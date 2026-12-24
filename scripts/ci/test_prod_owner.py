import contextlib
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "direct"))
import prod_owner as owner


BIND = {"environment": "PROD", "accountAlias": "sender-a", "slot": "im-" + "a"*32,
        "accountFingerprint": "b"*64, "destinationGroups": {"news": "123@g.us", "sport": "456@g.us"}}
RELAY = {"watchers": {"facebookpage": {"backend": "LurkApiPublic", "sources": {
    "page-a": {"pageid": "125", "watchstartutc": "2026-12-25T00:00:00Z", "intervalseconds": 1200}}},
    "whatsapp": {"sources": {"inbox": {"accountalias": "reader-a", "groupid": "789@g.us"}}}},
    "routes": {"facebookpage": {"page": {"sourceid": "page-a",
        "nexthop": {"kind": "Destination", "destinations": ["news"]}}},
        "whatsapp": {"chat": {"sourceid": "inbox", "nexthop": {"kind": "Destination",
            "destinations": [{"accountalias": "sender-a", "groupalias": "sport"}]}}}}}


class OwnerConfigTests(unittest.TestCase):
    def test_both_profiles_and_references(self):
        refs, profile, conf = owner.compose(RELAY, BIND, "r1")
        self.assertEqual(profile, "both")
        self.assertEqual(refs, owner.catalog.references(BIND, "r1"))
        self.assertEqual(conf["Intelliman"]["RoutingRevision"], "r1")
        self.assertEqual(conf["Intelliman"]["Watchers"]["FacebookPage"]["Sources"]["page-a"]["IntervalSeconds"], 1200)
        self.assertEqual(conf["Intelliman"]["Routes"]["WhatsApp"]["chat"]["NextHop"]["Destinations"],
                         [{"AccountAlias": "sender-a", "GroupAlias": "sport"}])
        self.assertNotIn("123@g.us", json.dumps(conf))
        self.assertNotIn("789@g.us", json.dumps(refs))
        self.assertNotIn(BIND["slot"], json.dumps(refs))
        for kind, expected in (("facebookpage", "pages"), ("whatsapp", "reader")):
            raw = {section: {kind: RELAY[section][kind]} for section in RELAY}
            self.assertEqual(owner.compose(raw, BIND, "r2")[1], expected)

    def test_generated_settings_pass_existing_edge_staging_route_check(self):
        refs, _, config = owner.compose(RELAY, BIND, "r1")
        secret = [{"ID": "a"*25, "Spec": {"Name": "intelliman-edge-prod-settings"},
                   "SecretData": json.dumps(config)}]
        with patch.dict(os.environ, {"ROUTING_REFERENCES": json.dumps(refs)}, clear=True), patch.object(
                owner.edge, "podman", return_value=json.dumps(secret)) as podman:
            setting_id, provider, trial, features = owner.edge.checked_settings("intelliman-edge-prod", True, True)
            self.assertEqual(setting_id, "a"*25)
            self.assertEqual(provider, owner.edge.PAGE_CREDENTIALS["LurkApiPublic"])
            self.assertIsNone(trial)
            self.assertFalse(any(features.values()))
            podman.assert_called_once_with("secret", "inspect", "--showsecret", "intelliman-edge-prod-settings")

    def test_wrong_scope_route_source_binding_and_trial_rejected(self):
        edits = [
            lambda r: r["routes"]["facebookpage"]["page"]["nexthop"].update(kind="Queue"),
            lambda r: r["routes"]["facebookpage"]["page"]["nexthop"].update(destinations=["unknown"]),
            lambda r: r["routes"]["facebookpage"]["page"].update(sourceid="wrong"),
            lambda r: r["watchers"]["facebookpage"].update(trialpostid="private"),
            lambda r: r["routes"]["whatsapp"]["chat"]["nexthop"]["destinations"][0].update(accountalias="other"),
            lambda r: r["watchers"]["whatsapp"]["sources"].update(extra={"accountalias":"reader-b", "groupid":"890@g.us"}),
            lambda r: r["watchers"]["facebookpage"]["sources"]["page-a"].update(pageid=125),
            lambda r: r["watchers"]["facebookpage"]["sources"]["page-a"].update(watchstartutc="2026-02-30T00:00:00Z"),
        ]
        for edit in edits:
            raw=deepcopy(RELAY)
            edit(raw)
            with self.assertRaises((ValueError, KeyError, TypeError)):
                owner.compose(raw, BIND, "r1")
        with self.assertRaises(ValueError):
            owner.compose(RELAY, {**BIND, "environment": "TEST"}, "r1")

    def test_private_output_and_stable_keys_no_network(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            binding, relay, workspace = root/"binding.json", root/"relay.json", root/"workspace"
            binding.write_text(json.dumps(BIND))
            relay.write_text(json.dumps(RELAY))
            first = owner.prepare(binding, relay, workspace)
            second = owner.prepare(binding, relay, workspace)
            self.assertNotEqual(first, second)
            expected = {"binding.json", "edge-settings.json", "routing-references.json",
                        "worker-standby.parameters.json", "manifest.json"}
            self.assertEqual({p.name for p in first.iterdir()}, expected)
            for p in first.iterdir():
                self.assertEqual(p.stat().st_mode & 0o777, 0o600)
            self.assertEqual(first.stat().st_mode & 0o777, 0o700)
            params = lambda path: json.loads((path/"worker-standby.parameters.json").read_text())["parameters"]
            self.assertEqual(params(first)["guardKey"], params(second)["guardKey"])
            self.assertEqual(params(first)["mode"], {"value": "standby"})
            self.assertNotIn("123@g.us", (first/"edge-settings.json").read_text())
            self.assertNotIn("789@g.us", (first/"routing-references.json").read_text())
            with patch.object(owner.subprocess, "run", side_effect=AssertionError("No network/process calls allowed")):
                with contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(io.StringIO()) as error:
                    self.assertEqual(owner.main(["prepare", str(binding), str(relay), "--workspace", str(workspace)]), 0)
                self.assertNotIn("123@g.us", output.getvalue() + error.getvalue())
                self.assertNotIn(BIND["accountFingerprint"], output.getvalue() + error.getvalue())

    def test_case_collision_fails_without_output(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            binding, relay, workspace = root/"binding.json", root/"relay.json", root/"workspace"
            binding.write_text(json.dumps(BIND))
            relay.write_text('{"Watchers":{},"watchers":{}, "Routes":{}}')
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(owner.main(["prepare", str(binding), str(relay), "--workspace", str(workspace)]), 2)
            self.assertFalse(workspace.exists())
            self.assertNotIn(BIND["slot"], out.getvalue() + err.getvalue())


def app(status, minimum):
    return {"id": "private-app-id", "properties": {"runningStatus": status,
            "template": {"scale": {"minReplicas": minimum}}}}


class OperatorTests(unittest.TestCase):
    def test_status_only_reads_existing_state(self):
        azure = Mock(subscription="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
        azure.check.return_value = app("Stopped", 0)
        azure.replicas.return_value = 0
        with patch.object(owner, "Azure", return_value=azure), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(owner.main(["status", "--subscription", azure.subscription]), 0)
        self.assertIn("Stopped, 0 actual replicas", out.getvalue())
        azure.scale.assert_not_called()
        azure.power.assert_not_called()

    def test_open_only_changes_operator_and_reuses_proxy(self):
        azure = Mock(subscription="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
        azure.check.return_value = app("Stopped", 0)
        azure.app.side_effect = [app("Stopped", 1), app("Running", 1)]
        azure.replicas.return_value = 1
        with patch.object(owner.subprocess, "run") as run, contextlib.redirect_stdout(io.StringIO()):
            owner.open_operator(azure, 0)
        azure.scale.assert_called_once_with(1)
        azure.power.assert_called_once_with("private-app-id", "start")
        args = run.call_args.args[0]
        self.assertEqual(args[-6:], ["--environment","PROD","--subscription",azure.subscription,"--port","0"])
        self.assertIn("onboarding_test_proxy.py", args[2])
        # Explicit close only; proxy exit cannot automatically mutate the account.
        self.assertEqual(azure.power.call_count, 1)

    def test_close_restores_zero_minimum_and_stopped(self):
        azure = Mock()
        azure.check.side_effect = [app("Running", 1), app("Stopped", 0)]
        azure.app.side_effect = [app("Stopped", 1), app("Running", 0), app("Stopped", 0)]
        azure.replicas.return_value = 0
        with contextlib.redirect_stdout(io.StringIO()):
            owner.close_operator(azure)
        azure.scale.assert_called_once_with(0)
        self.assertEqual([c.args for c in azure.power.call_args_list],
                         [("private-app-id", "stop"), ("private-app-id", "stop")])

    def test_actual_azure_scope_checks_fail_wrong_target_or_nonempty_queue(self):
        azure = owner.Azure("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
        image, _ = owner.edge.release("PROD")
        scope = f"/subscriptions/{azure.subscription}/resourceGroups/{owner.GROUP}/providers/Microsoft.App/"
        operator = {"id": scope + "containerApps/" + owner.OPERATOR, "properties": {
            "environmentId": scope + "managedEnvironments/intelliman-aca-prod",
            "runningStatus": "Stopped", "workloadProfileName": "Consumption", "configuration": {},
            "template": {"scale": {"minReplicas": 0, "maxReplicas": 1}, "containers": [
                {"name": "operator", "image": image}, {"name": "onboarding-waha", "image": owner.edge.WAHA}],
                "volumes": [{"storageName": "onboarding-sender-prod"}]}}}
        sender = app("Stopped", 0)
        empty = {"status": "Active", "messageCount": 0, "countDetails": {"activeMessageCount": 0}}
        with patch.object(azure, "app", side_effect=[operator, sender]), patch.object(
                azure, "replicas", return_value=0), patch.object(azure, "run", return_value=empty):
            self.assertEqual(azure.check(), operator)
        with patch.object(azure, "app", return_value={**operator, "id": "wrong"}):
            with self.assertRaises(owner.OwnerError):
                azure.check()
        with patch.object(azure, "app", side_effect=[operator, sender]), patch.object(
                azure, "replicas", return_value=0), patch.object(azure, "run",
                return_value={**empty, "messageCount": 1}):
            with self.assertRaises(owner.OwnerError):
                azure.check()
        # Shutdown admission must not be blocked by a queue change; checks still
        # reject an unexpected exact app or image.
        with patch.object(azure, "app", return_value=operator), patch.object(azure, "run") as run:
            self.assertEqual(azure.check(require_idle=False), operator)
            run.assert_not_called()

    def test_actual_replica_readback_uses_only_exact_revision_urls(self):
        azure = owner.Azure("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
        path = f"/subscriptions/{azure.subscription}/resourceGroups/{owner.GROUP}/providers/Microsoft.App/containerApps/{owner.OPERATOR}/revisions"
        revision = owner.OPERATOR + "--test000"
        with patch.object(azure, "run", side_effect=[
                {"value": [{"name": revision, "id": path + "/" + revision}]},
                {"value": []}]) as run:
            self.assertEqual(azure.replicas(owner.OPERATOR), 0)
        self.assertTrue(run.call_args_list[1].args[-1].endswith(
            path + "/" + revision + "/replicas?api-version=" + owner.API))
        with patch.object(azure, "run", return_value={"value": [], "nextLink": "https://unrelated.example"}):
            with self.assertRaises(owner.OwnerError):
                azure.replicas(owner.OPERATOR)

    def test_copy_operator_key_never_printed_or_arg(self):
        azure = Mock(subscription="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
        azure.check.return_value = app("Running", 1)
        azure.app.return_value = app("Running", 1)
        azure.replicas.return_value = 1
        azure.run.return_value = {"value": "fixture-secret"}
        with patch.object(owner.sys, "platform", "darwin"), patch.object(owner.subprocess, "run") as run, contextlib.redirect_stdout(io.StringIO()) as out:
            owner.open_operator(azure, 0, copy_key=True)
        self.assertEqual(run.call_args_list[0].args[0], ["pbcopy"])
        self.assertEqual(run.call_args_list[0].kwargs["input"], "fixture-secret")
        self.assertNotIn("fixture-secret", str(run.call_args_list[1].args))
        self.assertNotIn("fixture-secret", out.getvalue())


if __name__ == "__main__":
    unittest.main()
