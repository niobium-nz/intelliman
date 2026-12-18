"""Exercise the native Edge inspection with only synthetic records."""
import unittest
from unittest.mock import patch

import native_edge as probe


class NativeEdgeTests(unittest.TestCase):
    def setUp(self):
        self.pod = "a" * 64
        self.rows = {}
        for role in ("server", "reader", "infra", "dapr"):
            key = probe.POD + "-" + role
            self.rows[key] = {
                "Pod": self.pod, "Image": probe.READER_ID if role == "reader" else probe.SERVER_ID,
                "State": {"Pid": 0, "Running": False, "StartedAt": "0001-01-01T00:00:00Z"},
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
        self.reader = self.rows[probe.POD + "-reader"]
        self.reader["Mounts"] = [{"Destination": "/app/.sessions", "Name": probe.VOLUME}]
        self.rows[probe.POD] = dict(Id=self.pod, Containers=list(self.rows), InfraContainerID=probe.POD + "-infra")
        self.enterContext(patch.object(probe, "inspect", side_effect=lambda kind, name: self.rows[name]))

    def test_confirmed_stopped_pod(self):
        self.assertEqual(probe.check_profile("both"), self.pod)

    def test_inactive_watcher_with_active_capture_or_polling(self):
        settings = self.server["Config"]
        for source in ("FacebookPage", "WhatsApp"):
            key = "Intelliman__Watchers__" + source + "__Enabled="
            values = [key + "false" if value.startswith(key) else value for value in settings["Env"]]
            with self.subTest(source=source), patch.dict(settings, Env=values):
                with self.assertRaisesRegex(RuntimeError, "watcher settings"):
                    probe.check_profile("both")

    def test_started_then_stopped_container_is_not_clean(self):
        self.reader["State"]["StartedAt"] = "2026-01-01T00:00:00Z"
        with self.assertRaises(RuntimeError):
            probe.check_profile("both")

    def test_public_ingress_or_wrong_pod(self):
        for change in (dict(Pod="another"), dict(HostConfig={"PortBindings": {"3000": 3000}})):
            with patch.dict(self.rows[probe.POD + "-infra"], change), self.assertRaises(RuntimeError):
                probe.check_profile("both")

    def test_auth_volume_wrong_mount_or_owner(self):
        with patch.dict(self.server, Mounts=self.reader["Mounts"]), self.assertRaises(RuntimeError):
            probe.check_profile("both")
        self.reader["Mounts"][0]["Name"] = "another"
        with self.assertRaises(RuntimeError):
            probe.check_profile("both")

    def test_duplicate_image_or_unexpected_configuration(self):
        with patch.dict(self.reader, Image=probe.SERVER_ID), self.assertRaises(RuntimeError):
            probe.check_profile("both")
        with self.assertRaises(RuntimeError):
            probe.check_profile("reader")
        self.sidecar["Mounts"][0]["RW"] = True
        with self.assertRaises(RuntimeError):
            probe.check_profile("both")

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
