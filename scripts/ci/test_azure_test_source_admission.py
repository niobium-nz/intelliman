"""Fictional native source evidence checks; no Azure, GitHub or credential I/O."""
import unittest
from pathlib import Path
from unittest.mock import Mock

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
