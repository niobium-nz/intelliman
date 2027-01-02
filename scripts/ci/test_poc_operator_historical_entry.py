"""Invented static and local-file tests only; no native operator/GitHub/OIDC call."""
import hashlib
import importlib
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import poc_operator_historical_entry as entry

_ROOT = Path(__file__).resolve().parents[2]
_WORKFLOW = _ROOT / ".github/workflows/onboarding-operator-window.yml"


def pin(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


class PrivateFixtureTests(unittest.TestCase):
    def setUp(self):
        # Worker default group-writable umask differs from the protected
        # runner. Invented private test files, never host configuration.
        previous = os.umask(0o077)
        self.addCleanup(os.umask, previous)


class OriginalSourceTests(PrivateFixtureTests):
    def test_exact_flat_closure_and_immutable_module_execution_no_reread(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            child, parent = "intelli_entry_invented_child", "intelli_entry_invented_parent"
            bodies = {child + ".py": b"value = 42\n", parent + ".py":
                      ("from " + child + " import value\nresult = value + 1\n").encode(), "tracked.txt": b"fixture"}
            for name, data in bodies.items():
                (root / name).write_bytes(data)
            originals = entry._closure(root, {name: pin(data) for name, data in bodies.items()})
            loader = entry._ExactLoader(root, originals)
            # Even a later changed checkout cannot alter loaded code. A real
            # bootstrap also independently rechecks clean current source.
            (root / (child + ".py")).write_text("raise RuntimeError('not admitted')\n")
            sys.meta_path.insert(0, loader)
            try:
                module = importlib.import_module(parent)
                self.assertEqual(module.result, 43)
                self.assertEqual(module.__file__, str(root / (parent + ".py")))
                self.assertNotIn(str(root), sys.path)
            finally:
                sys.meta_path.remove(loader)
                for name in (parent, child):
                    sys.modules.pop(name, None)

    def test_untracked_pycache_package_symlink_hardlink_wrong_raw_and_bounds_refuse(self):
        for case in ("pycache", "package", "extra", "symlink", "hardlink", "modified", "oversize"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp); ci = root / "ci"; ci.mkdir()
                p = ci / "fixture.py"; p.write_bytes(b"value = 1\n")
                expected = {p.name: pin(p.read_bytes())}
                if case == "pycache": (ci / "__pycache__").mkdir()
                if case == "package": (ci / "fixture").mkdir()
                if case == "extra": (ci / "extra.py").write_bytes(b"")
                if case in ("symlink", "hardlink"):
                    other = root / "other"; other.write_bytes(p.read_bytes()); p.unlink()
                    if case == "symlink": p.symlink_to(other)
                    else: os.link(other, p)
                if case == "modified": p.write_bytes(b"value = 2\n")
                if case == "oversize": p.write_bytes(b"x" * (entry._MAX_FILE + 1))
                with self.assertRaises((ValueError, OSError)):
                    entry._closure(ci, expected)

    def test_trusted_stdlib_and_prior_module_names_cannot_be_shadowed(self):
        with self.assertRaises(ValueError): entry._ExactLoader(Path("/invented"), {"json": b""})
        with self.assertRaises(ValueError): entry._ExactLoader(Path("/invented"), {"unittest": b""})

    def test_fixed_git_flat_full_original_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); ci = root / "scripts/ci"; ci.mkdir(parents=True)
            env = dict(entry._GIT_ENV, GIT_AUTHOR_NAME="fixture", GIT_AUTHOR_EMAIL="invented@example.invalid",
                       GIT_COMMITTER_NAME="fixture", GIT_COMMITTER_EMAIL="invented@example.invalid")
            def git(*args):
                return subprocess.run(("/usr/bin/git", "-C", str(root), *args), env=env, check=True,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout
            git("init", "-q")
            for name in (entry._ENTRY, "poc_operator_historical_bootstrap.py"):
                (ci / name).write_bytes(b"pass\n")
            git("add", "scripts/ci"); git("-c", "core.hooksPath=/dev/null", "commit", "-qm", "invented")
            source = git("rev-parse", "HEAD").decode().strip()
            inventory = entry._inventory(root, source)
            self.assertEqual(inventory, {name: pin(b"pass\n") for name in (entry._ENTRY, "poc_operator_historical_bootstrap.py")})
            self.assertEqual(set(entry._closure(ci, inventory)), {Path(name).stem for name in inventory})
            for relative in ("shallow", "info/sparse-checkout", "objects/info/alternates"):
                bad = root / ".git" / relative; bad.write_bytes(b"invented\n")
                try:
                    with self.assertRaises((ValueError, OSError, subprocess.SubprocessError)): entry._inventory(root, source)
                finally: bad.unlink()
            git("config", "remote.origin.promisor", "true")
            with self.assertRaises(ValueError): entry._inventory(root, source)


class PrivateRunnerTests(PrivateFixtureTests):
    def test_only_fresh_owner_private_home_and_original_empty_env_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp); commands = temp / "_runner_file_commands"; commands.mkdir()
            path = commands / "set_env_12345678-1234-1234-1234-123456789abc"; path.touch()
            env = {"GITHUB_ENV": str(path), "HOME": "/old", "AZURE_CONFIG_DIR": "/old/azure", "OTHER": "unchanged"}
            scoped = entry._new_home(env, temp, "123")
            again = entry._new_home(env, temp, "123")
            self.assertNotEqual(scoped["HOME"], again["HOME"])
            self.assertEqual(env["HOME"], "/old"); self.assertEqual(scoped["OTHER"], "unchanged")
            for key in ("HOME", "AZURE_CONFIG_DIR"):
                self.assertEqual(stat.S_IMODE(Path(scoped[key]).stat().st_mode), 0o700)
            entry._propagate(scoped, temp)
            self.assertEqual(path.read_text(), f'HOME={scoped["HOME"]}\nAZURE_CONFIG_DIR={scoped["AZURE_CONFIG_DIR"]}\n')
            with self.assertRaises(ValueError): entry._propagate(scoped, temp)
            wrong = temp / "set_env_12345678-1234-1234-1234-123456789abc"; wrong.touch()
            with self.assertRaises(ValueError): entry._propagate(dict(scoped, GITHUB_ENV=str(wrong)), temp)
            self.assertEqual(wrong.read_bytes(), b"")
            link = commands / "set_env_22345678-1234-1234-1234-123456789abc"; link.symlink_to(wrong)
            with self.assertRaises(OSError): entry._propagate(dict(scoped, GITHUB_ENV=str(link)), temp)
            self.assertEqual(wrong.read_bytes(), b"")

    def test_wrong_native_role_refuses_before_any_source_or_directory_work(self):
        for change in ({"GITHUB_SHA": "0" * 40, "GITHUB_RUN_ID": "1", "OPERATION": "inspect"},
                       {"GITHUB_SHA": "0" * 40, "GITHUB_RUN_ID": "1", "STAGE": "PROD"},
                       {"GITHUB_SHA": "bad", "GITHUB_RUN_ID": "1"}):
            with self.subTest(change=change), patch.object(entry, "_directory") as directory:
                with self.assertRaises(ValueError): entry._root_context(change)
                directory.assert_not_called()


class FailureCategoryTests(unittest.TestCase):
    def test_only_exact_closed_bootstrap_category_forwarded(self):
        import poc_operator_historical_bootstrap as bootstrap
        for name in entry._BOOTSTRAP_FAILURE_STAGES:
            self.assertEqual(entry._failure_category("entry-bootstrap",bootstrap,bootstrap._StageFailure(name)),name)
        for error in (ValueError("fictional private error"),bootstrap._StageFailure("fictional private error"),
                      bootstrap._StageFailure({"fictional":"private"})):
            self.assertEqual(entry._failure_category("entry-bootstrap",bootstrap,error),"entry-bootstrap")
        self.assertEqual(entry._failure_category("entry-import",bootstrap,bootstrap._StageFailure("bootstrap-native")),"entry-import")


class WorkflowTests(unittest.TestCase):
    def test_exact_manual_only_fixed_source_and_full_checkout(self):
        s = _WORKFLOW.read_text()
        self.assertEqual(s.count("options: [inspect, inspect-stopped, open, close-completed-owner-window, reconcile-expired, renew-certificate, verify-linked-test, verify-linked-test-groups, inspect-historical-native-inventory]"), 1)
        self.assertIn("- cron: '47 20 * * 1'", s)
        self.assertIn("(inputs.operation != 'inspect-historical-native-inventory' || (github.event_name == 'workflow_dispatch' &&\n       inputs.target_environment == 'test' && inputs.expected_source != '' && inputs.expected_source == github.sha &&\n       inputs.window_minutes == '30' && inputs.originating_run_id == ''))", s)
        self.assertIn("fetch-depth: ${{ inputs.operation == 'inspect-historical-native-inventory' && '0' || '1' }}", s)
        self.assertIn("sparse-checkout: ${{ inputs.operation != 'inspect-historical-native-inventory' && 'scripts/ci' || '' }}", s)
        self.assertIn("persist-credentials: false", s)
        self.assertEqual(s.count("actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803"), 1)
        self.assertEqual(s.count("azure/login@a641126d1b8aa4d1fa005f4f92df94a3a4c4c906"), 1)
        self.assertEqual(s.count('cat-file blob "$GITHUB_SHA:scripts/ci/poc_operator_historical_entry.py"'), 2)
        self.assertEqual(s.count("GIT_NO_LAZY_FETCH=1 GIT_ALLOW_PROTOCOL="), 2)
        self.assertLess(s.index("/usr/bin/python3 -I -S -B - preflight"), s.index("azure/login@"))
        self.assertLess(s.index("azure/login@"), s.index("/usr/bin/python3 -I -S -B - observe"))
        self.assertIn("else\n            python3 -B -E -s scripts/ci/azure_onboarding_window.py", s)
        self.assertNotIn("inspect-current-native-inventory", s)
        self.assertEqual(s.count('test "$(command -v az)" = /usr/bin/az'), 2)
