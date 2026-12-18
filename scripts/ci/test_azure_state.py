"""No Azure credentials. Only the state bootstrap may create the two modeled TEST tables."""
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import azure_state as state
from azure_state import host


class StateChecks(unittest.TestCase):
    def setUp(self):
        enter = self.enterContext
        enter(redirect_stdout(StringIO()))
        enter(patch.dict(os.environ, ATTEMPT="1", QUEUE_RUN=""))
        self.root = "/subscriptions/example/resourceGroups/rg-intelliman-test/providers/"
        self.account = self.root + host.STORAGE
        self.collection = self.account + "/tableServices/default/tables"
        self.tables = [{"name": name, "id": f"{self.collection}/{name}"} for name in state.TABLES]
        self.changes = [{"changeType": "Create", "resourceId": t["id"]} for t in self.tables]
        self.preview = {"status": "Succeeded", "changes": self.changes}
        self.directory = Path(enter(tempfile.TemporaryDirectory()))
        self.file = self.directory / "intelliman-state.json"
        self.file.write_bytes(b"fixture")
        enter(patch.object(state, "TEMPLATE", ("state", hashlib.sha256(b"fixture").hexdigest())))
        self.scope = enter(patch.object(host, "checked_scope", return_value=self.root))
        self.verify = enter(patch.object(host, "verify"))
        self.inventory = enter(patch.object(host, "get_list", return_value=[]))
        self.cli = enter(patch.object(host, "az", side_effect=self.respond))
        self.prior = []
        self.fail = False

    def respond(self, *args):
        self.assertEqual(args[:2], ("deployment", "group"))
        self.assertEqual(args[args.index("--resource-group") + 1], host.GROUP)
        if args[2] == "list":
            return self.prior
        self.assertEqual(args[args.index("--template-file") + 1], str(self.file))
        self.assertEqual(args[args.index("--mode") + 1], "Incremental")
        self.assertEqual(args[args.index("--name") + 1], "intelliman-test-state")
        self.assertEqual(args[args.index("--validation-level") + 1], "Provider")
        if args[2] == "what-if":
            self.assertIn("--no-pretty-print", args)
            return self.preview
        if args[2] == "create":
            self.inventory.return_value = self.tables
            if self.fail:
                raise TimeoutError("simulated response loss")
        else:
            self.assertEqual(args[2], "validate")
        return {"properties": {"provisioningState": "Succeeded"}}

    def operations(self):
        return [c.args[2] for c in self.cli.call_args_list]

    def test_validate_does_not_create(self):
        self.changes.extend([{"changeType": "Ignore"}, {"changeType": "NoChange"}])
        state.run("validate-state", self.directory)
        self.assertEqual(self.operations(), ["validate", "what-if"])
        self.inventory.assert_called_once_with(self.collection, "2024-01-01")
        self.verify.assert_called_once_with(self.account, host.STORAGE)

    def test_only_provision_creates_and_checks_afterwards(self):
        state.run("provision-state", self.directory)
        self.assertEqual(self.operations(), ["validate", "what-if", "list", "create"])
        self.assertEqual(self.inventory.call_count, 3)
        self.assertEqual(self.scope.call_count, 3)

    def test_existing_tables_are_never_updated(self):
        self.inventory.return_value = self.tables + [{"name": "Other", "id": self.collection + "/Other"}]
        for op in state.OPERATIONS:
            state.run(op, self.directory)
        self.cli.assert_not_called()

    def test_readback_is_read_only_even_on_missing_or_partial_state(self):
        for items in [[], self.tables[:1], self.tables[1:]]:
            self.inventory.return_value = items
            with self.assertRaises(RuntimeError):
                state.run("check-state", self.directory)
        self.cli.assert_not_called()

    def test_partial_mismatched_or_ambiguous_inventory_stops(self):
        for items in [self.tables[:1], self.tables * 2, [dict(self.tables[0], id="elsewhere")],
                      [dict(self.tables[0], name="sourceobservations")]]:
            self.inventory.return_value = items
            with self.assertRaises(RuntimeError):
                state.run("provision-state", self.directory)
        self.cli.assert_not_called()

    def test_unknown_operation_foreign_template_and_symlink_stop_before_azure(self):
        with self.assertRaises(RuntimeError):
            state.run("provision", self.directory)
        self.file.write_bytes(b"other")
        with self.assertRaises(RuntimeError):
            state.run("provision-state", self.directory)
        self.file.unlink()
        target = self.directory / "other"
        target.write_bytes(b"fixture")
        self.file.symlink_to(target)
        with self.assertRaises(RuntimeError):
            state.run("provision-state", self.directory)
        self.scope.assert_not_called()

    def test_queue_input_and_retry_do_not_reach_azure(self):
        for settings in [{"QUEUE_RUN": "trial"}, {"ATTEMPT": "2"}, {"ATTEMPT": ""}]:
            with patch.dict(os.environ, **settings), self.assertRaises(RuntimeError):
                state.run("provision-state", self.directory)
        self.scope.assert_not_called()

    def test_rejects_any_change_beyond_the_two_creates(self):
        for kind in ["Delete", "Modify", "Unsupported", "Deploy", "Create"]:
            self.preview["changes"] = self.changes + [{"changeType": kind, "resourceId": "other"}]
            with self.assertRaises(RuntimeError):
                state.run("provision-state", self.directory)
        for changes in [[], self.changes[:1], self.changes[:1] * 2,
                        [self.changes[0], dict(self.changes[1], resourceId="other")]]:
            self.preview["changes"] = changes
            with self.assertRaises(RuntimeError):
                state.run("provision-state", self.directory)
        self.assertNotIn("create", self.operations())

    def test_failed_preview_or_previous_deployment_stops(self):
        self.preview["status"] = "Failed"
        with self.assertRaises(RuntimeError):
            state.run("provision-state", self.directory)
        self.preview["status"] = "Succeeded"
        self.prior = ["intelliman-test-state"]
        with self.assertRaises(RuntimeError):
            state.run("provision-state", self.directory)
        self.assertNotIn("create", self.operations())

    def test_changed_inventory_stops_before_create(self):
        self.inventory.side_effect = [[], self.tables]
        with self.assertRaises(RuntimeError):
            state.run("provision-state", self.directory)
        self.assertNotIn("create", self.operations())

    def test_lost_reply_requires_separate_read_only_reconciliation(self):
        self.fail = True
        with self.assertRaisesRegex(RuntimeError, "check-state.*Do not retry"):
            state.run("provision-state", self.directory)
        state.run("check-state", self.directory)
        self.assertEqual(self.operations().count("create"), 1)

    def test_incomplete_readback_cannot_report_success(self):
        self.inventory.side_effect = [[], [], self.tables[:1]]
        with self.assertRaisesRegex(RuntimeError, "unconfirmed"):
            state.run("provision-state", self.directory)
        self.assertEqual(self.operations().count("create"), 1)
