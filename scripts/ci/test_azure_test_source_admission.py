"""Fictional native source evidence checks; no Azure, GitHub or credential I/O."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import unittest
from unittest.mock import Mock, patch

import azure_test_source_admission as admission


class TestCurrentProtectedSource(unittest.TestCase):
    def setUp(self):
        self.sha = "a" * 40
        self.env = {"GITHUB_REPOSITORY": admission.REPOSITORY, "GITHUB_REF": "refs/heads/main",
                    "GITHUB_REF_PROTECTED": "true", "GITHUB_SHA": self.sha,
                    "GITHUB_EVENT_NAME": "workflow_dispatch"}
        self.read = Mock(return_value={"protected": True, "commit": {"sha": self.sha}})

    def test_current_exact_protected_main_admitted(self):
        admission.verify_source(self.env, self.sha, self.read)
        self.read.assert_called_once_with()

    def test_retired_candidate_and_wrong_checkout_refuse_before_native_read(self):
        for extra in ({"GITHUB_REF_PROTECTED": "false"}, {"TEST_CANDIDATE_SHA": self.sha},
                      {"GITHUB_REF": "refs/heads/other"}, {"GITHUB_EVENT_NAME": "push"},
                      {"GITHUB_REPOSITORY": "fictional/other"}, {"GITHUB_SHA": "bad"}):
            with self.assertRaises(RuntimeError):
                admission.verify_source(self.env | extra, self.sha, self.read)
        with self.assertRaises(RuntimeError):
            admission.verify_source(self.env, "b" * 40, self.read)
        self.read.assert_not_called()

    def test_branch_protection_or_source_drift_refuses(self):
        for result in ({"protected": False, "commit": {"sha": self.sha}},
                       {"protected": True, "commit": {"sha": "b" * 40}},
                       {"protected": "true", "commit": {"sha": self.sha}}, {}):
            self.read.return_value = result
            with self.assertRaises(RuntimeError):
                admission.verify_source(self.env, self.sha, self.read)

    def test_main_uses_authenticated_exact_read_only_after_token_free_checkout(self):
        token = "fictional-do-not-log-token"
        context = self.env | {"GH_TOKEN": token, "PATH": "/fixture/bin", "HOME": "/fixture/home",
                              "UNRELATED_PRIVATE": "fictional-do-not-pass"}
        def process(argv, **kwargs):
            self.assertNotIn("GH_TOKEN", os.environ)
            self.assertTrue(kwargs["capture_output"])
            self.assertEqual(subprocess.DEVNULL, kwargs["stdin"])
            self.assertTrue(kwargs["check"])
            if argv == ["git", "rev-parse", "HEAD"]:
                self.assertNotIn("env", kwargs)
                return subprocess.CompletedProcess(argv, 0, (self.sha + "\n").encode())
            self.assertEqual(["gh", "api", "--method", "GET", f"repos/{admission.REPOSITORY}/branches/main"], argv)
            self.assertEqual({"PATH": context["PATH"], "HOME": context["HOME"], "GH_TOKEN": token,
                              "GH_PROMPT_DISABLED": "1"}, kwargs["env"])
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.read.return_value).encode())
        with (patch.dict(os.environ, context, clear=True),
              patch("azure_test_source_admission.subprocess.run", side_effect=process) as invoke,
              redirect_stdout(io.StringIO()) as stdout):
            admission.main()
        self.assertEqual(2, invoke.call_count)
        self.assertEqual("PASS - exact current protected source before TEST sign-in.\n", stdout.getvalue())
        self.assertNotIn(token, stdout.getvalue())

    def test_cli_entrypoint_sanitizes_process_errors_and_refuses_before_signin(self):
        token = "fictional-do-not-log-token"
        context = self.env | {"GH_TOKEN": token, "PATH": "/fixture/bin", "HOME": "/fixture/home"}
        script = Path(admission.__file__)
        for failing in ("git", "gh"):
            def process(argv, **kwargs):
                if argv[0] == failing:
                    raise subprocess.CalledProcessError(1, argv, output=b"fictional-private-output",
                                                        stderr=b"fictional-private-error")
                return subprocess.CompletedProcess(argv, 0, (self.sha + "\n").encode())
            with (patch.dict(os.environ, context, clear=True),
                  patch("subprocess.run", side_effect=process) as invoke,
                  redirect_stdout(io.StringIO()) as stdout, self.assertRaises(SystemExit) as caught):
                runpy.run_path(str(script), run_name="__main__")
            self.assertEqual("STOP - current protected TEST source not verified. No Azure sign-in attempted.", str(caught.exception))
            self.assertEqual(1 if failing == "git" else 2, invoke.call_count)
            self.assertEqual("", stdout.getvalue())

    def test_shared_workflow_orders_native_read_before_oidc_for_every_service_operation(self):
        workflow=(Path(__file__).resolve().parents[2]/".github/workflows/azure-test-services.yml").read_text()
        services=workflow.split("\n  services:\n",1)[1].split("\n  candidate:\n",1)[0]
        check=services.split("- name: Verify current protected main before TEST sign-in",1)[1]
        preflight=check.split("- name: Sign in to TEST with GitHub OIDC",1)[0]
        self.assertIn("GH_TOKEN: ${{ github.token }}",preflight)
        self.assertIn("azure_test_source_admission.py",preflight)
        self.assertNotIn("if:",preflight)
        self.assertNotIn("secrets.",preflight)
        self.assertLess(services.index("azure_test_source_admission.py"),services.index("uses: azure/login@"))
