"""IM-111. Offline first-install and reconciliation tests. No Azure or operator connection."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

import azure_direct_standby as standby
from azure_direct_standby import access, bindings, host, preview, sender, worker
import test_direct_preview as fixture


class StandbyFixture(fixture.PreviewFixture):
    def setUp(self):
        super().setUp()
        self.log = self.enterContext(redirect_stdout(StringIO()))
        self.records = []
        self.after_list = None
        self.create_result = "Succeeded"
        self.status = 201
        self.wires = []
        self.pending = []
        self.power_status = 202
        self.deployment = self.scope + "Microsoft.Resources/deployments/intelliman-test-direct-standby"
        self.enterContext(patch.object(standby.http.client.HTTPSConnection, "connect", autospec=True, side_effect=self.connect))
        self.enterContext(patch.object(standby.time, "sleep"))
        host.read_resource.side_effect = self.read
        inputs = fixture.fixture()
        self.params = dict(inputs, mode="standby", serverDigest=fixture.IMAGE.split(":")[-1])
        self.settings = dict(ATTEMPT="1", EXPECTED_SUBSCRIPTION="test", OPERATION=standby.INSTALL,
                             GITHUB_REPOSITORY="niobium-nz/intelliman", GITHUB_REF="refs/heads/main",
                             GITHUB_REF_PROTECTED="true", GITHUB_SHA="a"*40, CHECKED_IMAGE=fixture.IMAGE,
                             DIRECT_DESTINATION_ALIASES=json.dumps(inputs["destinationAliases"]),
                             DIRECT_CONFIGURATION_VERSION=inputs["configurationVersion"])
        self.private = dict(GH_TOKEN="private-token", DIRECT_OPERATOR_KEY=inputs["operatorKey"],
                            DIRECT_GUARD_KEY=inputs["guardKey"],
                            DIRECT_DESTINATION_GROUPS=json.dumps(inputs["destinationGroups"]),
                            EDGE_FEDERATION=json.dumps({name: dict(issuer="https://issuer.invalid", subject=name)
                                                        for name in ("storage", "publisher")}))
        enter = self.enterContext
        self.gate = enter(patch.object(standby.resolver, "release_gate"))
        self.observe = enter(patch.object(access, "baseline", return_value=(worker.IDLE, "ready", "etag")))
        self.grants = enter(patch.object(access, "inspect_access", return_value=True))
        enter(patch.object(sender, "context", return_value=("host", "client")))
        enter(patch.object(host, "check_hosting"))
        self.component = enter(patch.object(worker.direct, "component", return_value=True))
        enter(patch.object(worker.direct, "isolation"))
        enter(patch.object(worker, "guard"))
        enter(patch.object(sender, "get", side_effect=AssertionError("Never wake the sender")))
        config, self.scale, self.server, self.supervisor = self.proposed("standby")
        self.server["env"][-1]["name"] = "Intelliman__Destinations__north__GroupId"
        self.server["env"].append(dict(name="Intelliman__Destinations__south-2__GroupId", secretRef="destination-1"))
        config["secrets"].append(dict(name="destination-1"))
        for row in self.server["env"]:
            if row["name"] == "Intelliman__ConfigurationVersion":
                row["value"] = inputs["configurationVersion"]

        # ARM keeps unresolved reference expressions in what-if. Installed apps must contain actual values.
        self.live = deepcopy(self.changes[0]["after"])
        self.live["location"] = host.REGION
        self.props = self.live["properties"]
        self.config = self.props["configuration"]
        self.config.pop("ingress")
        name = sender.APP + "--standby"
        self.props.update(latestRevisionName=name, latestReadyRevisionName=name,
                          runningStatus="Running", provisioningState="Succeeded")
        self.resources[self.scope + preview.APP] = self.live
        media = "https://intellimanstdtest.blob.core.windows.net/"
        self.resources[self.scope + host.STORAGE] = dict(properties=dict(primaryEndpoints=dict(blob=media)))
        self.live_env = self.props["template"]["containers"][1]["env"]
        for row in self.live_env:
            if row["name"] == "AZURE_CLIENT_ID":
                row["value"] = "client"
            if row["name"] == "Intelliman__Storage__Media":
                row["value"] = media
        self.revision.update(name=name, id=self.app + "/" + name)
        self.active = dict(active=True, replicas=0, template=deepcopy(self.props["template"]))
        self.resources[self.revision["id"]] = dict(properties=self.active)

    def invoke(self, *, inspect=False, **overrides):
        inputs = {**self.settings, **self.private}
        if inspect:
            inputs.update({k: "" for k in self.private})
            inputs["OPERATION"] = standby.INSPECT
        with patch.dict(os.environ, {**inputs, **overrides}):
            standby.run(self.root)

    def submit(self, wire):
        self.calls.append("create")
        self.records.append(dict(name=standby.NAME, state="Succeeded"))

    def connect(self, connection):
        # Use the real http.client encoder and parser against an in-memory socket.
        self.assertEqual((connection.host, connection.port), ("management.azure.com", 443))
        wire = bytearray()
        self.wires.append(wire)
        connection.sock = Mock()
        connection.sock.sendall.side_effect = wire.extend

        def response(*args):
            power = wire.startswith(b"POST ")
            if power:
                self.power(wire)
            else:
                self.submit(wire)
            if not power and isinstance(self.create_result, Exception):
                stream = Mock()
                stream.readline.side_effect = self.create_result
                return stream
            return BytesIO(f"HTTP/1.1 {self.power_status if power else self.status} Test\r\nLocation: https://other.invalid/\r\n"
                           "Content-Length: 0\r\n\r\n".encode())

        connection.sock.makefile.side_effect = response

    def power(self, wire):
        self.assertIn(b"/stop?", wire)
        self.calls.append("stop")
        if self.power_status in (200, 202):
            self.props["runningStatus"] = "Stopped"
            self.active.update(active=False, replicas=0)
            self.revision["properties"].update(active=False, replicas=0)
            self.replicas = []

    def keep_one_inert_replica(self):
        name = self.revision["name"]
        self.active["replicas"] = self.revision["properties"]["replicas"] = 1
        self.replicas = [dict(name=name+"-abc-123", id=self.revision["id"]+"/replicas/"+name+"-abc-123",
            properties=dict(containers=[dict(name=c, ready=True) for c in ("dispatcher", "supervisor")]))]

    def inventory(self, name):
        if name == self.app:
            return [self.revision]
        if name == self.revision["id"] + "/replicas" and hasattr(self, "replicas"):
            return self.replicas
        return super().inventory(name)

    def read(self, path, version):
        if path == self.deployment:
            self.assertEqual(version, "2025-04-01")
            self.calls.append("status")
            state = self.pending.pop(0) if self.pending else self.create_result
            return dict(properties=dict(provisioningState=state))
        return self.resources[path]

    def cli(self, *args):
        self.assertFalse(self.private.keys() & os.environ.keys())
        if args[:2] == ("account", "get-access-token"):
            self.assertEqual(args[2:], ("--resource", "https://management.azure.com/",
                                        "--subscription", "test", "--query", "accessToken"))
            return "synthetic-arm-token"
        self.assertEqual(args[:2], ("deployment", "group"))
        self.assertEqual(args[args.index("--resource-group") + 1], host.GROUP)
        operation = args[2]
        self.calls.append(operation)
        if operation == "list":
            rows = self.records.copy()
            if self.after_list:
                self.after_list()
            return rows
        self.assertIn(operation, ("validate", "what-if"))
        self.assertEqual(args[args.index("--name") + 1], standby.NAME)
        self.assertEqual(args[args.index("--mode") + 1], "Incremental")
        self.assertEqual(args[args.index("--validation-level") + 1], "Provider")
        self.assertEqual(args[args.index("--template-file") + 1], str(self.model))
        file = Path(args[args.index("--parameters") + 1].removeprefix("@"))
        self.assertEqual(file.parent.stat().st_mode & 0o777, 0o700)
        with file.open("rb") as stream:
            self.assertEqual(bindings.read(stream), self.params)
        self.files.append(file)
        self.check_private(str(args))
        if operation == "validate":
            return self.result
        return self.preview

    def check_private(self, text):
        for marker in [*self.private.values(), "synthetic-arm-token", "@g.us", "issuer.invalid", "north", "south-2"]:
            self.assertNotIn(marker, text)


class StandbyTests(StandbyFixture):
    def test_all_legacy_standby_entrypoints_refuse_unprotected_or_retired_candidate_before_azure(self):
        candidates = ({"GITHUB_REF_PROTECTED": "false"},
                      {"TEST_CANDIDATE_SHA": "a"*40, "GITHUB_REF_PROTECTED": "true"},
                      {"TEST_CANDIDATE_SHA": "a"*40, "GITHUB_REF_PROTECTED": "false"},
                      {"GITHUB_REF": "refs/heads/feature/other"}, {"GITHUB_REPOSITORY": "fiction/other"},
                      {"GITHUB_SHA": "bad"})
        with patch.object(host, "checked_scope") as azure:
            for op in (standby.INSPECT, standby.INSTALL, standby.REFRESH, standby.ROLLBACK):
                for flags in candidates:
                    with self.subTest(op=op,flags=flags), self.assertRaisesRegex(RuntimeError,"requires protected main"):
                        self.invoke(OPERATION=op, **flags)
            azure.assert_not_called()
        self.gate.assert_not_called()
        self.assertEqual([],self.wires)


    def test_one_standby_write_and_readback(self):
        self.pending = ["Accepted", "Running"]
        self.invoke()
        self.assertEqual(self.calls, ["list", "validate", "what-if", "list", "create",
                                      "status", "status", "status", "list", "list"])
        self.assertEqual(len(self.wires), 1)
        headers, body = self.wires[0].split(b"\r\n\r\n", 1)
        self.assertEqual(headers.splitlines()[0], f"PUT {self.deployment}?api-version=2025-04-01 HTTP/1.1".encode())
        self.assertIn(b"Authorization: Bearer synthetic-arm-token", headers.splitlines())
        self.assertIn(b"Content-Type: application/json", headers.splitlines())
        self.assertEqual(json.loads(body), {"properties": {
            "mode": "Incremental", "template": json.loads(self.model.read_bytes()),
            "parameters": {key: {"value": value} for key, value in self.params.items()}}})
        self.assertEqual(self.gate.call_count, 2)
        self.assertEqual(self.grants.call_count, 2)
        self.assertTrue(all(not path.exists() for path in self.files))
        self.assertIn("Direct standby installed", self.log.getvalue())
        self.check_private(self.log.getvalue())

    def test_new_standby_stays_stopped_and_no_start_is_sent(self):
        self.observe.return_value = (worker.IDLE, "old-ready", "old-etag", {}, {}, "Stopped")
        self.props["runningStatus"] = "Stopped"
        self.active["active"] = self.revision["properties"]["active"] = False
        self.invoke()
        self.assertEqual(len(self.wires), 1)
        self.assertEqual(self.props["runningStatus"], "Stopped")
        self.assertIn("Direct standby installed", self.log.getvalue())

    def test_sticky_standby_stops_once_only_after_exact_new_templates(self):
        self.keep_one_inert_replica()
        self.live["etag"] = "new-etag"
        self.invoke()
        self.assertEqual(len(self.wires), 2)
        headers, body = self.wires[-1].split(b"\r\n\r\n", 1)
        path = self.scope + preview.APP
        self.assertEqual(headers.splitlines()[0], f"POST {path}/stop?api-version={host.APP_VERSION} HTTP/1.1".encode())
        self.assertIn(b"If-Match: new-etag", headers.splitlines())
        self.assertEqual(body, b"")
        self.assertEqual(self.calls.count("stop"), 1)
        self.assertEqual(self.gate.call_count, 3)
        self.assertIn("Direct standby installed", self.log.getvalue())
        self.check_private(self.log.getvalue())

    def test_sticky_unexpected_revision_is_never_stopped(self):
        self.keep_one_inert_replica()
        self.active["template"]["scale"]["minReplicas"] = 1
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.assertNotIn("stop", self.calls)
        self.assertEqual(len(self.wires), 1)

    def test_unconfirmed_stop_is_not_retried_or_reported_at_zero(self):
        self.keep_one_inert_replica()
        self.power_status = 409
        with self.assertRaisesRegex(RuntimeError, "inspect only"):
            self.invoke()
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.assertEqual(self.calls.count("stop"), 1)
        self.assertNotIn("Direct standby installed", self.log.getvalue())

    def test_read_only_inspection_without_secrets_works_before_and_after(self):
        self.invoke(inspect=True, DIRECT_DESTINATION_ALIASES="", DIRECT_CONFIGURATION_VERSION="")
        self.assertIn("NOT INSTALLED", self.log.getvalue())
        self.records.append(dict(name=standby.NAME, state="Succeeded"))
        self.invoke(inspect=True)
        self.assertIn("Direct standby installed", self.log.getvalue())
        self.assertEqual(self.calls, ["list", "list", "list"])
        self.check_private(self.log.getvalue())
        self.gate.assert_not_called()

    def test_untrusted_operation_or_release_never_reaches_azure(self):
        for changes in [dict(ATTEMPT="2"), dict(OPERATION="worker"), dict(QUEUE_RUN="trial"),
                        dict(CHECKED_IMAGE=""), dict(CHECKED_IMAGE=fixture.IMAGE + "0")]:
            with self.subTest(case=list(changes)), self.assertRaises(RuntimeError):
                self.invoke(**changes)
        self.model.write_bytes(b"tampered")
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.assertFalse(self.calls)

    def test_incomplete_approval_or_bindings_stop_before_provider_validation(self):
        for changes in [{key: ""} for key in self.private] + [
                dict(DIRECT_CONFIGURATION_VERSION=""), dict(DIRECT_DESTINATION_ALIASES='["north","North"]'),
                dict(DIRECT_DESTINATION_GROUPS='{"north":"123@g.us","north":"124@g.us","south-2":"125@g.us"}'),
                dict(DIRECT_OPERATOR_KEY=self.private["DIRECT_GUARD_KEY"])]:
            with self.subTest(case=list(changes)), self.assertRaises((RuntimeError, ValueError)):
                self.invoke(**changes)
        self.assertEqual(set(self.calls), {"list"})
        self.check_private(self.log.getvalue())

    def test_prior_attempts_block_new_install_even_on_failure(self):
        for state in ["Running", "Canceled", "Failed", "Succeeded"]:
            self.records[:] = [dict(name=standby.NAME.upper(), state=state)]
            with self.subTest(state=state), self.assertRaises(RuntimeError):
                self.invoke()
        self.assertEqual(self.calls, ["list"] * 4)

    def test_no_install_without_current_main_and_detached_unchanged_resolver(self):
        idle = self.observe.return_value
        for mock, responses in [
                (self.gate, [None, RuntimeError("stale branch")]),
                (self.observe, [(worker.OBSERVER, "ready", "etag")]),
                (self.observe, [idle, idle, (worker.IDLE, "ready", "drift"), (worker.IDLE, "ready", "drift")]),
                (self.grants, [False]), (self.grants, [True, False]), (self.component, [True, False])]:
            with self.subTest(mock=mock._mock_name), self.assertRaises(RuntimeError):
                mock.side_effect = responses
                self.invoke()
            mock.side_effect = None
            self.assertNotIn("create", self.calls)

    def test_new_deployment_or_changed_file_blocks_submission(self):
        def changed():
            if self.files:
                self.files[0].write_bytes(b"changed")
        self.after_list = changed
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.after_list = lambda: self.records.append(dict(name=standby.NAME, state="Running"))
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.assertNotIn("create", self.calls)
        self.assertTrue(all(not path.exists() for path in self.files))

    def test_reject_extra_resources_changed_destination_and_activation(self):
        for subject, changes in [
                (self.preview, dict(changes=self.changes + [dict(changeType="NoChange")])),
                (self.preview, dict(changes=self.changes + [dict(changeType="Delete")])),
                (self.preview, dict(diagnostics=["incomplete"])), (self.result, dict(error="denied")),
                (self.scale, dict(rules=[dict(name="other")])), (self.scale, dict(minReplicas=1)),
                (self.server["env"][-1], dict(secretRef="destination-0")),
                (self.supervisor["env"][0], dict(value="worker"))]:
            with patch.dict(subject, changes), self.subTest(case=list(changes)), self.assertRaises(RuntimeError):
                self.invoke()
        self.assertNotIn("create", self.calls)
        self.assertTrue(all(not path.exists() for path in self.files))

    def test_live_ingress_or_stale_revision_is_never_treated_as_standby(self):
        self.records.append(dict(name=standby.NAME, state="Succeeded"))
        for subject, changes in [
                (self.config, dict(ingress=dict(external=False))), (self.config, dict(dapr=dict(enabled=True))),
                (self.props, dict(latestRevisionName="other")), (self.props, dict(provisioningState="Updating")),
                (self.live_env[2], dict(value="stale-client")), (self.active, dict(replicas=1)),
                (self.active["template"]["scale"], dict(minReplicas=1)),
                (self.active["template"]["containers"][0], dict(args=["--eval", "other"])),
                (self.live_env[-1], dict(secretRef="other"))]:
            with patch.dict(subject, changes), self.subTest(case=list(changes)), self.assertRaises(RuntimeError):
                self.invoke(inspect=True)
        self.assertEqual(set(self.calls), {"list"})
        self.assertNotIn("Direct standby installed", self.log.getvalue())

    def test_same_revision_ingress_drift_in_last_application_response(self):
        self.records.append(dict(name=standby.NAME, state="Succeeded"))
        original = host.read_resource.side_effect
        calls = 0

        def drift(path, version):
            nonlocal calls
            item = deepcopy(original(path, version))
            if path == self.scope + preview.APP:
                calls += 1
                # Alternate complete and changed responses without touching revision metadata.
                if calls % 2 == 0:
                    item["properties"]["configuration"]["ingress"] = {"external": True}
            return item

        host.read_resource.side_effect = drift
        with self.assertRaisesRegex(RuntimeError, "ingress"):
            self.invoke(inspect=True)
        self.assertEqual(calls, 2)
        self.assertNotIn("Direct standby installed", self.log.getvalue())

    def test_transport_failures_and_redirects_cannot_repeat_the_put(self):
        for status in [200, 202, 302, 307, 408, 429, 500, 502, 503, 504]:
            with self.subTest(status=status), self.assertRaises(RuntimeError):
                self.status = status
                self.calls.clear()
                self.wires.clear()
                self.records.clear()
                self.invoke()
            self.assertEqual(len(self.wires), 1)
            self.assertEqual(self.calls[-1], "create")
            self.assertNotIn("status", self.calls)
        self.check_private(self.log.getvalue())

    def test_accepted_request_only_polls_the_same_deployment_and_times_out(self):
        self.create_result = "Running"
        with self.assertRaisesRegex(RuntimeError, "pending"):
            self.invoke()
        self.assertEqual(len(self.wires), 1)
        self.assertEqual(self.calls.count("status"), 60)
        self.assertEqual(self.calls.count("create"), 1)
        self.assertTrue(all(not path.exists() for path in self.files))
        self.assertNotIn("Direct standby installed", self.log.getvalue())

    def test_lost_or_uncertain_response_is_never_retried(self):
        for result in (TimeoutError(), "Failed"):
            self.calls.clear()
            self.records.clear()
            self.wires.clear()
            self.create_result = result
            with self.assertRaises((TimeoutError, RuntimeError)):
                self.invoke()
            self.assertTrue(all(not file.exists() for file in self.files))
            with self.assertRaises(RuntimeError):
                self.invoke()
            self.invoke(inspect=True)
            self.assertEqual(self.calls.count("create"), 1)
            self.assertEqual(len(self.wires), 1)
        self.check_private(self.log.getvalue())

    def test_failed_readback_does_not_initiate_a_repair(self):
        self.active["replicas"] = 1
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.assertEqual(self.calls.count("create"), 1)
        self.assertNotIn("Direct standby installed", self.log.getvalue())


class InstalledRefreshNameTests(StandbyFixture):
    def inspect_name(self, suffix):
        self.records.append(dict(name=standby.NAME, state="Succeeded"))
        old_path = self.revision["id"]
        name = sender.APP + "--" + suffix
        self.props.update(latestRevisionName=name, latestReadyRevisionName=name, runningStatus="Stopped")
        self.revision.update(id=self.app + "/" + name, name=name)
        self.resources[self.revision["id"]] = self.resources.pop(old_path)
        self.props["template"]["revisionSuffix"] = suffix
        self.active["template"]["revisionSuffix"] = suffix
        self.active["active"] = self.revision["properties"]["active"] = False
        self.invoke(inspect=True)

    def test_read_only_inspection_accepts_only_the_verified_test_refresh_name(self):
        self.inspect_name("r-" + fixture.IMAGE.rsplit(":", 1)[1][:16])
        self.assertIn("Direct standby installed", self.log.getvalue())
        self.assertEqual(self.wires, [])

    def test_wrong_digest_suffix_remains_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "Unexpected service binding or fixed revision suffix"):
            self.inspect_name("r-" + "0" * 16)
        self.assertEqual(self.wires, [])

    def test_read_only_inspection_accepts_the_matching_rollback_name(self):
        self.inspect_name("b-" + fixture.IMAGE.rsplit(":", 1)[1][:16] + "-" + "a" * 12)
        self.assertIn("Direct standby installed", self.log.getvalue())
        self.assertEqual(self.wires, [])

    def test_read_only_inspection_rejects_rollback_name_for_a_different_digest(self):
        with self.assertRaisesRegex(RuntimeError, "Unexpected service binding or fixed revision suffix"):
            self.inspect_name("b-" + "0" * 16 + "-" + "a" * 12)
        self.assertEqual(self.wires, [])


class RefreshTests(TestCase):
    def setUp(self):
        self.scope = "/subscriptions/test/resourceGroups/rg-intelliman-test/providers/"
        self.path = self.scope + preview.APP
        repo = "docker.io/niobiumnz/intelliman@sha256:"
        self.previous, self.image = repo + "1" * 64, repo + "2" * 64
        self.name = sender.APP + "--r-" + "2" * 16
        self.config = {"ingress": None, "dapr": {"enabled": False}, "secrets": [{"name": "existing"}]}
        old = {"containers": [{"name": "dispatcher", "image": self.previous},
                              {"name": "supervisor", "image": "existing-vendor"}],
               "scale": {"minReplicas": 0, "maxReplicas": 1, "rules": []}, "revisionSuffix": "old"}
        self.desired = deepcopy(old)
        self.desired["containers"][0]["image"] = self.image
        self.desired["revisionSuffix"] = "r-" + "2" * 16
        self.old = self.app(sender.APP + "--old", old)
        self.new = self.app(self.name, self.desired)
        self.before = standby.Installed("standby", self.old, old, "existing-client", "existing-storage", 0)
        self.after = standby.Installed("standby", self.new, self.desired, "existing-client", "existing-storage", 0)
        self.gate = self.enterContext(patch.object(standby.resolver, "release_gate"))
        self.inspect = self.enterContext(patch.object(standby, "inspect_installed", side_effect=[self.before, self.before, self.after, self.after]))
        self.write = self.enterContext(patch.object(standby, "write_once", return_value=202))
        self.power = self.enterContext(patch.object(standby, "quiesce"))
        self.rows = self.enterContext(patch.object(host, "get_list", return_value=[{"name": sender.APP + "--old"}]))
        self.scope_check = self.enterContext(patch.object(host, "checked_scope", return_value=self.scope))
        self.read = self.enterContext(patch.object(host, "read_resource", side_effect=[self.old, self.new]))
        self.enterContext(patch.object(standby.time, "sleep"))
        self.enterContext(redirect_stdout(StringIO()))

    def app(self, revision, template):
        return {"etag": "observed-etag", "properties": {"runningStatus": "Stopped", "provisioningState": "Succeeded",
                "latestRevisionName": revision, "latestReadyRevisionName": revision,
                "configuration": deepcopy(self.config), "template": deepcopy(template)}}

    def invoke(self):
        standby.refresh(self.scope, self.previous, self.image, {}, "v1", ["test"], "synthetic-token")

    def test_image_only_patch_preserves_stopped_mode(self):
        self.invoke()
        self.write.assert_called_once_with("PATCH", self.path, host.APP_VERSION, {"template": self.desired}, "observed-etag")
        self.assertTrue(self.power.call_args.kwargs["restore_stopped"])
        self.assertEqual(self.read.call_count, 2)
        self.assertEqual([c.args[1] for c in self.inspect.call_args_list], [self.previous, self.previous, self.image, self.image])
        self.assertEqual(self.gate.call_count, 2)

    def test_new_patch_is_refused_if_current_standby_is_running(self):
        self.old["properties"]["runningStatus"] = "Running"
        with self.assertRaisesRegex(RuntimeError, "explicitly stopped"):
            self.invoke()
        self.write.assert_not_called()
        self.power.assert_not_called()

    def test_previously_attempted_revision_is_not_replayed(self):
        self.rows.return_value = [{"name": self.name}]
        with self.assertRaisesRegex(RuntimeError, "already attempted"):
            self.invoke()
        self.write.assert_not_called()

    def test_changed_before_snapshot_is_not_overwritten(self):
        self.inspect.side_effect = [self.before, self.after]
        with self.assertRaisesRegex(RuntimeError, "changed before refresh"):
            self.invoke()
        self.write.assert_not_called()

    def test_app_response_defaults_do_not_fail_the_same_revision_template(self):
        top = self.new["properties"]["template"]
        top["scale"].update(cooldownPeriod=300, pollingInterval=30)
        top["containers"][0]["resources"] = {"ephemeralStorage": "2Gi"}
        self.after.active_template.pop("revisionSuffix")
        self.invoke()
        self.write.assert_called_once()
        self.power.assert_called_once()

    def test_actual_ready_revision_difference_never_triggers_power_action(self):
        actual = deepcopy(self.after.active_template)
        actual["containers"][1]["image"] = "unexpected-vendor"
        first_read = self.after._replace(active_template=actual)
        self.inspect.side_effect = [self.before, self.before, first_read]
        with self.assertRaisesRegex(RuntimeError, "differs from the image-only request"):
            self.invoke()
        self.write.assert_called_once()
        self.power.assert_not_called()

    def test_changed_configuration_after_patch_does_not_trigger_another_action(self):
        self.new["properties"]["configuration"]["ingress"] = {"external": True}
        with self.assertRaisesRegex(RuntimeError, "Unexpected TEST state"):
            self.invoke()
        self.write.assert_called_once()
        self.power.assert_not_called()

    def test_unconfirmed_response_is_not_retried_or_powered(self):
        self.write.return_value = 500
        with self.assertRaisesRegex(RuntimeError, "outcome unconfirmed"):
            self.invoke()
        self.write.assert_called_once()
        self.read.assert_not_called()
        self.power.assert_not_called()

    def arrange_rollback(self):
        previous_digest, target_digest = self.previous.split(":")[-1], self.image.split(":")[-1]
        old_name = sender.APP + "--r-" + target_digest[:16]
        self.old_path = self.path + "/revisions/" + old_name
        self.retired = {"name": old_name, "id": self.old_path,
                        "properties": {"active": False, "replicas": 0, "provisioningState": "Provisioned",
                                       "template": {"containers": [{"name": "dispatcher", "image": self.image}]}}}
        suffix = "b-" + target_digest[:16] + "-" + previous_digest[:12]
        self.desired["revisionSuffix"] = suffix
        self.name = sender.APP + "--" + suffix
        self.new["properties"].update(latestRevisionName=self.name, latestReadyRevisionName=self.name)
        self.rows.return_value = [{"name": old_name}, {"name": sender.APP + "--r-" + previous_digest[:16]}]
        self.read.side_effect = [self.retired, self.retired, self.old, self.new]

    def invoke_rollback(self):
        standby.refresh(self.scope, self.previous, self.image, {}, "v1", ["test"], "synthetic-token", rollback=True)

    def test_rollback_to_a_retained_old_image_creates_an_inert_new_revision_only(self):
        self.arrange_rollback()
        self.invoke_rollback()
        self.write.assert_called_once_with("PATCH", self.path, host.APP_VERSION, {"template": self.desired}, "observed-etag")
        self.assertTrue(self.power.call_args.kwargs["restore_stopped"])
        self.assertEqual([c.args[0] for c in self.read.call_args_list],
                         [self.old_path, self.old_path, self.path, self.path])
        self.assertEqual(self.new["properties"]["configuration"], self.config)
        self.assertEqual(self.rows.call_count, 2)

    def test_rollback_requires_the_earlier_target_revision(self):
        self.arrange_rollback()
        self.rows.return_value = []
        with self.assertRaisesRegex(RuntimeError, "Missing the previous installed TEST image revision"):
            self.invoke_rollback()
        self.write.assert_not_called()
        self.power.assert_not_called()

    def test_rollback_rejects_an_active_or_unverified_old_revision(self):
        self.arrange_rollback()
        for bad in ({"active": True}, {"replicas": 1}, {"provisioningState": "Failed"},
                    {"template": {"containers": [{"name": "dispatcher", "image": self.previous}]}}):
            with self.subTest(bad=bad):
                retired = deepcopy(self.retired)
                retired["properties"].update(bad)
                self.read.side_effect = [retired]
                self.inspect.side_effect = [self.before]
                with self.assertRaisesRegex(RuntimeError, "not the verified inactive target"):
                    self.invoke_rollback()
        self.write.assert_not_called()
        self.power.assert_not_called()

    def test_duplicate_rollback_detected_before_any_image_write_or_power_action(self):
        self.arrange_rollback()
        self.rows.side_effect = [self.rows.return_value, [*self.rows.return_value, {"name": self.name}]]
        with self.assertRaisesRegex(RuntimeError, "already attempted"):
            self.invoke_rollback()
        self.write.assert_not_called()
        self.power.assert_not_called()

    def test_existing_legacy_refresh_name_is_still_refused_by_normal_refresh(self):
        self.arrange_rollback()
        with self.assertRaisesRegex(RuntimeError, "already attempted"):
            self.invoke()
        self.write.assert_not_called()
        self.power.assert_not_called()

    def test_rollback_write_outcome_uncertain_is_not_retried(self):
        self.arrange_rollback()
        self.write.return_value = 500
        with self.assertRaisesRegex(RuntimeError, "outcome unconfirmed"):
            self.invoke_rollback()
        self.write.assert_called_once()
        self.assertEqual(self.read.call_count, 2)  # Only the prior inactive revision was read.
        self.power.assert_not_called()

    def test_rollback_cannot_use_the_temporary_unprotected_path(self):
        for flags in ({"GITHUB_REF_PROTECTED": "false"}, {"GITHUB_REF_PROTECTED": "true",
                                                         "TEST_CANDIDATE_SHA": "a" * 40}):
            with self.subTest(flags=flags), patch.dict(os.environ,
                    {"OPERATION": standby.ROLLBACK, "ATTEMPT": "1", **flags}, clear=True):
                with self.assertRaisesRegex(RuntimeError, "requires protected main"):
                    standby.run("unused")
        self.scope_check.assert_not_called()
        self.write.assert_not_called()
