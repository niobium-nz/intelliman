"""#210. Exercise the workflow controller with fictional GitHub, ARM and HTTP responses."""
from contextlib import redirect_stdout
import copy
from dataclasses import replace
from datetime import timedelta
from io import StringIO
import json
import os
from pathlib import Path
from subprocess import CompletedProcess, run
from tempfile import TemporaryDirectory
from textwrap import dedent
import unittest
from unittest.mock import patch

import azure_onboarding_window as native
from bundle_catalog_runtime import bundle
from onboarding_vendor_provenance import ENTRY
from onboarding_window import DEADLINE, PHASE, REVISION, SOURCE, WINDOW, Lease
from test_cancelled_window_origin import origin_fixture, START, CLOSING
from test_hosted_operator_policy import CLIENT, MANAGED, PRINCIPAL, SUB, TENANT, expect, meta
from test_hosted_release import fixture, marker_responses, ACTUAL_VENDOR


class InterruptedWindow:
    def __init__(self, stage, *, reviewed=None):
        self.env, self.github = origin_fixture(stage, reviewed=reviewed)
        self.other, releases, image = fixture(stage)
        self.github.update(releases)
        self.github.update(marker_responses("c" * 40))
        self.other["unrelated"] = "preserved"
        self.model = model = replace(expect(stage), schema=native.COMMON, server_image=image,
                                     configured_stable_host=stage.lower() + ".fixture.invalid",
                                     vendor_bootstrap_sha256=ACTUAL_VENDOR)
        self.env.update(OPERATION=native.CLOSE, ORIGINATING_RUN_ID="123", SELECTED_ENVIRONMENT=stage.lower(),
                        EXPECTED_TENANT=TENANT, EXPECTED_SUBSCRIPTION=SUB, EXPECTED_CLIENT=CLIENT,
                        RESOURCE_GROUP="rg-intelliman-" + stage.lower(), LOCATION="westus2",
                        AZURE_RESOURCE_PREFIX="intelliman", ONBOARDING_ENTRA_CLIENT_ID=CLIENT,
                        ONBOARDING_OPERATOR_OBJECT_IDS=PRINCIPAL, ONBOARDING_STABLE_HOSTNAME=model.stable_host)
        self.app, self.auth, self.revisions = meta(model, stopped=False)
        self.props = self.app["properties"]
        ingress = self.props["configuration"]["ingress"]
        ingress["customDomains"] = [{"name": model.stable_host, "bindingType": "SniEnabled",
                                     "certificateId": model.environment_id + "/managedCertificates/cert"}]
        operator, vendor = self.props["template"]["containers"]
        operator["image"] = image
        for row in operator["env"]:
            if row["name"] == "AllowedHosts":
                row["value"] = "localhost;127.0.0.1;[::1];" + model.stable_host
            if row["name"].endswith("HostedAccess__Host"):
                row["value"] = model.stable_host
        vendor["args"][1] = bundle(ENTRY)
        self.auth["properties"]["login"]["allowedExternalRedirectUrls"] = ["https://" + model.stable_host]
        self.revisions[0]["properties"]["template"] = copy.deepcopy(self.props["template"])
        self.lease = Lease("123/1", START + timedelta(minutes=10), self.revisions[0]["name"], "a"*40, "available")
        self.tags = {**self.other, **self.lease.tags}
        self.clock = START + timedelta(minutes=3)
        self.writes = []
        self.fault = None
        self.interrupted = False
        self.output = StringIO()
        self.after_write = lambda _: None

    def github_response(self, command, **kwargs):
        prefix = f"/repos/{native.REPO}/"
        assert command[:2] == ["gh", "api"] and len(command) == 3 and command[2].startswith(prefix)
        return CompletedProcess(command, 0, stdout=json.dumps(self.github[command[2][len(prefix):]]).encode())

    def az(self, *args):
        if args[:2] == ("account", "show"):
            return dict(environmentName="AzureCloud", state="Enabled", tenantId=TENANT, id=SUB,
                        user=dict(type="servicePrincipal", name=CLIENT))
        assert args[:2] == ("group", "show") and args[3] == self.env["RESOURCE_GROUP"]
        return dict(id=self.model.scope.removesuffix("/providers/"), location="westus2",
                    properties=dict(provisioningState="Succeeded"))

    def read(self, path, version):
        if self.interrupted:
            raise InterruptedError()
        if path == self.model.identity_id:
            return {"properties": {"clientId": MANAGED}}
        if path == self.model.app_id + "/providers/Microsoft.Resources/tags/default":
            return {"properties": {"tags": dict(self.tags)}}
        if path == self.model.app_id + "/authConfigs/current":
            return self.auth
        assert path == self.model.app_id
        return self.app

    def power(self, stopped):
        self.props["runningStatus"] = "Stopped" if stopped else "Running"
        self.revisions[0]["properties"]["replicas"] = int(not stopped)

    def write(self, method, path, version, body=None):
        if method == "POST":
            action = "start" if path.endswith("/start") else "stop"
            assert path == self.model.app_id + "/" + action and version == native.APP_API
        else:
            assert method == "PATCH" and path == self.model.app_id + "/providers/Microsoft.Resources/tags/default"
            action = body["operation"]
            tags = body["properties"]["tags"]
        self.writes.append(action)
        if self.fault == "lost-before-" + action:
            raise TimeoutError()
        if action in ("start", "stop"):
            self.power(action == "stop")
        elif action == "Merge":
            self.tags.update(tags)
        else:
            assert action == "Delete" and tags == Lease.from_tags(self.tags).tags
            assert self.props["runningStatus"] == "Stopped" and self.revisions[0]["properties"]["replicas"] == 0
            for key in tags:
                del self.tags[key]
        self.after_write(action)
        if self.fault == "lost-after-" + action:
            raise TimeoutError()
        return 200

    def sleep(self, seconds):
        self.clock += timedelta(seconds=seconds)

    def dispatch(self, **overrides):
        with TemporaryDirectory() as root:
            summary = Path(root) / "summary"
            env = {**self.env, "GITHUB_STEP_SUMMARY": str(summary), **overrides}
            self.output = output = StringIO()
            with patch.dict(os.environ, env, clear=True), redirect_stdout(output), \
                    patch.object(native.subprocess, "run", self.github_response), \
                    patch.object(native.azure, "az", self.az), patch.object(native.azure, "read_resource", self.read), \
                    patch.object(native.azure, "get_list", return_value=self.revisions), \
                    patch.object(native, "once", self.write), patch.object(native, "datetime") as clock, \
                    patch.object(native.time, "sleep", self.sleep), patch.object(native.signal, "signal"), \
                    patch.object(native.http.client, "HTTPSConnection") as http:
                clock.now.side_effect = lambda tz: self.clock
                redirect = http.return_value.getresponse.return_value.__enter__.return_value
                redirect.status = 302
                redirect.getheader.return_value = "/.auth/login/aad"
                native.main()
                if env["OPERATION"] == native.CLOSE:
                    http.assert_not_called()
            receipt = json.loads(output.getvalue().splitlines()[-1])
            assert json.loads(summary.read_text().split("~~~json")[-1].split("~~~")[0]) == receipt
            return receipt


class CloseWindowTests(unittest.TestCase):
    def test_workflow_preflight_refuses_invalid_dispatch_before_login(self):
        workflow = (Path(__file__).resolve().parents[2] / native.WORKFLOW).read_text()
        self.assertIn("cancel-in-progress: false", workflow)
        self.assertIn("github.ref_protected && github.run_attempt == 1", workflow)
        self.assertIn("ORIGINATING_RUN_ID: ${{ inputs.originating_run_id || '' }}", workflow)
        self.assertIn("python3 -B -E -s scripts/ci/azure_onboarding_window.py", workflow)
        preflight = workflow.split("run: |\n", 1)[1].split("      - uses: azure/login@", 1)[0]
        # Run the actual pre-login shell block. Both source reads are local
        # stand-ins and no installed CLI, Git credentials or network is used.
        script = 'git() { echo "$GITHUB_SHA"; }\ngh() { echo "$MAIN"; }\n' + dedent(preflight)
        for stage in ("TEST", "PROD"):
            env, _ = origin_fixture(stage)
            env.update(OPERATION=native.CLOSE, ORIGINATING_RUN_ID="123", SELECTED_ENVIRONMENT=stage.lower(),
                       MAIN=env["GITHUB_SHA"], EXPECTED_PARENT_SOURCE="", WINDOW_MINUTES="30",
                       ONBOARDING_ENTRA_CLIENT_ID=CLIENT, ONBOARDING_OPERATOR_OBJECT_IDS=PRINCIPAL)
            for change in ({}, {"ORIGINATING_RUN_ID": ""}, {"ORIGINATING_RUN_ID": "0123"},
                           {"ORIGINATING_RUN_ID": "123\n4"}, {"ORIGINATING_RUN_ID": "123/1"},
                           {"MAIN": "b"*40}, {"OPERATION": "open"}, {"SELECTED_ENVIRONMENT": "other"}):
                with self.subTest(stage=stage, change=change):
                    result = run(["bash", "-c", script], env={**env, **change}, capture_output=True, timeout=5)
                    self.assertEqual(not change, result.returncode == 0)

    def test_real_controller_after_open_runner_loss_and_independent_stopped_inspection(self):
        for stage, reviewed in (("TEST", False), ("TEST", True), ("PROD", True)):
            with self.subTest(stage=stage, reviewed=reviewed):
                f = InterruptedWindow(stage, reviewed=reviewed)
                f.tags, f.clock = dict(f.other), START
                f.power(True)
                # The runner disappears during the owner interval. Even its
                # finally block cannot perform the next management read.
                def interrupt(seconds):
                    f.clock += timedelta(minutes=2)
                    f.interrupted = True
                    raise InterruptedError()
                with patch.object(f, "sleep", interrupt):
                    with self.assertRaises(InterruptedError):
                        f.dispatch(OPERATION="open", GITHUB_RUN_ID="123", ORIGINATING_RUN_ID="", WINDOW_MINUTES="10")
                f.interrupted = False
                self.assertEqual(["Merge", "start", "Merge"], f.writes)
                self.assertEqual(f.lease, Lease.from_tags(f.tags))
                f.clock += timedelta(minutes=1)
                receipt = f.dispatch()
                self.assertEqual({"environment": stage, "operation": native.CLOSE, "status": "stopped",
                                  "originatingRunId": "123", "originatingAttempt": 1, "leaseRetired": True,
                                  "deadlineUtc": f.lease.tags[DEADLINE], "observedUtc": "2026-12-25T00:03:02Z",
                                  "verifiedBeforeDeadline": True,
                                  "nativeAuthenticationVerified": True, "replicas": 0}, receipt)
                self.assertEqual(f.other, f.tags)
                inspection = f.dispatch(OPERATION="inspect", ORIGINATING_RUN_ID="")
                self.assertEqual(("Stopped", 0, True, False), tuple(inspection[k] for k in
                                 ("status", "replicas", "nativeAuthenticationVerified", "ownedWindowPresent")))
                no_op = f.dispatch()
                self.assertTrue(no_op["readOnly"])
                self.assertTrue({"deadlineUtc", "observedUtc", "verifiedBeforeDeadline"}.isdisjoint(no_op))
                self.assertEqual(["Merge", "start", "Merge", "Merge", "stop", "Delete"], f.writes)

    def test_early_credit_depends_on_final_readback_even_after_lost_delete_response(self):
        for stage in ("TEST", "PROD"):
            for fault in (None, "lost-after-Delete"):
                for offset in (-1, 0, 4_000_000):
                    with self.subTest(stage=stage, fault=fault, microseconds_from_deadline=offset):
                        f = InterruptedWindow(stage)
                        f.clock = f.lease.deadline - timedelta(seconds=3)
                        f.fault = fault
                        observed = f.lease.deadline + timedelta(microseconds=offset)
                        read = f.read

                        def delayed_read(path, version):
                            result = read(path, version)
                            if f.writes[-1:] == ["Delete"] and path.endswith("/authConfigs/current"):
                                f.clock = observed
                            return result

                        f.read = delayed_read
                        receipt = f.dispatch()
                        self.assertEqual("stopped", receipt["status"])
                        self.assertIs(receipt["leaseRetired"], True)
                        self.assertEqual(0, receipt["replicas"])
                        self.assertEqual(f.lease.tags[DEADLINE], receipt["deadlineUtc"])
                        self.assertEqual(observed.isoformat().replace("+00:00", "Z"), receipt["observedUtc"])
                        self.assertIs(receipt["verifiedBeforeDeadline"], offset < 0)
                        self.assertEqual(["Merge", "stop", "Delete"], f.writes)
                        self.assertEqual(f.other, f.tags)

    def test_clock_reversal_disqualifies_early_credit_even_if_time_recovers(self):
        for stage in ("TEST", "PROD"):
            for action in ("Merge", "Delete"):
                with self.subTest(stage=stage, after=action):
                    f = InterruptedWindow(stage)
                    # After Merge the clock recovers during the two-second
                    # confirmation wait. After Delete it still exceeds admission
                    # time but precedes the last write authorization.
                    f.after_write = lambda name: f.sleep(-1) if name == action else None
                    receipt = f.dispatch()
                    self.assertIs(receipt["verifiedBeforeDeadline"], False)
                    self.assertEqual("2026-12-25T00:03:01Z", receipt["observedUtc"])
                    self.assertEqual("stopped", receipt["status"])
                    self.assertIs(receipt["leaseRetired"], True)
                    self.assertEqual(["Merge", "stop", "Delete"], f.writes)
                    self.assertEqual(f.other, f.tags)

    def test_delayed_availability_cannot_race_an_unmarked_stop_in_original_finally(self):
        for error in (TimeoutError, InterruptedError):
            f = InterruptedWindow("TEST", reviewed=True)
            f.tags, f.clock = dict(f.other), START
            f.power(True)
            pending = {}
            def delay(action):
                if action == "Merge" and PHASE in f.tags:
                    # Accepted but invisible to reads until after the original
                    # runner exits. An unmarked stop here would be replayable.
                    pending[PHASE] = f.tags.pop(PHASE)
                    raise error()
            f.after_write = delay
            with self.assertRaises((InterruptedError, ValueError)):
                f.dispatch(OPERATION="open", GITHUB_RUN_ID="123", ORIGINATING_RUN_ID="", WINDOW_MINUTES="10")
            self.assertEqual(["Merge", "start", "Merge"], f.writes)
            self.assertEqual("availability-unconfirmed", json.loads(f.output.getvalue().splitlines()[-1])["status"])
            f.clock += timedelta(minutes=3)
            f.after_write = lambda _: None
            f.tags.update(pending)
            self.assertEqual("stopped", f.dispatch()["status"])
            self.assertEqual(["Merge", "start", "Merge", "Merge", "stop", "Delete"], f.writes)

    def test_runner_loss_during_close_holds_instead_of_repeating_uncertain_stop_or_retirement(self):
        for termination in ("Merge", "stop"):
            f = InterruptedWindow("TEST")
            def disappear(name):
                if name == termination:
                    f.interrupted = True
            f.after_write = disappear
            with self.assertRaises((ValueError, InterruptedError)):
                f.dispatch()
            f.interrupted = False
            with self.assertRaises(ValueError):
                f.dispatch()
            self.assertEqual(replace(f.lease, phase="closing").tags[PHASE], f.tags[PHASE])
            self.assertEqual(["Merge"] if termination == "Merge" else ["Merge", "stop"], f.writes)
            if termination == "stop":
                held = json.loads(f.output.getvalue().splitlines()[-1])
                self.assertEqual("stopped-lease-retained", held["status"])
                self.assertTrue({"deadlineUtc", "observedUtc", "verifiedBeforeDeadline"}.isdisjoint(held))

    def test_never_close_wrong_missing_or_stale_owner_or_unverified_installation(self):
        for change in (
                lambda f: f.tags.clear(), lambda f: f.tags.pop(PHASE),
                lambda f: f.tags.update({PHASE: "available/124/1"}),
                lambda f: f.tags.update(replace(f.lease, phase="closing").tags),
                lambda f: f.tags.update(replace(f.lease, owner="123/2").tags),
                lambda f: f.tags.update(replace(f.lease, owner="125/1").tags),
                lambda f: f.tags.update({SOURCE: "b"*40}), lambda f: f.tags.pop(REVISION),
                lambda f: f.tags.update({REVISION: f.lease.revision + "-other"}),
                lambda f: f.tags.update(replace(f.lease, deadline=START + timedelta(minutes=8)).tags),
                lambda f: setattr(f, "clock", f.lease.deadline),
                lambda f: f.tags.update({"intelliman-hosted-install-run": "1234/2"}),
                lambda f: f.auth["properties"]["platform"].update(enabled=False),
                lambda f: f.props.update(latestReadyRevisionName="other"),
                lambda f: f.app["identity"].update(type="SystemAssigned"),
                lambda f: f.revisions[0]["properties"]["template"]["containers"][0].update(image="another"),
                lambda f: f.env.update(SELECTED_ENVIRONMENT="test"), lambda f: f.env.update(ORIGINATING_RUN_ID=""),
                lambda f: f.env.update(OPERATION="open"), lambda f: f.env.update(EXPECTED_CLIENT=MANAGED),
                lambda f: f.github["actions/runs/123"].update(status="in_progress")):
            f = InterruptedWindow("PROD")
            change(f)
            with self.subTest(case=change.__code__.co_firstlineno), self.assertRaises((ValueError, RuntimeError, KeyError)):
                f.dispatch()
            self.assertEqual([], f.writes)

    def test_another_valid_duration_cannot_extend_an_expired_ten_minute_window(self):
        f = InterruptedWindow("PROD")
        f.clock = START + timedelta(minutes=12)
        f.tags[DEADLINE] = "2026-12-25T00:20:00Z"
        with self.assertRaises(ValueError):
            f.dispatch()
        self.assertEqual([], f.writes)

    def test_no_lease_needs_independently_stopped_state_and_valid_origin(self):
        f = InterruptedWindow("TEST")
        f.tags = dict(f.other)
        with self.assertRaises(ValueError):
            f.dispatch()
        f.power(True)
        f.github["actions/runs/123"]["conclusion"] = "success"
        with self.assertRaises(ValueError):
            f.dispatch()
        self.assertFalse(f.writes)

    def test_lost_responses_need_readback_and_no_second_early_stop(self):
        for action in ("Merge", "stop", "Delete"):
            f = InterruptedWindow("TEST")
            f.fault = "lost-after-" + action
            self.assertEqual("stopped", f.dispatch()["status"])
            self.assertEqual(["Merge", "stop", "Delete"], f.writes)
            self.assertEqual(f.other, f.tags)
            f = InterruptedWindow("PROD")
            f.fault = "lost-before-" + action
            with self.assertRaises(ValueError):
                f.dispatch()
            self.assertIn(WINDOW, f.tags)
            if action != "Merge":
                with self.assertRaises(ValueError):
                    f.dispatch()
            self.assertEqual(["Merge", "stop", "Delete"][:{"Merge": 1, "stop": 2, "Delete": 3}[action]], f.writes)

    def test_drift_after_intent_or_stop_cannot_authorize_more_writes(self):
        for action in ("Merge", "stop"):
            for change in (lambda f: f.auth["properties"]["platform"].update(enabled=False),
                           lambda f: f.github["actions/runs/123"].update(status="in_progress", run_attempt=2),
                           lambda f: f.github[CLOSING].update(status="completed", conclusion="cancelled"),
                           lambda f: f.github["git/ref/heads/main"]["object"].update(sha="b"*40),
                           lambda f: f.tags.update({"unrelated": "changed"}),
                           lambda f: f.tags.update({SOURCE: "b"*40}),
                           lambda f: f.revisions[0]["properties"].update(replicas=2)):
                f = InterruptedWindow("TEST")
                f.after_write = lambda name: change(f) if name == action else None
                with self.assertRaises(ValueError):
                    f.dispatch()
                self.assertEqual(["Merge"] if action == "Merge" else ["Merge", "stop"], f.writes)
                self.assertIn(WINDOW, f.tags)

    def test_rejected_stop_needs_fresh_active_close_and_review_before_resubmission(self):
        for drift in (None, "cancelled", "superseded", "review"):
            with self.subTest(drift=drift):
                f = InterruptedWindow("PROD")
                write = f.write
                def reject_first(method, path, version, body=None):
                    if method == "POST" and "stop" not in f.writes:
                        f.writes.append("stop")
                        if drift == "cancelled":
                            f.github[CLOSING].update(status="completed", conclusion="cancelled")
                        elif drift == "superseded":
                            f.github[CLOSING].update(run_attempt=2)
                        elif drift == "review":
                            f.github[CLOSING + "/approvals"][0]["user"]["type"] = "Bot"
                        raise native.OperationInProgress()
                    return write(method, path, version, body)
                f.write = reject_first
                if drift is None:
                    self.assertTrue(f.dispatch()["leaseRetired"])
                    self.assertEqual(["Merge", "stop", "stop", "Delete"], f.writes)
                else:
                    with self.assertRaises(ValueError):
                        f.dispatch()
                    self.assertEqual(["Merge", "stop"], f.writes)
                    self.assertEqual("closing", Lease.from_tags(f.tags).phase)

    def test_duplicate_github_decision_fields_refused_before_intent(self):
        f = InterruptedWindow("TEST")
        github_response = f.github_response
        def conflicting_metadata(command, **kwargs):
            result = github_response(command, **kwargs)
            if command[-1].endswith("/" + CLOSING):
                result.stdout = b'{"status":"completed",' + result.stdout[1:]
            return result
        f.github_response = conflicting_metadata
        with self.assertRaises(ValueError):
            f.dispatch()
        self.assertEqual([], f.writes)

    def test_verified_stopped_owned_lease_never_submits_stop(self):
        f = InterruptedWindow("PROD")
        f.power(True)
        self.assertTrue(f.dispatch()["leaseRetired"])
        self.assertEqual(["Merge", "Delete"], f.writes)


if __name__ == "__main__":
    unittest.main()
