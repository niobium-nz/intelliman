"""Scheduled and explicit native health admission remains exact TEST-only."""
import unittest

from azure_native_edge_health import checked_context


class NativeHealthWorkflowContextTests(unittest.TestCase):
    def test_scheduled_and_manual_are_same_fixed_scope(self):
        for event in ("schedule", "workflow_dispatch"):
            env = {"GITHUB_REPOSITORY": "niobium-nz/intelliman", "GITHUB_REF": "refs/heads/main",
                   "GITHUB_REF_PROTECTED": "true", "GITHUB_EVENT_NAME": event,
                   "GITHUB_RUN_ATTEMPT": "1", "STAGE": "PROD"}
            self.assertEqual(checked_context(env), "TEST")

    def test_wrong_or_replayed_context_refused(self):
        env = {"GITHUB_REPOSITORY": "niobium-nz/intelliman", "GITHUB_REF": "refs/heads/main",
               "GITHUB_REF_PROTECTED": "true", "GITHUB_EVENT_NAME": "schedule", "GITHUB_RUN_ATTEMPT": "1"}
        for key, value in (("GITHUB_REPOSITORY", "fork/intelliman"), ("GITHUB_REF", "refs/heads/feature/test"),
                           ("GITHUB_REF_PROTECTED", "false"), ("GITHUB_EVENT_NAME", "pull_request"),
                           ("GITHUB_RUN_ATTEMPT", "2")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                checked_context(dict(env, **{key: value}))
