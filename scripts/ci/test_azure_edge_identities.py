"""IM-111 (#17). Exercise identity bootstrap without a login or network access."""
from contextlib import redirect_stdout
from copy import deepcopy
import hashlib
from io import StringIO
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import azure_edge_identities as edge
from azure_edge_identities import host


class EdgeIdentityChecks(unittest.TestCase):
    def setUp(self):
        enter = self.enterContext
        self.log = enter(redirect_stdout(StringIO()))
        self.tenant = str(uuid4())
        enter(patch.dict(os.environ, ATTEMPT="1", QUEUE_RUN="", EXPECTED_TENANT=self.tenant))
        self.directory = Path(enter(tempfile.TemporaryDirectory()))
        self.file = self.directory / "intelliman-edge-identities.json"
        self.file.write_bytes(b"fixture")
        enter(patch.object(edge, "TEMPLATE", ("edge-identities", hashlib.sha256(b"fixture").hexdigest())))
        root = "/subscriptions/example/resourceGroups/rg-intelliman-test/providers/"
        self.scope = enter(patch.object(host, "checked_scope", return_value=root))
        self.collection = root + "Microsoft.ManagedIdentity/userAssignedIdentities"
        self.names = ["intelliman-edge-storage-test-identity", "intelliman-edge-publisher-test-identity"]
        self.targets = [self.identity(name) for name in self.names]
        self.existing = [self.identity("intelliman-dispatcher-test-identity")]
        self.credentials = {row["id"] + "/federatedIdentityCredentials": [] for row in self.targets}
        self.changes = [{"changeType": "Create", "resourceId": row["id"]} for row in self.targets]
        self.preview = {"status": "Succeeded", "changes": self.changes}
        self.prior = []
        self.after = self.targets
        self.outcome = "Succeeded"
        self.inventory = enter(patch.object(host, "get_list", side_effect=self.list_resources))
        self.cli = enter(patch.object(host, "az", side_effect=self.respond))

    def identity(self, name):
        return {"name": name, "id": f"{self.collection}/{name}", "type": "Microsoft.ManagedIdentity/userAssignedIdentities",
                "location": "westus2", "tags": {"purpose": name.removesuffix("-identity")},
                "properties": {"tenantId": self.tenant, "clientId": str(uuid4()), "principalId": str(uuid4())}}

    def list_resources(self, path, version):
        self.assertEqual(version, "2024-11-30")
        return self.existing if path == self.collection else self.credentials[path]

    def respond(self, *args):
        self.assertEqual(args[:2], ("deployment", "group"))
        self.assertEqual(args[args.index("--resource-group") + 1], host.GROUP)
        if args[2] == "list":
            self.assertEqual(args[-1], "[?name=='intelliman-test-edge-identities'].name")
            return self.prior
        self.assertEqual(args[args.index("--mode") + 1], "Incremental")
        self.assertEqual(args[args.index("--name") + 1], "intelliman-test-edge-identities")
        self.assertEqual(args[args.index("--template-file") + 1], str(self.file))
        self.assertEqual(args[args.index("--validation-level") + 1], "Provider")
        if args[2] == "what-if":
            self.assertIn("--no-prompt", args)
            return self.preview
        if args[2] == "create":
            self.existing.extend(self.after)
            if self.outcome == "timeout":
                raise TimeoutError(self.tenant)
            return {"properties": {"provisioningState": self.outcome}}
        self.assertEqual(args[2], "validate")
        return {"properties": {"provisioningState": "Succeeded"}}

    def operations(self):
        return [c.args[2] for c in self.cli.call_args_list]

    def test_validation_only(self):
        self.changes.extend([{"changeType": "Ignore"}, {"changeType": "NoChange"}])
        edge.run("validate-identities", self.directory)
        self.assertEqual(self.operations(), ["validate", "what-if"])

    def test_single_write_reads_back_both_and_never_updates_or_prints_ids(self):
        edge.run("provision-identities", self.directory)
        self.assertEqual(self.scope.call_count, 3)
        for operation in edge.OPERATIONS:
            edge.run(operation, self.directory)
        self.assertEqual(self.operations(), ["validate", "what-if", "list", "create"])
        for row in self.targets:
            for value in row["properties"].values():
                self.assertNotIn(value, self.log.getvalue())

    def test_missing_partial_duplicate_or_mismatched_ownership(self):
        with self.assertRaises(RuntimeError):
            edge.run("check-identities", self.directory)
        one, two = self.targets
        for rows in ([one], [one, one], [one, dict(two, location="eastus")], [one, dict(two, tags={})],
                     [one, dict(two, id=one["id"])], [one, dict(two, type="other")],
                     [one, self.identity(self.names[1].upper())]):
            self.existing = rows
            with self.assertRaises(RuntimeError):
                edge.run("provision-identities", self.directory)
        self.cli.assert_not_called()

    def test_wrong_tenant_shared_or_empty_identifiers(self):
        for k, value in (("tenantId", str(uuid4())), ("principalId", "0" * 32),
                         ("clientId", self.targets[0]["properties"]["clientId"]),
                         ("principalId", self.targets[0]["properties"]["principalId"])):
            self.existing = deepcopy(self.targets)
            self.existing[1]["properties"][k] = value
            with self.assertRaises(RuntimeError):
                edge.run("provision-identities", self.directory)
        self.cli.assert_not_called()

    def test_unexpected_issuer_on_either_identity(self):
        self.existing = self.targets
        for records in self.credentials.values():
            records.append({"issuer": "unapproved"})
            with self.assertRaisesRegex(RuntimeError, "federation"):
                edge.run("provision-identities", self.directory)
            records.clear()
        self.cli.assert_not_called()

    def test_reject_queue_context_unknown_action_retry_or_changed_template_before_access(self):
        for op, attempt, queue in (("provision-state", "1", ""), ("check-identities", "1", "x"),
                                   ("provision-identities", "2", "")):
            with patch.dict(os.environ, ATTEMPT=attempt, QUEUE_RUN=queue), self.assertRaises(RuntimeError):
                edge.run(op, self.directory)
        self.file.write_bytes(b"changed")
        with self.assertRaises(RuntimeError):
            edge.run("provision-identities", self.directory)
        self.scope.assert_not_called()
        self.cli.assert_not_called()

    def test_incomplete_unexpected_or_wrong_preview(self):
        for status, changes in (("Failed", self.changes), ("Succeeded", self.changes[:1]),
                                ("Succeeded", self.changes[:1] * 2),
                                ("Succeeded", [*self.changes, {"changeType": "Modify"}]),
                                ("Succeeded", [*self.changes, {"changeType": "Create", "resourceId": "other"}])):
            self.preview = {"status": status, "changes": changes}
            with self.assertRaises(RuntimeError):
                edge.run("provision-identities", self.directory)
        self.assertNotIn("create", self.operations())

    def test_prior_deployment_or_concurrent_creation(self):
        self.prior = ["intelliman-test-edge-identities"]
        with self.assertRaises(RuntimeError):
            edge.run("provision-identities", self.directory)
        self.prior = []
        self.inventory.side_effect = [[], self.targets, [], []]
        with self.assertRaises(RuntimeError):
            edge.run("provision-identities", self.directory)
        self.assertNotIn("create", self.operations())

    def test_lost_response_only_reconciled_by_read(self):
        self.outcome = "timeout"
        with self.assertRaisesRegex(RuntimeError, "check-identities.*Do not retry"):
            edge.run("provision-identities", self.directory)
        edge.run("check-identities", self.directory)
        self.assertNotIn(self.tenant, self.log.getvalue())
        self.assertEqual(self.operations(), ["validate", "what-if", "list", "create"])

    def test_partial_readback_is_uncertain(self):
        self.after = self.targets[:1]
        with self.assertRaisesRegex(RuntimeError, "Do not retry"):
            edge.run("provision-identities", self.directory)
        self.assertEqual(self.operations().count("create"), 1)
