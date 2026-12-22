"""IM-111 (#17). Exercise both resolver states without a live Azure or GitHub connection."""
from contextlib import redirect_stdout
from copy import deepcopy
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import azure_resolver as resolver
from azure_resolver import access, host, preview, sender, worker
import test_azure_sender as fixture


class ResolverTests(unittest.TestCase):
    def setUp(self):
        enter = self.enterContext
        self.log = enter(redirect_stdout(StringIO()))
        self.issuer = json.dumps({name: dict(issuer="https://issuer.invalid", subject=name)
                                  for name in ("storage", "publisher")})
        self.settings = dict(ATTEMPT="1", QUEUE_RUN="", OPERATION="detach-resolver",
                             EXPECTED_TENANT=fixture.TENANT, EDGE_FEDERATION=self.issuer, CHECKED_IMAGE="verified",
                             GH_TOKEN="private-token", GITHUB_REF="refs/heads/main", GITHUB_REF_PROTECTED="true",
                             GITHUB_REPOSITORY="niobium-nz/intelliman", GITHUB_SHA="a"*40)
        enter(patch.dict(os.environ, self.settings))
        self.main = {"protected": True, "commit": {"sha": self.settings["GITHUB_SHA"]}}
        self.run = dict(id=123, head_sha=self.settings["GITHUB_SHA"], head_branch="main",
                        event="workflow_dispatch", run_attempt=1, path=".github/workflows/azure-test-services.yml",
                        actor=dict(login="niobium-nz"), status="in_progress")
        self.issues = {str(n): dict(number=n, state="closed", state_reason="completed") for n in (12, 13)}
        self.cli = enter(patch.object(subprocess, "run", side_effect=self.github))
        self.scope = enter(patch.object(host, "checked_scope", return_value=fixture.SCOPE))
        enter(patch.object(sender, "context", return_value=(fixture.DOMAIN, fixture.IDENTITY)))
        enter(patch.object(sender, "check_storage"))
        enter(patch.object(sender, "get", side_effect=AssertionError("No HTTP wake")))
        enter(patch.object(sender, "SCRIPT", hashlib.sha256(b"script").hexdigest()))
        self.count = 0
        self.item = fixture.app()
        self.props = self.item["properties"]
        name = sender.APP + "--resolver"
        self.props.update(runningStatus="Running", latestRevisionName=name, latestReadyRevisionName=name)
        self.config = self.props["configuration"]
        self.config["secrets"] = [dict(name=s) for s in ("client", "operator", "observer")]
        self.revision = None
        self.path = fixture.SCOPE + sender.RESOURCE
        enter(patch.object(host, "read_resource", side_effect=self.read))
        enter(patch.object(host, "get_list", side_effect=self.listing))
        self.plan = enter(patch.object(preview, "run"))
        self.access = enter(patch.object(access, "inspect_access", return_value=True))
        self.guard = enter(patch.object(worker, "guard"))
        self.component = enter(patch.object(worker.direct, "component", return_value=True))
        self.submit = enter(patch.object(sender, "patch_app", side_effect=self.apply))
        enter(patch.object(resolver.time, "sleep"))

    def github(self, cmd, **kwargs):
        self.assertEqual(cmd[:2], ["gh", "api"])
        self.assertEqual(kwargs["env"]["GH_TOKEN"], "private-token")
        self.assertNotIn("GH_TOKEN", os.environ)
        self.assertNotIn("EDGE_FEDERATION", os.environ)
        self.assertNotIn("private-token", str(cmd))
        prefix = "repos/niobium-nz/intelliman/"
        if cmd[2] == prefix+"branches/main":
            return subprocess.CompletedProcess(cmd, 0, json.dumps(self.main))
        if cmd[2] == prefix+"actions/runs/123":
            return subprocess.CompletedProcess(cmd, 0, json.dumps(self.run))
        self.assertIn(cmd[2], [prefix+"issues/12", prefix+"issues/13"])
        return subprocess.CompletedProcess(cmd, 0, json.dumps(self.issues[cmd[2].split("/")[-1]]))

    def read(self, path, version):
        self.assertEqual(version, host.APP_VERSION)
        if path == self.path:
            return deepcopy(self.item)
        self.assertEqual(path, self.path+"/revisions/"+self.props["latestRevisionName"])
        return {"properties": dict(active=True, replicas=self.count, template=self.revision or self.props["template"])}

    def listing(self, path):
        name = self.props["latestRevisionName"]
        uri = self.path+"/revisions/"+name
        if path == uri+"/replicas":
            return [dict(name=name+"-one", id=path+"/"+name+"-one")] * self.count
        self.assertEqual(path, self.path+"/revisions")
        return [dict(name=name, id=uri, properties=dict(active=True, replicas=self.count))]

    def apply(self, scope, before, update):
        self.assertEqual((scope, before), (fixture.SCOPE, self.item))
        self.assertEqual(update, {"configuration": {"ingress": None}})
        self.config.pop("ingress")

    def invoke(self, **env):
        with patch.dict(os.environ, env):
            resolver.run(Path("models"))

    def test_inspect_live_or_detached_without_activating(self):
        self.count = 1
        self.invoke(OPERATION="inspect-resolver", GH_TOKEN="", EDGE_FEDERATION="", CHECKED_IMAGE="")
        self.assertIn("ingress attached. Replicas 1", self.log.getvalue())
        self.count = 0
        self.config["ingress"] = None
        self.invoke(OPERATION="inspect-resolver")
        self.assertIn("ingress absent. Replicas 0", self.log.getvalue())
        for action in (self.cli, self.plan, self.access, self.guard, self.submit):
            action.assert_not_called()

    def test_detach_once_and_verify_the_same_resolver(self):
        self.invoke()
        self.plan.assert_called_once_with(Path("models"))
        self.access.assert_called_once_with(json.loads(self.issuer))
        self.assertEqual(self.cli.call_count, 6)
        self.assertEqual(self.guard.call_count, 2)
        self.assertIn("verified at zero", self.log.getvalue())
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.submit.assert_called_once()
        for value in ("private-token", "issuer.invalid", fixture.DOMAIN, fixture.IDENTITY, fixture.TENANT):
            self.assertNotIn(value, self.log.getvalue())

    def test_ingress_update_succeeds_only_after_azure_scales_the_detached_resolver_to_zero(self):
        def apply_with_replica(*args):
            self.apply(*args)
            self.count = 1

        def settle_after_first_poll(seconds):
            self.assertEqual(seconds, 5)
            if resolver.time.sleep.call_count == 2:
                self.count = 0

        self.submit.side_effect = apply_with_replica
        resolver.time.sleep.side_effect = settle_after_first_poll
        self.invoke()
        self.submit.assert_called_once()
        self.assertEqual(self.guard.call_count, 2)
        self.assertIn("ingress absent. Replicas 1", self.log.getvalue())
        self.assertIn("verified at zero", self.log.getvalue())

    def test_no_second_patch_if_detached_resolver_does_not_settle_before_deadline(self):
        def apply_with_replica(*args):
            self.apply(*args)
            self.count = 1

        self.submit.side_effect = apply_with_replica
        with patch.object(resolver.time, "monotonic", side_effect=[5, 6, 725]):
            with self.assertRaisesRegex(RuntimeError, "Inspect before any further write"):
                self.invoke()
        self.submit.assert_called_once()
        self.assertEqual(self.guard.call_count, 1)
        self.assertNotIn("verified at zero", self.log.getvalue())

    def test_access_inspection_checks_the_active_detached_revision_without_waking_it(self):
        self.config.pop("ingress")
        revision = self.props["latestRevisionName"]
        with patch.object(worker.direct, "isolation"):
            mode, observed, *_ = access.baseline(fixture.SCOPE, allow_detached=True)
            self.assertEqual((mode, observed), (worker.IDLE, revision))
            self.revision = deepcopy(self.props["template"])
            self.revision["scale"]["rules"] = [dict(name="queue")]
            with self.assertRaises(RuntimeError):
                access.baseline(fixture.SCOPE, allow_detached=True)
        self.submit.assert_not_called()
        self.cli.assert_not_called()

    def test_restored_ingress_at_last_app_read_blocks_the_same_revision(self):
        ingress = self.config.pop("ingress")
        readings = 0

        def restore_on_final_read(path, version):
            nonlocal readings
            if path == self.path:
                readings += 1
                # Mode selection, then both sides of the replica inventory.
                if readings == 3:
                    self.config["ingress"] = ingress
            return self.read(path, version)

        with patch.object(worker.direct, "isolation"), patch.object(host, "read_resource", restore_on_final_read):
            with self.assertRaisesRegex(RuntimeError, "detached TEST intermediate"):
                access.baseline(fixture.SCOPE, allow_detached=True)
        self.assertEqual(readings, 3)
        self.submit.assert_not_called()
        self.cli.assert_not_called()

    def test_wrong_operation_queue_or_rerun(self):
        for settings in [dict(OPERATION="activate"), dict(QUEUE_RUN="test"), dict(ATTEMPT="2")]:
            with self.assertRaises(RuntimeError):
                self.invoke(**settings)
        self.scope.assert_not_called()
        self.submit.assert_not_called()

    def test_no_release_no_cutover(self):
        for settings in [dict(CHECKED_IMAGE=""), dict(EDGE_FEDERATION=""), dict(GH_TOKEN=""),
                         dict(GITHUB_SHA="b"*40), dict(GITHUB_REF_PROTECTED="false"),
                         dict(GITHUB_REPOSITORY="another/repo"), dict(GITHUB_REF="refs/heads/feature/test")]:
            with self.assertRaises(RuntimeError):
                self.invoke(**settings)
        for row in self.issues.values():
            for change in ({"state": "open"}, {"state_reason": "not_planned"}, {"pull_request": {}}):
                with patch.dict(row, change), self.assertRaises(RuntimeError):
                    self.invoke()
        self.plan.assert_not_called()
        self.submit.assert_not_called()

    def temporary(self):
        self.main["protected"] = False
        return dict(TEST_CANDIDATE_SHA=self.settings["GITHUB_SHA"], GITHUB_REF_PROTECTED="false",
                    GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_ACTOR="niobium-nz",
                    GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT="1")

    def test_exact_owner_dispatch_can_detach_for_test_standby(self):
        self.invoke(**self.temporary())
        self.submit.assert_called_once()
        repo = "repos/niobium-nz/intelliman/"
        calls = [call.args[0][2] for call in self.cli.mock_calls]
        self.assertEqual(calls.count(repo+"actions/runs/123"), 2)
        self.assertEqual(calls.count(repo+"branches/main"), 2)

    def test_exact_owner_dispatch_rejects_mismatched_context(self):
        ok = self.temporary()
        for key, value in dict(TEST_CANDIDATE_SHA="b"*40, GITHUB_ACTOR="someone-else",
                               GITHUB_EVENT_NAME="push", GITHUB_RUN_ATTEMPT="2", GITHUB_RUN_ID="abc").items():
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                self.invoke(**(ok | {key: value}))
        with patch.dict(os.environ, ok | {"OPERATION": "enable-worker-mode"}), self.assertRaises(RuntimeError):
            resolver.release_gate("private-token")
        for mismatch in (dict(status="completed"), dict(event="push"), dict(run_attempt=2),
                         dict(actor={"login": "someone-else"}), dict(head_sha="b"*40),
                         dict(path=".github/workflows/azure-prod-standby.yml")):
            with self.subTest(mismatch=mismatch), patch.dict(self.run, mismatch), self.assertRaises(RuntimeError):
                self.invoke(**ok)
        self.main["commit"]["sha"] = "b"*40
        with self.assertRaises(RuntimeError):
            self.invoke(**ok)
        self.plan.assert_not_called()
        self.submit.assert_not_called()

    def test_preflight_failure_or_changed_main(self):
        self.access.return_value = False
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.access.return_value = True
        self.component.return_value = False
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.component.return_value = True
        self.guard.side_effect = lambda *a, **k: self.main.update(protected=False)
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.submit.assert_not_called()

    def test_reject_trial_wrong_active_template_or_draining_replica(self):
        template = self.props["template"]
        self.count = 1
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.count = 0
        with patch.dict(template["scale"], rules=[dict(name="extra")]), self.assertRaises(RuntimeError):
            self.invoke()
        with patch.dict(self.config, dapr=dict(enabled=True)), self.assertRaises(RuntimeError):
            self.invoke()
        self.revision = deepcopy(template)
        self.revision["containers"][1]["args"][1] = "trial"
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.submit.assert_not_called()

    def test_second_snapshot_detects_drift(self):
        self.plan.side_effect = lambda _: self.props["template"].update(revisionSuffix="changed")
        with self.assertRaisesRegex(RuntimeError, "drift"):
            self.invoke()
        self.submit.assert_not_called()

    def test_reject_attached_revision_rule_before_any_change(self):
        for kind in ("azureQueue", "tcp", "http", "custom"):
            self.revision = deepcopy(self.props["template"])
            self.revision["scale"]["rules"] = [{"name": "extra", kind: {}}]
            with self.subTest(kind=kind), self.assertRaises(RuntimeError):
                self.invoke()
            self.submit.assert_not_called()
            self.plan.assert_not_called()

    def test_never_reissue_uncertain_patch(self):
        for failure in (RuntimeError("uncertain"), None):
            self.submit.reset_mock()
            self.submit.side_effect = failure
            with self.assertRaises(RuntimeError):
                self.invoke()
            self.submit.assert_called_once()

    def test_drift_after_detachment_requires_reconciliation(self):
        def changed(*args):
            self.apply(*args)
            self.props["template"].update(revisionSuffix="changed")
        self.submit.side_effect = changed
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.submit.assert_called_once()

    def test_unrelated_configuration_change_is_not_a_confirmed_detachment(self):
        def changed(*args):
            self.apply(*args)
            self.config.update(maxInactiveRevisions=8)
        self.submit.side_effect = changed
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.assertNotIn("PASS - TEST ingress removed", self.log.getvalue())
        self.submit.assert_called_once()
