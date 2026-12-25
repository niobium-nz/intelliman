"""Admission regressions for post-main/feature CI metadata reads."""
import unittest

from ci_inventory_receipt import REPOSITORY, VERIFY_PATH, validate


class CiInventoryReceiptTests(unittest.TestCase):
    def setUp(self):
        self.args = dict(repository=REPOSITORY, run="12345", attempt="2",
                         head="a"*40, branch="main",
                         trusted_main="a"*40, current_main="a"*40)
        self.receipt = dict(repository=dict(full_name=REPOSITORY),
                            head_repository=dict(full_name=REPOSITORY),
                            id=12345, run_attempt=2, path=VERIFY_PATH,
                            event="push", head_branch="main", head_sha="a"*40,
                            status="completed", conclusion="success")

    def test_current_main_success(self):
        self.assertEqual(validate(self.receipt, **self.args), "main")

    def test_checked_pin_dispatch_requires_both_successful_exact_main_profiles(self):
        receipt = dict(self.receipt, event="repository_dispatch")
        jobs = {"total_count": 2, "jobs": [
            {"name": name, "run_id": 12345, "run_attempt": 2, "head_sha": "a" * 40,
             "status": "completed", "conclusion": "success"}
            for name in ("Verify Intelliman", "Verify signed optional adapter graph")]}
        self.assertEqual(validate(receipt, **self.args, event="repository_dispatch", jobs=jobs), "main")
        for field, value in (("conclusion", "skipped"), ("run_attempt", 1), ("head_sha", "b" * 40),
                             ("run_id", 54321), ("name", "Verify signed optional adapter graph")):
            changed = dict(jobs, jobs=[dict(jobs["jobs"][0], **{field: value}), jobs["jobs"][1]])
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate(receipt, **self.args, event="repository_dispatch", jobs=changed)
        with self.assertRaises(ValueError):
            validate(receipt, **self.args, event="repository_dispatch")
        with self.assertRaises(ValueError):
            validate(dict(receipt, head_branch="feature/test"), **dict(self.args, branch="feature/test"),
                     event="repository_dispatch", jobs=jobs)

    def test_feature_receipt_uses_current_trusted_main(self):
        args = dict(self.args, head="b"*40, branch="feature/example")
        receipt = dict(self.receipt, head_sha="b"*40, head_branch="feature/example")
        self.assertEqual(validate(receipt, **args), "feature")

    def test_main_receipt_cannot_substitute_an_old_head(self):
        args = dict(self.args, head="b"*40)
        with self.assertRaises(ValueError):
            validate(dict(self.receipt, head_sha=args["head"]), **args)

    def test_trusted_main_must_remain_current(self):
        for branch, head in (("main", "a"*40), ("feature/example", "b"*40)):
            with self.subTest(branch=branch), self.assertRaises(ValueError):
                validate(dict(self.receipt, head_branch=branch, head_sha=head),
                         **dict(self.args, branch=branch, head=head, current_main="c"*40))

    def test_branch_must_be_main_or_feature(self):
        for branch in ("develop", "feature/", "feature", "draft/example"):
            with self.subTest(branch=branch), self.assertRaises(ValueError):
                validate(dict(self.receipt, head_branch=branch), **dict(self.args, branch=branch))

    def test_context_fields_must_be_exact_and_safe(self):
        for key, value in [("repository", "fork/intelliman"), ("run", "0"),
                           ("run", "../123"), ("attempt", "02"),
                           ("attempt", "2\n"), ("head", "a"*40+"\n"),
                           ("trusted_main", "b"*40), ("current_main", None),
                           ("branch", None)]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                validate(self.receipt, **dict(self.args, **{key: value}))

    def test_no_fork_failed_wrong_workflow_or_attempt_receipt(self):
        for key, value in [("repository", {"full_name": "fork/intelliman"}),
                           ("head_repository", {"full_name": "fork/intelliman"}),
                           ("head_repository", None), ("id", 54321), ("id", "12345"),
                           ("run_attempt", 1), ("run_attempt", True),
                           ("path", ".github/workflows/server-image.yml"),
                           ("event", "pull_request"), ("head_branch", "feature/example"),
                           ("head_sha", "b"*40), ("status", "in_progress"),
                           ("conclusion", "failure"), ("conclusion", "cancelled"),
                           ("conclusion", "skipped")]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                validate(dict(self.receipt, **{key: value}), **self.args)
