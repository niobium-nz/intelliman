"""Read the independently assigned 5he11 agent review for the exact current PR head."""

import argparse
import json
import re
import subprocess

REPO = "repos/niobium-nz/intelliman"
BOT = "chatgpt-codex-connector[bot]"
MARKER = re.compile(r"<!-- codex-review-state:v1 (.*?) -->")
INDEPENDENT = re.compile(r"<!-- intelliman-independent-review:v1 ([^\r\n]*?) -->")
REVIEWER = "5he11"
EFFORTS = {"low", "medium", "high", "xhigh", "max", "ultra", "persistent"}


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



def native_objections(comments, head):
    """Known current-head unresolved findings still matter even when native
    execution is optional. A pending/absent flag cannot clear a known finding.
    """
    state = {}
    for comment in sorted(comments, key=lambda item:item.get("updated_at", "")):
        user = comment.get("user") or {}
        body = comment.get("body")
        if user.get("login") != BOT or user.get("type") != "Bot" or not isinstance(body, str) or not body.startswith("<!-- codex-pull-request-review-summary -->"):
            continue
        marker = MARKER.search(body)
        if not marker:
            continue
        try:
            value = json.loads(marker[1])
        except (ValueError, TypeError):
            continue
        if not isinstance(value,dict):
            continue
        for name in ("code_review","security_review"):
            item = value.get(name)
            if not isinstance(item,dict) or item.get("commit_sha") != head:
                continue
            if item.get("has_unresolved_findings") is True:
                state[name] = True
            elif item.get("status") == "completed" and item.get("has_unresolved_findings") is False:
                state[name] = False
    return [f"{name} has known unresolved findings on this head" for name, unresolved in state.items() if unresolved]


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



def independent_review(reviews, head, author):
    """Read the genuine designated account's latest exact decisive review body.

    The text declares execution metadata; the independently assigned reviewer
    and GitHub account verification establish authority, not the marker alone.
    """
    if not isinstance(head, str) or not re.fullmatch(r"[a-f0-9]{40}", head) or author == REVIEWER:
        return None
    decision = None
    for review in reviews:
        user = review.get("user") or {}
        if user.get("login") == REVIEWER and user.get("type") == "User" and review.get("state") in (
                "APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            decision = review
    if decision is None or decision.get("state") != "APPROVED" or decision.get("commit_id") != head:
        return None
    body = decision.get("body")
    if not isinstance(body, str):
        return None
    markers = INDEPENDENT.findall(body)
    if len(markers) != 1:
        return None
    def unique(pairs):
        values = {}
        for key, value in pairs:
            if key in values:
                raise ValueError("Duplicate review metadata")
            values[key] = value
        return values
    try:
        meta = json.loads(markers[0], object_pairs_hook=unique)
    except (ValueError, TypeError):
        return None
    if not (isinstance(meta, dict) and set(meta) == {"head_sha", "model", "reasoning_effort", "code_review",
                "security_review", "unresolved_findings", "review_depth"}
            and meta["head_sha"] == head and isinstance(meta["model"], str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{1,79}", meta["model"])
            and meta["model"].lower() not in {"unknown", "default", "unspecified"}
            and isinstance(meta["reasoning_effort"], str) and meta["reasoning_effort"] in EFFORTS
            and meta["review_depth"] == "exhaustive" and meta["code_review"] == "pass" and meta["security_review"] == "pass"
            and type(meta["unresolved_findings"]) is int and meta["unresolved_findings"] == 0):
        return None
    return meta


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pr", type=int)
    parser.add_argument("--supplementary-native", action="store_true", help="Report optional native review evidence")
    args = parser.parse_args()
    path = f"pulls/{args.pr}"
    pr = json.loads(api(path))
    head = pr["head"]["sha"]
    print(f'{pr["html_url"]} at {head}, base {pr["base"]["sha"]}')
    reviews = entries(f"{path}/reviews")
    comments = entries(f"issues/{args.pr}/comments")
    pending = native_objections(comments, head)
    approvals, objections = formal_reviews(reviews, head, pr["user"]["login"])
    evidence = independent_review(reviews, head, pr["user"]["login"])
    if args.supplementary_native:
        native = native_reviews(comments, head)
        print("Supplementary native review:", "; ".join(native) or "completed")
    print("Current formal approvals:", ", ".join(approvals) or "none")
    if REVIEWER not in approvals or evidence is None:
        pending.append("Independent current-head 5he11 approval with actual model/effort and resolved exhaustive code/security review needed")
    else:
        print("Independent agent review model:", evidence["model"], "reasoning effort:", evidence["reasoning_effort"])
    if objections:
        pending.append("Changes requested by " + ", ".join(objections))
    if json.loads(api(path))["head"]["sha"] != head:
        pending.append("Head changed during inspection. Repeat the check.")
    if pending:
        raise SystemExit("\n".join(pending))
    print("Independent review receipt and formal approval found. Verify actual separate reviewer, eligibility, all findings, CI, threads and merge tree separately.")


if __name__ == "__main__":
    main()
