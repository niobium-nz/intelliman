"""Offline validation contract for a future fixed public native metadata smoke.

No network, token, workflow or deployment caller. Supplied evidence is a
fixture/claim, not trusted GitHub transport, owner authority or current state.
An independently reviewed native caller must separately prove origin,
read-only permissions, bounded complete response paging and protected source.
"""
from dataclasses import dataclass
from datetime import datetime
import re
import zipfile

from check_reviews import formal_reviews, independent_review, native_objections
from ci_checked_image_receipt import selected, extract

REPO = "niobium-nz/intelliman"
REPO_ID = 1495945697
PR = 245
PR_NODE = "PR_kwDOWSpR4c8AAAABai7Kvw"
PR_ID = 6076418751
AUTHOR = "niobium-nz"
AUTHOR_ID = 202386497
REVIEWER = "5he11"
REVIEWER_ID = 965517
REVIEW_ID = 6520015861
BASE = "a90dce704d15caabb4cd3ce6dd0078b3855a2c11"
HEAD = "a6f1de6295820e211d5c1c32993e935f6117d791"
MERGED = "d009a79bb43b528b512846b7a0885bf2fa5583a8"
TREE = "8979e1917c379ba75a60174b5e5ed565172f0456"
PIN = "scripts/ci/catalog-release.json"
PIN_BLOB = "330aaffb60244951dbdec8b02244205d77e89c7a"
CI_RUN = 52078149034
CI_ARTIFACT = 17963213548

# These fixed historical public repository IDs are the proposed *read-only*
# sample. No method below contacts them, and no input can pick another API path.
GET_PATHS = {
    "pr": f"pulls/{PR}",
    "merge": f"commits/{MERGED}",
    "compare": f"compare/{BASE}...{HEAD}",
    "reviews": f"pulls/{PR}/reviews?per_page=100",
    "inline": f"pulls/{PR}/comments?per_page=100",
    "issue": f"issues/{PR}/comments?per_page=100",
    "permission": f"collaborators/{REVIEWER}/permission",
    "ci": f"actions/runs/{CI_RUN}/attempts/1",
    "jobs": f"actions/runs/{CI_RUN}/attempts/1/jobs?per_page=100",
    "artifacts": f"actions/runs/{CI_RUN}/artifacts?per_page=100",
    "receipt": f"actions/artifacts/{CI_ARTIFACT}/zip",
}
# Native GraphQL is a read-only query (never a mutation). This constant is
# fixed transport input; this pure module never performs it.
THREAD_QUERY = """query {
  repository(owner: "niobium-nz", name: "intelliman") {
    databaseId
    nameWithOwner
    pullRequest(number: 245) {
      id
      number
      merged
      mergeCommit { oid }
      reviewThreads(first: 100) {
        totalCount
        pageInfo { hasNextPage }
        nodes { id isResolved }
      }
    }
  }
}"""


@dataclass(frozen=True)
class ReceiptExpectation:
    artifact_id: int
    size: int
    archive_digest: str
    receipt_sha256: str


# Exact native receipt metadata already independently verified for #245.
HISTORICAL_RECEIPT = ReceiptExpectation(
    CI_ARTIFACT, 791,
    "sha256:ae96b75b9d6fe19c8940155183a8effa4353b6cd2ba842d057f6f5f7150463fe",
    "sha256:6f7a715c4c881ca0b05f1bdbbcec63f5b1132c1ab65d06990042d3a728033163",
)


class Unconfirmed(ValueError):
    """Fixed refusal for an unconfirmed local historical fixture."""


def require(ok):
    if not ok:
        raise Unconfirmed("Historical metadata fixture unconfirmed.")


def exact_id(actual, wanted):
    return type(actual) is int and actual == wanted


def actor(value, login, identifier):
    return (isinstance(value, dict) and value.get("login") == login
            and exact_id(value.get("id"), identifier) and value.get("type") == "User")


def repository(value):
    return (isinstance(value, dict) and value.get("full_name") == REPO
            and exact_id(value.get("id"), REPO_ID))


def instant(value):
    require(isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value))
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")


def exact_file(rows):
    require(isinstance(rows, list) and len(rows) == 1)
    f = rows[0]
    require(f.get("filename") == PIN and f.get("sha") == PIN_BLOB and f.get("status") == "modified")


def check_pr(evidence):
    pr = evidence["pr"]
    require(exact_id(pr.get("number"), PR) and exact_id(pr.get("id"), PR_ID)
            and pr.get("node_id") == PR_NODE and pr.get("state") == "closed"
            and pr.get("merged") is True and pr.get("merge_commit_sha") == MERGED
            and actor(pr.get("user"), AUTHOR, AUTHOR_ID))
    head, base = pr["head"], pr["base"]
    require(head.get("sha") == HEAD and repository(head.get("repo"))
            and base.get("ref") == "main" and repository(base.get("repo")))
    # The current/live PR base SHA is not authority. Use the immutable
    # squash parent and historical compare + review receipt binding below.
    merged = evidence["merge"]
    require(merged.get("sha") == MERGED and merged["commit"]["tree"]["sha"] == TREE
            and [p["sha"] for p in merged["parents"]] == [BASE])
    exact_file(merged["files"])
    compare = evidence["compare"]
    require(compare["base_commit"]["sha"] == BASE and compare["merge_base_commit"]["sha"] == BASE
            and compare.get("status") == "ahead" and exact_id(compare.get("ahead_by"), 1)
            and exact_id(compare.get("behind_by"), 0) and exact_id(compare.get("total_commits"), 1)
            and len(compare["commits"]) == 1 and compare["commits"][0]["sha"] == HEAD
            and compare["commits"][0]["commit"]["tree"]["sha"] == TREE)
    exact_file(compare["files"])
    return instant(pr["merged_at"])


def check_review_ledger(evidence, merged_at):
    # Complete list adapter requirements are separate from the fixture. This
    # fixed historical case has one formal review and zero comments/threads.
    # A changed inventory is held, even if a later record looks favorable.
    reviews = evidence["reviews"]
    require(isinstance(reviews, list) and len(reviews) == 1)
    review = reviews[0]
    require(exact_id(review.get("id"), REVIEW_ID) and review.get("state") == "APPROVED"
            and review.get("commit_id") == HEAD and actor(review.get("user"), REVIEWER, REVIEWER_ID)
            and review.get("author_association") == "COLLABORATOR"
            and instant(review["submitted_at"]) <= merged_at)
    require(evidence["inline"] == [] and evidence["issue"] == [])
    require(formal_reviews(reviews, HEAD, AUTHOR) == ([REVIEWER], []))
    require(independent_review(reviews, HEAD, BASE, BASE, AUTHOR) is not None)
    require(native_objections(evidence["issue"], HEAD) == [])


def check_reviewer_permission(evidence):
    permission = evidence["permission"]
    require(permission.get("permission") == "write" and actor(permission.get("user"), REVIEWER, REVIEWER_ID))


def check_graphql_envelope(evidence):
    response = evidence["threads"]
    require(isinstance(response, dict))
    # GraphQL errors must be absent or an actual empty list. Null,
    # false-like primitives and objects are not a verified error-free reply.
    errors = response.get("errors", [])
    require(isinstance(errors, list))
    return errors


def check_graphql_identity(evidence):
    repo = evidence["threads"]["data"]["repository"]
    require(repo.get("nameWithOwner") == REPO and exact_id(repo.get("databaseId"), REPO_ID))
    pr = repo["pullRequest"]
    require(pr.get("id") == PR_NODE and exact_id(pr.get("number"), PR) and pr.get("merged") is True
            and pr["mergeCommit"]["oid"] == MERGED)


def check_graphql_threads(evidence):
    threads = evidence["threads"]["data"]["repository"]["pullRequest"]["reviewThreads"]
    require(exact_id(threads.get("totalCount"), 0) and threads["pageInfo"]["hasNextPage"] is False
            and threads.get("nodes") == [])


def check_reviews(evidence, merged_at):
    check_review_ledger(evidence, merged_at)
    check_reviewer_permission(evidence)
    require(not check_graphql_envelope(evidence))
    check_graphql_identity(evidence)
    check_graphql_threads(evidence)


def check_ci_metadata(evidence, expectation):
    require(repository(evidence["ci"].get("repository")) and
            repository(evidence["ci"].get("head_repository")))
    verified = selected(evidence["ci"], evidence["jobs"], evidence["artifacts"],
                        source=MERGED, run=CI_RUN, event="push")
    require(verified == {"artifact_id": expectation.artifact_id,
                         "artifact_digest": expectation.archive_digest, "size": expectation.size})
    return verified


def check_ci(evidence, expectation):
    verified = check_ci_metadata(evidence, expectation)
    receipt = extract(evidence["receipt"], verified, source=MERGED, run=CI_RUN, event="push")
    require(receipt["receipt_sha256"] == expectation.receipt_sha256)
    return receipt["receipt_sha256"]


def rehearse(evidence, expectation=HISTORICAL_RECEIPT):
    """Validate supplied fixture shape; does not authenticate source or authority."""
    try:
        require(isinstance(evidence, dict) and set(evidence) == set(GET_PATHS) | {"threads"})
        require(isinstance(expectation, ReceiptExpectation) and expectation.artifact_id == CI_ARTIFACT)
        merged_at = check_pr(evidence)
        check_reviews(evidence, merged_at)
        check_ci(evidence, expectation)
    except (ValueError, TypeError, KeyError, AttributeError, RuntimeError, OSError, IndexError, RecursionError, zipfile.BadZipFile):
        raise Unconfirmed("Historical metadata fixture unconfirmed.") from None
    return {"schema": 1, "classification": "historical-metadata-fixture-only",
            "readOnlyFixtureShape": True, "nativeTransportVerified": False,
            "operationAuthorityVerified": False, "installedStateVerified": False,
            "dispatchAuthorized": False}
