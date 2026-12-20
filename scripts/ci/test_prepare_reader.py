"""IM-108. Check environment selection and the offline Podman boundary."""
import importlib.util
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1] / "direct" / "edge" / "prepare_reader.py"
SPEC = importlib.util.spec_from_file_location("prepare_reader", SOURCE)
reader = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reader)


class PrepareReaderTests(unittest.TestCase):
    def setUp(self):
        self.volume = "intelliman-edge-test-reader-auth"
        self.row = dict(Name=self.volume, Driver="local", Scope="local", MountCount=0, Options={})
        self.calls = []
        self.info = "true linux amd64"
        self.image = reader.edge.WAHA_ID + " linux amd64"
        self.users = ""
        self.result = reader.CONFIRMED
        self.enterContext(patch.object(reader.edge, "podman", self.podman))

    def podman(self, *args):
        self.calls.append(args)
        if args[0] == "info":
            return self.info
        if args[:2] == ("image", "inspect"):
            self.assertEqual(args[-1], reader.edge.WAHA)
            return self.image
        if args[:2] == ("volume", "inspect"):
            self.assertEqual(args[2], self.volume)
            return json.dumps([self.row])
        if args[0] == "ps":
            self.assertEqual(args, ("ps", "--all", "--filter", "volume=" + self.volume, "--quiet"))
            return self.users
        self.assertEqual(args[0], "run")
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def test_only_one_local_offline_run_for_each_exact_environment(self):
        for stage in ("TEST", "PROD"):
            self.volume = "intelliman-edge-" + stage.lower() + "-reader-auth"
            self.row.update(Name=self.volume)
            self.calls.clear()
            reader.prepare(stage)
            self.assertEqual([a[0] for a in self.calls], ["info", "image", "volume", "ps", "run"])
            run = self.calls[-1]
            self.assertEqual(run[:-1], ("run", "--rm", "--network=none", *reader.edge.COMMON,
                "--volume", self.volume + ":/app/.sessions:nocreate,nocopy", "--entrypoint=/usr/bin/tini",
                reader.edge.WAHA, "--", "sh", "-ec", reader.LOCKED, "prepare", reader.CLAIM))
            self.assertIn("flock --no-fork --nonblock /app/.sessions/.owner", reader.LOCKED)
            self.assertIn("'wx'", reader.CLAIM)
            self.assertIn("start: false", run[-1])

    def test_no_mutation_on_invalid_scope_or_volume(self):
        for changes in (dict(Driver="plugin"), dict(Scope="global"), dict(Name="other"),
                        dict(MountCount=1), dict(Options={"device": "share"})):
            self.calls.clear()
            with self.subTest(changes=changes), patch.dict(self.row, changes), self.assertRaises(ValueError):
                reader.prepare("TEST")
            self.assertNotIn("run", (a[0] for a in self.calls))
        self.users = "stopped-container"
        with self.assertRaises(ValueError):
            reader.prepare("TEST")
        self.assertNotIn("run", (a[0] for a in self.calls))

    def test_bad_stage_platform_or_image_stops_before_volume_access(self):
        with self.assertRaises(ValueError):
            reader.prepare("test")
        self.assertFalse(self.calls)
        self.image = "wrong linux amd64"
        with self.assertRaises(ValueError):
            reader.prepare("TEST")
        self.info = "false linux amd64"
        with self.assertRaises(ValueError):
            reader.prepare("TEST")
        self.assertEqual([a[0] for a in self.calls], ["info", "image", "info"])

    def test_no_repeated_write_after_ambiguous_result(self):
        for result in ("", reader.CONFIRMED + " extra", subprocess.TimeoutExpired("run", 90)):
            self.calls.clear()
            self.result = result
            with self.subTest(result=result), self.assertRaises((ValueError, subprocess.TimeoutExpired)):
                reader.prepare("TEST")
            self.assertEqual([a[0] for a in self.calls].count("run"), 1)
            self.assertEqual(self.calls[-1][0], "run")
