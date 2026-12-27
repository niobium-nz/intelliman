import json
import os
import unittest
from dataclasses import replace
from email.message import Message
from io import BytesIO
from onboarding_release_schema import COMMON
from hosted_release import VerifiedOnboardingRelease
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import azure_onboarding_window as native
from onboarding_window import Lease, OperationInProgress, Snapshot
from test_hosted_operator_policy import expect, meta, SUB
from test_onboarding_window import START, REV, SOURCE


class AzureWindowTests(unittest.TestCase):
    def test_power_readback_proves_own_revision_even_if_auth_closed(self):
        model = expect()
        app, _, revisions = meta(model)
        result = native.power(app, revisions, model)
        self.assertEqual(("Stopped", 0, model.name + "--fixture"), result)
        app["properties"]["provisioningState"] = "InProgress"
        self.assertEqual("Progressing", native.power(app, revisions, model)[0])
        app["properties"]["runningStatus"] = "Running"
        self.assertEqual("Progressing", native.power(app, revisions, model)[0])
        revisions[0]["id"] = model.app_id + "/revisions/other"
        with self.assertRaises(ValueError):
            native.power(app, revisions, model)

    def test_only_exact_arm_calls_and_selective_tags(self):
        model = expect()
        operator = native.AzureOperator(model)
        lease = Lease("123/1", START, REV, SOURCE)
        with patch.object(native, "once", side_effect=[200, 202, 200, 200]) as write:
            operator.patch("Merge", lease.tags)
            operator.start()
            operator.stop()
            operator.patch("Delete", lease.tags)
            self.assertEqual([
                ("PATCH", model.app_id + "/providers/Microsoft.Resources/tags/default", native.TAG_API,
                    {"operation": "Merge", "properties": {"tags": lease.tags}}),
                ("POST", model.app_id + "/start", native.APP_API),
                ("POST", model.app_id + "/stop", native.APP_API),
                ("PATCH", model.app_id + "/providers/Microsoft.Resources/tags/default", native.TAG_API,
                    {"operation": "Delete", "properties": {"tags": lease.tags}}),
            ], [call.args for call in write.call_args_list])
        with patch.object(native, "once") as write:
            with self.assertRaises(ValueError):
                operator.patch("Replace", lease.tags)
            with self.assertRaises(ValueError):
                operator.patch("Delete", {"unrelated": "do not touch"})
            write.assert_not_called()

    def test_missing_hosted_auth_still_reports_exact_power_without_start(self):
        model = expect()
        app, _, revisions = meta(model)
        tags = {"properties": {"tags": {"unrelated": "preserve"}}}
        operator = native.AzureOperator(model)
        def read(path, _version):
            if path == model.app_id:
                return app
            if path.endswith("/tags/default"):
                return tags
            if path.endswith("/authConfigs/current"):
                raise RuntimeError("Missing.")
            self.fail("Unexpected resource read.")
        with patch.object(native.azure, "read_resource", side_effect=read), patch.object(native.azure, "get_list", return_value=revisions):
            received = operator.inspect()
            self.assertEqual("Stopped", received.power)
            self.assertEqual(0, received.replicas)
            self.assertFalse(received.native_verified)
            self.assertEqual(tags["properties"]["tags"], received.tags)

    def test_anonymous_probe_checks_only_native_redirect_never_follows_it(self):
        model = expect()
        operator = native.AzureOperator(model)
        operator.host = model.name + ".fixture.westus2.azurecontainerapps.io"
        with patch.object(operator, "inspect", return_value=Snapshot("Running", 1, REV, {}, True)):
            for code, location, accepted in (
                (302, "/.auth/login/aad?post_login_redirect_uri=%2Foperator", True),
                (302, "https://login.microsoftonline.com/tenant/oauth2/v2.0/authorize?redirect_uri=https%3A%2F%2F" + operator.host + "%2F.auth%2Flogin%2Faad%2Fcallback", True),
                (302, "https://login.microsoftonline.com/tenant/oauth2/v2.0/authorize?redirect_uri=https%3A%2F%2Funrelated.invalid%2F.auth%2Flogin%2Faad%2Fcallback", False),
                (302, "https://unrelated.invalid/.auth/login/aad", False),
                (200, None, False),
                (403, None, False),
            ):
                with patch.object(native.http.client, "HTTPSConnection") as connection:
                    channel = connection.return_value
                    result = channel.getresponse.return_value.__enter__.return_value
                    result.status = code
                    result.getheader.return_value = location
                    self.assertEqual(accepted, operator.ready_probe())
                    connection.assert_called_once_with(operator.host, timeout=10)
                    channel.request.assert_called_once_with("GET", "/operator/whatsapp/onboarding", headers={"Accept": "text/html", "User-Agent": "Mozilla/5.0 (compatible; Intelliman operator verification)"})
                    channel.close.assert_called_once()

    def test_recovery_requires_exact_terminal_native_workflow_and_source(self):
        model = expect()
        operator = native.AzureOperator(model)
        lease = Lease("123/1", START, REV, SOURCE)
        repo = {"full_name": native.REPO, "id": 17}
        run = {"id": 123, "run_attempt": 1, "head_sha": SOURCE, "status": "completed",
               "event": "workflow_dispatch", "head_branch": "main", "path": native.WORKFLOW,
               "display_title": "Onboarding operator (test / open)", "repository": repo, "head_repository": repo}
        for changed in ({}, {"status": "in_progress"}, {"head_sha": "b" * 40},
                        {"display_title": "Onboarding operator (prod / open)"}, {"path": ".github/workflows/other.yml"}):
            response = SimpleNamespace(returncode=0, stdout=json.dumps({**run, **changed}).encode())
            with patch.object(native.subprocess, "run", return_value=response) as runner:
                self.assertEqual(not changed, operator.recovery_authorized(lease))
                runner.assert_called_once()
                self.assertEqual(["gh", "api", f"/repos/{native.REPO}/actions/runs/123/attempts/1"], runner.call_args.args[0])

    def test_certificate_recovery_respects_stage_and_event(self):
        lease = Lease("123/1", START, REV, SOURCE)
        repo = {"full_name": native.REPO, "id": 17}
        run = {"id": 123, "run_attempt": 1, "head_sha": SOURCE, "status": "completed",
               "head_branch": "main", "path": native.WORKFLOW,
               "repository": repo, "head_repository": repo}
        for stage, event, title, accepted in (
                ("TEST", "schedule", "Onboarding operator (test / renew-certificate)", True),
                ("TEST", "schedule", "Onboarding operator (test / open)", False),
                ("TEST", "workflow_dispatch", "Onboarding operator (test / renew-certificate)", True),
                ("TEST", "workflow_dispatch", "Onboarding operator (test / verify-linked-test)", True),
                ("TEST", "workflow_dispatch", "Onboarding operator (test / verify-linked-test-groups)", True),
                ("PROD", "workflow_dispatch", "Onboarding operator (prod / verify-linked-test-groups)", False),
                ("TEST", "schedule", "Onboarding operator (test / verify-linked-test)", False),
                ("PROD", "workflow_dispatch", "Onboarding operator (prod / verify-linked-test)", False),
                ("PROD", "schedule", "Onboarding operator (prod / renew-certificate)", False),
                ("PROD", "workflow_dispatch", "Onboarding operator (prod / renew-certificate)", True)):
            operator = native.AzureOperator(SimpleNamespace(stage=stage, app_id=expect().app_id))
            response = SimpleNamespace(returncode=0, stdout=json.dumps({**run, "event": event, "display_title": title}).encode())
            with patch.object(native.subprocess, "run", return_value=response):
                self.assertEqual(accepted, operator.recovery_authorized(lease))

    def test_explicit_native_conflict_reports_only_the_known_rejected_stop(self):
        with patch.dict(os.environ, {"EXPECTED_SUBSCRIPTION": SUB}), patch.object(native.azure, "az", return_value="fixture"), \
                patch.object(native.http.client, "HTTPSConnection") as connection:
            response = connection.return_value.getresponse.return_value.__enter__.return_value
            response.status = 409
            response.isclosed.return_value = True
            response.headers = Message()
            response.headers["Content-Length"] = str(len(b'{"error":{"code":"ContainerAppOperationInProgress"}}'))
            response.read.return_value = b'{"error":{"code":"ContainerAppOperationInProgress"}}'
            with self.assertRaises(OperationInProgress):
                native.once("POST", expect().app_id + "/stop", native.APP_API)
            response.read.return_value = b'{"error":{"code":"OtherConflict"}}'
            self.assertEqual(409, native.once("POST", expect().app_id + "/stop", native.APP_API))
            response.read.return_value = b'{"error":{"code":"ContainerAppOperationInProgress"}}'
            self.assertEqual(409, native.once("POST", expect().app_id + "/start", native.APP_API))

    def test_ambiguous_or_incomplete_conflict_never_licenses_a_second_stop(self):
        rejected = b'{"error":{"code":"ContainerAppOperationInProgress","message":"still starting"}}'
        cases = [
            (rejected, False, True),
            (rejected, True, False),
            (rejected + b" " * 16384, False, False),
            (b'{"error":{"code":"Other","code":"ContainerAppOperationInProgress"}}', False, False),
            (b'{"error":null,' + rejected[1:], False, False),
            (b'{"code":"Other",' + rejected[1:], False, False),
            (rejected.replace(b'"still starting"', b'NaN'), False, False),
            (rejected.replace(b'"still starting"', b'"\xff"'), False, False),
            (b'{"error":null}', False, False),
            (b'[', False, False),
        ]
        for index, (body, short, accepted) in enumerate(cases):
            with self.subTest(index=index), patch.dict(os.environ, {"EXPECTED_SUBSCRIPTION": SUB}), \
                    patch.object(native.azure, "az", return_value="fixture"), \
                    patch.object(native.http.client, "HTTPSConnection") as connection:
                socket = MagicMock()
                header = f"HTTP/1.1 409 Conflict\r\nContent-Length: {len(body) + int(short)}\r\n\r\n"
                socket.makefile.return_value = BytesIO(header.encode() + body)
                response = native.http.client.HTTPResponse(socket)
                response.begin()
                channel = connection.return_value
                channel.getresponse.return_value = response
                failure = OperationInProgress if accepted else ValueError
                with self.assertRaises(failure):
                    native.AzureOperator(expect()).stop()
                channel.request.assert_called_once()
                channel.close.assert_called_once()

    def test_stop_conflict_requires_unambiguous_http_framing(self):
        body = b'{"error":{"code":"ContainerAppOperationInProgress"}}'
        length = f"Content-Length: {len(body)}\r\n"
        chunked = "Transfer-Encoding: chunked\r\n"
        chunks = f"{len(body):x}\r\n".encode() + body + b"\r\n0\r\n\r\n"
        for header, payload, expected in (
                (length + "Content-Length: 999\r\n", body, False),
                (length + "Content-Range: bytes 0-50/100\r\n", body, False),
                (length + "x-ms-error-code: AnotherConflict\r\n", body, False),
                (length + "x-ms-error-code: ContainerAppOperationInProgress\r\n", body, True),
                (chunked + length, chunks, False),
                (chunked, chunks, False),
                (chunked, chunks[:-2], False),
                (chunked, chunks[:-2] + b"x-ms-error-code: AnotherConflict\r\n\r\n", False)):
            with self.subTest(header=header):
                socket = MagicMock()
                socket.makefile.return_value = BytesIO(
                    ("HTTP/1.1 409 Conflict\r\n" + header + "\r\n").encode() + payload)
                response = native.http.client.HTTPResponse(socket)
                response.begin()
                with response:
                    self.assertIs(native.stop_rejected(response, response.read(16385)), expected)

    def test_once_has_no_retry_or_redirect(self):
        with patch.dict(os.environ, {"EXPECTED_SUBSCRIPTION": SUB}), patch.object(native.azure, "az", return_value="fictional-only"), \
                patch.object(native.http.client, "HTTPSConnection") as connection:
            response = connection.return_value.getresponse.return_value.__enter__.return_value
            response.status = 202
            path = expect().app_id + "/start"
            self.assertEqual(202, native.once("POST", path, native.APP_API))
            connection.assert_called_once_with("management.azure.com", timeout=45)
            connection.return_value.request.assert_called_once_with("POST", path + "?api-version=" + native.APP_API, None,
                                                                    {"Authorization": "Bearer fictional-only"})
            connection.return_value.close.assert_called_once()


    def test_linked_test_preflight_requires_configured_stable_host_before_start(self):
        expected=replace(expect(),schema=COMMON,configured_stable_host="qa.fixture.invalid")
        runner=MagicMock();runner.inspect.return_value=Snapshot("Stopped",0,REV,{},True)
        installed=VerifiedOnboardingRelease(expected.server_image,expected.vendor_bootstrap_sha256,"a"*40,"sha256:"+"b"*64,COMMON)
        runner.host=expected.name+".fixture.westus2.azurecontainerapps.io"
        with self.assertRaises(ValueError):native.require_linked_preflight(expected,runner,lambda *_: installed)
        runner.start.assert_not_called()
        runner.host=expected.stable_host
        self.assertEqual("Stopped",native.require_linked_preflight(expected,runner,lambda *_: installed).power)
        with self.assertRaises(ValueError):native.require_linked_preflight(expected,runner,lambda *_:replace(installed,image="other"))
        with self.assertRaises(ValueError):
            native.require_linked_preflight(expected,runner,lambda *_:replace(installed,install_kind="reconcile-stopped"))
        runner.start.assert_not_called()


    def test_linked_claim_guard_binds_host_revision_and_prior_receipt(self):
        expected=replace(expect(),schema=COMMON,configured_stable_host="qa.fixture.invalid")
        runner=MagicMock();runner.host=expected.stable_host
        tags={"intelliman-hosted-release-record":"fictional","intelliman-hosted-install-run":"123/1"}
        previous=Snapshot("Stopped",0,REV,tags,True)
        lease=Lease("123/1",START,REV,SOURCE)
        claimed=Snapshot("Stopped",0,REV,{**tags,**lease.tags},True)
        self.assertTrue(native.linked_preflight_guard(expected,runner,previous,claimed))
        for changed in (replace(claimed,active_revision=REV+"-another"),replace(claimed,native_verified=False),
                        replace(claimed,tags={**claimed.tags,"intelliman-hosted-install-run":"124/1"})):
            self.assertFalse(native.linked_preflight_guard(expected,runner,previous,changed))
        runner.host=expected.name+".fixture.westus2.azurecontainerapps.io"
        self.assertFalse(native.linked_preflight_guard(expected,runner,previous,claimed))

if __name__ == "__main__":
    unittest.main()
