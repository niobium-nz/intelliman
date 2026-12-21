"""IM-111 (#17). Exercise one administrator deployment without network, tokens or role operations."""
from contextlib import redirect_stderr
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import azure_federation_install as install
import test_azure_federation_plan as preview
from azure_direct_access import PURPOSES, activation


class FederationInstallTests(preview.FederationPlanFixture):
    def setUp(self):
        super().setUp()
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(install, "HOME", self.home))
        self.error = self.enterContext(redirect_stderr(StringIO()))
        self.operator = "private-operator"
        self.rows = []
        for binding in self.trust.values():
            binding["issuer"] = "https://private-issuer.example/fixture/"
        self.file = self.home / "bindings.json"
        self.file.write_text(json.dumps(self.trust))
        self.file.chmod(0o600)
        self.write = self.enterContext(patch.object(install, "write_once", side_effect=self.submit))
        self.delay = self.enterContext(patch.object(install.time, "sleep"))
        self.preview = ["TEST", "prepare", str(self.directory)]
        self.apply = ["TEST", "install", str(self.directory)]
        self.read = ["TEST", "inspect"]

    def azure(self, *args):
        self.assertNotIn("EDGE_FEDERATION", os.environ)
        if args == ("account", "show"):
            return {"tenantId": self.tenant, "id": self.sub, "user": {"type": self.actor, "name": self.operator}}
        if args[:3] == ("deployment", "group", "list"):
            return self.rows
        return super().azure(*args)

    def submit(self, method, target, version, properties):
        self.assertEqual((method, target, version),
                         ("PUT", self.scope + "Microsoft.Resources/deployments/intelliman-test-edge-federation",
                          "2025-04-01"))
        self.assertEqual(properties, dict(mode="Incremental", template=json.loads(self.reviewed),
                         parameters={"provision": {"value": True}, "bindings": {"value": self.trust}}))
        self.assertEqual(install.private(install.PLAN), install.private(install.INTENT))
        self.rows.append(dict(name=install.plan.NAME, state="Succeeded"))
        self.items[target] = dict(properties=dict(provisioningState="Succeeded", mode="Incremental"))
        for role, parent, create in zip(PURPOSES, self.paths[:2], self.creates, strict=True):
            resource = deepcopy(create["after"])
            resource["properties"].update(self.trust[role])
            self.items[resource["id"]] = resource
            self.federation[parent] = [deepcopy(resource)]
        return 201

    def invoke(self, args, expected=0):
        self.assertEqual(install.main(args), expected)
        report = self.log.getvalue() + self.error.getvalue() + str(self.requests)
        for path in (self.home / install.INTENT, self.home / install.PLAN):
            if path.is_file():
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                report += path.read_text()
        for value in [self.tenant, *self.principals, "private-operator", "private-issuer", "private-storage",
                      "private-publisher", "private-response", "private-etag"]:
            self.assertNotIn(value, report)

    def test_install_once_repeats_both_previews_and_reconciles_without_rewriting(self):
        self.invoke(self.read)
        self.assertIn("ABSENT", self.log.getvalue())
        self.invoke(self.preview)
        self.assertFalse((self.home / install.INTENT).exists())
        self.write.assert_not_called()
        self.invoke(self.apply)
        self.invoke(self.read)
        self.assertEqual(self.log.getvalue().count("VERIFIED"), 2)
        self.invoke(self.apply, 2)
        self.invoke(self.preview, 2)
        self.assertEqual(len(self.requests), 4)
        self.write.assert_called_once()

    def test_lost_response_after_commit_inspects_only(self):
        def lost(*args):
            self.submit(*args)
            raise TimeoutError("private-response")

        self.invoke(self.preview)
        self.write.side_effect = lost
        self.invoke(self.apply, 2)
        self.assertNotIn("VERIFIED", self.log.getvalue())
        self.invoke(self.read)
        self.invoke(self.apply, 2)
        self.write.assert_called_once()

    def test_no_history_yet_after_unknown_result_never_retries(self):
        self.invoke(self.preview)
        self.write.side_effect = TimeoutError("private-response")
        self.invoke(self.apply, 2)
        self.invoke(self.read, 2)
        self.invoke(self.apply, 2)
        self.assertNotIn("ABSENT", self.log.getvalue())
        self.write.assert_called_once()

    def test_partial_install_and_wrong_resource_path_never_verify(self):
        def partial(*args):
            self.submit(*args)
            self.federation[self.paths[1]].clear()
            return 201

        self.invoke(self.preview)
        self.write.side_effect = partial
        self.invoke(self.apply, 2)
        self.invoke(self.read, 2)
        self.invoke(self.apply, 2)
        self.assertIn("storage 1, publisher 0, Dispatcher 0", self.error.getvalue())
        self.federation[self.paths[1]] = [deepcopy(self.items[self.creates[1]["resourceId"]])]
        self.federation[self.paths[0]][0]["id"] += "-other"
        self.invoke(self.read, 2)
        self.write.assert_called_once()

    def test_unreadable_or_competing_receipt_prevents_submission(self):
        self.invoke(self.preview)
        with patch.object(install.os, "fsync", side_effect=OSError("private-response")):
            self.invoke(self.apply, 2)
        self.assertTrue((self.home / install.INTENT).exists())
        self.invoke(self.apply, 2)
        self.write.assert_not_called()

    def test_inspection_does_not_print_unrecognized_history_or_claim_absence(self):
        self.rows.append(dict(name=install.plan.NAME, state="private-response"))
        self.invoke(self.read, 2)
        self.assertIn("deployment history Unknown", self.error.getvalue())
        self.assertNotIn("ABSENT", self.log.getvalue())
        self.write.assert_not_called()

    def test_receipt_lookup_denied_or_directory_missing_never_means_absent(self):
        self.invoke(self.preview)
        self.write.side_effect = TimeoutError("private-response")
        self.invoke(self.apply, 2)
        original = os.stat

        def denied(path, *args, **kwargs):
            if path == install.INTENT and "dir_fd" in kwargs:
                raise PermissionError("private-response")
            return original(path, *args, **kwargs)

        with patch.object(os, "stat", side_effect=denied):
            self.invoke(self.read, 2)
        with patch.object(install, "HOME", self.home / "missing"):
            self.invoke(self.read, 2)
        self.home.chmod(0o755)
        self.invoke(self.read, 2)
        self.assertNotIn("ABSENT", self.log.getvalue())
        self.write.assert_called_once()

    def test_changing_designated_grant_after_preview_requires_a_fresh_decision(self):
        self.invoke(self.preview)
        # Even if both snapshots have no other queue access, the prepared decision must be identical.
        designation = json.dumps({"principalId": str(uuid4()), "assignmentId": str(uuid4())})
        with patch.dict(os.environ, TEST_QUEUE_ADMIN_GRANT=designation):
            self.invoke(self.apply, 2)
        self.assertFalse((self.home / install.INTENT).exists())
        self.write.assert_not_called()

    def test_inner_preview_cannot_accept_an_intervening_role_change(self):
        self.invoke(self.preview)
        original = install.access.assignments(self.scope, dict(zip(
            (*PURPOSES, "dispatcher"), self.principals, strict=True)))
        drift = {**original, install.access.QUEUE_POLICY: False}
        with patch.object(install.access, "assignments", side_effect=[original, drift, drift, original]):
            self.invoke(self.apply, 2)
        self.assertFalse((self.home / install.INTENT).exists())
        self.write.assert_not_called()

    def test_inner_preview_cannot_record_a_plan_against_different_clients(self):
        original = install.access.identity_records(self.scope)
        drift = original._replace(clients={**original.clients, "storage": str(uuid4())})
        with patch.object(install.access, "identity_records", side_effect=[original, drift, drift, original]):
            self.invoke(self.preview, 2)
        self.assertFalse((self.home / install.PLAN).exists())
        self.write.assert_not_called()

    def test_intervening_client_change_during_reconciliation_cannot_verify(self):
        self.invoke(self.preview)
        self.invoke(self.apply)
        original = install.access.identity_records(self.scope)
        drift = original._replace(clients={**original.clients, "publisher": str(uuid4())})
        with patch.object(install.access, "identity_records", side_effect=[original, drift, original]):
            self.invoke(self.read, 2)
        self.assertEqual(self.log.getvalue().count("VERIFIED"), 1)
        self.write.assert_called_once()

    def test_unexpected_arm_status_keeps_receipt(self):
        self.invoke(self.preview)
        self.write.side_effect = None
        self.write.return_value = 200
        self.invoke(self.apply, 2)
        self.invoke(self.apply, 2)
        self.write.assert_called_once()
        self.assertTrue((self.home / install.INTENT).is_file())

    def test_pending_timeout_does_not_follow_remote_urls_or_repeat(self):
        def pending(*args):
            self.submit(*args)
            self.items[install.target(self.scope)]["properties"]["provisioningState"] = "Running"
            return 201

        self.write.side_effect = pending
        self.invoke(self.preview)
        self.invoke(self.apply, 2)
        self.assertEqual(self.delay.call_count, 36)
        self.invoke(self.read, 2)
        self.invoke(self.apply, 2)
        self.write.assert_called_once()

    def test_deployment_history_is_case_insensitive_even_for_failures(self):
        self.invoke(self.preview)
        self.rows.append(dict(name=install.plan.NAME.upper(), state="Failed"))
        self.invoke(self.apply, 2)
        self.invoke(self.read, 2)
        self.write.assert_not_called()

    def test_wrong_operator_replaced_client_and_changed_binding_fail_before_write(self):
        self.invoke(self.preview)
        self.operator += "-other"
        self.invoke(self.apply, 2)
        self.operator = "private-operator"
        with patch.dict(self.items[self.paths[1]]["properties"], clientId=str(uuid4())):
            self.invoke(self.apply, 2)
        self.trust["publisher"]["subject"] += "changed"
        self.file.write_text(json.dumps(self.trust))
        self.invoke(self.apply, 2)
        self.write.assert_not_called()

    def test_no_plan_wrong_environment_and_non_user_rejected(self):
        for args in ([], ["PROD", "install", str(self.directory)], ["TEST", "write"], self.apply):
            self.invoke(args, 2)
        self.actor = "servicePrincipal"
        self.invoke(self.preview, 2)
        self.assertFalse(self.requests)
        self.write.assert_not_called()

    def test_unprotected_or_linked_input_is_never_accepted(self):
        self.file.chmod(0o644)
        self.invoke(self.preview, 2)
        self.file.chmod(0o600)
        original = self.file.rename(self.home / "source")
        self.file.symlink_to(original)
        self.invoke(self.preview, 2)
        self.assertFalse(self.requests)
        self.write.assert_not_called()

    def test_invalid_rehearsal_never_installs(self):
        self.trust["storage"]["issuer"] = "https://synthetic.INVALiD./"
        self.file.write_text(json.dumps(self.trust))
        self.invoke(self.preview)
        self.invoke(self.apply, 2)
        self.write.assert_not_called()

    def test_require_isolation_even_after_successful_preview(self):
        self.invoke(self.preview)
        self.draining = 1
        self.invoke(self.apply, 2)
        self.draining = 0
        self.inherited.append(self.role(0, self.group, activation.SENDER)["properties"])
        self.inherited[0]["principalId"] = str(uuid4())
        self.invoke(self.apply, 2)
        self.write.assert_not_called()

    def test_partial_or_mismatched_direct_readback_never_claims_success(self):
        def mismatch(*args):
            self.submit(*args)
            self.items[self.creates[1]["resourceId"]]["properties"]["subject"] += "changed"
            return 201

        self.invoke(self.preview)
        self.write.side_effect = mismatch
        self.invoke(self.apply, 2)
        self.invoke(self.read, 2)
        self.write.assert_called_once()
