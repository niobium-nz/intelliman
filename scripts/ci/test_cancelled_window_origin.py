"""#210. Offline GitHub evidence for an interrupted interactive operator window."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import unittest

from cancelled_window_origin import verify_origin


WORKFLOW = "actions/workflows/onboarding-operator-window.yml"
RUN = "actions/runs/123"
CLOSING = "actions/runs/124"
JOBS = RUN + "/attempts/1/jobs?per_page=100"
APPROVALS = RUN + "/approvals"
MAIN = "git/ref/heads/main"
START = datetime(2026, 12, 25, tzinfo=timezone.utc)


def origin_fixture(stage, *, reviewed=None):
    if reviewed is None:
        reviewed = stage == "PROD"
    repo = {"id": 42, "full_name": "niobium-nz/intelliman"}
    source = "a" * 40
    path = ".github/workflows/onboarding-operator-window.yml"
    title = f"Onboarding operator ({stage.lower()} / open)"
    env = dict(STAGE=stage, GITHUB_ACTOR_ID="74", GITHUB_RUN_ID="124", GITHUB_REPOSITORY=repo["full_name"],
               GITHUB_REPOSITORY_ID="42", GITHUB_REF="refs/heads/main", GITHUB_REF_PROTECTED="true",
               GITHUB_WORKFLOW_REF=f"{repo['full_name']}/{path}@refs/heads/main", GITHUB_SHA=source,
               GITHUB_WORKFLOW_SHA=source, GITHUB_RUN_ATTEMPT="1", GITHUB_EVENT_NAME="workflow_dispatch")
    cancelled = dict(run_attempt=1, head_sha=source, head_branch="main", status="completed", conclusion="cancelled")
    run = dict(cancelled, id=123, workflow_id=51, path=path, event="workflow_dispatch", name=title,
               display_title=title, repository=repo, head_repository=repo.copy(), head_commit={"id": source},
               actor={"id": 71, "type": "User"}, triggering_actor={"id": 71, "type": "User"})
    close_title = f"Onboarding operator ({stage.lower()} / close-completed-owner-window)"
    closing = dict(deepcopy(run), id=124, name=close_title, display_title=close_title, status="in_progress",
                   conclusion=None, actor={"id": 74, "type": "User"}, triggering_actor={"id": 74, "type": "User"})

    def step(number, name, begin, end, conclusion="success"):
        return dict(number=number, name=name, status="completed", conclusion=conclusion,
                    started_at=(START + timedelta(seconds=begin)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    completed_at=(START + timedelta(seconds=end)).strftime("%Y-%m-%dT%H:%M:%SZ"))

    checkout = "Run actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803"
    login = "Run azure/login@a641126d1b8aa4d1fa005f4f92df94a3a4c4c906"
    job = dict(cancelled, id=61, run_id=123, workflow_name=title,
               name="Manage only the same-environment authenticated operator window", steps=[
                   step(1, "Set up job", -10, -9),
                   step(2, checkout, -9, -7),
                   step(3, "Confirm exact source and installed hosted-operator inputs", -7, -7),
                   step(4, login, -7, 0),
                   step(5, "Inspect or manage the exact operator window", 0, 120, "cancelled"),
                   step(9, "Post " + login, 120, 121),
                   step(10, "Post " + checkout, 121, 121),
                   step(11, "Complete job", 121, 121)])
    target = {"name": stage.lower(), "id": 81 if stage == "PROD" else 82}
    approval = dict(state="approved", user={"id": 72, "type": "User"}, environments=[target.copy()])
    rules = [{"type": "branch_policy"}]
    if reviewed:
        rules.append({"type": "required_reviewers", "prevent_self_review": True,
                      "reviewers": [{"type": "User", "reviewer": {"id": 72, "type": "User"}}]})
    policy = "environments/" + stage.lower()
    return env, {
        CLOSING: closing, CLOSING + "/approvals": [deepcopy(approval)] if reviewed else [],
        policy: {**target, "protection_rules": rules, "can_admins_bypass": not reviewed,
                 "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}},
        policy + "/deployment-branch-policies": {"total_count": 1, "branch_policies": [{"type": "branch", "name": "main"}]},
        WORKFLOW: dict(id=51, path=path, state="active", name="Open or reconcile authenticated onboarding operator"),
        RUN: run, JOBS: {"total_count": 1, "jobs": [job]}, APPROVALS: [approval] if reviewed else [],
        MAIN: {"ref": "refs/heads/main", "object": {"sha": source, "type": "commit"}}}


class CancelledWindowOriginTests(unittest.TestCase):
    def setUp(self):
        self.env, self.responses = origin_fixture("PROD")

    def reject_changes(self, record, **changes):
        for key, value in changes.items():
            original = record[key]
            with self.subTest(field=key, value=value):
                record[key] = value
                try:
                    with self.assertRaises(ValueError):
                        verify_origin("PROD", "123", env=self.env, fetch=self.responses.__getitem__)
                finally:
                    record[key] = original

    def test_same_source_first_attempt_in_each_environment_returns_only_cancelled_step_interval(self):
        for stage in ("TEST", "PROD"):
            env, responses = origin_fixture(stage)
            with self.subTest(stage=stage):
                result = verify_origin(stage, "123", env=env, fetch=responses.pop)
                self.assertEqual((START, START + timedelta(minutes=2)), result)
                self.assertEqual({}, responses)

    def test_invalid_or_self_origin_refused_before_lookup(self):
        for value in (None, 123, True, "", "0", "0123", "+123", "123\n", "١٢٣", "1" * 19, "../123", "124"):
            with self.subTest(run=value), self.assertRaises(ValueError):
                verify_origin("PROD", value, env=self.env, fetch=self.fail)

    def test_trusted_dispatch_and_live_main_required(self):
        self.reject_changes(self.env, STAGE="TEST", GITHUB_RUN_ID="0124", GITHUB_REPOSITORY="fork/intelliman",
                            GITHUB_REPOSITORY_ID="43", GITHUB_REF="refs/tags/main", GITHUB_REF_PROTECTED="false",
                            GITHUB_WORKFLOW_REF="other@refs/heads/main", GITHUB_SHA="a" * 39,
                            GITHUB_WORKFLOW_SHA="b" * 40, GITHUB_RUN_ATTEMPT="2", GITHUB_EVENT_NAME="schedule")
        self.reject_changes(self.responses[WORKFLOW], id=True, state="disabled_manually", path="other.yml")
        self.reject_changes(self.responses[MAIN], ref="refs/heads/other", object=None)
        self.reject_changes(self.responses[MAIN]["object"], sha="b" * 40, type="tag")

    def test_only_terminal_interactive_open_on_exact_source_and_repository(self):
        run = self.responses[RUN]
        self.reject_changes(run, id="123", workflow_id=52, run_attempt=True, path="other.yml", event="schedule",
                            display_title="Onboarding operator (prod / renew-certificate)", head_branch="other",
                            head_sha="b" * 40, status="in_progress", conclusion="failure", actor=None)
        self.reject_changes(run, run_attempt=2, display_title="Onboarding operator (test / open)", conclusion="success",
                            name="Other", head_commit={"id": "b" * 40}, triggering_actor={"id": 101})
        for key in ("repository", "head_repository"):
            self.reject_changes(run[key], id="42", full_name="fork/intelliman")
        self.reject_changes(run["actor"], id=True)

    def test_native_review_must_be_distinct_unambiguous_and_for_the_origin_stage(self):
        approval, = self.responses[APPROVALS]
        for reviews in (None, [], [approval, approval]):
            self.reject_changes(self.responses, **{APPROVALS: reviews})
        self.reject_changes(approval, state="rejected", user=None, environments=approval["environments"] * 2)
        closing, = self.responses["actions/runs/124/approvals"]
        self.reject_changes(closing["user"], id=74)
        self.reject_changes(self.responses, **{"actions/runs/124/approvals": []})
        self.reject_changes(self.env, GITHUB_ACTOR_ID="72")
        self.reject_changes(approval["user"], id=71)
        self.reject_changes(approval["user"], id="72")
        self.reject_changes(approval["environments"][0], name="test", id=True)
        env, responses = origin_fixture("TEST")
        responses[APPROVALS] = [approval]
        with self.assertRaises(ValueError):
            verify_origin("TEST", "123", env=env, fetch=responses.__getitem__)

    def test_current_close_must_be_the_active_first_attempt_on_the_same_stage_and_source(self):
        closing = self.responses[CLOSING]
        self.reject_changes(closing, id=123, workflow_id=True, run_attempt=2, path="other.yml", event="schedule",
                            name="Onboarding operator (prod / open)", head_branch="other", head_sha="b" * 40,
                            display_title="Onboarding operator (test / close-completed-owner-window)",
                            status="completed", conclusion="cancelled", head_commit=None)
        self.reject_changes(closing["actor"], id=71)
        self.reject_changes(closing["triggering_actor"], id=71)
        for key in ("repository", "head_repository"):
            self.reject_changes(closing[key], id=True, full_name="fork/intelliman")
        closing.pop("conclusion")
        with self.assertRaises(ValueError):
            verify_origin("PROD", "123", env=self.env, fetch=self.responses.__getitem__)

    def test_only_user_actors_and_reviewers_on_both_dispatches(self):
        for path in (RUN, CLOSING):
            for key in ("actor", "triggering_actor"):
                self.reject_changes(self.responses[path][key], type="Bot")
            self.reject_changes(self.responses[path + "/approvals"][0]["user"], type="Team")
        rule = self.responses["environments/prod"]["protection_rules"][1]
        self.reject_changes(rule["reviewers"][0]["reviewer"], type=None)
        self.reject_changes(rule, reviewers=rule["reviewers"] * 2)

    def test_configured_review_rule_applies_equally_and_prod_cannot_downgrade(self):
        for stage in ("TEST", "PROD"):
            env, responses = origin_fixture(stage, reviewed=True)
            self.assertEqual((START, START + timedelta(minutes=2)),
                             verify_origin(stage, "123", env=env, fetch=responses.__getitem__))
            target = responses["environments/" + stage.lower()]
            for field, replacement in (("can_admins_bypass", True), ("id", 12345), ("name", "other")):
                current = target[field]
                target[field] = replacement
                with self.assertRaises(ValueError):
                    verify_origin(stage, "123", env=env, fetch=responses.__getitem__)
                target[field] = current
            responses[APPROVALS] = []
            with self.assertRaises(ValueError):
                verify_origin(stage, "123", env=env, fetch=responses.__getitem__)
        env, responses = origin_fixture("PROD", reviewed=False)
        with self.assertRaises(ValueError):
            verify_origin("PROD", "123", env=env, fetch=responses.__getitem__)
        rules = self.responses["environments/prod"]["protection_rules"]
        self.reject_changes(rules[1], prevent_self_review=False, reviewers=[], type="other")
        self.reject_changes(rules[1]["reviewers"][0], type="Team", reviewer={"id": 73})
        policy = self.responses["environments/prod/deployment-branch-policies"]
        self.reject_changes(policy, total_count=2, branch_policies=[])
        self.reject_changes(policy["branch_policies"][0], type="tag", name="other")

    def test_only_one_matching_cancelled_job_from_original_attempt(self):
        page = self.responses[JOBS]
        job, = page["jobs"]
        self.reject_changes(page, total_count=True, jobs=[job, job])
        self.reject_changes(page, total_count=2, jobs=[])
        self.reject_changes(job, id=False, run_id=124, run_attempt=2, name="Another job", head_branch="other",
                            workflow_name="Onboarding operator (test / open)", head_sha="b" * 40,
                            status="queued", conclusion="success")

    def test_required_steps_are_unique_ordered_and_cancelled_during_management(self):
        job, = self.responses[JOBS]["jobs"]
        steps = job["steps"]
        for step in steps[1:5]:
            self.reject_changes(job, steps=steps + [step])
            self.reject_changes(step, name="Wrong step", status="queued", conclusion="skipped", number=True)
        self.reject_changes(steps[3], number=3)
        self.reject_changes(steps[4], conclusion="success", started_at=None, completed_at="2026-12-24T23:59:59Z")
        self.reject_changes(steps[4], started_at="2026-12-25T00:00:00", completed_at="2026-12-25T00:42:01Z")


if __name__ == "__main__":
    unittest.main()
