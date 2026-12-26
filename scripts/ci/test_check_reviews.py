import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch
import check_reviews

from check_reviews import BOT, REVIEWER, formal_reviews, independent_review, native_reviews, native_objections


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
    return {"user": {"login": login, "type": "User"}, "commit_id": sha, "state": state, "id": 101}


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
        head="a"*40; base="b"*40
        meta={"head_sha":head,"base_sha":base,"merge_base_sha":base,"known_findings_reconciled":True,"reconciled_review_ids":[],"model":"gpt-6.2-astra","reasoning_effort":"ultra",
              "code_review":"pass","security_review":"pass","review_depth":"exhaustive","unresolved_findings":0}
        def approval(values=None, **overrides):
            row=review("APPROVED",head,REVIEWER)
            row["body"]="Independent substantive review.\n<!-- intelliman-independent-review:v1 "+json.dumps(meta if values is None else values)+" -->"
            row.update(overrides);return row
        self.assertEqual(meta,independent_review([approval()],head,base,base,"author"))
        for changed in ({"head_sha":"b"*40},{"base_sha":"c"*40},{"merge_base_sha":"c"*40},{"known_findings_reconciled":False},{"model":"unknown"},{"reasoning_effort":None},
                        {"security_review":"pending"},{"review_depth":"quick"},{"unresolved_findings":True},{"unresolved_findings":1}):
            self.assertIsNone(independent_review([approval({**meta,**changed})],head,base,base,"author"))
        for state in ("DISMISSED","CHANGES_REQUESTED"):
            self.assertIsNone(independent_review([approval(),review(state,head,REVIEWER)],head,base,base,"author"))
        self.assertIsNone(independent_review([approval(body="native bot summary")],head,base,base,"author"))
        self.assertIsNone(independent_review([approval(commit_id="b"*40)],head,base,base,"author"))
        self.assertIsNone(independent_review([approval(user={"login":"other","type":"User"})],head,base,base,"author"))
        self.assertIsNone(independent_review([approval()],head,base,base,REVIEWER))
        self.assertIsNone(independent_review([approval(body=approval()["body"]*2)],head,base,base,"author"))


    def test_default_cli_blocks_known_objections_but_not_absent_or_stale_native_checks(self):
        head="a"*40; base="b"*40
        meta={"head_sha":head,"base_sha":base,"merge_base_sha":base,"known_findings_reconciled":True,"reconciled_review_ids":[],"model":"gpt-6.2-astra","reasoning_effort":"ultra","review_depth":"exhaustive",
              "code_review":"pass","security_review":"pass","unresolved_findings":0}
        approval=review("APPROVED",head,REVIEWER)
        approval["body"]="Exhaustive review description.\n<!-- intelliman-independent-review:v1 "+json.dumps(meta)+" -->"
        pr={"head":{"sha":head},"base":{"sha":base,"ref":"main"},"user":{"login":"author"},"html_url":"fictional"}
        unresolved=summary(head,unresolved=True)
        later=summary(head,unresolved=False);later["updated_at"]="2026-12-15T00:00:00Z"
        pending=summary(head,security="pending")
        # Known finding cannot disappear just because a subsequent check is pending.
        state={"code_review":{"status":"pending","commit_sha":head},"security_review":{"status":"pending","commit_sha":head}}
        pending["updated_at"]="2026-12-16T00:00:00Z"
        pending["body"]="<!-- codex-pull-request-review-summary -->\n<!-- codex-review-state:v1 "+json.dumps(state)+" -->"
        self.assertTrue(native_objections([unresolved,pending],head))
        self.assertFalse(native_objections([unresolved,later,pending],head))
        for comments,blocked in (([],False),([summary("c"*40,unresolved=True)],False),
                                  ([pending],False),([unresolved],True),([unresolved,pending],True),([unresolved,later,pending],False)):
            def entries(path): return [approval] if path.endswith("/reviews") else comments
            with self.subTest(blocked=blocked),patch("sys.argv",["check_reviews.py","1"]),                  patch.object(check_reviews,"api",side_effect=lambda path:json.dumps({"base_commit":{"sha":base},"merge_base_commit":{"sha":base}} if path.startswith("compare/") else pr)),patch.object(check_reviews,"entries",side_effect=entries),redirect_stdout(StringIO()):
                if blocked:
                    with self.assertRaises(SystemExit) as ctx:check_reviews.main()
                    self.assertIn("known unresolved findings",str(ctx.exception))
                else:check_reviews.main()


    def test_formal_approval_reconciles_persisted_review_objection_ledger(self):
        head,base="a"*40,"b"*40
        values={"head_sha":head,"base_sha":base,"merge_base_sha":base,"model":"gpt-6.2-astra","reasoning_effort":"ultra",
                "review_depth":"exhaustive","code_review":"pass","security_review":"pass","unresolved_findings":0,
                "known_findings_reconciled":True,"reconciled_review_ids":[101,102]}
        earlier=review("CHANGES_REQUESTED","c"*40,REVIEWER)
        draft=review("COMMENTED","d"*40,REVIEWER);draft["id"]=102;draft["body"]=check_reviews.OBJECTION+"Known draft finding"
        def approve(meta):
            row=review("APPROVED",head,REVIEWER);row["id"]=103
            row["body"]="Disposition evidence for 101,102. <!-- intelliman-independent-review:v1 "+json.dumps(meta)+" -->";return row
        self.assertEqual(values,independent_review([earlier,draft,approve(values)],head,base,base,"author"))
        self.assertIsNone(independent_review([earlier,draft,approve({**values,"reconciled_review_ids":[101]})],head,base,base,"author"))
        self.assertIsNone(independent_review([earlier,draft,approve(values)],head,"c"*40,"c"*40,"author"))
        follow=review("COMMENTED",head,REVIEWER);follow["id"]=104;follow["body"]=check_reviews.OBJECTION+"New objection"
        self.assertIsNone(independent_review([earlier,draft,approve(values),follow],head,base,base,"author"))

    def test_dismissed_prior_unmarked_review_requires_explicit_reconciliation(self):
        head,base="a"*40,"b"*40
        dismissed=review("DISMISSED","c"*40,REVIEWER)
        meta={"head_sha":head,"base_sha":base,"merge_base_sha":base,"model":"gpt-6.2-astra","reasoning_effort":"ultra",
              "review_depth":"exhaustive","code_review":"pass","security_review":"pass","unresolved_findings":0,
              "known_findings_reconciled":True,"reconciled_review_ids":[]}
        approval=review("APPROVED",head,REVIEWER);approval["id"]=102
        def body(values):return "Earlier dismissal independently reconciled. <!-- intelliman-independent-review:v1 "+json.dumps(values)+" -->"
        approval["body"]=body(meta)
        self.assertIsNone(independent_review([dismissed,approval],head,base,base,"author"))
        approval["body"]=body({**meta,"reconciled_review_ids":[101]})
        self.assertIsNotNone(independent_review([dismissed,approval],head,base,base,"author"))
        self.assertIsNone(independent_review([approval,dismissed],head,base,base,"author"))

    def test_cli_rejects_base_change_on_same_head(self):
        head,base="a"*40,"b"*40
        pr={"head":{"sha":head},"base":{"sha":base,"ref":"main"},"user":{"login":"author"},"html_url":"fictional"}
        moved={**pr,"base":{"sha":"c"*40,"ref":"main"}}
        compared={"base_commit":{"sha":base},"merge_base_commit":{"sha":base}}
        with patch("sys.argv",["check_reviews.py","1"]),patch.object(check_reviews,"api",side_effect=[json.dumps(pr),json.dumps(compared),json.dumps(moved)]),patch.object(check_reviews,"entries",return_value=[]),redirect_stdout(StringIO()):
            with self.assertRaises(SystemExit) as ctx:check_reviews.main()
            self.assertIn("base or target changed",str(ctx.exception))
