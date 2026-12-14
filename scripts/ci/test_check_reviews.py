import json
import unittest

from check_reviews import BOT, formal_reviews, native_reviews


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
