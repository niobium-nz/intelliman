"""Exercise the native Edge inspection with only synthetic records."""
import json
import hashlib
import os
from pathlib import Path
import tempfile
import subprocess
import unittest
from unittest.mock import patch

import native_edge as probe


class NativeEdgeTests(unittest.TestCase):
    def setUp(self):
        self.release = probe.FixtureRelease("docker.io/niobiumnz/intelliman@sha256:" + "8"*64, "9"*64)
        self.pod = "a" * 64
        self.rows = {}
        for role in ("server", "reader", "infra", "dapr"):
            key = probe.POD + "-" + role
            self.rows[key] = {
                "Pod": self.pod, "Image": probe.READER_ID if role == "reader" else self.release.server_id,
                "State": {"Status": "created", "Pid": 0, "Running": False, "StartedAt": "0001-01-01T00:00:00Z"},
                "HostConfig": {"ReadonlyRootfs": True, "PortBindings": {}},
                "Config": {"Env": []}, "Mounts": [],
            }
        self.server = self.rows[probe.POD + "-server"]
        self.server["Config"]["Env"] = [
            "Intelliman__Environment=TEST", "Intelliman__Role=Edge", "ASPNETCORE_URLS=http://127.0.0.1:8080",
            "Intelliman__Watchers__FacebookPage__Enabled=true",
            "Intelliman__Watchers__WhatsApp__Enabled=true",
            "Intelliman__Watchers__FacebookPage__Polling__Enabled=true",
            "Intelliman__Watchers__WhatsApp__Capture__Enabled=true",
        ]
        self.sidecar = self.rows[probe.POD + "-dapr"]
        self.sidecar["Mounts"] = [{"Destination": f, "RW": False}
                                  for f in ("/opt/daprd", "/opt/components/queues.yaml")]
        for row, purpose in ((self.server, "storage"), (self.sidecar, "bus")):
            row["Mounts"].append({"Source": str(probe.edge.identity_dir(probe.POD, purpose)),
                                  "Destination": probe.edge.TOKEN_DIR, "RW": False})
            row["Config"]["Env"].append("AZURE_FEDERATED_TOKEN_FILE=" + probe.edge.TOKEN_PATH)
        self.server["Config"]["Env"].append("AZURE_TOKEN_CREDENTIALS=WorkloadIdentityCredential")
        self.reader = self.rows[probe.POD + "-reader"]
        self.reader["Mounts"] = [{"Destination": "/app/.sessions", "Name": probe.VOLUME, "Type": "volume", "RW": True}]
        self.members = []
        for index, role in enumerate(("infra", "dapr", "reader", "server"), 1):
            name = probe.POD + "-" + role
            self.add_member(name, self.rows[name], str(index) * 64)
        self.rows[probe.POD] = dict(Name=probe.POD, Id=self.pod, Containers=self.members, InfraContainerID="1" * 64)
        self.enterContext(patch.object(probe, "inspect", side_effect=lambda kind, name: self.rows[name]))

    def add_member(self, name, row, member):
        row.update(Id=member, Name=name)
        self.rows[member] = row
        self.members.append(dict(Id=member, Name=name, State="created"))

    def offline_network(self):
        for member in self.members:
            row = self.rows[member["Id"]]
            row["HostConfig"]["NetworkMode"] = "none" if member["Id"] == "1" * 64 else "container:" + "1" * 64
        self.rows[probe.VOLUME] = {"CreatedAt": "before"}

    def test_independent_profile_refuses_legacy_or_sender_runtime_environment(self):
        release=probe.FixtureRelease(self.release.image,self.release.server_id,probe.edge.INDEPENDENT_CONTRACT)
        self.assertEqual(self.pod,probe.check_profile("both",release)[0])
        for field in ("Intelliman__ConfigurationVersion=old","intelliman__senderroutes__source__Destinations__0=foreign",
                      "Intelliman__Destinations__receiver__GroupId=foreign","Intelliman__Dapr__PublisherAppId=old",
                      "Intelliman__WhatsApp__AccountAlias=foreign"):
            with self.subTest(field=field),patch.dict(self.server["Config"],Env=self.server["Config"]["Env"]+[field]):
                with self.assertRaisesRegex(RuntimeError,"Unexpected sender or historical"):
                    probe.check_profile("both",release)

    def test_offline_pod_members_are_bound_by_id(self):
        self.offline_network()
        self.members.reverse()
        self.rows["1" * 64]["Mounts"] = None
        owner, ids = probe.check_profile("both", self.release, offline=True)
        self.assertEqual(owner, self.pod)
        self.assertEqual(list(ids.items()), [("dapr", "2" * 64), ("reader", "3" * 64), ("server", "4" * 64)])
        self.assertEqual([call.args[1] for call in probe.inspect.call_args_list if call.args[0] == "container"],
                         ["1" * 64, *ids.values()])

    def test_same_size_unrelated_or_inconsistent_inventory_never_starts(self):
        self.offline_network()
        pod = self.rows[probe.POD]
        changes = [(pod, "Name", "another"), (pod, "InfraContainerID", "9" * 64),
                   (self.members[0], "Name", self.reader["Name"]), (self.members[1], "Name", "another"),
                   (self.members[2], "Id", self.server["Id"]), (self.members[2], "Id", self.pod),
                   (self.members[2], "State", "running"), (self.members[3], "Name", self.reader["Name"]),
                   (self.reader, "Id", "9" * 64), (self.server, "Name", self.reader["Name"]),
                   (self.reader["State"], "Status", "exited"), (self.server["State"], "Pid", False),
                   (self.server["State"], "StartedAt", "0001-01-01T00:00:00.1Z")]
        with patch.object(probe.edge, "stage"), patch.object(probe, "podman") as cli:
            for target, key, value in changes:
                with self.subTest(key=key, value=value), patch.dict(target, {key: value}), self.assertRaises(RuntimeError):
                    probe.exercise(None, "both", "before", "synthetic", "marker", None, self.release)
            cli.assert_not_called()

    def test_infrastructure_container_cannot_receive_application_mounts(self):
        self.offline_network()
        parent = self.rows["1" * 64]
        with patch.object(probe.edge, "stage"), patch.object(probe, "podman") as cli:
            for role, mount in (("reader", self.reader["Mounts"][0]), ("server", self.server["Mounts"][0]),
                                ("dapr", self.sidecar["Mounts"][-1])):
                with self.subTest(role=role), patch.dict(parent, Mounts=[mount]):
                    with self.assertRaisesRegex(RuntimeError, "infrastructure mount"):
                        probe.exercise(None, "both", "before", "synthetic", "marker", None, self.release)
            cli.assert_not_called()

    def test_replaced_role_during_readback_never_starts(self):
        self.offline_network()

        def replace_reader(kind, name):
            if kind == "container" and name == self.server["Id"]:
                self.members[2]["Id"] = "9" * 64
            return self.rows[name]

        with patch.object(probe.edge, "stage"), patch.object(probe, "podman") as cli:
            probe.inspect.side_effect = replace_reader
            with self.assertRaisesRegex(RuntimeError, "Pod changed"):
                probe.exercise(None, "both", "before", "synthetic", "marker", None, self.release)
            cli.assert_not_called()

    def test_mount_types_and_access_flags_are_exact(self):
        for mount, key, value in [(self.reader["Mounts"][0], "RW", False),
                                  (self.reader["Mounts"][0], "RW", 1),
                                  (self.reader["Mounts"][0], "Type", "bind"),
                                  (self.server["Mounts"][0], "RW", 0)]:
            with self.subTest(key=key, value=value), patch.dict(mount, {key: value}), self.assertRaises(RuntimeError):
                probe.check_profile("both", self.release)

    def test_refuse_network_and_volume_changes_before_start(self):
        self.offline_network()
        with patch.object(probe.edge, "stage"), patch.object(probe, "podman") as cli:
            for role, mode in (("infra", "pasta"), ("server", "host"), ("reader", "container:" + "a" * 64),
                               ("dapr", "bridge")):
                host = self.rows[probe.POD + "-" + role]["HostConfig"]
                with self.subTest(role=role), patch.dict(host, NetworkMode=mode), self.assertRaises(RuntimeError):
                    probe.exercise(None, "both", "before", "synthetic", "marker", None, self.release)
            with self.assertRaisesRegex(RuntimeError, "volume replacement"):
                probe.exercise(None, "both", "missing", "synthetic", "marker", None, self.release)
            cli.assert_not_called()

    def test_unconfirmed_start_is_not_repeated(self):
        self.offline_network()
        with patch.object(probe.edge, "stage") as stage, patch.object(probe, "podman",
                side_effect=subprocess.TimeoutExpired("start", 1)) as cli:
            with self.assertRaises(subprocess.TimeoutExpired):
                probe.exercise(None, "both", "before", "synthetic", "marker", None, self.release)
            stage.assert_called_once_with("TEST", "both", self.release.image, None, offline=True)
            cli.assert_called_once_with("start", "2" * 64)

    def test_trial_refuses_account_mount_or_connectivity_before_start(self):
        self.offline_network()
        gate = probe.POD + "-reader-gate"
        env = self.server["Config"]["Env"]
        self.server["Config"]["Env"] = [v.replace("=true", "=false") if "FacebookPage" in v else v for v in env]
        self.reader["Config"]["Env"].append(
            "WHATSAPP_HOOK_URL=http://127.0.0.1:8088/events/whatsapp/reader")
        self.add_member(gate, {**self.reader, "Config": {"Env": []}}, "5" * 64)

        with patch.object(probe.edge, "stage") as stage, \
                patch.object(probe, "podman") as cli:
            with self.assertRaisesRegex(RuntimeError, "filter mounts"):
                probe.exercise_reader_trial(None, "before", self.release)
            stage.assert_called_once_with("TEST", "reader-trial", self.release.image, None, offline=True)
            with patch.dict(self.rows["1" * 64]["HostConfig"], NetworkMode="pasta"):
                with self.assertRaisesRegex(RuntimeError, "offline networking"):
                    probe.exercise_reader_trial(None, "before", self.release)
            self.assertEqual([c.args for c in cli.call_args_list],
                             [("secret", "create", probe.POD + "-reader-trial", "-")] * 2)
            for call in cli.call_args_list:
                self.assertEqual(json.loads(call.kwargs["data"])["group"], "111@g.us")

    def test_reject_shared_or_writable_identity_and_fallback(self):
        changed = [(self.server["Mounts"][0], "RW", True),
                   (self.sidecar["Mounts"][-1], "Source", self.server["Mounts"][0]["Source"]),
                   (self.reader, "Mounts", self.reader["Mounts"] + self.server["Mounts"]),
                   (self.reader["Config"], "Env", ["AZURE_CLIENT_ID=synthetic"]),
                   (self.server["Config"], "Env", self.server["Config"]["Env"][:-1]),
                   (self.sidecar["Config"], "Env", self.sidecar["Config"]["Env"] + ["AZURE_CLIENT_SECRET=x"])]
        for target, key, value in changed:
            with self.subTest(key=key), patch.dict(target, {key: value}), self.assertRaises(RuntimeError):
                probe.check_profile("both", self.release)

    def test_wrong_component_or_pod_is_not_ready(self):
        metadata = {"id": probe.POD, "components": [
            {"name": "intelliman-edge-queues", "type": "pubsub.azure.servicebus.queues"}]}
        with patch.object(probe, "get", side_effect=[(200, json.dumps(metadata)), (204, "")]):
            self.assertTrue(probe.check_dapr("fixture"))
        for change in (dict(id="other"), dict(components=[]),
                       dict(components=[{"name": "intelliman-edge-queues", "type": "pubsub.redis"}])):
            with patch.dict(metadata, change), patch.object(probe, "get", return_value=(200, json.dumps(metadata))):
                self.assertFalse(probe.check_dapr("fixture"))

    def test_private_command_only_reads_the_absent_test_session(self):
        with patch.object(probe, "podman", return_value="Reader status Missing.") as cli:
            probe.check_private_status("fixture")
            cli.assert_called_once_with("exec", "fixture", "timeout", "15", "dotnet",
                                        "/app/Intelliman.Server.dll", "--reader-session", "TEST", "status")
            for wrong in ("", "Reader status Working.", "Reader status Stopped.", "Reader status Missing.\nextra"):
                cli.return_value = wrong
                with self.assertRaisesRegex(RuntimeError, "Unexpected private reader status"):
                    probe.check_private_status("fixture")

    def test_reader_requires_empty_session_list_and_key_passed_on_stdin(self):
        with patch.object(probe, "podman", return_value="unexpected") as cli:
            with self.assertRaisesRegex(RuntimeError, "Unexpected reader"):
                probe.check_reader("fixture", "disposable-value")
            self.assertEqual(cli.call_args.kwargs, {"data": "disposable-value"})
            self.assertNotIn("disposable-value", str(cli.call_args.args))
            cli.return_value = "empty"
            self.assertTrue(probe.check_reader("fixture", "disposable-value"))

    def test_prepared_status_requires_the_same_stopped_vendor_and_private_result(self):
        with patch.object(probe, "podman", return_value="Reader status Stopped.") as cli:
            probe.check_private_status("fixture", True)
            for wrong in ("Reader status Missing.", "Reader status Working.", "Reader status Stopped.\nextra"):
                cli.return_value = wrong
                with self.assertRaises(RuntimeError):
                    probe.check_private_status("fixture", True)
            cli.return_value = "stopped"
            self.assertTrue(probe.check_reader("fixture", "disposable-value", True))
            cli.return_value = "empty"
            with self.assertRaises(RuntimeError):
                probe.check_reader("fixture", "disposable-value", True)

    def test_prepared_run_stops_on_ambiguous_initialization(self):
        with patch.object(probe.subprocess, "run") as action, patch.object(probe, "podman") as cli:
            action.return_value = subprocess.CompletedProcess([], 0, stdout=b"")
            with self.assertRaisesRegex(RuntimeError, "Unconfirmed"):
                probe.initialize()
            action.assert_called_once()
            cli.assert_not_called()

    def test_confirmed_stopped_pod(self):
        self.assertEqual(probe.check_profile("both", self.release)[0], self.pod)

    def test_inactive_watcher_with_active_capture_or_polling(self):
        settings = self.server["Config"]
        for source in ("FacebookPage", "WhatsApp"):
            key = "Intelliman__Watchers__" + source + "__Enabled="
            values = [key + "false" if value.startswith(key) else value for value in settings["Env"]]
            with self.subTest(source=source), patch.dict(settings, Env=values):
                with self.assertRaisesRegex(RuntimeError, "watcher settings"):
                    probe.check_profile("both", self.release)

    def test_started_then_stopped_container_is_not_clean(self):
        self.reader["State"]["StartedAt"] = "2026-01-01T00:00:00Z"
        with self.assertRaises(RuntimeError):
            probe.check_profile("both", self.release)

    def test_public_ingress_or_wrong_pod(self):
        for change in (dict(Pod="another"), dict(HostConfig={"PortBindings": {"3000": 3000}})):
            with patch.dict(self.rows[probe.POD + "-infra"], change), self.assertRaises(RuntimeError):
                probe.check_profile("both", self.release)

    def test_auth_volume_wrong_mount_or_owner(self):
        with patch.dict(self.server, Mounts=self.reader["Mounts"]), self.assertRaises(RuntimeError):
            probe.check_profile("both", self.release)
        self.reader["Mounts"][0]["Name"] = "another"
        with self.assertRaises(RuntimeError):
            probe.check_profile("both", self.release)

    def test_duplicate_image_or_unexpected_configuration(self):
        with patch.dict(self.reader, Image=self.release.server_id), self.assertRaises(RuntimeError):
            probe.check_profile("both", self.release)
        with self.assertRaises(RuntimeError):
            probe.check_profile("reader", self.release)
        self.sidecar["Mounts"][0]["RW"] = True
        with self.assertRaises(RuntimeError):
            probe.check_profile("both", self.release)

    def test_non_runner_refused_before_podman(self):
        with patch.dict(probe.os.environ, EDGE_RUNNER="self-hosted"), patch.object(probe, "podman") as cli:
            with self.assertRaises(RuntimeError):
                probe.run(None)
            cli.assert_not_called()

    def test_existing_store_refused_before_staging(self):
        with patch.dict(probe.os.environ, GITHUB_ACTIONS="true", EDGE_RUNNER="github-hosted",
                        GITHUB_REPOSITORY="niobium-nz/intelliman"), \
                patch.object(probe.platform, "machine", return_value="x86_64"), \
                patch.object(probe.platform, "system", return_value="Linux"), \
                patch.object(probe, "podman", side_effect=["true linux amd64", "", "", "existing"]) as cli:
            with self.assertRaisesRegex(RuntimeError, "empty"):
                probe.run(None)
            self.assertTrue(all(c.args[0] == "info" or c.args[1] == "ls" for c in cli.call_args_list))


class IndependentMonitorFixtureTests(unittest.TestCase):
    base = "a"*40
    source = "b"*40
    image = "docker.io/niobiumnz/intelliman@sha256:" + "1"*64
    server_id = "2"*64
    digest = "d"*64
    release = probe.FixtureRelease(image, server_id, probe.edge.INDEPENDENT_CONTRACT, source, 10, 1, base, digest)

    def runner(self, **changes):
        return dict(GITHUB_ACTIONS="true", EDGE_RUNNER="github-hosted",
                    GITHUB_REPOSITORY="niobium-nz/intelliman", GITHUB_EVENT_NAME="workflow_dispatch",
                    GITHUB_REF="refs/heads/main", GITHUB_REF_PROTECTED="true",
                    GITHUB_RUN_ATTEMPT="1", GITHUB_SHA=self.base) | changes

    def record(self):
        return {"role": "monitor", "environment": "TEST", "queueContract": probe.edge.INDEPENDENT_CONTRACT,
                "source": self.source, "run": 10, "attempt": 1, "image": self.image, "image_id": "sha256:"+self.server_id}

    def test_new_role_fixture_does_not_read_legacy_or_sender_selection(self):
        with patch.dict(os.environ,self.runner(),clear=True), \
                patch.object(probe.platform,"system",return_value="Linux"),patch.object(probe.platform,"machine",return_value="x86_64"), \
                patch.object(probe.edge,"release",side_effect=AssertionError("legacy pin read")), \
                patch.object(probe,"checked_monitor_release",return_value=(self.record(),self.digest)) as own, \
                patch.object(probe,"git_read",return_value=(self.base+"\n").encode()), \
                patch.object(probe.freshness,"compare",return_value=probe.freshness.Result.MATCH) as compatible, \
                patch.object(probe,"podman") as cli:
            self.assertEqual(self.release,probe.fixture_release(probe.edge.INDEPENDENT_CONTRACT))
            own.assert_called_once_with(self.base)
            compatible.assert_called_once_with(self.source,self.base)
            cli.assert_not_called()
        with patch.dict(os.environ,self.runner(),clear=True), \
                patch.object(probe.platform,"system",return_value="Linux"),patch.object(probe.platform,"machine",return_value="x86_64"), \
                patch.object(probe.edge,"release",return_value=(self.image,self.server_id)), \
                patch.object(probe,"checked_monitor_release",side_effect=AssertionError("monitor pin read")):
            self.assertEqual(probe.FixtureRelease(self.image,self.server_id),probe.fixture_release())

    def test_independent_runner_exact_admission_refuses_before_record_or_podman(self):
        for field,value in (("GITHUB_EVENT_NAME","push"),("GITHUB_REF","refs/heads/feature/other"),
                            ("GITHUB_REF_PROTECTED","false"),("GITHUB_RUN_ATTEMPT","2"),
                            ("GITHUB_REPOSITORY","fixture/other"),("EDGE_RUNNER","self-hosted"),
                            ("DIRECT_CONFIGURATION_VERSION","foreign"),("DIRECT_DESTINATION_ALIASES",""),
                            ("ROUTING_REFERENCES","poisoned")):
            with self.subTest(field=field),patch.dict(os.environ,self.runner(**{field:value}),clear=True), \
                    patch.object(probe.platform,"system",return_value="Linux"),patch.object(probe.platform,"machine",return_value="x86_64"), \
                    patch.object(probe,"checked_monitor_release") as own,patch.object(probe,"podman") as cli:
                with self.assertRaises(RuntimeError):probe.run(None,queue_contract=probe.edge.INDEPENDENT_CONTRACT)
                own.assert_not_called();cli.assert_not_called()

    def test_missing_changed_or_incompatible_selection_can_never_touch_podman(self):
        with patch.dict(os.environ,self.runner(),clear=True), \
                patch.object(probe.platform,"system",return_value="Linux"),patch.object(probe.platform,"machine",return_value="x86_64"), \
                patch.object(probe,"git_read") as git,patch.object(probe,"checked_monitor_release") as own, \
                patch.object(probe.freshness,"compare") as compatible,patch.object(probe,"podman") as cli:
            git.return_value=("f"*40+"\n").encode()
            with self.assertRaises(RuntimeError):probe.run(None,queue_contract=probe.edge.INDEPENDENT_CONTRACT)
            own.assert_not_called()
            git.return_value=(self.base+"\n").encode()
            own.side_effect=RuntimeError("missing own record")
            with self.assertRaises(RuntimeError):probe.run(None,queue_contract=probe.edge.INDEPENDENT_CONTRACT)
            compatible.assert_not_called()
            own.side_effect=None;own.return_value=(self.record(),self.digest)
            for result in (probe.freshness.Result.STALE,probe.freshness.Result.UNKNOWN):
                compatible.return_value=result
                with self.assertRaises(RuntimeError):probe.run(None,queue_contract=probe.edge.INDEPENDENT_CONTRACT)
            cli.assert_not_called()

    def test_real_local_invented_record_requires_exact_tree_index_and_bytes(self):
        previous=Path.cwd()
        with tempfile.TemporaryDirectory() as directory:
            try:
                os.chdir(directory)
                path=Path("scripts/ci/monitor-release-test.json")
                path.parent.mkdir(parents=True)
                raw=json.dumps(self.record()).encode()
                path.write_bytes(raw)
                blob=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\x00"+raw).hexdigest().encode()
                tree=b"100644 blob "+blob+b"\t"+str(path).encode()+b"\x00"
                index=b"100644 "+blob+b" 0\t"+str(path).encode()+b"\x00"
                head=(self.base+"\n").encode()
                parent=b"040000 tree "+b"c"*40+b"\tscripts/ci\x00"
                frozen=(self.record(),hashlib.sha256(raw).hexdigest())
                with patch.dict(probe.edge.MONITOR_RELEASES,TEST=path.resolve()),patch.object(probe,"git_read") as git, \
                        patch.object(probe.edge,"monitor_release_record",side_effect=AssertionError("record pathname reopened")):
                    git.side_effect=[head,parent,tree,index]
                    self.assertEqual(frozen,probe.checked_monitor_release(self.base))
                    git.side_effect=[head,b""]
                    with self.assertRaises(RuntimeError):probe.checked_monitor_release(self.base)
                    for bad_tree,bad_index in ((b"",index),(tree,b""),(tree,index.replace(b" 0\t",b" 1\t"))):
                        git.side_effect=[head,parent,bad_tree,bad_index]
                        with self.assertRaises(RuntimeError):probe.checked_monitor_release(self.base)
                    path.write_bytes(raw+b" ")
                    git.side_effect=[head,parent,tree,index]
                    with self.assertRaises(RuntimeError):probe.checked_monitor_release(self.base)
                    path.write_bytes(raw)
                    path.unlink()
                    path.symlink_to("other.json")
                    git.side_effect=[head,parent,tree,index]
                    with self.assertRaises((RuntimeError,OSError)):probe.checked_monitor_release(self.base)
            finally:
                os.chdir(previous)

    def test_independent_settings_are_monitor_only_and_trial_is_refused_before_create(self):
        own=json.loads(probe.private_settings(self.release))["Intelliman"]
        self.assertEqual({"Relay","Watchers"},set(own))
        self.assertEqual({"QueueContract":probe.edge.INDEPENDENT_CONTRACT},own["Relay"])
        self.assertEqual("reader",own["Watchers"]["WhatsApp"]["Sources"]["inbox"]["AccountAlias"])
        self.assertNotIn("ConfigurationVersion",own)
        with patch.object(probe.edge,"stage") as stage,patch.object(probe,"podman") as cli, \
                patch.object(probe,"checked_monitor_release",return_value=(self.record(),self.digest)) as checked:
            for profile in ("pages","reader","both"):
                probe.stage_profile(self.release,None,profile,offline=True)
            self.assertEqual(3,stage.call_count)
            for call in stage.call_args_list:
                self.assertEqual(self.image,call.args[2])
                self.assertEqual(probe.edge.INDEPENDENT_CONTRACT,call.kwargs["queue_contract"])
                self.assertEqual(self.digest,call.kwargs["expected_monitor_release_sha256"])
            self.assertEqual(6,checked.call_count)
            with self.assertRaises(RuntimeError):probe.stage_profile(self.release,None,"reader-trial")
            with self.assertRaises(RuntimeError):probe.exercise_reader_trial(None,"before",self.release)
            self.assertEqual(3,stage.call_count)
            cli.assert_not_called()

    def test_full_release_identity_and_exact_bytes_required_at_both_stage_fences(self):
        valid=(self.record(),self.digest)
        for changed in ((self.record(),"4"*64),
                        (dict(self.record(),source="e"*40),self.digest),
                        (dict(self.record(),run=11),self.digest),
                        (dict(self.record(),attempt=2),self.digest)):
            for when in ("before","after"):
                with self.subTest(changed=changed,when=when),patch.object(probe.edge,"stage") as stage, \
                        patch.object(probe,"checked_monitor_release",side_effect=[changed] if when=="before" else [valid,changed]):
                    with self.assertRaisesRegex(RuntimeError,"selected release identity changed"):
                        probe.stage_profile(self.release,None,"pages",offline=True)
                    self.assertEqual(0 if when=="before" else 1,stage.call_count)

    def test_network_disabled_fixture_hashes_own_invented_mounted_settings_only(self):
        expected=hashlib.sha256(probe.private_settings(self.release).encode()).hexdigest()
        with patch.object(probe,"podman",return_value=expected+"  /app/appsettings.Production.json") as cli:
            probe.check_independent_settings_mount("fictional-server",self.release)
            cli.assert_called_once_with("exec","fictional-server","sha256sum","/app/appsettings.Production.json")
            cli.return_value="changed"
            with self.assertRaises(RuntimeError):probe.check_independent_settings_mount("fictional-server",self.release)


    def test_workflow_has_existing_read_only_permission_and_explicit_independent_preflight(self):
        workflow=(Path(__file__).resolve().parents[2]/".github/workflows/edge-staging.yml").read_text()
        self.assertIn("independent_monitor:",workflow)
        self.assertIn("inputs.operator_engine && !inputs.independent_monitor",workflow)
        self.assertIn('test "$GITHUB_REF_PROTECTED" = true',workflow)
        self.assertIn('test "$GITHUB_RUN_ATTEMPT" = 1',workflow)
        self.assertLess(workflow.index("--check-independent-release"),workflow.index("Build a runner-local engine"))
        self.assertIn("contents: read",workflow)
        self.assertIn("!(github.event_name == 'workflow_dispatch' && inputs.independent_monitor)",
                      workflow[workflow.index("  native-health-package:"):])
        for privilege in ("actions: write","contents: write","id-token: write"):
            self.assertNotIn(privilege,workflow)
