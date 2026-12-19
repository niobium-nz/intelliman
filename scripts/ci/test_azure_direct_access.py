"""IM-111 (#17). Simulated ARM management metadata, with no account or network."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import azure_direct_access as access
from azure_direct_access import activation, edge, host, preview, sender, state, worker


class DirectAccessTests(unittest.TestCase):
    def setUp(self):
        enter = self.enterContext
        self.log = enter(redirect_stdout(StringIO()))
        self.tenant, self.sub = str(uuid4()), str(uuid4())
        self.trust = {name: {"issuer": "https://issuer.invalid/private/", "subject": "private-" + name}
                      for name in access.PURPOSES}
        enter(patch.dict(os.environ, EXPECTED_TENANT=self.tenant, EXPECTED_SUBSCRIPTION=self.sub,
                         EDGE_FEDERATION=json.dumps(self.trust), OPERATION="inspect-direct-access",
                         TRIAL="", WINDOW_START=""))
        self.group = f"/subscriptions/{self.sub}/resourceGroups/{host.GROUP}"
        self.scope = self.group + "/providers/"
        self.paths = [self.scope + edge.TYPE + "/" + n for n in edge.NAMES]
        self.paths.append(self.scope + host.hosting_ids("Dispatcher")[2])
        self.items, self.federation = {}, {}
        self.principals = [str(uuid4()) for _ in self.paths]
        for i, path in enumerate(self.paths):
            name = path.split("/")[-1]
            props = dict(tenantId=self.tenant, principalId=self.principals[i], clientId=str(uuid4()))
            self.items[path] = dict(id=path, type=edge.TYPE, name=name, location="westus2",
                                    tags={"purpose": name.removesuffix("-identity")}, properties=props)
            self.federation[path] = [] if i == 2 else [
                {"properties": {**self.trust[access.PURPOSES[i]], "audiences": [access.AUDIENCE]}}]
        queue = self.scope + host.BUS + "/queues/dispatchpostcommand"
        media = self.scope + host.STORAGE + "/blobServices/default/containers/intelliman-media"
        self.roles = [self.role(1, queue, activation.SENDER), self.role(2, queue, activation.RECEIVER),
                      self.role(0, media, access.BLOB_WRITER), self.role(2, media, activation.BLOB_READER)]
        for name in ("SourceObservations", "FacebookPollProgress"):
            path = self.scope + host.STORAGE + "/tableServices/default/tables/" + name
            self.roles.append(self.role(0, path, access.TABLE_WRITER))
        self.inherited = []
        self.scope_check = enter(patch.object(host, "checked_scope", return_value=self.scope))
        enter(patch.object(host, "verify"))
        self.tables = enter(patch.object(state, "inventory", return_value=(set(), True)))
        self.power = enter(patch.object(activation, "running", return_value="Stopped"))
        enter(patch.object(sender, "context", return_value=("private", "client")))
        self.resolver_path = self.scope + sender.RESOURCE
        self.app = dict(etag="private-etag", properties=dict(latestReadyRevisionName="ready",
                        configuration=dict(ingress=dict(external=True)), template=dict(containers=[])))
        self.items[self.resolver_path] = self.app
        self.apps = [self.scope + host.hosting_ids(role)[1] for role in host.ROLES]
        enter(patch.object(host, "inventory", return_value=[p.lower() for p in self.apps + [self.resolver_path]]))
        self.draining = 0
        for name in host.QUEUES:
            self.items[activation.queue(self.scope, name)] = dict(properties=dict(
                status="Active", messageCount=0,
                countDetails=dict(activeMessageCount=0, deadLetterMessageCount=0, scheduledMessageCount=0)))
        self.resolver = enter(patch.object(worker, "snapshot", return_value=(self.app, 0)))
        self.snapshot = enter(patch.object(preview, "snapshot", return_value=self.resolver_path + "/revisions/ready"))
        enter(patch.object(host, "read_resource", side_effect=lambda path, version: self.items[path]))
        enter(patch.object(host, "get_list", side_effect=self.list_resources))
        self.cli = enter(patch.object(host, "az", return_value=self.inherited))

    def role(self, owner, path, role):
        definition = f"/subscriptions/{self.sub}/providers/Microsoft.Authorization/roleDefinitions/{role}"
        return {"properties": dict(scope=path, roleDefinitionId=definition, principalType="ServicePrincipal",
                                   principalId=self.principals[owner])}

    def list_resources(self, path, version=None):
        if path.endswith("/revisions"):
            self.assertIn(path.removesuffix("/revisions"), self.apps)
            return [dict(properties=dict(replicas=self.draining))]
        if path == self.scope + "Microsoft.Authorization/roleAssignments":
            self.assertEqual(version, "2022-04-01")
            return self.roles
        self.assertTrue(path.endswith("/federatedIdentityCredentials"))
        self.assertEqual(version, edge.VERSION)
        return self.federation[path.removesuffix("/federatedIdentityCredentials")]

    def test_matches_exact_bindings_without_revealing_values(self):
        self.assertTrue(access.inspect())
        self.cli.assert_called_once_with("role", "assignment", "list", "--scope", self.group, "--include-inherited",
                                         "--fill-principal-name", "false", "--fill-role-definition-name", "false")
        self.assertEqual(self.resolver.call_count, 2)
        self.resolver.assert_called_with(self.scope, "private", "client", worker.OBSERVER, "")
        self.assertEqual(self.snapshot.call_count, 2)
        self.assertEqual(self.power.call_count, 4)
        self.assertNotIn("EDGE_FEDERATION", os.environ)
        for private in [self.sub, self.tenant, *self.principals, "issuer.invalid", "private-publisher"]:
            self.assertNotIn(private, self.log.getvalue())

    def test_detached_inspection_does_not_authorize_a_second_detachment(self):
        del self.app["properties"]["configuration"]["ingress"]
        self.assertTrue(access.inspect())
        self.resolver.assert_called_with(self.scope, "private", "client", worker.IDLE, "")
        self.assertIn("ingress absent. Replicas 0", self.log.getvalue())
        self.assertNotIn("private-etag", self.log.getvalue())
        with self.assertRaisesRegex(RuntimeError, "idle TEST resolver"):
            access.inspect_access(self.trust)
        self.cli.assert_called_once()

    def test_reject_same_revision_with_changed_ingress_or_etag(self):
        for change in ("configuration", "etag"):
            with self.subTest(change=change):
                before = deepcopy(self.app)
                def drift(*args):
                    if change == "configuration":
                        self.app["properties"]["configuration"].pop("ingress")
                    else:
                        self.app["etag"] = "changed"
                    return []
                self.cli.side_effect = drift
                self.resolver.side_effect = [(before, 0), (self.app, 0)]
                with self.assertRaisesRegex(RuntimeError, "observed resolver changed"):
                    access.inspect_access(self.trust, allow_detached=True)
                self.app.update(before)

    def test_reject_drift_within_one_observation(self):
        stale = deepcopy(self.app)
        stale["properties"]["template"]["containers"].append("different")
        self.resolver.return_value = (stale, 0)
        with self.assertRaisesRegex(RuntimeError, "during observation"):
            access.inspect()
        self.cli.assert_not_called()

    def test_draining_consumer_or_work_in_either_queue_blocks_access_check(self):
        self.draining = 1
        with self.assertRaisesRegex(RuntimeError, "draining"):
            access.inspect()
        self.draining = 0
        for name in host.QUEUES:
            details = self.items[activation.queue(self.scope, name)]["properties"]["countDetails"]
            with patch.dict(details, scheduledMessageCount=1), self.assertRaisesRegex(RuntimeError, "empty"):
                access.inspect()
        self.cli.assert_not_called()

    def test_each_missing_grant_blocks(self):
        for i in range(len(self.roles)):
            value = self.roles.pop(i)
            with self.subTest(i=i):
                checks = self.assignments()
                self.assertEqual(list(checks.values()).count(False), 1)
            self.roles.insert(i, value)

    def assignments(self):
        return access.assignments(self.scope, dict(zip(("storage", "publisher", "dispatcher"), self.principals)))

    def test_wrong_owner_scope_or_role_never_suffices(self):
        row = self.roles[0]["properties"]
        for change in [dict(principalId=self.principals[0]), dict(scope=self.scope + host.BUS),
                       dict(roleDefinitionId=activation.SENDER), dict(principalType="User"), dict(condition="restricted")]:
            with self.subTest(field=list(change)), patch.dict(row, change):
                self.assertFalse(self.assignments()["Edge publish on dispatch queue"])

    def test_duplicate_or_excess_grants_and_legacy_publisher_block(self):
        for extra in [self.roles[0], self.role(0, self.group, access.TABLE_WRITER)]:
            self.roles.append(extra)
            self.assertFalse(all(self.assignments().values()))
            self.roles.pop()
        self.inherited.append(dict(principalId=self.principals[2]))
        self.assertFalse(all(self.assignments().values()))
        self.inherited.clear()
        other = self.role(1, self.roles[0]["properties"]["scope"], activation.SENDER)
        other["properties"]["principalId"] = str(uuid4())
        self.roles.append(other)
        self.assertFalse(self.assignments()["No other visible built-in bus data grants on dispatch queue"])
        other["properties"]["scope"] = self.scope + host.BUS + "/queues/preprocesspostcommand"
        self.assertTrue(all(self.assignments().values()))

    def test_other_bus_data_roles_observed_at_parent_scopes_but_not_reader(self):
        other = self.role(1, self.scope + host.BUS, access.BUS_OWNER)
        other["properties"]["principalId"] = str(uuid4())
        self.roles.append(other)
        self.assertFalse(all(self.assignments().values()))
        self.roles.pop()
        self.inherited.append(other["properties"])
        self.assertFalse(all(self.assignments().values()))
        other["properties"]["roleDefinitionId"] = "/roles/reader"
        self.roles.append(other)
        self.assertTrue(all(self.assignments().values()))

    def test_no_config_never_matches_even_with_two_credentials(self):
        os.environ["EDGE_FEDERATION"] = ""
        self.assertFalse(access.inspect())

    def test_issuer_subject_audience_and_inventory_must_match(self):
        path = self.paths[0]
        rows = self.federation[path]
        for change in [dict(issuer="https://other.invalid"), dict(subject="different"),
                       dict(audiences=["other"]), dict(claimsMatchingExpression={"value": "other"})]:
            with patch.dict(rows[0]["properties"], change):
                self.assertFalse(all(access.identities(self.scope, self.trust)[1].values()))
        for extra in [[], rows * 2, self.federation[self.paths[1]]]:
            self.federation[path] = extra
            self.assertFalse(all(access.identities(self.scope, self.trust)[1].values()))
        self.federation[path] = rows
        self.federation[self.paths[2]] = rows
        self.assertFalse(all(access.identities(self.scope, self.trust)[1].values()))

    def test_malformed_or_shared_trust_fails_before_account_access(self):
        value = self.trust["storage"]
        for bad in ["null", "{}", '{"storage":1,"storage":2}', json.dumps(dict(storage=value, publisher=value)),
                    json.dumps(self.trust).replace("https:", "http:")]:
            with patch.dict(os.environ, EDGE_FEDERATION=bad), self.assertRaises((ValueError, RuntimeError)):
                access.inspect()
        self.scope_check.assert_not_called()

    def test_distinct_issuers_cannot_reuse_the_same_subject(self):
        storage = self.trust["storage"]
        publisher = dict(issuer="https://another.invalid/", subject=storage["subject"])
        os.environ["EDGE_FEDERATION"] = json.dumps(dict(storage=storage, publisher=publisher))
        with self.assertRaisesRegex(RuntimeError, "distinct"):
            access.inspect()
        self.scope_check.assert_not_called()

    def test_reject_wrong_identity_or_tenant(self):
        item = self.items[self.paths[0]]
        for change in [dict(tenantId=str(uuid4())), dict(principalId=self.principals[2]), dict(clientId="0" * 32)]:
            with patch.dict(item["properties"], change), self.assertRaises(RuntimeError):
                access.identities(self.scope, self.trust)
        with patch.dict(item, tags={}), self.assertRaises(RuntimeError):
            access.identities(self.scope, self.trust)

    def test_never_accepts_publication_or_trial_inputs(self):
        for env in [dict(OPERATION="publish"), dict(TRIAL="unexpected"), dict(WINDOW_START="unexpected")]:
            with patch.dict(os.environ, env), self.assertRaises(RuntimeError):
                access.inspect()
        self.scope_check.assert_not_called()

    def test_absent_tables_active_consumers_or_changed_sender_stop_inspection(self):
        for call, value in [(self.tables, (set(), False)), (self.power, "Running"), (self.resolver, (self.app, 1))]:
            old = call.return_value
            call.return_value = value
            with self.assertRaises(RuntimeError):
                access.inspect()
            call.return_value = old
        self.snapshot.side_effect = ["earlier", "later"]
        with self.assertRaises(RuntimeError):
            access.inspect()
