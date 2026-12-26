import json
import unittest

from check_reviews import BOT, REVIEWER, formal_reviews, independent_review, native_reviews


def summary(sha="head", login=BOT, security="completed", unresolved=False):
    state = {
        "code_review": {"status": "completed", "commit_sha": sha, "has_unresolved_findings": unresolved},
        "security_review": {"status": security, "commit_sha": sha, "has_unresolved_findings": None},
    }
    return {
        "user": {"login": login, "type": "Bot"},
        "updated_at": "2026-12-14T00:00:00Z",
        "body": "<!-- codex-pull-request-review-summary -->\n"
                f"<!-- codex-review-state:v1 {json.dumps(state)} -->",
    }


def review(state, sha="head", login="reviewer"):
    return {"user": {"login": login, "type": "User"}, "commit_id": sha, "state": state}


class ReviewTests(unittest.TestCase):
    def test_requires_native_code_and_security_on_current_head(self):
        self.assertEqual(native_reviews([summary()], "head"), [])
        for comments in ([], [summary("old")], [summary(login="other")],
                         [summary(security="pending")], [summary(unresolved=True)]):
            self.assertTrue(native_reviews(comments, "head"))

    def test_stale_author_and_dismissed_reviews_do_not_count(self):
        for reviews in ([review("APPROVED", "old")], [review("APPROVED", login="author")],
                        [review("APPROVED"), review("DISMISSED")], [review("COMMENTED")]):
            self.assertEqual(formal_reviews(reviews, "head", "author"), ([], []))

    def test_latest_decision_survives_comments_and_keeps_other_objections(self):
        reviews = [review("CHANGES_REQUESTED"), review("APPROVED"), review("COMMENTED"),
                   review("CHANGES_REQUESTED", login="second")]
        self.assertEqual(formal_reviews(reviews, "head", "author"), (["reviewer"], ["second"]))


    def test_exact_independent_designated_review_accepts_actual_model_and_both_checks(self):
        head="a"*40
        meta={"head_sha":head,"model":"gpt-6.2-astra","reasoning_effort":"ultra",
              "code_review":"pass","security_review":"pass","review_depth":"exhaustive","unresolved_findings":0}
        def approval(values=None, **overrides):
            row=review("APPROVED",head,REVIEWER)
            row["body"]="Independent substantive review.\n<!-- intelliman-independent-review:v1 "+json.dumps(meta if values is None else values)+" -->"
            row.update(overrides);return row
        self.assertEqual(meta,independent_review([approval()],head,"author"))
        for changed in ({"head_sha":"b"*40},{"model":"unknown"},{"reasoning_effort":None},
                        {"security_review":"pending"},{"review_depth":"quick"},{"unresolved_findings":True},{"unresolved_findings":1}):
            self.assertIsNone(independent_review([approval({**meta,**changed})],head,"author"))
        for state in ("DISMISSED","CHANGES_REQUESTED"):
            self.assertIsNone(independent_review([approval(),review(state,head,REVIEWER)],head,"author"))
        self.assertIsNone(independent_review([approval(body="native bot summary")],head,"author"))
        self.assertIsNone(independent_review([approval(commit_id="b"*40)],head,"author"))
        self.assertIsNone(independent_review([approval(user={"login":"other","type":"User"})],head,"author"))
        self.assertIsNone(independent_review([approval()],head,REVIEWER))
        self.assertIsNone(independent_review([approval(body=approval()["body"]*2)],head,"author"))
