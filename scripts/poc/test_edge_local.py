"""IM-103 F08. No Docker daemon, phone or provider connection required."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("edge-local.sh").resolve()
READER = "0123456789abcdef"


class ReaderStartupTest(unittest.TestCase):
    def run_lab(self, failure):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tests = root / "tests/Intelliman.Server.Tests/bin/Release/net10.0"
            tests.mkdir(parents=True)
            (tests / "Intelliman.Server.Tests.dll").touch()
            (root / "daprd").touch()
            (root / "scripts").mkdir()
            (root / "scripts/poc").symlink_to(SCRIPT.parent)
            for command, body in {
                "sha256sum": "cat >/dev/null",
                "docker": """
case "$1" in
    run) echo service ;;
    exec)
        if [[ $2 == -i ]]; then
            [[ $3 == 0123456789abcdef && $4 == node ]]
            echo listener >> calls
            exit 1
        fi
        echo 'HTTP/1.0 204 No Content' ;;
    create)
        echo prepare >> calls
        [[ $FAILURE != prepare ]] || exit 1
        echo runner ;;
    container)
        [[ $* == 'container rm -f runner' ]]
        echo cleanup >> calls ;;
    stop) echo stop >> calls ;;
    *) echo unexpected >> calls; exit 1 ;;
esac"""
            }.items():
                tool = root / command
                tool.write_text("#!/bin/bash\nset -eu\n" + body + "\n")
                tool.chmod(0o700)
            result = subprocess.run(
                ["bash", str(SCRIPT), str(root / "daprd"), "--whatsapp-reader", READER],
                input=b"private-fixture", capture_output=True, cwd=root, timeout=15,
                env={"PATH": tmp + os.pathsep + os.environ["PATH"], "FAILURE": failure, "TMPDIR": tmp})
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn(b"private-fixture", result.stdout + result.stderr)
            return (root / "calls").read_text().splitlines()

    def test_capacity_failure_cannot_open_listener(self):
        self.assertEqual(["prepare", "stop"], self.run_lab("prepare"))

    def test_failed_listener_releases_unstarted_runner(self):
        self.assertEqual(["prepare", "listener", "cleanup", "stop"], self.run_lab("listener"))
