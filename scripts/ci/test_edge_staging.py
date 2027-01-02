"""IM-111 (#17). Exercise staging with no Podman engine or access to secrets."""
from contextlib import nullcontext
import hashlib
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from edge_handoff_store import Store, key
from native_routing_stage_request import profile_plan, read_request
from native_routing_stage_settings import inspect, materialize_from_store
from test_edge_handoff_reconciliation import FakeConnection, SyntheticResponse
from test_native_routing_stage_request import IMAGE as PREPARED_IMAGE, NOW
from test_native_routing_stage_settings import LATER, MATCH, inputs, settings_path


EDGE = Path(__file__).resolve().parents[1] / "direct" / "edge"
spec = importlib.util.spec_from_file_location("stage_edge", EDGE / "stage_edge.py")
edge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(edge)
IMAGE = "docker.io/niobiumnz/intelliman@sha256:" + "1" * 64
SERVER_ID = "2" * 64
SETTINGS_ID = "b" * 25


class EdgeStagingTests(unittest.TestCase):
    def setUp(self):
        # Local mount paths can contain "reader-" even for a Pages-only pod.
        self.binary = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="reader-lab-"))) / "daprd"
        self.binary.write_bytes(b"fixture")
        self.binary.chmod(0o755)
        self.enterContext(patch.object(edge, "DAPR_SHA256", hashlib.sha256(b"fixture").hexdigest()))
        self.run = self.enterContext(patch.object(subprocess, "run"))
        self.run.side_effect = self.response
        self.root = self.binary.resolve().parent
        self.enterContext(patch.object(edge, "RELEASE", self.root / "release.json"))
        edge.RELEASE.write_text(json.dumps(dict(source="a" * 40, run=123, attempt=1,
                                                image=IMAGE, image_id="sha256:" + SERVER_ID)))
        self.enterContext(patch.object(edge, "PROD_RELEASE", self.root / "catalog-release.json"))
        edge.PROD_RELEASE.write_text(edge.RELEASE.read_text())
        own_releases = {stage: self.root / f"monitor-release-{stage.lower()}.json" for stage in ("TEST", "PROD")}
        self.enterContext(patch.object(edge, "MONITOR_RELEASES", own_releases))
        for stage, path in own_releases.items():
            path.write_text(json.dumps(dict(json.loads(edge.RELEASE.read_text()), role="monitor", environment=stage,
                                            queueContract=edge.INDEPENDENT_CONTRACT)))
        self.enterContext(patch.dict(os.environ, INTELLIMAN_EDGE_IDENTITY_ROOT=str(self.root),
                                     DIRECT_CONFIGURATION_VERSION="r1",
                                     DIRECT_DESTINATION_ALIASES='["north","south","west"]'))
        self.routes = {
            "FacebookPage": {"pages": {"SourceId": "example", "Destinations": ["south", "north"]}},
            "WhatsApp": {"group": {"SourceId": "inbox", "Destinations": ["north"]}},
        }
        self.settings = {"Intelliman": {"ConfigurationVersion": "r1", "Routes": self.routes}}
        self.report = None
        self.trial_label = "1"
        self.facebook_provider_label = "1"
        self.durable_source_label = "1"
        self.whatsapp_history_label = "1"
        self.independent_label = "3"
        for stage in ("test", "prod"):
            parent = self.root / ("intelliman-edge-" + stage)
            parent.mkdir(mode=0o700)
            for purpose in ("bus", "storage"):
                directory = parent / purpose
                directory.mkdir()
                directory.chmod(0o711)
                (directory / "token").write_text("synthetic-" + purpose)

    def response(self, command, **kwargs):
        output = "1654:400\n1654:400" if command[2] == "unshare" else "true linux amd64"
        if command[2:4] == ["image", "inspect"]:
            labels = 'Labels "nz.co.niobium.intelliman.page-trial"'
            if labels in command[5]:
                output = self.trial_label
            elif 'Labels "nz.co.niobium.intelliman.page-provider-selection"' in command[5]:
                output = self.facebook_provider_label
            elif 'Labels "nz.co.niobium.intelliman.durable-source"' in command[5]:
                output = self.durable_source_label
            elif 'Labels "nz.co.niobium.intelliman.whatsapp-retained-history"' in command[5]:
                output = self.whatsapp_history_label
            elif command[5] == edge.INDEPENDENT_IMAGE_LABEL:
                output = self.independent_label
            else:
                output = SERVER_ID + " linux amd64"
        if command[2:5] == ["secret", "inspect", "--format"]:
            self.assertEqual(command[5], "{{.ID}} {{.Spec.Name}}")
            output = SETTINGS_ID + " " + command[-1]
        elif command[2:4] == ["secret", "inspect"]:
            self.assertTrue(kwargs["capture_output"])
            self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(command[4], "--showsecret")
            output = self.report if self.report is not None else json.dumps([{
                "ID": SETTINGS_ID, "Spec": {"Name": command[-1]}, "SecretData": json.dumps(self.settings)}])
        return subprocess.CompletedProcess(command, 0, stdout=output)

    def stage(self, environment="TEST", profile="pages", *, independent=False):
        edge.stage(environment, profile, IMAGE, self.binary,
                   queue_contract=edge.INDEPENDENT_CONTRACT if independent else None)
        return [" ".join(c) for c in self.stage_commands(environment, IMAGE)]

    def stage_commands(self, environment, image):
        commands = [c.args[0] for c in self.run.call_args_list]
        for command in commands:
            self.assertEqual(command[:2], ["podman", "--remote=false"])
            self.assertIn(command[2], ["info", "image", "secret", "volume", "pod", "create", "unshare"])
            if command[2:4] == ["image", "inspect"]:
                self.assertEqual(command[4], "--format")
                self.assertIn(command[5], ("{{.Id}} {{.Os}} {{.Architecture}}",
                                          '{{index .Config.Labels "nz.co.niobium.intelliman.page-trial"}}',
                                          '{{index .Config.Labels "nz.co.niobium.intelliman.page-provider-selection"}}',
                                          '{{index .Config.Labels "nz.co.niobium.intelliman.durable-source"}}',
                                          '{{index .Config.Labels "nz.co.niobium.intelliman.whatsapp-retained-history"}}',
                                          edge.INDEPENDENT_IMAGE_LABEL))
                self.assertEqual(command[6:], [image])
            elif command[2:4] == ["secret", "inspect"]:
                self.assertEqual(command[-1], "intelliman-edge-" + environment.lower() + "-settings")
                self.assertIn(command[4:-1], (["--showsecret"], ["--format", "{{.ID}} {{.Spec.Name}}"]))
            elif command[2] in ("secret", "image", "volume"):
                self.assertEqual(command[3], "exists")
            self.assertFalse(any(arg.startswith(("--publish", "--replace", "--privileged")) for arg in command))
        pod, = [c for c in commands if c[2] == "pod"]
        self.assertEqual(pod[3], "create")
        self.assertIn("--network=pasta:-t,none,-u,none,-T,none,-U,none", pod)
        created = [c for c in commands if c[2] == "create"]
        for command in created:
            self.assertIn("--read-only", command)
            self.assertIn("--pull=never", command)
            self.assertIn("--log-driver=none", command)
            self.assertIn("--cap-drop=ALL", command)
            self.assertIn("--security-opt=no-new-privileges", command)
            self.assertIn("--http-proxy=false", command)
        return created

    def refused_routes(self, profile="both"):
        self.run.reset_mock()
        with self.assertRaisesRegex(ValueError, "^Edge route check failed") as refusal:
            self.stage(profile=profile)
        self.assertIsInstance(refusal.exception, edge.RouteCheckError)
        self.assertNotIn("private-marker", str(refusal.exception))
        self.assertNotIn("private-marker", str(self.run.call_args_list))
        self.assertFalse(any(c.args[0][2] in ("pod", "create") for c in self.run.call_args_list))

    def independent_settings(self):
        self.settings = {"Intelliman": {"Relay": {"QueueContract": edge.INDEPENDENT_CONTRACT},
            "Watchers": {"FacebookPage": {"Backend": "ScrapeCreatorsPublic", "Sources": {
                "Page-A": {"PageId": "123", "WatchStartUtc": "2026-12-01T00:00:00Z"}}},
                "WhatsApp": {"Sources": {"Reader-A": {"AccountAlias": "reader", "GroupId": "456@g.us"}}}}}}
        return self.settings["Intelliman"]

    def test_pure_independent_test_logical_roster_preserves_original_keys_and_no_native_or_sender_read(self):
        root=self.independent_settings();root.update(Environment="TEST",Role="Edge")
        root["Watchers"]["WhatsApp"]["Runtime"]={"AccountAlias":"reader"}
        self.run.reset_mock()
        with patch.object(edge,"podman",side_effect=AssertionError("actual monitor read")) as command,                 patch.object(edge.bindings,"route_settings",side_effect=AssertionError("sender read")),                 patch.object(edge.bindings,"route_sender_account",side_effect=AssertionError("sender read")):
            result=edge.project_independent_test_source_roster(json.dumps(self.settings).encode(),environment="TEST",profile="both",selected_reader_account="reader")
        self.assertEqual(result.private_roster(),(("FacebookPage","Page-A"),("WhatsApp","Reader-A")))
        for name in ("actual_provenance_verified","actual_currentness_verified","actual_custody_verified","actual_approval_verified","actual_provider_membership_verified","authority_verified"):
            self.assertIs(getattr(result,name),False)
        for private in ("Page-A","Reader-A","reader","123","456@g.us"):
            self.assertNotIn(private,repr(result))
        self.run.assert_not_called();command.assert_not_called()

    def test_pure_roster_refuses_legacy_trial_ambiguous_sources_and_wrong_independent_reader(self):
        def reject(raw,**changes):
            args={"environment":"TEST","profile":"both","selected_reader_account":"reader",**changes}
            with self.assertRaisesRegex(ValueError,"^Independent TEST monitor logical source roster is unconfirmed[.]$") as err:
                edge.project_independent_test_source_roster(raw,**args)
            self.assertIsNone(err.exception.__cause__);self.assertIsNone(err.exception.__context__)
        self.independent_settings();raw=json.dumps(self.settings).encode()
        for changes in ({"environment":"PROD"},{"profile":"pages"},{"profile":"reader"},{"selected_reader_account":"different"}):reject(raw,**changes)
        mutations=(lambda r:r.update(Environment="PROD"),lambda r:r.update(Role="Sender"),lambda r:r.update(Routes={}),
            lambda r:r["Relay"].update(QueueContract="legacy"),lambda r:r["Relay"].update(Enabled=False),
            lambda r:r["Relay"].update(HistoryRecovery={"Enabled":True}),
            lambda r:r["Watchers"]["FacebookPage"].update(TrialEnabled=True),
            lambda r:r["Watchers"]["FacebookPage"].update(TrialPostId="invented"),
            lambda r:r["Watchers"]["FacebookPage"].update(Enabled=False),
            lambda r:r["Watchers"]["WhatsApp"].update(Capture={"Enabled":False}),
            lambda r:r["Watchers"]["WhatsApp"].update(Runtime={"AccountAlias":"different"}),
            lambda r:r["Watchers"]["FacebookPage"]["Sources"]["Page-A"].update(PageId="bad"),
            lambda r:r["Watchers"]["WhatsApp"]["Sources"]["Reader-A"].update(GroupId="bad"),
            lambda r:r["Watchers"]["FacebookPage"]["Sources"].update({"Extra":{"PageId":"124","WatchStartUtc":"2026-12-01T00:00:00Z"}}),
            lambda r:r["Watchers"]["WhatsApp"]["Sources"].update({"Extra":{"AccountAlias":"reader","GroupId":"457@g.us"}}),
            lambda r:r["Watchers"]["WhatsApp"]["Sources"].update({"reader-a":{"AccountAlias":"reader","GroupId":"457@g.us"}}),
            lambda r:r["Watchers"]["FacebookPage"]["Sources"].update({"Bad__Key":r["Watchers"]["FacebookPage"]["Sources"].pop("Page-A")}),
            lambda r:r["Watchers"]["FacebookPage"]["Sources"].update({"Bad_":r["Watchers"]["FacebookPage"]["Sources"].pop("Page-A")}))
        for change in mutations:
            root=self.independent_settings();change(root);reject(json.dumps(self.settings).encode())
        for bad in (b"",b"x"*65537,b"\xff",raw.replace(b'"PageId": "123"',b'"PageId":"123","pageid":"124"'),
                    raw.replace(b'"PageId": "123"',b'"PageId":"123","PageId":"123"'),
                    raw.replace(b'"PageId": "123"',b'"PageId":"123","other":NaN'),
                    raw.replace(b'"PageId": "123"',b'"PageId":"123","other":1e999')):reject(bad)
        self.run.assert_not_called()

    def test_independent_monitor_stages_without_sender_reference_even_if_environment_is_poisoned(self):
        self.independent_settings()
        with patch.dict(os.environ, {"ROUTING_REFERENCES": "invalid-historical-reference"}), \
                patch.object(edge.bindings, "route_settings", side_effect=AssertionError("sender reference read")), \
                patch.object(edge.bindings, "route_sender_account", side_effect=AssertionError("sender reference read")):
            for stage in ("TEST", "PROD"):
                for profile in ("pages", "reader", "both"):
                    with self.subTest(stage=stage, profile=profile):
                        self.run.reset_mock()
                        created = self.stage(stage, profile, independent=True)
                        self.assertEqual(3 if profile in ("reader", "both") else 2, len(created))
                        calls = self.run.call_args_list
                        self.assertTrue(any(edge.INDEPENDENT_IMAGE_LABEL in call.args[0] for call in calls))
                        self.assertFalse(any("invalid-historical-reference" in str(call) for call in calls))
                        self.assertFalse(any("Page-A" in str(call) or "Reader-A" in str(call) for call in calls))

    def test_registered_context_uses_exact_existing_stager_plan_without_ambient_engine(self):
        self.independent_settings()
        raw = edge.MONITOR_RELEASES["TEST"].read_bytes()
        record = json.loads(raw)
        commands = []

        def selected_call(args):
            commands.append(tuple(args))
            return self.response(["fictional", "--remote=false", *args], capture_output=True,
                                 stdin=subprocess.DEVNULL).stdout.strip()

        context = SimpleNamespace(
            package=SimpleNamespace(summary={"monitorRecord": record, "monitorRecordSha256": hashlib.sha256(raw).hexdigest()}),
            profile="both", identity_root=self.root,
            invoke=selected_call, hold_daprd=Mock(), begin_stage=Mock(), end_stage=Mock(),
            checked_daprd_path=Mock(return_value=self.binary), prepare_stopped_effects=Mock(), execute_stopped_effects=Mock(), stage_summary=Mock(return_value={"fictional": True}))
        with patch.dict(os.environ, {"INTELLIMAN_EDGE_IDENTITY_ROOT": "/foreign",
                                    "ROUTING_REFERENCES": "invalid-historical-reference"}), \
                patch.object(edge.bindings, "route_settings", side_effect=AssertionError("sender reference read")), \
                patch.object(edge.bindings, "route_sender_account", side_effect=AssertionError("sender reference read")):
            self.assertEqual(edge.stage_registered_monitor(context, self.binary), {"fictional": True})
        self.run.assert_not_called()
        context.hold_daprd.assert_called_once_with(self.binary, edge.DAPR_SHA256)
        context.begin_stage.assert_called_once_with(edge.__file__)
        context.checked_daprd_path.assert_called_once_with(self.binary,edge.DAPR_SHA256)
        context.end_stage.assert_called_once_with(True)
        context.prepare_stopped_effects.assert_called_once_with(
            self.binary, EDGE/"test/queues.yaml", SETTINGS_ID, ("pages-key","SCRAPECREATORS_API_KEY"))
        context.execute_stopped_effects.assert_called_once_with()
        self.assertFalse(any(cmd[0] in ("create","pod") for cmd in commands))
        self.assertTrue(any(str(self.root/"intelliman-edge-test"/"bus"/"token") in cmd for cmd in commands))
        self.assertFalse(any("/foreign" in " ".join(cmd) for cmd in commands))
        self.assertIsNone(edge._NATIVE_MONITOR_CONTEXT.get())

    def test_independent_monitor_refuses_sender_fields_and_malformed_own_sources_before_create(self):
        cases = (
            ("root", "RoutingRevision", "private-marker"), ("root", "ConfigurationVersion", "private-marker"),
            ("root", "Destinations", {}), ("root", "SenderRoutes", {}), ("root", "LegacyDispatch", {}),
            ("root", "WhatsApp", {"AccountAlias": "private-marker"}),
            ("root", "Dapr", {"PublisherAppId": "private-marker"}),
            ("page", "PageId", "bad"), ("page", "Destinations", ["private-marker"]),
            ("page", "WatchStartUtc", "bad"), ("reader", "GroupId", "bad"),
            ("reader", "Destinations", ["private-marker"]),
            ("relay", "QueueContract", "unrecognized"), ("relay", "Enabled", False),
            ("relay", "PublicationOutbox", {"Enabled": True}),
            ("relay", "DurableDispatch", {"Enabled": True}))
        for scope, key, value in cases:
            with self.subTest(scope=scope, key=key):
                root = self.independent_settings()
                selected = {"root": root, "relay": root["Relay"],
                    "page": root["Watchers"]["FacebookPage"]["Sources"]["Page-A"],
                    "reader": root["Watchers"]["WhatsApp"]["Sources"]["Reader-A"]}[scope]
                selected[key] = value
                self.run.reset_mock()
                with self.assertRaisesRegex(edge.RouteCheckError, "^Monitor source check failed") as error:
                    self.stage(profile="both", independent=True)
                self.assertNotIn("private-marker", str(error.exception))
                self.assertFalse(any(call.args[0][2] in ("pod", "create") for call in self.run.call_args_list))

    def test_independent_monitor_requires_new_reviewed_image_capability_and_disallows_old_trial(self):
        self.independent_settings()
        self.independent_label = ""
        with self.assertRaisesRegex(ValueError, "does not implement independent queue publications"):
            self.stage(independent=True)
        self.assertFalse(any(call.args[0][2] in ("pod", "create") for call in self.run.call_args_list))
        self.run.reset_mock()
        self.independent_label = "3"
        with self.assertRaisesRegex(edge.RouteCheckError, "^Monitor source check failed"):
            self.stage(profile="reader-trial", independent=True)
        self.assertFalse(any(call.args[0][2] in ("pod", "create") for call in self.run.call_args_list))

    def test_independent_monitor_uses_own_release_even_when_sender_catalog_and_legacy_records_change(self):
        self.independent_settings()
        different = "docker.io/niobiumnz/intelliman@sha256:" + "9" * 64
        edge.PROD_RELEASE.write_text(json.dumps(dict(json.loads(edge.PROD_RELEASE.read_text()), image=different)))
        edge.RELEASE.unlink()
        with patch.object(edge, "select_release", side_effect=AssertionError("historical sender release selected")):
            for stage in ("TEST", "PROD"):
                self.run.reset_mock()
                self.assertEqual(edge.select_monitor_release(stage, IMAGE), (IMAGE, SERVER_ID))
                self.stage(stage, "pages", independent=True)
            edge.PROD_RELEASE.unlink()
            self.run.reset_mock()
            self.stage("PROD", "pages", independent=True)

    def test_independent_monitor_refuses_missing_wrong_role_stage_contract_or_digest_pin_before_host(self):
        self.independent_settings()
        for stage, path in edge.MONITOR_RELEASES.items():
            valid = path.read_text()
            for change in (dict(role="sender"), dict(environment="PROD" if stage == "TEST" else "TEST"),
                           dict(queueContract="legacy"), dict(image="docker.io/niobiumnz/intelliman@sha256:" + "9" * 64),
                           dict(run=True), dict(image_id="sha256:invalid"), dict(unexpected="field")):
                with self.subTest(stage=stage, change=change):
                    self.run.reset_mock()
                    path.write_text(json.dumps(dict(json.loads(valid), **change)))
                    with self.assertRaises(ValueError): self.stage(stage, independent=True)
                    self.run.assert_not_called()
            path.unlink()
            self.run.reset_mock()
            with self.assertRaisesRegex(ValueError, "monitor release record"): self.stage(stage, independent=True)
            self.run.assert_not_called()
            other = self.root / (stage + "-other-pin.json")
            other.write_text(valid)
            path.symlink_to(other)
            with self.assertRaisesRegex(ValueError, "monitor release record"): self.stage(stage, independent=True)
            self.run.assert_not_called()
            path.unlink()
            path.write_text(valid)

    def test_independent_stage_binds_exact_fixture_bytes_not_just_equal_json(self):
        self.independent_settings()
        path=edge.MONITOR_RELEASES["TEST"]
        raw=path.read_bytes()
        digest=hashlib.sha256(raw).hexdigest()
        self.assertEqual(edge.parse_monitor_release_record(raw,"TEST"),edge.monitor_release_record("TEST",expected_sha256=digest))
        edge.stage("TEST","pages",IMAGE,self.binary,queue_contract=edge.INDEPENDENT_CONTRACT,
                   expected_monitor_release_sha256=digest)
        self.run.reset_mock()
        path.write_bytes(raw+b" ")
        self.assertEqual(edge.parse_monitor_release_record(raw,"TEST"),edge.parse_monitor_release_record(raw+b" ","TEST"))
        with self.assertRaisesRegex(ValueError,"differs from the selected fixture identity"):
            edge.stage("TEST","pages",IMAGE,self.binary,queue_contract=edge.INDEPENDENT_CONTRACT,
                       expected_monitor_release_sha256=digest)
        self.run.assert_not_called()
        with self.assertRaisesRegex(ValueError,"Historical staging cannot"):
            edge.stage("TEST","pages",IMAGE,self.binary,expected_monitor_release_sha256=digest)
        self.run.assert_not_called()
        with self.assertRaises(ValueError):edge.parse_monitor_release_record(b" "*65537,"TEST")
        with self.assertRaises(ValueError):edge.parse_monitor_release_record(b'{"role":"monitor","role":"other"}',"TEST")
        real=path.parent
        link=real.parent/(real.name+"-linked")
        link.symlink_to(real,target_is_directory=True)
        with patch.dict(edge.MONITOR_RELEASES,TEST=link/path.name):
            with self.assertRaisesRegex(ValueError,"monitor release record"):
                edge.monitor_release_record("TEST",expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())

    def test_release_mode_and_private_monitor_settings_must_match_before_create_or_reference_reads(self):
        with patch.object(edge.bindings, "route_settings", side_effect=AssertionError("sender references read")):
            # An explicit v3 selection must not adopt historical private settings.
            with self.assertRaisesRegex(edge.RouteCheckError, "^Monitor source check failed"):
                self.stage(independent=True)
            self.assertFalse(any(call.args[0][2] in ("pod", "create") for call in self.run.call_args_list))
            self.run.reset_mock()
            self.independent_settings()
            # Explicitly selecting the old staging mode must not let new private
            # settings enter historical route processing or silently select v3.
            with self.assertRaises(edge.RouteCheckError): self.stage()
            self.assertFalse(any(call.args[0][2] in ("pod", "create") for call in self.run.call_args_list))

    def test_verified_inactive_handoff_builds_only_the_selected_stopped_graph(self):
        # IM-111 (#215). The fictional catalog, private store and engine are separate
        # fixtures. No command outcome can certify native custody.
        catalog = json.loads(edge.PROD_RELEASE.read_bytes())
        edge.PROD_RELEASE.write_text(json.dumps(dict(catalog, image=PREPARED_IMAGE)))
        for stage in ("TEST", "PROD"):
            for kind, backend in (("pages", "ScrapeCreatorsPublic"), ("pages", "LurkApiPublic"), ("reader", None)):
                for interrupted in (False, True):
                    with self.subTest(stage=stage, kind=kind, backend=backend, interrupted=interrupted):
                        self.check_prepared_graph(inputs(stage, kind, backend), interrupted)

    def check_prepared_graph(self, args, interrupted):
        payload, bundle, stage, observation = args
        slot = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        request = read_request(payload, stage, NOW)
        plan = profile_plan(request, bundle, stage, NOW)
        calls = []
        connection = FakeConnection(SyntheticResponse(200, raw=bundle), calls)
        store = Store(stage, "fictional", lambda host, timeout: connection)

        def prepare():
            return materialize_from_store(slot, payload, stage, observation, lambda: NOW, store=store,
                                          approved_id=request["requestId"], release=PREPARED_IMAGE)

        self.assertEqual(MATCH, prepare())
        pod = "intelliman-edge-" + stage.lower()
        # Pass the exact inactive bytes at the secret inspection boundary.
        self.report = json.dumps([{"ID": SETTINGS_ID, "Spec": {"Name": pod + "-settings"},
                                   "SecretData": settings_path(slot, args).read_bytes().decode("ascii")}])

        def respond(command, **kwargs):
            if interrupted and command[2] == "create" and pod + "-server" in command:
                raise subprocess.TimeoutExpired(command, 90)
            return self.response(command, **kwargs)

        self.run.reset_mock()
        self.run.side_effect = respond
        env = {"INTELLIMAN_EDGE_IDENTITY_ROOT": str(self.root), "ROUTING_REFERENCES": plan["references"].decode("ascii")}
        outcome = self.assertRaises(subprocess.TimeoutExpired) if interrupted else nullcontext()
        with patch.dict(os.environ, env, clear=True), outcome:
            edge.stage(stage, plan["kind"], request["image"], self.binary)
        created = self.stage_commands(stage, PREPARED_IMAGE)
        self.assertEqual([pod + "-" + role for role in plan["containerRoles"]],
                         [c[c.index("--name") + 1] for c in created])
        for command in created:
            self.assertEqual(pod, command[command.index("--pod") + 1])
        if interrupted:
            self.assertEqual(created[-1], self.run.call_args.args[0])
        dapr, *readers, server = created
        self.assertIn(PREPARED_IMAGE, dapr)
        self.assertEqual(PREPARED_IMAGE, server[-1])
        self.assertIn(f"--secret={SETTINGS_ID},type=mount,target=/app/appsettings.Production.json,"
                      "uid=1654,gid=1654,mode=0400", server)
        self.assertIn(f"{EDGE / stage.lower() / 'queues.yaml'}:/opt/components/queues.yaml:ro", dapr)
        if readers:
            reader, = readers
            self.assertIn(edge.WAHA, reader)
            self.assertIn(f"{pod}-reader-auth:/app/.sessions:nocreate,nocopy", reader)
        else:
            self.assertTrue(any(arg.startswith(f"--secret={pod}-{plan['providerReference']},") for arg in server))
        self.assertEqual(MATCH, inspect(slot, payload, bundle, stage, LATER))
        with self.assertRaises(ValueError):
            prepare()
        self.assertEqual([("GET", key(stage, request["revision"], PREPARED_IMAGE))],
                         [(method, path) for method, path, _ in calls])

    def test_owner_only_queue_component_is_rejected_before_podman(self):
        component = self.root / "test" / "queues.yaml"
        component.parent.mkdir()
        component.write_text("# fixture only")
        component.chmod(0o600)
        with patch.object(edge, "__file__", str(self.root / "stage_edge.py")):
            with self.assertRaisesRegex(edge.ComponentCheckError, "Dapr user cannot read"):
                self.stage()
        self.run.assert_not_called()

    def test_read_only_component_can_be_bound_for_the_mapped_dapr_user(self):
        component = self.root / "test" / "queues.yaml"
        component.parent.mkdir()
        component.write_text("# fixture only")
        component.chmod(0o444)
        with patch.object(edge, "__file__", str(self.root / "stage_edge.py")):
            sidecar, _ = self.stage()
        self.assertIn(f"{component}:/opt/components/queues.yaml:ro", sidecar)

    def test_mount_checked_settings_id_and_allow_a_subset_per_route(self):
        sidecar, reader, server = self.stage(profile="both")
        self.assertIn("--secret=" + SETTINGS_ID + ",type=mount,target=/app/appsettings.Production.json,", server)
        self.assertNotIn(SETTINGS_ID, sidecar + reader)
        self.assertNotIn("settings,type=mount", server)
        self.assertEqual(sum("--showsecret" in c.args[0] for c in self.run.call_args_list), 1)
        arguments = [arg for c in self.run.call_args_list for arg in c.args[0] if not arg.startswith("/")]
        for value in ("DIRECT_", "north", "south", "west", "SourceId"):
            self.assertFalse(any(value in arg for arg in arguments))

    def history_settings(self):
        root = self.settings["Intelliman"]
        watcher = {"Runtime": {"AccountAlias": "reader-one", "AccountFingerprint": "a" * 64},
                   "Sources": {"inbox": {"GroupId": "12345@g.us", "AccountAlias": "reader-one",
                                         "HistoryRecovery": {"Enabled": True},
                                         "WatchStartUtc": "2026-12-01T00:00:00Z"}}}
        root["Watchers"] = {"WhatsApp": watcher}
        root["Relay"] = {"HistoryRecovery": {"WhatsAppEnabled": True},
                         "PublicationOutbox": {"Enabled": True}}
        return root, watcher

    def test_reader_history_requires_normal_durable_test_reader_and_cannot_bypass_challenge(self):
        root, _ = self.history_settings()
        root["Relay"].pop("PublicationOutbox")
        self.refused_routes("reader")
        root["Relay"]["PublicationOutbox"] = {"Enabled": True}
        self.run.reset_mock()
        commands = self.stage("TEST", "reader")
        self.assertIn("test/queues.yaml:/opt/components/queues.yaml:ro", next(c for c in commands if "-dapr " in c))
        self.refused_routes("reader-trial")
        self.refused_routes("pages")
        root["Relay"]["HistoryRecovery"]["TargetEnabled"] = True
        self.refused_routes("reader")
        root["Relay"]["HistoryRecovery"]["TargetEnabled"] = False
        root["Relay"]["HistoryRecovery"]["WhatsAppEnabled"] = "true"
        self.refused_routes("reader")

    def test_reader_history_requires_explicit_selected_source_and_valid_watch_boundary(self):
        _, watcher = self.history_settings()
        source = watcher["Sources"]["inbox"]
        for enabled in (None, False, "true", 1):
            source["HistoryRecovery"] = {} if enabled is None else {"Enabled": enabled}
            self.refused_routes("reader")
        source["HistoryRecovery"] = {"Enabled": True}
        for boundary in (None, "2026-12-01", "2026-12-01T00:00:00", "2026-12-01T00:00:00+13:00",
                         "2026-02-30T00:00:00Z", "0001-01-01T00:00:00Z", 1):
            if boundary is None:
                source.pop("WatchStartUtc", None)
            else:
                source["WatchStartUtc"] = boundary
            self.refused_routes("reader")
        source["WatchStartUtc"] = "2026-12-01T00:00:00.1234567+00:00"
        self.run.reset_mock()
        self.stage(profile="reader")

    def test_reader_history_uses_exact_owning_account_and_never_other_account_history(self):
        root, watcher = self.history_settings()
        root["Routes"]["WhatsApp"]["other"] = {"SourceId": "OTHER", "Destinations": ["north"]}
        watcher["Sources"]["OTHER"] = {"GroupId": "23456@g.us", "AccountAlias": "reader-two",
                                         "HistoryRecovery": {"Enabled": True}, "WatchStartUtc": "invalid-private-marker"}
        # History belonging to the other reader cannot block this valid
        # selected account, or make a disabled current source eligible.
        self.stage(profile="reader")
        watcher["Sources"]["inbox"]["HistoryRecovery"]["Enabled"] = False
        self.refused_routes("reader")
        watcher["Sources"]["inbox"]["HistoryRecovery"]["Enabled"] = True
        watcher["Runtime"]["AccountAlias"] = "reader-two"
        self.refused_routes("reader")
        watcher["Sources"]["OTHER"]["WatchStartUtc"] = "2026-12-01T00:00:00Z"
        self.run.reset_mock()
        self.stage(profile="reader")  # exact upper-case source key preserved
        watcher["Runtime"]["AccountAlias"] = "Reader-Two"
        self.refused_routes("reader")
        watcher["Runtime"].pop("AccountAlias")
        self.refused_routes("reader")  # two accounts, no exact selection
        watcher["Runtime"]["AccountAlias"] = "reader-one"
        for wrong in (None, "A" * 64, "private-marker", "a" * 63):
            watcher["Runtime"]["AccountFingerprint"] = wrong
            self.refused_routes("reader")
        watcher["Runtime"]["AccountFingerprint"] = "a" * 64
        root["Routes"]["WhatsApp"]["other"]["SourceId"] = "other"
        self.refused_routes("reader")  # ordinal source identity mismatch

    def test_reader_history_single_account_and_legacy_fallback_match_registration(self):
        root, watcher = self.history_settings()
        watcher["Runtime"].pop("AccountAlias")
        self.stage(profile="reader")
        watcher["Sources"]["inbox"].pop("AccountAlias")
        watcher["AccountAlias"] = "reader-legacy"
        self.run.reset_mock()
        self.stage(profile="reader")
        watcher["AccountAlias"] = "invalid-private-marker!"
        self.refused_routes("reader")
        watcher["AccountAlias"] = "reader-legacy"
        root["Routes"]["WhatsApp"]["other"] = {"SourceId": "other", "Destinations": ["north"]}
        watcher["Sources"]["other"] = {"GroupId": "12345@g.us"}
        self.refused_routes("reader")  # duplicate owning group

    def test_reader_history_checks_typed_image_before_create_but_ordinary_mode_unchanged(self):
        root, _ = self.history_settings()
        for label in ("", "0", "<no value>"):
            self.whatsapp_history_label = label
            self.run.reset_mock()
            with self.assertRaisesRegex(ValueError, "typed WhatsApp retained history"):
                self.stage(profile="reader")
            self.assertFalse(any(c.args[0][2] in ("pod", "create") for c in self.run.call_args_list))
        self.whatsapp_history_label = "1"
        self.independent_label = "3"
        self.run.reset_mock()
        self.stage(profile="reader")
        self.assertTrue(any("whatsapp-retained-history" in " ".join(c.args[0]) for c in self.run.call_args_list))
        # Global opt-in is the controlling freeze. Old Direct/PROD can
        # retain inactive per-source settings without this image capability.
        root.pop("Relay")
        self.whatsapp_history_label = ""
        self.run.reset_mock()
        self.stage("TEST", "reader")
        self.assertFalse(any("whatsapp-retained-history" in " ".join(c.args[0]) for c in self.run.call_args_list))
        self.run.reset_mock()
        self.stage("PROD", "reader")
        self.assertFalse(any("whatsapp-retained-history" in " ".join(c.args[0]) for c in self.run.call_args_list))

    def test_typed_image_label_condition_matches_optional_compile_symbol(self):
        from xml.etree import ElementTree
        repo = Path(edge.__file__).resolve().parents[3]
        project = ElementTree.parse(repo / "src/Intelliman.Server/Intelliman.Server.csproj")
        labels = [item for item in project.findall(".//ContainerLabel")
                  if item.get("Include") == "nz.co.niobium.intelliman.whatsapp-retained-history"]
        self.assertEqual(len(labels), 1)
        self.assertEqual(labels[0].get("Value"), "1")
        props = ElementTree.parse(repo / "Directory.Build.props")
        conditions = [group.get("Condition") for group in props.findall(".//PropertyGroup")
                      if "INTELLIMAN_WAHA_HISTORY" in (group.findtext("DefineConstants") or "")]
        self.assertEqual(conditions, [labels[0].get("Condition")])

    def test_test_reader_trial_uses_pinned_private_scope_and_leaves_all_workloads_stopped(self):
        import time
        trial_id = "c" * 25
        group = "12345@g.us"
        self.settings["Intelliman"]["Watchers"] = {"WhatsApp": {"Sources": {"inbox": {"GroupId": group}}}}
        now = int(time.time())
        plan = {"group": group, "challenge": "123456abcdef", "since": now + 15, "expires": now + 15 + 1800}
        self.trial = plan

        def with_plan(command, **kwargs):
            result = self.response(command, **kwargs)
            if command[2:4] == ["secret", "inspect"] and command[-1].endswith("-reader-trial"):
                if command[4] == "--showsecret":
                    result.stdout = json.dumps([{"ID": trial_id, "Spec": {"Name": command[-1]},
                                                 "SecretData": json.dumps(self.trial)}])
                else:
                    result.stdout = trial_id + " " + command[-1]
            return result

        self.run.side_effect = with_plan
        edge.stage("TEST", "reader-trial", IMAGE, self.binary)
        commands = [c.args[0][2:] for c in self.run.call_args_list]
        created = [c for c in commands if c[0] == "create"]
        self.assertEqual(len(created), 4)
        _, guard, reader, server = created
        self.assertIn("intelliman-edge-test-reader-gate", guard)
        self.assertIn("--secret=" + trial_id + ",type=env,target=INTELLIMAN_READER_TRIAL", guard)
        self.assertNotIn(group, str(commands))
        self.assertNotIn(plan["challenge"], str(commands))
        self.assertIn("WHATSAPP_HOOK_URL=http://127.0.0.1:8088/events/whatsapp/reader", reader)
        self.assertNotIn("8088", " ".join(server))
        self.assertNotIn("start", [c[0] for c in commands])
        self.assertEqual(commands[-1][-1], "intelliman-edge-test-reader-trial")

        for invalid in ({**plan, "group": "54321@g.us"}, {**plan, "expires": plan["since"] + 1801}, {**plan, "extra": 1}):
            self.trial = invalid
            self.refused_routes("reader-trial")
        self.trial = plan
        self.routes["WhatsApp"]["group"]["Destinations"] = ["north", "south"]
        self.refused_routes("reader-trial")
        self.run.reset_mock()
        with self.assertRaisesRegex(ValueError, "require TEST"):
            edge.stage("PROD", "reader-trial", IMAGE, self.binary)
        self.run.assert_not_called()

    def test_reader_window_needs_fresh_separate_assertions_and_is_test_only(self):
        pod = "intelliman-edge-test"
        now = 2_000_000_000
        bus, storage = (edge.identity_dir(pod, name) / "token" for name in ("bus", "storage"))
        for item in (bus, storage):
            item.chmod(0o400)
            os.utime(item, (now, now))
        edge.check_reader_trial_assertions(pod, at=now + 239)
        with self.assertRaisesRegex(ValueError, "stale"):
            edge.check_reader_trial_assertions(pod, at=now + 240)
        # An advance of one file must not hide a stalled second workload.
        os.utime(bus, (now + 180, now + 180))
        with self.assertRaisesRegex(ValueError, "stale"):
            edge.check_reader_trial_assertions(pod, at=now + 240)
        os.utime(storage, (now + 180, now + 180))
        edge.check_reader_trial_assertions(pod, at=now + 240)
        with self.assertRaisesRegex(ValueError, "TEST"):
            edge.check_reader_trial_assertions("intelliman-edge-prod", at=now)
        bus.unlink()
        bus.symlink_to(storage)
        with self.assertRaisesRegex(ValueError, "stale"):
            edge.check_reader_trial_assertions(pod, at=now + 240)
        self.run.assert_not_called()

    def test_replaced_or_missing_settings_after_server_create_leave_the_pod_stopped(self):
        for change in ("other-id", "other-name", "missing", "timeout"):
            def replace(command, **kwargs):
                result = self.response(command, **kwargs)
                if command[2:5] == ["secret", "inspect", "--format"]:
                    if change == "missing":
                        raise subprocess.CalledProcessError(1, command)
                    if change == "timeout":
                        raise subprocess.TimeoutExpired(command, 90)
                    if change == "other-id":
                        result.stdout = "c" * 25 + " " + command[-1]
                    else:
                        result.stdout = SETTINGS_ID + " other-settings"
                return result

            self.run.reset_mock()
            self.run.side_effect = replace
            with self.subTest(change=change), self.assertRaises((ValueError, subprocess.SubprocessError)):
                self.stage(profile="both")
            commands = [m.args[0][2:] for m in self.run.call_args_list]
            self.assertEqual(commands[-1], ["secret", "inspect", "--format", "{{.ID}} {{.Spec.Name}}",
                                            "intelliman-edge-test-settings"])
            self.assertIn("intelliman-edge-test-server", commands[-2])
            self.assertEqual([c[0] for c in commands if c[0] not in ("info", "image", "volume", "secret", "unshare")],
                             ["pod", "create", "create", "create"])
            self.assertEqual(sum(c[:2] == ["secret", "inspect"] for c in commands), 2)

    def test_check_only_enabled_routes_and_all_their_destinations(self):
        del self.routes["WhatsApp"]
        self.stage(profile="pages")
        self.refused_routes()
        self.routes["WhatsApp"] = {"group": {"SourceId": "inbox", "Destinations": ["north"]}}
        self.routes["FacebookPage"]["other"] = {"SourceId": "other", "Destinations": ["west", "North"]}
        self.run.reset_mock()
        self.stage(profile="reader")
        self.refused_routes("pages")
        self.refused_routes()

    def test_reject_missing_or_incompatible_dispatcher_bindings(self):
        for key, values in (
                ("DIRECT_CONFIGURATION_VERSION", [None, "", "R1", "r2", "private-marker"]),
                ("DIRECT_DESTINATION_ALIASES", [None, "", "{}", "[]", '["north"]', '["north","South"]',
                                               '["north","south","South"]', '["north","south","bad__key"]'])):
            for value in values:
                with self.subTest(key=key, value=value), patch.dict(os.environ):
                    if value is None:
                        del os.environ[key]
                    else:
                        os.environ[key] = value
                    self.refused_routes()

    def test_reject_invalid_edge_bindings_before_first_write(self):
        for bad in (None, 1, "north", {"0": "north"}, [], ["north", "north"], [None],
                    ["south", "private-marker"], ["north", ["south"]]):
            self.routes["WhatsApp"]["group"]["Destinations"] = bad
            self.refused_routes()
        for bad in (None, {}, [], {"x": None}, {"x": {}}):
            self.routes["WhatsApp"] = bad
            self.refused_routes("reader")
        for bad in (None, {}, [], {"Intelliman": {}}, {"Intelliman": {"ConfigurationVersion": "r1"}}):
            self.settings = bad
            self.refused_routes("pages")

    def test_reject_case_collisions_flattened_keys_and_duplicate_json(self):
        data = json.dumps(self.settings)
        for prefix in ('"Intelliman:Routes:FacebookPage:pages:Destinations:2":"private-marker",',
                       '"intelliman":{},', '"Intelliman":{},'):
            self.report = json.dumps([dict(ID=SETTINGS_ID, Spec=dict(Name="intelliman-edge-test-settings"),
                                           SecretData="{" + prefix + data[1:])])
            self.refused_routes()
        self.report = None
        self.routes["FacebookPage"]["pages"]["destinations"] = ["private-marker"]
        self.refused_routes()

    def test_inspection_failure_does_not_print_or_retry_private_input(self):
        def fail(command, **kwargs):
            if command[2:4] == ["secret", "inspect"]:
                raise subprocess.CalledProcessError(1, command, output="private-marker", stderr="private-marker")
            return self.response(command, **kwargs)

        self.run.side_effect = fail
        self.refused_routes()
        self.assertEqual(sum("--showsecret" in c.args[0] for c in self.run.call_args_list), 1)

    def test_inspection_must_return_one_exact_named_setting_and_safe_id(self):
        valid = dict(ID=SETTINGS_ID, Spec=dict(Name="intelliman-edge-test-settings"),
                     SecretData=json.dumps(self.settings))
        for bad in ([], [valid, valid], {}, [None], [dict(valid, Spec=dict(Name="intelliman-edge-prod-settings"))],
                    [dict(valid, ID="short")], [dict(valid, ID="b" * 24 + ",")], [dict(valid, SecretData=None)],
                    [dict(valid, SecretData="{private-marker")]):
            self.report = json.dumps(bad)
            self.refused_routes()
        self.report = "private-marker"
        self.refused_routes()

    def test_offline_mode_is_for_isolated_test_pods_only(self):
        with self.assertRaises(ValueError):
            edge.stage("PROD", "both", IMAGE, self.binary, offline=True)
        self.run.assert_not_called()
        edge.stage("TEST", "both", IMAGE, self.binary, offline=True)
        commands = [c.args[0][2:] for c in self.run.call_args_list]
        pod, = [c for c in commands if c[0] == "pod"]
        self.assertEqual(pod, ["pod", "create", "--name", "intelliman-edge-test",
                               "--share=net", "--network=none"])
        override, = [c for c in commands if "DAPR_HOST_IP=127.0.0.1" in c]
        self.assertIn("intelliman-edge-test-dapr", override)
        self.assertFalse(any(c[0] in ("run", "start") for c in commands))

    def test_only_selected_page_secret_is_mounted(self):
        self.settings["Intelliman"]["Watchers"] = {"FacebookPage": {"Backend": "LurkApiPublic"}}
        sidecar, server = self.stage()
        self.assertIn("intelliman-edge-test-lurk-pages-key,type=env,target=LURKAPI_API_KEY", server)
        self.assertNotIn("SCRAPECREATORS_API_KEY", server)
        self.assertNotIn("LURKAPI_API_KEY", sidecar)
        self.assertNotIn("intelliman-edge-test-pages-key", str(self.run.call_args_list))

    def test_lurk_settings_require_an_image_that_supports_provider_selection(self):
        self.settings["Intelliman"]["Watchers"] = {"FacebookPage": {"Backend": "LurkApiPublic"}}
        self.facebook_provider_label = "<no value>"
        with self.assertRaisesRegex(ValueError, "does not implement Facebook provider selection"):
            self.stage()
        self.assertFalse(any(call.args[0][2] in ("pod", "create") for call in self.run.call_args_list))

    def test_page_provider_must_be_known_before_staging(self):
        self.settings["Intelliman"]["Watchers"] = {"FacebookPage": {"Backend": "unknown"}}
        self.refused_routes("pages")

    def test_explicit_destination_route_with_generated_references(self):
        root = self.settings["Intelliman"]
        root.pop("ConfigurationVersion")
        root["RoutingRevision"] = "r1"
        page = self.routes["FacebookPage"]["pages"]
        targets = page.pop("Destinations")
        page["NextHop"] = {"Kind": "Destination", "Destinations": targets}
        os.environ.pop("DIRECT_CONFIGURATION_VERSION")
        os.environ.pop("DIRECT_DESTINATION_ALIASES")
        os.environ["ROUTING_REFERENCES"] = '{"routingRevision":"r1","destinationAliases":["north","south"]}'
        self.stage()
        self.assertNotIn("DIRECT_DESTINATION_ALIASES", str(self.run.call_args_list))

    def test_scoped_catalog_route_must_match_the_selected_sender(self):
        root = self.settings["Intelliman"]
        root.pop("ConfigurationVersion")
        root["RoutingRevision"] = "r1"
        page = self.routes["FacebookPage"]["pages"]
        page.pop("Destinations")
        hop = {"Kind": "Destination", "Destinations": [{"AccountAlias": "sender-a", "GroupAlias": "north"}]}
        page["NextHop"] = hop
        os.environ.pop("DIRECT_CONFIGURATION_VERSION")
        os.environ.pop("DIRECT_DESTINATION_ALIASES")
        os.environ["ROUTING_REFERENCES"] = '{"routingRevision":"r1","destinationAliases":["north","south"],"senderAccountAlias":"sender-a"}'
        self.stage()
        hop["Destinations"][0]["AccountAlias"] = "another-sender"
        self.refused_routes("pages")

    def test_no_staging_for_queue_next_hop_without_preprocessor(self):
        page = self.routes["FacebookPage"]["pages"]
        page.pop("Destinations")
        page["NextHop"] = {"Kind": "Queue", "Queue": "preprocesspostcommand"}
        self.refused_routes("pages")

    def queue_route(self):
        self.settings["Intelliman"]["Routes"]["FacebookPage"]["pages"] = {
            "SourceId": "example", "NextHop": {"Kind": "Queue", "Queue": "preprocesspostcommand"},
            "Preprocess": {"ProfileId": "caption", "ProfileVersion": "v1", "Destinations": ["north"]}}
        self.settings["Intelliman"]["Relay"] = {
            "Enabled": True, "PublicationOutbox": {"Enabled": True}, "PreprocessSource": {"Enabled": True}}

    def test_durable_source_uses_canonical_route_and_exact_two_test_topics(self):
        self.queue_route()
        commands = self.stage(profile="both")
        dapr = next(c for c in commands if " -dapr " in c or "-dapr " in c)
        self.assertIn("queues-preprocess.yaml:/opt/components/queues.yaml:ro", dapr)
        self.assertIn("-e Intelliman__Environment=TEST", next(c for c in commands if "-server " in c))
        original = (EDGE / "test" / "queues.yaml").read_text()
        selected = (EDGE / "test" / "queues-preprocess.yaml").read_text()
        self.assertEqual(selected, original.replace("      value: dispatchpostcommand",
                                                   '      value: "dispatchpostcommand,preprocesspostcommand"'))
        self.assertNotIn("preprocesspostcommand", (EDGE / "prod" / "queues.yaml").read_text())

    def test_queue_scope_uses_existing_generated_sender_reference(self):
        self.queue_route()
        root = self.settings["Intelliman"]
        root.pop("ConfigurationVersion")
        root["RoutingRevision"] = "r1"
        route = root["Routes"]["FacebookPage"]["pages"]
        targets = [{"AccountAlias": "sender-a", "GroupAlias": "north"}]
        route["Preprocess"]["Destinations"] = targets
        os.environ.pop("DIRECT_CONFIGURATION_VERSION")
        os.environ.pop("DIRECT_DESTINATION_ALIASES")
        os.environ["ROUTING_REFERENCES"] = '{"routingRevision":"r1","destinationAliases":["north"],"senderAccountAlias":"sender-a"}'
        self.stage()
        targets.append("north")
        self.refused_routes("pages")
        targets.pop()
        targets[0]["AccountAlias"] = "different-sender"
        self.refused_routes("pages")

    def test_history_feature_requires_normal_durable_page_without_extra_topic(self):
        self.settings["Intelliman"]["Relay"] = {"HistoryRecovery": {"Enabled": True}}
        self.refused_routes("pages")
        self.settings["Intelliman"]["Relay"]["PublicationOutbox"] = {"Enabled": True}
        self.refused_routes("reader")
        self.run.reset_mock()
        commands = self.stage("TEST", "pages")
        self.assertIn("test/queues.yaml:/opt/components/queues.yaml:ro", next(c for c in commands if "-dapr " in c))
        self.settings["Intelliman"]["Watchers"] = {"FacebookPage": {"TrialPostId": "fixture"}}
        self.refused_routes("pages")

    def test_durable_outbox_only_retains_existing_direct_component(self):
        self.settings["Intelliman"]["Relay"] = {"PublicationOutbox": {"Enabled": True}}
        commands = self.stage()
        dapr = next(c for c in commands if "-dapr " in c)
        self.assertIn("test/queues.yaml:/opt/components/queues.yaml:ro", dapr)
        self.assertNotIn("queues-preprocess", dapr)

    def test_durable_source_refuses_old_release_production_and_invalid_switches_before_create(self):
        self.queue_route()
        self.durable_source_label = "0"
        with self.assertRaisesRegex(ValueError, "does not implement"):
            edge.stage("TEST", "pages", IMAGE, self.binary)
        self.assertFalse(any(c.args[0][2] == "pod" for c in self.run.call_args_list))
        self.durable_source_label = "1"
        self.run.reset_mock()
        with self.assertRaises(edge.RouteCheckError):
            edge.stage("PROD", "pages", IMAGE, self.binary)
        self.assertFalse(any(c.args[0][2] == "pod" for c in self.run.call_args_list))
        for bad in (False, "true"):
            self.queue_route()
            self.settings["Intelliman"]["Relay"]["PublicationOutbox"]["Enabled"] = bad
            self.refused_routes(profile="pages")
        self.queue_route()
        self.settings["Intelliman"]["Relay"]["Enabled"] = False
        self.refused_routes(profile="pages")

    def test_preprocess_queue_checks_exact_profile_and_destination(self):
        for change in (
            lambda r: r["NextHop"].update(Queue="dispatchpostcommand"),
            lambda r: r["Preprocess"].update(ProfileVersion=""),
            lambda r: r["Preprocess"].update(Destinations=["unapproved"]),
            lambda r: r["Preprocess"].update(Destinations=[{"AccountAlias":"other","GroupAlias":"north"}]),
            lambda r: r.update(Destinations=["north"]),
        ):
            self.queue_route()
            change(self.settings["Intelliman"]["Routes"]["FacebookPage"]["pages"])
            self.refused_routes(profile="pages")

    def test_pages_only_has_no_reader_dependency(self):
        sidecar, server = self.stage()
        self.assertNotIn("DAPR_HOST_IP", sidecar)
        self.assertIn("intelliman-edge-test-bus-client,type=env,target=AZURE_CLIENT_ID", sidecar)
        self.assertNotIn("storage-key", sidecar)
        self.assertNotIn("bus-key", server)
        self.assertIn("intelliman-edge-test-storage-client,type=env,target=AZURE_CLIENT_ID", server)
        self.assertIn("target=SCRAPECREATORS_API_KEY", server)
        self.assertIn("WhatsApp__Capture__Enabled=false", server)
        self.assertIn("http://127.0.0.1:8080", server)
        for call in self.run.call_args_list:
            self.assertNotIn("intelliman-edge-test-reader", str(call))
            self.assertNotIn("WHATSAPP_READER_", str(call))
            self.assertNotIn(edge.WAHA, str(call))
            self.assertNotIn("volume", call.args[0][2:3])

    def test_historical_page_trial_profile_refuses_before_any_host_operation(self):
        for environment in ("TEST", "PROD"):
            for label in ("1", "", "<no value>", "2"):
                self.run.reset_mock()
                self.trial_label = label
                with self.subTest(environment=environment,label=label),self.assertRaisesRegex(ValueError,"Historical Page trial profile is retired"):
                    self.stage(environment, "pages-trial")
                self.run.assert_not_called()

    def test_continuous_page_never_adopts_historical_trial_settings(self):
        for value in ({"TrialPostId":"private-marker"},{"TrialPostId":None},
                      {"TrialEnabled":True},{"TrialEnabled":"true"},{"TrialEnabled":None},{"TrialEnabled":{}},{"TrialEnabled":[]},
                      {"TrialEnabled":{"nested":False}}, {"TrialEnabled":False,"TrialPostId":"private-marker"}):
            self.settings["Intelliman"]["Watchers"] = {"FacebookPage":value}
            self.refused_routes("pages")
        for off in (False,"false"," False "):
            self.settings["Intelliman"]["Watchers"] = {"FacebookPage":{"TrialEnabled":off}}
            self.run.reset_mock()
            sidecar,server=self.stage(profile="pages")
            self.assertNotIn("TrialEnabled",sidecar)
            self.assertNotIn("TrialEnabled",server)

    def test_reader_is_exclusive_and_separates_credentials(self):
        sidecar, reader, server = self.stage("TEST", "reader")
        self.assertNotIn("intelliman-edge-test-reader", sidecar)
        self.assertNotIn("WHATSAPP_READER_", sidecar)
        self.assertIn("intelliman-edge-test-reader-auth:/app/.sessions:nocreate,nocopy", reader)
        self.assertIn("flock --no-fork --nonblock --conflict-exit-code 73 /app/.sessions/.owner", reader)
        self.assertIn("reader-key-hash,type=env,target=WAHA_API_KEY", reader)
        self.assertIn("WHATSAPP_HOOK_RETRIES_ATTEMPTS=0", reader)
        self.assertIn("WAHA_PRINT_QR=False", reader)
        self.assertIn("reader-operator", server)
        self.assertNotIn("reader-operator", reader)
        self.assertNotIn("reader-auth", server)
        self.assertNotIn("pages-key", server)
        self.assertNotIn("storage-key", reader)
        self.assertNotIn("bus-key", reader)

    def test_combined_pod_separates_environments(self):
        for env in ("TEST", "PROD"):
            self.run.reset_mock()
            suffix = env.lower()
            sidecar, reader, server = self.stage(env, "both")
            self.assertIn(f"/{suffix}/queues.yaml:/opt/components/queues.yaml:ro", sidecar)
            self.assertIn(f"intelliman-edge-{suffix}-reader-auth", reader)
            self.assertIn("FacebookPage__Polling__Enabled=true", server)
            self.assertIn("WhatsApp__Capture__Enabled=true", server)
            self.assertIn(f"Intelliman__Environment={env}", server)
            for service in ("blob", "table"):
                self.assertIn(f"https://intellimanstd{suffix}.{service}.core.windows.net", server)
            for call in self.run.call_args_list:
                self.assertNotIn("edge-" + ("prod" if env == "TEST" else "test"), str(call))
            component = (EDGE / suffix / "queues.yaml").read_text()
            self.assertIn(f"intelliman-sb-{suffix}.servicebus.windows.net", component)
            self.assertIn(f"scopes:\n  - intelliman-edge-{suffix}\n", component)
            self.assertIn("pubsub.azure.servicebus.queues", component)
            self.assertIn('disableEntityManagement\n      value: "true"', component)
            self.assertIn("allowedTopics\n      value: dispatchpostcommand", component)
            self.assertIn('azureAuthMethods\n      value: "workloadidentity"', component)
            self.assertNotIn("azureClientSecret", component)
            self.assertNotIn("envRef:", component)
            self.assertNotIn("AZURE_", reader)
            self.assertNotIn(edge.TOKEN_DIR, reader)
            self.assertIn("AZURE_TOKEN_CREDENTIALS=WorkloadIdentityCredential", server)
            for cmd, own, other in ((server, "storage", "bus"), (sidecar, "bus", "storage")):
                self.assertIn(f"/intelliman-edge-{suffix}/{own}:{edge.TOKEN_DIR}:ro", cmd)
                self.assertIn(f"-{own}-tenant,type=env,target=AZURE_TENANT_ID", cmd)
                self.assertIn(f"-{own}-client,type=env,target=AZURE_CLIENT_ID", cmd)
                self.assertIn("AZURE_FEDERATED_TOKEN_FILE=" + edge.TOKEN_PATH, cmd)
                self.assertNotIn(f"/{other}:", cmd)
                self.assertNotIn(f"-{other}-client", cmd)
            for marker in ("synthetic-", "AZURE_CLIENT_SECRET", "storage-key", "bus-key", "EDGE_CREDENTIAL"):
                self.assertNotIn(marker, str(self.run.call_args_list))

    def test_unsafe_projection_stops_before_creating_any_pod(self):
        parent = self.root / "intelliman-edge-test"
        directory = parent / "bus"
        token = directory / "token"
        def refused():
            with self.assertRaises((ValueError, OSError)):
                self.stage()
            self.assertFalse(any(c.args[0][2] in ("pod", "create") for c in self.run.call_args_list))

        parent.chmod(0o755)
        refused()
        parent.chmod(0o700)
        directory.chmod(0o777)
        refused()
        directory.chmod(0o711)
        token.write_bytes(b"")
        refused()
        token.unlink()
        refused()
        token.symlink_to(parent / "storage" / "token")
        refused()
        token.unlink()
        os.link(parent / "storage" / "token", token)
        refused()
        token.unlink()
        directory.rmdir()
        directory.symlink_to(parent / "storage")
        refused()

    def test_bind_mount_alias_with_single_link_stops_before_staging(self):
        parent = self.root / "intelliman-edge-test"
        source = (parent / "storage" / "token").lstat()
        self.assertEqual(source.st_nlink, 1)
        original = Path.lstat

        def alias(path):
            return source if path == parent / "bus" / "token" else original(path)

        with patch.object(Path, "lstat", alias), self.assertRaisesRegex(ValueError, "separate token file"):
            self.stage()
        self.assertFalse(any(c.args[0][2] in ("pod", "create") for c in self.run.call_args_list))

    def test_bad_mapped_owner_or_permissions_prevent_staging(self):
        for output in ("0:400", "1654:444", "1654:600"):
            def wrong(command, **kwargs):
                response = self.response(command, **kwargs)
                if command[2] == "unshare":
                    response.stdout = "1654:400\n" + output
                return response
            self.run.side_effect = wrong
            with self.subTest(output=output), self.assertRaises(ValueError):
                self.stage()
        self.assertFalse(any(c.args[0][2] in ("pod", "create") for c in self.run.call_args_list))

    def test_well_formed_but_different_digest_never_reaches_podman(self):
        other = "docker.io/niobiumnz/intelliman@sha256:" + "9" * 64
        for environment in ("TEST", "PROD"):
            with self.subTest(environment=environment), self.assertRaisesRegex(ValueError, "release"):
                edge.stage(environment, "both", other, self.binary)
        self.run.assert_not_called()

    def test_prod_never_falls_back_to_legacy_release(self):
        edge.PROD_RELEASE.unlink()
        self.assertEqual(edge.release("TEST"), (IMAGE, SERVER_ID))
        with self.assertRaisesRegex(ValueError, "PROD release record"):
            edge.stage("PROD", "pages", IMAGE, self.binary)
        other = "docker.io/niobiumnz/intelliman@sha256:" + "9" * 64
        edge.PROD_RELEASE.write_text(json.dumps({**json.loads(edge.RELEASE.read_text()), "image": other}))
        self.assertEqual(edge.release("PROD"), (other, SERVER_ID))
        self.assertEqual(edge.select_release("TEST", other), (other, SERVER_ID))
        self.assertEqual(edge.select_release("TEST", IMAGE), (IMAGE, SERVER_ID))
        with self.assertRaisesRegex(ValueError, "release digest"):
            edge.stage("PROD", "pages", IMAGE, self.binary)
        with self.assertRaises(ValueError):
            edge.release("UNKNOWN")
        self.run.assert_not_called()

    def test_invalid_or_ambiguous_release_record_rejected_before_podman(self):
        valid = edge.RELEASE.read_text()
        record = json.loads(valid)
        for value in ["null", "{}", valid[:-1] + ',"image":"' + IMAGE + '"}',
                      *[json.dumps({**record, **change}) for change in (
                          dict(source="main"), dict(run=True), dict(attempt=0), dict(extra="x"),
                          dict(image_id=None), dict(image_id="sha256:broken"), dict(image=IMAGE + ":latest"))]]:
            edge.RELEASE.write_text(value)
            with self.assertRaises(ValueError):
                self.stage()
        edge.RELEASE.unlink()
        other = self.root / "other.json"
        other.write_text(valid)
        edge.RELEASE.symlink_to(other)
        with self.assertRaises(ValueError):
            self.stage()
        self.run.assert_not_called()

    def test_prefixed_local_id_keeps_both_containers_on_the_release_digest(self):
        def prefixed(command, **kwargs):
            result = self.response(command, **kwargs)
            if command[2:4] == ["image", "inspect"]:
                result.stdout = "sha256:" + result.stdout
            return result
        self.run.side_effect = prefixed
        sidecar, server = self.stage("TEST", "pages")
        self.assertIn(IMAGE + " --app-id", sidecar)
        self.assertTrue(server.endswith(" " + IMAGE))

    def test_wrong_local_image_or_platform_stops_before_accessing_pod_inputs(self):
        for details in ["9" * 64 + " linux amd64", SERVER_ID + " linux arm64",
                        SERVER_ID + " windows amd64", SERVER_ID, ""]:
            def mismatch(command, **kwargs):
                result = self.response(command, **kwargs)
                if command[2:4] == ["image", "inspect"]:
                    result.stdout = details
                return result
            self.run.reset_mock()
            self.run.side_effect = mismatch
            with self.subTest(details=details), self.assertRaisesRegex(ValueError, "image"):
                self.stage(profile="both")
            self.assertEqual([call.args[0][2] for call in self.run.call_args_list], ["info", "image"])

    def test_invalid_inputs_stop_before_podman(self):
        for env, mode, image in [("LOCAL", "reader", IMAGE), ("PROD", "sender", IMAGE),
                                 ("TEST", "both", "intelliman:latest"), ("TEST", "both", IMAGE + ":latest")]:
            with self.assertRaises(ValueError):
                edge.stage(env, mode, image, self.binary)
        self.binary.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.stage()
        self.run.assert_not_called()

    def test_preflight_rejects_wrong_engine_and_absent_inputs(self):
        self.run.side_effect = None
        self.run.return_value.stdout = "false linux amd64"
        with self.assertRaises(ValueError):
            self.stage()
        for resource, operation, target in [
            ("image", "inspect", IMAGE),
            ("volume", "exists", "intelliman-edge-test-reader-auth"),
            ("image", "exists", edge.WAHA),
            ("secret", "exists", "intelliman-edge-test-settings"),
        ]:
            def call(command, **kwargs):
                if command[2:4] == [resource, operation] and command[-1] == target:
                    raise subprocess.CalledProcessError(1, command)
                return self.response(command, **kwargs)

            self.run.reset_mock()
            self.run.side_effect = call
            with self.subTest(missing=target), self.assertRaises(subprocess.CalledProcessError):
                self.stage(profile="both")
            self.assertFalse(any(c.args[0][2] in ("pod", "create") for c in self.run.call_args_list))

    def test_timeout_never_retries_or_deletes(self):
        def interrupted(command, **kwargs):
            if command[2] == "create":
                raise subprocess.TimeoutExpired(command, 90)
            return self.response(command, **kwargs)

        self.run.side_effect = interrupted
        with self.assertRaises(subprocess.TimeoutExpired):
            self.stage(profile="both")
        writes = [c.args[0][2] for c in self.run.call_args_list if c.args[0][2] not in ("info", "image", "volume", "secret", "unshare")]
        self.assertEqual(writes, ["pod", "create"])
