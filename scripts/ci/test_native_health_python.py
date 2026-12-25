"""Fictional, offline native host and crypto-backend parity only."""
import json
import os
import tempfile
from pathlib import Path
import sys
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

EDGE = Path(__file__).resolve().parents[1] / "direct" / "edge"
sys.path.insert(0, str(EDGE))
from health_issuer import crypto
from native_edge_health import READER_ENGINE, inspect, native_stores


class NativeCryptoTests(unittest.TestCase):
    def test_standard_rsa_backend_matches_existing_node_public_and_signature(self):
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = private.public_key()
        pub = public.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode("ascii")
        pem = private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()).decode("ascii")
        for request in ({"action":"public", "publicKey":pub},
                        {"action":"sign", "publicKey":pub, "privateKey":pem, "data":"fictional.payload"}):
            old = subprocess.run(["node", str(EDGE / "issuer-key.cjs")], input=json.dumps(request).encode("ascii"),
                                 capture_output=True, timeout=15, check=True).stdout
            self.assertEqual(old, crypto(**request))
        wrong = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode("ascii")
        with self.assertRaises(ValueError):
            crypto(action="sign", publicKey=pub, privateKey=wrong, data="fictional.payload")
        with self.assertRaises(ValueError):
            crypto(action="public", publicKey=pub.rstrip())


class NativeInventoryTests(unittest.TestCase):
    def collect(self, rows, rootless="true linux amd64", machine=("linux", "x86_64", 1001)):
        calls=[]
        def run(args):
            calls.append(args)
            if args==["info", "--format", "{{.Host.Security.Rootless}} {{.Host.OS}} {{.Host.Arch}}"]:return rootless
            if args==["info", "--format", "{{.Store.GraphRoot}}"]:return "/fixture/graph"
            if args==["pod", "ps", "--format", "json"]:return json.dumps(rows)
            self.fail("Unexpected command")
        result=inspect("TEST",runner=run,disk=lambda root:SimpleNamespace(f_bavail=3,f_frsize=4096),
                       memory=lambda:45678,machine=lambda:machine)
        self.assertEqual(3,len(calls))
        return result

    def test_scope_counts_no_names_and_actual_graph_capacity(self):
        result=self.collect([{"Name":"intelliman-edge-test","Status":"Exited"},
            {"Name":"intelliman-edge-test-p-"+"a"*64,"Status":"Running"},
            {"Name":"intelliman-edge-test-p-"+"b"*64,"Status":"Unknown"},
            {"Name":"other-private-pod","Status":"Running"}])
        self.assertEqual((3,1,1,1),(result["observedOwnPods"],result["observedRunningPods"],result["unconfirmedOwnPods"],result["additionalPodCount"]))
        self.assertEqual(12288,result["graphFreeBytes"])
        self.assertFalse(result["allOwnedPodsStopped"])
        self.assertNotIn("other-private-pod",repr(result))
        self.assertTrue(self.collect([])["allOwnedPodsStopped"])

    def test_both_rootless_graphs_must_be_seen_and_capacity_uses_minimum(self):
        def graph(root, rows):
            def run(args):
                if args[0]=="pod":return json.dumps(rows)
                return root if "GraphRoot" in args[-1] else "true linux amd64"
            return run, root
        system=graph("/fictional/system", [{"name":"intelliman-edge-test","status":"Stopped"}])
        isolated=graph("/fictional/reader", [{"name":"intelliman-edge-test-p-"+"a"*64,"status":"Running"},
                                           {"name":"unrelated-fictional","status":"Stopped"}])
        args=dict(disk=lambda root:SimpleNamespace(f_bavail=8 if root=="/fictional/system" else 3,f_frsize=4096),
                  memory=lambda:45678,machine=lambda:("linux","x86_64",1001))
        result=inspect("TEST",stores=(system,isolated),**args)
        self.assertEqual(12288,result["graphFreeBytes"])
        self.assertEqual((2,1,1),(result["observedOwnPods"],result["observedRunningPods"],result["additionalPodCount"]))
        self.assertFalse(result["allOwnedPodsStopped"])
        self.assertNotIn("unrelated-fictional",repr(result))
        for stores in ((system,system),(system,(isolated[0],"/wrong/reader"))):
            with self.assertRaises(ValueError):inspect("TEST",stores=stores,**args)
        def unavailable(args):raise subprocess.CalledProcessError(125,["fictional"])
        with self.assertRaises(subprocess.CalledProcessError):inspect("TEST",stores=(system,(unavailable,"/fictional/reader")),**args)

    def test_private_reader_runroot_is_distinct_from_system_manager_runtime(self):
        with tempfile.TemporaryDirectory() as folder:
            home=Path(folder).resolve()
            runroot=home/".run";runroot.mkdir(mode=0o700)
            reader=home/READER_ENGINE/"bin"/"podman";reader.parent.mkdir(parents=True)
            reader.write_text("fictional wrapper");reader.chmod(0o500)
            with patch.dict(os.environ,{"HOME":str(home),"XDG_RUNTIME_DIR":"/fixture/systemd-run"}):
                stores=native_stores("TEST",os.getuid(),home=lambda:home)
                with patch("native_edge_health.subprocess.run",return_value=SimpleNamespace(stdout=b"true linux amd64")) as invoke:
                    for runner,_ in stores:runner(["info","--format","fixture"])
                system,isolated=invoke.call_args_list
                self.assertEqual("/fixture/systemd-run",system.kwargs["env"]["XDG_RUNTIME_DIR"])
                self.assertEqual(str(runroot),isolated.kwargs["env"]["XDG_RUNTIME_DIR"])
                self.assertEqual(str(reader),isolated.args[0][0])
                self.assertEqual("/fixture/systemd-run",os.environ["XDG_RUNTIME_DIR"])
            # Never create, chmod, follow or adopt a foreign Reader runroot.
            runroot.chmod(0o755)
            with self.assertRaises(ValueError):native_stores("TEST",os.getuid(),home=lambda:home)
            runroot.chmod(0o700);runroot.rmdir()
            with self.assertRaises(OSError):native_stores("TEST",os.getuid(),home=lambda:home)
            target=home/"other";target.mkdir(mode=0o700);runroot.symlink_to(target,target_is_directory=True)
            with self.assertRaises(ValueError):native_stores("TEST",os.getuid(),home=lambda:home)

    def test_refuses_foreign_rootless_state_unknown_or_duplicate_rows(self):
        for kwargs in ({"rootless":"false linux amd64"},{"machine":("linux","x86_64",0)}):
            with self.assertRaises(ValueError):self.collect([],**kwargs)
        for rows in (None,[{"Name":"x","Status":"Stopped"},{"Name":"x","Status":"Running"}]):
            with self.assertRaises(ValueError):self.collect(rows)

if __name__ == "__main__":
    unittest.main()
