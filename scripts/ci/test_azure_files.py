"""IM-102. Offline checks for the protected TEST Files job runner."""
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import azure_files as probe
import azure_test as host

SCOPE = "/subscriptions/test/resourceGroups/rg-intelliman-test/providers/"
TRIAL = "9091786f-b33f-47d2-bb59-2a4d134675dd"


def definition(phase="seed"):
    return {"location": "West US 2", "tags": {"purpose": probe.PURPOSE, "trial": TRIAL}, "properties": {
        "environmentId": SCOPE + host.ENVIRONMENT, "provisioningState": "Succeeded",
        "workloadProfileName": "Consumption", "configuration": {
            "triggerType": "Manual", "replicaRetryLimit": 0, "replicaTimeout": 360,
            "manualTriggerConfig": {"parallelism": 1, "replicaCompletionCount": 1}},
        "template": {"volumes": [{"name": "synthetic", "storageType": "AzureFile",
                                  "storageName": "im102-synthetic"}],
                     "containers": [{"image": probe.IMAGE, "command": ["/usr/local/bin/node"],
                                     "args": ["--eval", "fixture"],
                                     "env": [{"name": "INTELLIMAN_FILES_PHASE", "value": phase},
                                             {"name": "INTELLIMAN_STORAGE_FIXTURE", "value": TRIAL}],
                                     "volumeMounts": [{"volumeName": "synthetic", "mountPath": "/mnt/synthetic"}]}]}}}


def guarded(phase="holder"):
    item = definition(phase)
    template = item["properties"]["template"]
    template["volumes"].append({"name": "control", "storageType": "EmptyDir"})
    app = template["containers"][0]
    app["name"] = "probe"
    app["args"] = ["--eval", "runtime", "check"]
    control = {"volumeName": "control", "mountPath": "/mnt/test-control"}
    app["volumeMounts"].append(control.copy())
    template["containers"].append({"name": "dispatcher", "command": ["/bin/bash"],
                                   "args": ["-c", "script"], "image": probe.SERVER,
                                   "env": [{"name": "INTELLIMAN_FILES_PHASE", "value": phase}],
                                   "volumeMounts": [control]})
    return item


class AzureFilesTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("builtins.print"))
        self.enterContext(patch.object(probe, "PROBE", hashlib.sha256(b"fixture").hexdigest()))
        self.enterContext(patch.object(probe, "DISPATCHER", hashlib.sha256(b"script").hexdigest()))
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.template = self.directory / "intelliman-files.json"
        self.template.write_bytes(b"arm")
        self.enterContext(patch.object(probe, "TEMPLATE", ("files", hashlib.sha256(b"arm").hexdigest())))
        self.enterContext(patch.object(host, "checked_scope", return_value=SCOPE))

    def test_validate_is_read_only_and_only_accepts_pinned_files(self):
        with patch.object(probe, "preflight"), patch.object(host, "az") as az:
            az.return_value = {"properties": {"provisioningState": "Succeeded"}}
            probe.run("validate-files", self.directory)
            self.assertEqual(az.call_args.args[:3], ("deployment", "group", "validate"))
            self.template.write_bytes(b"unexpected")
            for operation in ("validate-files", "run-files", "provision"):
                with self.assertRaises(RuntimeError):
                    probe.run(operation, self.directory)
            az.assert_called_once()

    def test_rechecks_inventory_and_digest_after_validation(self):
        with patch.object(probe, "preflight") as preflight, patch.object(host, "az") as az:
            def change(*_):
                self.template.write_bytes(b"changed")
                return {"properties": {"provisioningState": "Succeeded"}}
            az.side_effect = change
            with self.assertRaisesRegex(RuntimeError, "template"):
                probe.run("run-files", self.directory)
            self.assertEqual(preflight.call_count, 2)
            az.assert_called_once()

    def test_unrelated_storage_or_other_mount_cannot_be_reused(self):
        env = {"location": host.REGION, "properties": {"provisioningState": "Succeeded"}}
        with patch.object(host, "read_resource", return_value=env), patch.object(host, "inventory") as occupied:
            occupied.return_value = [(SCOPE + probe.STORAGE).lower()]
            with self.assertRaisesRegex(RuntimeError, "Occupied"):
                probe.preflight(SCOPE)
            occupied.return_value = []
            with patch.object(probe, "items", return_value=[{"id": SCOPE + probe.MOUNT, "properties": {
                    "azureFile": {"accountName": "intellimanstdtest", "accessMode": "ReadWrite",
                                  "shareName": "synthetic"}}}]):
                with self.assertRaisesRegex(RuntimeError, "binding"):
                    probe.preflight(SCOPE)

    def test_refuses_unreviewed_job_and_busy_execution(self):
        with patch.object(host, "read_resource") as read, patch.object(subprocess, "run") as launch:
            for field, value in (("image", "latest"), ("args", ["--eval", "tampered"]),
                                 ("env", []), ("command", ["other"])):
                item = definition()
                item["properties"]["template"]["containers"][0][field] = value
                read.return_value = item
                with self.assertRaises(RuntimeError):
                    probe.start(SCOPE, "seed", TRIAL)
            read.return_value = definition()
            with patch.object(probe, "executions", return_value={"busy": "Running"}):
                with self.assertRaisesRegex(RuntimeError, "active"):
                    probe.start(SCOPE, "seed", TRIAL)
            launch.assert_not_called()

    def test_stale_success_and_multiple_results_cannot_pass(self):
        with patch.object(probe.time, "sleep"), patch.object(probe, "executions") as executions:
            before = {"old": "Succeeded"}
            executions.side_effect = [before, dict(before, test="Running"), dict(before, test="Failed")]
            started = ("id", set(before), probe.time.monotonic())
            self.assertFalse(probe.finish("seed", started))
            executions.side_effect = [{"one": "Succeeded", "two": "Succeeded"}]
            with self.assertRaisesRegex(RuntimeError, "Ambiguous"):
                probe.finish("seed", started)

    def test_run_requires_both_sides_of_handoff_and_fresh_write_readback(self):
        for failure in (None, *probe.PHASES):
            events = []

            def launch(_, phase, trial):
                self.assertEqual(trial, TRIAL)
                events.append("start " + phase)
                return phase

            def observe(phase, started):
                self.assertEqual(phase, started)
                events.append("finish " + phase)
                return phase != failure

            with patch.object(probe, "start", launch), patch.object(probe, "finish", observe), \
                    patch.object(probe, "markers") as markers:
                if failure:
                    with self.assertRaisesRegex(RuntimeError, "incomplete"):
                        probe.exercise(SCOPE, TRIAL)
                else:
                    probe.exercise(SCOPE, TRIAL)
                    self.assertEqual(events[:6], ["start seed", "finish seed", "start update", "finish update",
                                                 "start verify", "finish verify"])
                if failure == "seed":
                    self.assertNotIn("start update", events)
                if failure in ("owner", "peer"):
                    markers.assert_called_once_with(TRIAL)
                else:
                    markers.assert_not_called()
                self.assertEqual(events[-4:], ["start owner", "start peer", "finish owner", "finish peer"])

    def test_marker_diagnostics_only_check_specific_synthetic_paths(self):
        for trial, release in ((probe.FIRST_TRIAL, "releasing"), (TRIAL, "released")):
            with patch.object(host, "az", side_effect=[True, False, False, False]) as az:
                probe.markers(trial)
                self.assertEqual([entry.args for entry in az.call_args_list], [
                    ("storage", "file", "exists", "--account-name", "intellimanpocfilestest",
                     "--share-name", "synthetic", "--path", trial + "." + step, "--query", "exists")
                    for step in ("held", "refused", release, "acquired")])

    def test_unavailable_marker_metadata_is_inconclusive_and_sanitized(self):
        for result in (RuntimeError("private"), {"unexpected": "private"}):
            with patch.object(host, "az", side_effect=[result]), patch("builtins.print") as log:
                probe.markers(TRIAL)
                log.assert_called_once_with("Marker metadata unavailable. No inference about the failure stage.")

    def test_only_the_expected_manual_job_is_started_without_overrides(self):
        with patch.object(host, "read_resource", return_value=definition()), \
                patch.object(subprocess, "run") as launch, patch.object(probe, "executions", return_value={}):
            launch.return_value.returncode = 0
            probe.start(SCOPE, "seed", TRIAL)
            self.assertEqual(launch.call_args.args[0], ["az", "rest", "--method", "post", "--url",
                             probe.endpoint(probe.job(SCOPE, "seed") + "/start"), "--only-show-errors",
                             "--output", "none"])
            self.assertEqual(launch.call_args.kwargs["stderr"], subprocess.DEVNULL)
            launch.return_value.returncode = 1
            with self.assertRaisesRegex(RuntimeError, "Start failed"):
                probe.start(SCOPE, "seed", TRIAL)

    def test_guard_requires_existing_lab_and_separate_reviewed_template(self):
        with self.assertRaises(FileNotFoundError):
            probe.run("validate-guard", self.directory)
        (self.directory / "intelliman-guard.json").write_bytes(b"guard")
        with patch.object(probe, "GUARD", ("guard", hashlib.sha256(b"guard").hexdigest())), \
                patch.object(probe, "check_lab") as lab, patch.object(probe, "preflight"), \
                patch.object(host, "validate") as validate, patch.object(host, "az") as deploy, \
                patch.object(probe, "exercise_guard") as guard, patch.object(probe, "exercise") as files:
            validate.return_value = []
            lab.side_effect = RuntimeError("missing")
            with self.assertRaisesRegex(RuntimeError, "missing"):
                probe.run("run-guard", self.directory)
            validate.assert_not_called()
            lab.side_effect = None
            probe.run("validate-guard", self.directory)
            validate.assert_called_once_with(self.directory, probe.GUARD)
            deploy.assert_not_called()
            deploy.return_value = {"properties": {"provisioningState": "Succeeded"}}
            probe.run("run-guard", self.directory)
            self.assertEqual(lab.call_count, 4)
            guard.assert_called_once()
            files.assert_not_called()

    def test_guard_accepts_only_pinned_runtime_and_stopped_session_checker(self):
        item = guarded()
        container = item["properties"]["template"]["containers"][0]
        with patch.object(probe, "RUNTIME", hashlib.sha256(b"runtime").hexdigest()), \
                patch.object(probe, "SESSION", hashlib.sha256(b"check").hexdigest()):
            for scripts in (["fixture"], ["runtime"], ["runtime", "other"], ["check", "runtime"]):
                container["args"] = ["--eval", *scripts]
                with self.assertRaisesRegex(RuntimeError, "Unexpected image"):
                    probe.check_job(item, SCOPE + host.ENVIRONMENT, "holder", TRIAL)
            container["args"] = ["--eval", "runtime", "check"]
            probe.check_job(item, SCOPE + host.ENVIRONMENT, "holder", TRIAL)

    def test_guard_rejects_untrusted_dispatcher_or_commands(self):
        for name, value in (("image", "other"), ("command", ["/bin/sh"]), ("args", ["-c", "other"]),
                            ("env", [{"name": "INTELLIMAN_FILES_PHASE", "value": "successor"}])):
            item = guarded()
            item["properties"]["template"]["containers"][1][name] = value
            with self.assertRaisesRegex(RuntimeError, "Unexpected Dispatcher"):
                probe.check_job(item, SCOPE + host.ENVIRONMENT, "holder", TRIAL)

    def test_guard_denies_durable_control_storage_and_application_access_to_the_share(self):
        for change in ("storage", "share", "mount", "subpath", "duplicate", "extra"):
            template = guarded()["properties"]["template"]
            app, server = template["containers"]
            if change == "storage":
                template["volumes"][1]["storageType"] = "AzureFile"
            elif change == "share":
                server["volumeMounts"].append(app["volumeMounts"][0])
            elif change == "mount":
                server["volumeMounts"][0]["mountPath"] = "/mnt/synthetic"
            elif change == "subpath":
                app["volumeMounts"][1]["subPath"] = "private"
            elif change == "duplicate":
                template["containers"].append(server)
            else:
                template["volumes"].append({"name": "extra"})
            with self.assertRaises(RuntimeError):
                probe.check_guard_layout(template, "holder")

    def test_guard_accepts_reordered_containers_and_mounts(self):
        template = guarded("successor")["properties"]["template"]
        app = template["containers"][0]
        template["volumes"].reverse()
        app["volumeMounts"].reverse()
        template["containers"].reverse()
        volume, found, mount = probe.check_guard_layout(template, "successor")
        self.assertIs(found, app)
        self.assertEqual(volume["name"], mount["volumeName"])

    def test_guard_requires_success_by_both_jobs(self):
        for first, second in ((False, True), (True, False), (True, True)):
            with patch.object(probe, "start", side_effect=["first", "second"]) as start, \
                    patch.object(probe, "finish", side_effect=[first, second]) as finish, \
                    patch.object(probe, "markers") as markers:
                if first and second:
                    probe.exercise_guard(SCOPE, TRIAL)
                    markers.assert_not_called()
                else:
                    with self.assertRaisesRegex(RuntimeError, "guard incomplete"):
                        probe.exercise_guard(SCOPE, TRIAL)
                    markers.assert_called_once_with(TRIAL, guard=True)
                self.assertEqual([c.args[1] for c in start.call_args_list], ["holder", "successor"])
                self.assertEqual([c.args[1] for c in finish.call_args_list], ["first", "second"])
