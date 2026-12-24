"""IM-111 (#17). Simulated ARM management metadata, with no account or network."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import BytesIO, StringIO
import json
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import azure_access_plan as plan
import azure_direct_access as access
import check_edge_federation as federation
from azure_direct_access import activation, edge, host, sender, state, worker


class DirectAccessFixture(unittest.TestCase):
    def setUp(self):
        enter = self.enterContext
        self.log = enter(redirect_stdout(StringIO()))
        self.tenant, self.sub = str(uuid4()), str(uuid4())
        self.trust = {name: {"issuer": "https://issuer.invalid/private/", "subject": "private-" + name}
                      for name in access.PURPOSES}
        enter(patch.dict(os.environ, EXPECTED_TENANT=self.tenant, EXPECTED_SUBSCRIPTION=self.sub,
                         EDGE_FEDERATION=json.dumps(self.trust), OPERATION="inspect-direct-access",
                         TRIAL="", WINDOW_START="", TEST_QUEUE_ADMIN_GRANT=""))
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
        self.storage = enter(patch.object(sender, "check_storage"))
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


class DirectAccessTests(DirectAccessFixture):
    def test_matches_exact_bindings_without_revealing_values(self):
        self.assertTrue(access.inspect())
        self.cli.assert_called_once_with("role", "assignment", "list", "--scope", self.group, "--include-inherited",
                                         "--fill-principal-name", "false", "--fill-role-definition-name", "false")
        self.assertEqual(self.resolver.call_count, 2)
        self.resolver.assert_called_with(self.scope, "private", "client", worker.OBSERVER, "")
        self.assertEqual(self.storage.call_count, 2)
        self.storage.assert_called_with(self.scope)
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

    def test_only_first_standby_can_accept_a_stopped_detached_zero(self):
        props = self.app["properties"]
        props["runningStatus"] = "Stopped"
        with self.assertRaisesRegex(RuntimeError, "Unexpected stopped"):
            access.inspect_access(self.trust, allow_detached=True, allow_stopped=True)
        del props["configuration"]["ingress"]
        with self.assertRaisesRegex(RuntimeError, "Unexpected stopped"):
            access.inspect_access(self.trust, allow_detached=True)
        self.assertTrue(access.inspect_access(self.trust, allow_detached=True, allow_stopped=True))
        self.resolver.assert_called_with(self.scope, "private", "client", worker.IDLE, "", stopped=True)

    def test_explicitly_stopped_resolver_still_must_have_drained_zero(self):
        props = self.app["properties"]
        props["runningStatus"] = "Stopped"
        del props["configuration"]["ingress"]
        self.resolver.return_value = (self.app, 1)
        with self.assertRaisesRegex(RuntimeError, "idle TEST resolver"):
            access.inspect_access(self.trust, allow_detached=True, allow_stopped=True)
        self.cli.assert_not_called()

    def test_reject_changed_ingress_etag_or_revision(self):
        for change in ("configuration", "etag", "revision"):
            with self.subTest(change=change):
                before = deepcopy(self.app)

                def drift(*args):
                    if change == "configuration":
                        self.app["properties"]["configuration"].pop("ingress")
                    elif change == "revision":
                        self.app["properties"]["latestReadyRevisionName"] = "changed"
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
        self.assertFalse(self.assignments()[access.QUEUE_POLICY])
        other["properties"]["scope"] = self.scope + host.BUS + "/queues/preprocesspostcommand"
        self.assertTrue(all(self.assignments().values()))

    def test_prepared_state_grants_are_accepted_but_not_required_for_direct(self):
        baseline = self.assignments()
        self.assertTrue(all(baseline.values()))
        grants = access.prepared_state_grants(self.scope)
        self.assertEqual(12, len(grants))
        owners = {"storage": 0, "publisher": 1, "dispatcher": 2}
        optional = [self.role(owners[g.purpose], g.path, g.role) for g in grants]
        self.roles.extend(optional)
        self.assertEqual(baseline, self.assignments())
        # No new maintenance flag or mandatory grants for the old Direct path.
        self.roles.pop()
        self.assertEqual(baseline, self.assignments())
        original = self.roles.pop(0)
        self.assertFalse(self.assignments()["Edge publish on dispatch queue"])
        self.roles.insert(0, original)
        self.assertEqual(baseline, self.assignments())

    def test_prepared_state_near_matches_and_duplicates_remain_unexpected(self):
        optional = self.role(2, self.scope + host.STORAGE + "/tableServices/default/tables/TargetDeliveries",
                             access.TABLE_WRITER)
        self.roles.append(optional)
        self.assertTrue(self.assignments()[access.RESTRICTED])
        for change in ({"principalId": self.principals[0]},
                       {"scope": self.scope + host.STORAGE},
                       {"scope": self.scope.replace("rg-intelliman-test", "rg-intelliman-prod") + host.STORAGE
                                 + "/tableServices/default/tables/TargetDeliveries"},
                       {"roleDefinitionId": optional["properties"]["roleDefinitionId"].rsplit("/", 1)[0]
                                            + "/" + access.TABLE_READER},
                       {"principalType": "User"}, {"condition": "conditional"}):
            with self.subTest(field=list(change)), patch.dict(optional["properties"], change):
                self.assertFalse(self.assignments()[access.RESTRICTED])
        self.roles.append(optional)
        self.assertFalse(self.assignments()[access.RESTRICTED])
        self.roles.pop()
        self.assertTrue(self.assignments()[access.RESTRICTED])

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

    def owner_designation(self):
        subscription = f"/subscriptions/{self.sub}"
        item = {"principalId": str(uuid4()), "assignmentId": str(uuid4())}
        props = self.role(0, subscription, access.BUS_OWNER)["properties"]
        props.update(principalId=item["principalId"], principalType="User", condition=None, conditionVersion=None)
        path = subscription + "/providers/Microsoft.Authorization/roleAssignments/" + item["assignmentId"]
        return item, props, path

    def test_keeps_only_the_designated_existing_test_subscription_grant(self):
        item, props, path = self.owner_designation()
        self.inherited.append({"id": path, **props})
        self.roles.append(dict(id=path.upper(), properties=props))
        self.assertFalse(self.assignments()[access.QUEUE_POLICY])
        with patch.dict(os.environ, TEST_QUEUE_ADMIN_GRANT=json.dumps(item)):
            self.assertTrue(access.inspect())
            self.roles.pop(0)
            required = self.assignments()
            self.assertTrue(required[access.QUEUE_POLICY])
            self.assertFalse(required["Edge publish on dispatch queue"])
            self.roles.append(self.role(0, self.group, access.TABLE_WRITER))
            self.assertFalse(self.assignments()[access.RESTRICTED])
        receipt = self.log.getvalue()
        self.assertEqual(receipt.count("RETAINED - owner-designated TEST subscription Data Owner grant."), 1)
        self.assertIn("The designated administrator still has TEST queue data access.", receipt)
        self.assertIn("MATCH - " + access.QUEUE_POLICY, receipt)
        self.assertNotIn("REVIEW - other visible", receipt)
        for private in (*item.values(), self.sub):
            self.assertNotIn(private, receipt)

    def test_legacy_sender_or_other_human_still_blocks_with_designation(self):
        item, props, path = self.owner_designation()
        self.inherited.append({"id": path, **props})
        with patch.dict(os.environ, TEST_QUEUE_ADMIN_GRANT=json.dumps(item)):
            self.assertTrue(self.assignments()[access.QUEUE_POLICY])
            outsider = self.role(0, self.roles[0]["properties"]["scope"], activation.SENDER)
            outsider["properties"]["principalId"] = str(uuid4())
            self.roles.append(outsider)
            self.assertFalse(self.assignments()[access.QUEUE_POLICY])
            self.roles.pop()
            self.inherited.append({**self.inherited[0], "principalId": str(uuid4())})
            self.assertFalse(self.assignments()[access.QUEUE_POLICY])

    def test_rejects_near_matches_in_both_azure_assignment_views(self):
        item, props, path = self.owner_designation()
        with patch.dict(os.environ, TEST_QUEUE_ADMIN_GRANT=json.dumps(item)):
            for changed_id, changes in (
                    (path + "-rotated", {}), (path, {"principalType": "ServicePrincipal"}),
                    (path, {"principalType": "Group"}), (path, {"principalType": None}),
                    (path, {"condition": "limited"}), (path, {"conditionVersion": "2.0"}),
                    (path, {"scope": self.group}), (path, {"scope": self.scope + host.BUS}),
                    (path, {"roleDefinitionId": props["roleDefinitionId"].replace(access.BUS_OWNER, activation.SENDER)}),
                    (path, {"roleDefinitionId": props["roleDefinitionId"].replace(self.sub, str(uuid4()))}),
                    (path, {"roleDefinitionId": props["roleDefinitionId"].replace(access.BUS_OWNER, activation.RECEIVER)})):
                with self.subTest(fields=list(changes)):
                    current = {**props, **changes}
                    self.inherited.append({"id": changed_id, **current})
                    self.assertFalse(self.assignments()[access.QUEUE_POLICY])
                    self.inherited.pop()
                    self.roles.append(dict(id=changed_id, properties=current))
                    self.assertFalse(self.assignments()[access.QUEUE_POLICY])
                    self.roles.pop()

    def test_invalid_designation_and_prod_scope_never_clear_queue_access(self):
        item, _, _ = self.owner_designation()
        for raw in ("null", "{}", "not-json", json.dumps(list(item.values())),
                    json.dumps({**item, "principalId": self.principals[1]}),
                    json.dumps({**item, "assignmentId": "00000000-0000-0000-0000-000000000000"}),
                    json.dumps({**item, "role": "Reader"}),
                    json.dumps(item)[:-1] + ',"assignmentId":"duplicate"}', " " * 257):
            with patch.dict(os.environ, TEST_QUEUE_ADMIN_GRANT=raw), self.assertRaises((ValueError, RuntimeError)):
                self.assignments()
        with patch.dict(os.environ, TEST_QUEUE_ADMIN_GRANT=json.dumps(item)), \
                self.assertRaisesRegex(RuntimeError, "Invalid TEST queue administrator designation"):
            access.assignments(self.scope.replace("rg-intelliman-test", "rg-intelliman-prod"),
                               dict(zip((*access.PURPOSES, "dispatcher"), self.principals, strict=True)))
        self.cli.assert_not_called()

    def test_reports_only_distinct_role_and_scope_categories_for_extra_bus_grants(self):
        queue = self.scope + host.BUS + "/queues/dispatchpostcommand"
        private_principal = str(uuid4())
        for path, role in [(queue, activation.SENDER), (queue.upper(), activation.SENDER),
                           (self.scope + host.BUS, activation.RECEIVER), (self.group, access.BUS_OWNER),
                           (queue + "-unrelated", access.BUS_OWNER), (queue, access.BLOB_WRITER)]:
            extra = self.role(0, path, role)
            extra["properties"]["principalId"] = private_principal
            self.roles.append(extra)
        self.inherited.append(self.roles[-3]["properties"])
        self.assertFalse(access.inspect())
        diagnostics = [line for line in self.log.getvalue().splitlines() if line.startswith("REVIEW -")]
        self.assertCountEqual(diagnostics, ["REVIEW - other visible sender permission: dispatch queue.",
                                           "REVIEW - other visible receiver permission: Service Bus namespace.",
                                           "REVIEW - other visible data owner permission: resource group or inherited."])
        for private in (private_principal, self.group, self.sub, self.tenant, activation.RECEIVER):
            self.assertNotIn(private, self.log.getvalue())
        self.assertIn("BLOCKED - " + access.QUEUE_POLICY, self.log.getvalue())
        self.assertIn("MATCH - " + access.RESTRICTED, self.log.getvalue())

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

    def test_absent_tables_active_consumers_or_running_sender_stop_inspection(self):
        for call, value in [(self.tables, (set(), False)), (self.power, "Running"), (self.resolver, (self.app, 1))]:
            old = call.return_value
            call.return_value = value
            with self.assertRaises(RuntimeError):
                access.inspect()
            call.return_value = old


class EdgeFederationTests(DirectAccessFixture):
    def setUp(self):
        super().setUp()
        self.errors = self.enterContext(redirect_stderr(StringIO()))

    def check(self, mode="compare", result=0, payload=None):
        data = json.dumps(self.trust).encode() if payload is None else payload
        self.assertEqual(federation.main([mode], BytesIO(data)), result)
        for secret in [self.sub, self.tenant, *self.principals, "issuer.invalid", "private-", "untrusted!"]:
            self.assertNotIn(secret, self.log.getvalue() + self.errors.getvalue())
        self.resolver.assert_not_called()
        self.storage.assert_not_called()

    def test_validates_both_bindings_offline(self):
        self.trust["storage"]["subject"] = "s" * 600
        self.trust["storage"]["issuer"] = "https://[::1]:8443/allowed%2Fpath"
        self.check("validate")
        self.scope_check.assert_not_called()
        self.cli.assert_not_called()
        self.assertIn("format", self.log.getvalue())

    def test_rejects_invalid_private_inputs_before_azure(self):
        for field, bad in [("subject", ""), ("subject", "s" * 601), ("subject", "private-*"),
                           ("issuer", "https://issuer.invalid/" + "x" * 600),
                           ("issuer", "https://user@issuer.invalid"), ("issuer", "https://*.invalid/"),
                           ("issuer", "https://[::1]extra/"), ("issuer", "https://issuer.invalid/%GG"),
                           ("issuer", "https://issuer.invalid:99999"), ("issuer", "https://issuer.invalid:"),
                           ("issuer", "https://bad host/"), ("issuer", "https://issuer.invalid/?"),
                           ("issuer", "https://issuer.invalid/#"), ("issuer", "https://issuer.invalid\\path")]:
            with self.subTest(field=field), patch.dict(self.trust["storage"], {field: bad}):
                self.check(result=2)
                with self.assertRaises((ValueError, RuntimeError)):
                    access.expected_trust(json.dumps(self.trust))
        for payload in (b"", b"{}", b"\xff", b'{"untrusted!":1,"untrusted!":2}'):
            self.check(result=2, payload=payload)
        self.check("apply", result=2)
        self.scope_check.assert_not_called()
        self.assertNotIn("MATCH", self.log.getvalue())

    def test_no_expectation_cannot_claim_existing_credentials_match(self):
        def check_environment(*args):
            self.assertNotIn("EDGE_FEDERATION", os.environ)
            return self.scope

        self.scope_check.side_effect = check_environment
        self.federation[self.paths[0]] = []
        self.assertEqual(federation.main(["inventory"], None), 0)
        self.assertNotIn("EDGE_FEDERATION", os.environ)
        self.assertIn("ABSENT Edge storage", self.log.getvalue())
        self.assertIn("UNVERIFIED Edge publisher", self.log.getvalue())
        self.assertNotIn("MATCH Edge", self.log.getvalue())

    def test_exact_private_comparison_uses_only_metadata(self):
        self.check()
        self.assertIn("MATCH Edge publisher", self.log.getvalue())
        self.assertIn("MATCH Edge storage", self.log.getvalue())
        self.assertIn("6 of 6", self.log.getvalue())
        self.assertEqual(self.scope_check.call_count, 2)
        self.cli.assert_called_once_with("role", "assignment", "list", "--scope", self.group, "--include-inherited",
                                         "--fill-principal-name", "false", "--fill-role-definition-name", "false")

    def test_misbound_or_multiple_credentials_are_distinct_from_absence(self):
        self.federation[self.paths[0]] *= 2
        self.federation[self.paths[1]][0]["properties"]["issuer"] = "https://issuer.invalid/private"
        self.check(result=1)
        self.assertIn("MULTIPLE Edge storage", self.log.getvalue())
        self.assertIn("MISMATCH Edge publisher", self.log.getvalue())
        self.assertNotIn("ABSENT", self.log.getvalue())

    def test_each_role_and_queue_isolation_check_is_required(self):
        self.inherited.append(dict(principalId=str(uuid4()), roleDefinitionId="/roles/" + access.BUS_OWNER))
        self.check(result=1)
        self.assertIn("Unexpected queue data access REVIEW", self.log.getvalue())
        self.inherited.clear()
        self.inherited.append(dict(principalId=self.principals[0]))
        self.check(result=1)
        self.assertIn("Named role scopes REVIEW", self.log.getvalue())
        self.inherited.clear()
        self.roles.pop()
        self.check(result=1)
        self.assertIn("5 of 6", self.log.getvalue())

    def test_external_dispatcher_binding_never_passes(self):
        self.federation[self.paths[2]] = self.federation[self.paths[0]]
        self.check(result=1)
        self.assertIn("UNEXPECTED Dispatcher", self.log.getvalue())

    def test_changed_identity_or_incomplete_response_never_prints_a_match(self):
        original = access.identity_records(self.scope)
        changed = deepcopy(original)
        changed.bindings["storage"].clear()
        with patch.object(access, "identity_records", side_effect=[original, changed]):
            self.check(result=2)
        for invalid in (None, {}, "untrusted!", [None], [{}]):
            self.federation[self.paths[2]] = invalid
            self.check(result=2)
        self.assertNotIn("MATCH", self.log.getvalue())

    def test_changed_client_id_alone_stops_comparison(self):
        def rotate_client(*args):
            self.items[self.paths[0]]["properties"]["clientId"] = str(uuid4())
            return []

        self.cli.side_effect = rotate_client
        self.check(result=2)
        self.assertNotIn("MATCH", self.log.getvalue())
        self.assertIn("inconclusive", self.errors.getvalue())

    def test_suppresses_provider_error_and_rejects_tty_or_extra_args(self):
        with patch.object(host, "checked_scope", side_effect=RuntimeError("untrusted!")):
            self.check(result=2)
        stream = BytesIO(b"untrusted!")
        with patch.object(stream, "isatty", return_value=True):
            self.assertEqual(federation.main(["compare"], stream), 2)
            self.assertEqual(stream.tell(), 0)
        self.assertEqual(federation.main(["compare", "untrusted!"], None), 2)
        self.assertNotIn("untrusted!", self.errors.getvalue())
        self.scope_check.assert_not_called()


class AccessPlanTests(DirectAccessFixture):
    def setUp(self):
        super().setUp()
        self.owners = dict(zip(("storage", "publisher", "dispatcher"), self.principals))
        self.grants = access.grants(self.scope)
        self.template = self.enterContext(patch.object(host, "template", return_value="pinned.json"))
        self.requests = []
        self.actor = "user"
        self.creates = [self.create(row["properties"]) for row in self.roles]
        self.cli.side_effect = self.execute

    def create(self, grant):
        name = str(uuid4())
        kind = "Microsoft.Authorization/roleAssignments"
        resource = f"{grant['scope']}/providers/{kind}/{name}"
        index = self.principals.index(grant["principalId"])
        principal = f"[reference('{self.paths[index]}', '2024-11-30').principalId]"
        props = dict(roleDefinitionId=grant["roleDefinitionId"], principalId=principal)
        after = dict(id=resource, name=name, resourceGroup=host.GROUP, type=kind, apiVersion="2022-04-01",
                     properties=props)
        return dict(resourceId=resource, changeType="Create", before=None, after=after)

    def execute(self, *args):
        if args == ("account", "show"):
            return {"user": {"type": self.actor}}
        if args[:3] == ("role", "assignment", "list"):
            return self.inherited
        self.assertEqual(args[:3], ("deployment", "group", "what-if"))
        for key, value in [("--subscription", self.sub), ("--resource-group", host.GROUP),
                           ("--validation-level", "Provider"), ("--mode", "Incremental"),
                           ("--template-file", "pinned.json"), ("--result-format", "FullResourcePayloads")]:
            self.assertEqual(args[args.index(key) + 1], value)
        self.requests.append(args)
        changes = [dict(changeType="Ignore", unsupportedReason=None)]
        if "--parameters" in args:
            changes.extend(self.creates)
        return dict(status="Succeeded", changes=changes)

    def test_what_if_selects_only_missing_grants_and_preserves_bus_blocker(self):
        self.roles = self.roles[1:2]
        self.creates.pop(1)
        self.inherited.append(dict(principalId=str(uuid4()), roleDefinitionId=access.BUS_OWNER))
        plan.preview("test")
        self.assertEqual(len(self.requests), 2)
        self.assertNotIn("--parameters", self.requests[0])
        params = self.requests[1]
        self.assertCountEqual(params[params.index("--parameters") + 1:params.index("--no-pretty-print")],
                              ["edgePublish=true", "edgeMedia=true", "dispatcherMedia=true",
                               "edgeObservations=true", "edgeProgress=true"])
        self.template.assert_called_with("test", plan.model.TEST)
        log = self.log.getvalue()
        self.assertIn("BLOCKED - additional visible", log)
        self.assertIn("PRESENT - Dispatcher receive", log)
        self.assertEqual(log.count("PROPOSED - "), 5)
        for private in [self.sub, self.tenant, *self.principals, *self.paths, "issuer.invalid"]:
            self.assertNotIn(private, log)

    def test_complete_inventory_uses_only_empty_defaults(self):
        plan.preview("test")
        self.assertEqual(len(self.requests), 1)
        self.assertNotIn("--parameters", self.requests[0])
        self.assertEqual(self.log.getvalue().count("PRESENT - "), 6)

    def test_identity_or_grant_drift_invalidates_result(self):
        original = plan.inventory(self.scope)
        for changed in [({**original[0], "publisher": str(uuid4())}, original[1]),
                        (original[0], {**original[1], access.QUEUE_POLICY: False})]:
            with patch.object(plan, "inventory", side_effect=[original, changed]), self.assertRaises(RuntimeError):
                plan.preview("test")
        self.assertNotIn("PRESENT", self.log.getvalue())

    def test_reject_workflow_user_excess_access_or_unpinned_model_before_what_if(self):
        self.actor = "servicePrincipal"
        with self.assertRaises(RuntimeError):
            plan.preview("test")
        self.actor = "user"
        self.roles.append(self.roles[0])
        with self.assertRaises(RuntimeError):
            plan.preview("test")
        self.template.side_effect = RuntimeError()
        with self.assertRaises(RuntimeError):
            plan.preview("test")
        self.assertFalse(self.requests)

    def check(self, **changes):
        result = {"status": "Succeeded", "changes": self.creates, **changes}
        plan.check_changes(result, self.scope, self.owners, self.grants)

    def test_accepts_resolved_and_exact_unresolved_managed_identity(self):
        self.check()
        for row, role in zip(self.creates, self.roles, strict=True):
            row["after"]["properties"].update(principalId=role["properties"]["principalId"],
                                               principalType="ServicePrincipal")
        self.check()

    def test_default_and_missing_only_plans_reject_existing_receiver_redeployment(self):
        receiver = {**self.creates[1], "changeType": "NoChange"}
        other_grants = {k: v for k, v in self.grants.items() if k != "dispatcherReceive"}
        for missing, changes in [({}, []), (other_grants, self.creates[:1] + self.creates[2:])]:
            result = dict(status="Succeeded", changes=[*changes, receiver])
            with self.subTest(selected=len(missing)), self.assertRaises(RuntimeError):
                plan.check_changes(result, self.scope, self.owners, missing)

    def test_unsupported_reason_invalidates_even_ignored_entry(self):
        with self.assertRaises(RuntimeError):
            self.check(changes=[*self.creates, dict(changeType="Ignore", unsupportedReason="unknown")])

    def test_incomplete_or_unexpected_plan_fails(self):
        for case in [dict(status="Failed"), dict(error="test"), dict(potentialChanges=["unresolved"]),
                     dict(diagnostics=["incomplete"]), dict(changes=self.creates[1:]),
                     dict(changes=self.creates * 2), dict(changes=None)]:
            with self.subTest(case=list(case)), self.assertRaises(RuntimeError):
                self.check(**case)
        for kind in ["Create", "Modify", "Delete", "Unsupported", "Deploy"]:
            with self.subTest(kind=kind), self.assertRaises(RuntimeError):
                self.check(changes=[*self.creates, {**self.creates[0], "changeType": kind}])

    def test_reject_other_owner_scope_role_or_condition(self):
        row = self.creates[0]
        props = row["after"]["properties"]
        for change in [dict(principalId=self.principals[0]),
                       dict(principalId=props["principalId"].replace("publisher", "storage")),
                       dict(principalType="User"), dict(condition="restricted"),
                       dict(roleDefinitionId=props["roleDefinitionId"].replace(self.sub, str(uuid4()))),
                       dict(roleDefinitionId=props["roleDefinitionId"].replace(activation.SENDER, access.BUS_OWNER))]:
            with self.subTest(field=list(change)), patch.dict(props, change), self.assertRaises(RuntimeError):
                self.check()
        for target in [self.group, self.scope + host.BUS, self.scope + host.BUS + "/queues/preprocesspostcommand"]:
            broader = self.create(self.role(1, target, activation.SENDER)["properties"])
            with patch.dict(row, broader), self.assertRaises(RuntimeError):
                self.check()
        with patch.dict(row["after"], id=self.creates[1]["resourceId"]), self.assertRaises(RuntimeError):
            self.check()
