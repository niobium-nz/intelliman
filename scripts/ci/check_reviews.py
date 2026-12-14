"""Read native Codex receipts and formal GitHub decisions for one Intelliman PR."""

import argparse
import json
import re
import subprocess

REPO = "repos/niobium-nz/intelliman"
BOT = "chatgpt-codex-connector[bot]"
MARKER = re.compile(r"<!-- codex-review-state:v1 (.*?) -->")


def api(path, *options):
    return subprocess.check_output(["gh", "api", f"{REPO}/{path}", *options], text=True)


def entries(path):
    result = api(path, "--paginate", "--jq", ".[] | @json")
    return [json.loads(line) for line in result.splitlines()]


def native_reviews(comments, head):
    summaries = [
        comment for comment in comments
        if comment["user"]["login"] == BOT and comment["user"]["type"] == "Bot"
        and comment["body"].startswith("<!-- codex-pull-request-review-summary -->")
    ]
    if not summaries:
        return ["No native Codex review summary"]
    latest = max(summaries, key=lambda c: c["updated_at"])
    marker = MARKER.search(latest["body"])
    if not marker:
        return ["Unrecognized native review summary. Inspect the GitHub comment."]
    state = json.loads(marker[1])
    pending = []
    for name in ("code_review", "security_review"):
        review = state.get(name) or {}
        if review.get("commit_sha") != head or review.get("status") != "completed":
            pending.append(f"{name} has no completed receipt on this head")
        elif review.get("has_unresolved_findings"):
            pending.append(f"{name} has unresolved findings")
    return pending


def formal_reviews(reviews, head, author):
    # GitHub returns reviews in chronological order. Comments are not decisions.
    decisions = {}
    for review in reviews:
        login = review["user"]["login"]
        if login == author or review["user"]["type"] != "User":
            continue
        if review["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            decisions[login] = (review["state"], review["commit_id"])
    approvals = [login for login, decision in decisions.items() if decision == ("APPROVED", head)]
    objections = [login for login, (state, _) in decisions.items() if state == "CHANGES_REQUESTED"]
    return approvals, objections


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pr", type=int)
    args = parser.parse_args()
    path = f"pulls/{args.pr}"
    pr = json.loads(api(path))
    head = pr["head"]["sha"]
    print(f'{pr["html_url"]} at {head}, base {pr["base"]["sha"]}')
    pending = native_reviews(entries(f"issues/{args.pr}/comments"), head)
    approvals, objections = formal_reviews(entries(f"{path}/reviews"), head, pr["user"]["login"])
    print("Current formal approvals:", ", ".join(approvals) or "none")
    if not approvals:
        pending.append("Independent approval needed")
    if objections:
        pending.append("Changes requested by " + ", ".join(objections))
    if json.loads(api(path))["head"]["sha"] != head:
        pending.append("Head changed during inspection. Repeat the check.")
    if pending:
        raise SystemExit("\n".join(pending))
    print("Receipts and approval found. Verify reviewer eligibility, findings, CI, threads and merge tree separately.")


if __name__ == "__main__":
    main()
