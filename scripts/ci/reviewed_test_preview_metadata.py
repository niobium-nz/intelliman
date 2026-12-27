"""Non-operative metadata-shape rehearsal for a future stopped TEST intent.

No native API, token, workflow or dispatch caller. A fixture may model the
claimed local immutable shape, historical native evidence and exact owner
attestation, but it cannot authenticate their origin, current owner
authority, prior-operation custody or current installed state. It never
authorizes use of the existing Actions-write coordinator.
"""
from dataclasses import dataclass
import hashlib
import json
import re
import zipfile

from check_reviews import formal_reviews, independent_review, native_objections, MARKER, BOT
from ci_checked_image_receipt import selected, extract, VERIFY
from intent_native_metadata_smoke import actor, exact_id, instant, repository
from stopped_test_preview_intent import (
    REPO, REQUEST, OPERATION, SHA, DIGEST, IMAGE, canonical, parse_request,
    parse_pin, matches, unique,
)

REPO_ID = 1495945697
AUTHOR, AUTHOR_ID = "niobium-nz", 202386497
REVIEWER, REVIEWER_ID = "5he11", 965517
WORKFLOW = ".github/workflows/promote-stopped-hosted-operator.yml"
VERIFY_ID = 453206429
WORKFLOW_ID = 468272315
ATTESTATION = re.compile(r"<!-- intelliman-stopped-test-preview-authority:v1 ([^\r\n]*?) -->")
MAX_ROWS = 100
MAX_BODY = 64 * 1024
MAX_ID = 10**18
CLAIMS = frozenset({"schema", "classification", "merged", "base", "reviewedHeadClaim",
                    "tree", "requestId", "requestSha256", "catalogRecordSha256", "image",
                    "operation", "targetEnvironment", "dispatchAuthorized",
                    "nativeEvidenceVerified", "installedStateVerified"})
EVIDENCE = frozenset({"associated", "pr", "merge", "compare", "reviews", "inline", "issue",
                     "permission", "threads", "ci", "jobs", "artifacts", "receipt",
                     "event", "parent", "branch"})


class Unconfirmed(ValueError):
    """Fixed refusal: no payload, token, user data or diagnostic path leaks."""


def require(ok):
    if not ok:
        raise Unconfirmed("Stopped TEST preview metadata fixture unconfirmed.")


def positive_id(value):
    require(type(value) is int and 0 < value < MAX_ID)
    return value


def hash_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def request_blob(raw):
    # The repository's advertised Git object IDs are forty hex characters.
    # SHA-1 here is a Git object identity check; the request is separately
    # bound with SHA-256. It is not a signature or authority.
    require(isinstance(raw, bytes) and 0 < len(raw) <= 2048)
    return hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()


@dataclass(frozen=True)
class GrantFixture:
    """Fictional expectation of a future trusted native owner-grant record.

    This is not a proof or a usable grant. Only a later independently
    reviewed native caller could derive an actual record from an authorized
    protected policy and authenticate the eligible attestor and revocation
    state. Supplying this dataclass or writing a marker grants nothing.
    """
    policy_commit: str
    policy_sha256: str
    version: int
    attestor_id: int = REVIEWER_ID


def checked_shape(shape, raw, pin):
    require(isinstance(shape, dict) and set(shape) == CLAIMS
            and type(shape["schema"]) is int and shape["schema"] == 1
            and shape["classification"] == "local-preview-source-shape-only"
            and shape["dispatchAuthorized"] is False and shape["nativeEvidenceVerified"] is False
            and shape["installedStateVerified"] is False
            and shape["operation"] == OPERATION and shape["targetEnvironment"] == "test"
            and all(matches(SHA, shape[k]) for k in ("merged", "base", "reviewedHeadClaim", "tree"))
            and len({shape["merged"], shape["base"], shape["reviewedHeadClaim"]}) == 3
            and all(matches(DIGEST, shape[k]) for k in ("requestId", "requestSha256", "catalogRecordSha256"))
            and matches(IMAGE, shape["image"]))
    request = parse_request(raw)
    record = parse_pin(pin)
    require(request["sourceBeforeIntent"] == shape["base"]
            and request["requestId"] == shape["requestId"]
            and hash_bytes(raw) == shape["requestSha256"]
            and hash_bytes(pin) == shape["catalogRecordSha256"] == request["catalogRecordSha256"]
            and request["image"] == record["image"] == shape["image"])
    return request_blob(raw)


def bounded_rows(value):
    # A future native transport must independently reject pagination or
    # obtain the complete bounded inventory. A list supplied here is a claim.
    require(isinstance(value, list) and len(value) <= MAX_ROWS
            and all(isinstance(x, dict) for x in value))
    return value


def check_file(rows, blob):
    rows = bounded_rows(rows)
    require(len(rows) == 1)
    item = rows[0]
    require(item.get("filename") == REQUEST and item.get("sha") == blob
            and item.get("status") in ("added", "modified")
            and "previous_filename" not in item)
    return item["status"]


def pr_identity(pr, shape):
    positive_id(pr["number"]); positive_id(pr["id"])
    require(isinstance(pr.get("node_id"), str)
            and re.fullmatch(r"[A-Za-z0-9_=-]{1,128}", pr["node_id"])
            and pr.get("state") == "closed" and actor(pr.get("user"), AUTHOR, AUTHOR_ID)
            and pr["head"]["sha"] == shape["reviewedHeadClaim"]
            and repository(pr["head"]["repo"])
            and pr["base"]["ref"] == "main" and repository(pr["base"]["repo"]))
    return pr["number"], pr["id"], pr["node_id"]


def check_pr(e, shape, blob):
    pr = e["pr"]
    identity = pr_identity(pr, shape)
    require(pr.get("merged") is True and pr.get("merge_commit_sha") == shape["merged"])
    merged_at = instant(pr["merged_at"])
    # The native commit association endpoint must return exactly one
    # candidate, not select a convenient PR amid an ambiguous inventory.
    associated = bounded_rows(e["associated"])
    require(len(associated) == 1 and pr_identity(associated[0], shape) == identity)
    merged = e["merge"]
    require(merged.get("sha") == shape["merged"]
            and merged["commit"]["tree"]["sha"] == shape["tree"]
            and [p["sha"] for p in merged["parents"]] == [shape["base"]])
    status = check_file(merged["files"], blob)
    compare = e["compare"]
    # The REST PR's current live base SHA may move after merge; never use
    # it in place of the immutable squash parent and historical comparison.
    require(compare["base_commit"]["sha"] == shape["base"]
            and compare["merge_base_commit"]["sha"] == shape["base"]
            and compare.get("status") == "ahead" and exact_id(compare.get("behind_by"), 0))
    count = positive_id(compare["ahead_by"])
    require(count <= MAX_ROWS and exact_id(compare.get("total_commits"), count))
    commits = bounded_rows(compare["commits"])
    require(len(commits) == count and all(matches(SHA, x.get("sha")) for x in commits)
            and len({x["sha"] for x in commits}) == count
            and commits[-1]["sha"] == shape["reviewedHeadClaim"]
            and commits[-1]["commit"]["tree"]["sha"] == shape["tree"]
            and check_file(compare["files"], blob) == status)
    return identity, merged_at, status


def expected_attestation(grant, shape, pr_number):
    require(isinstance(grant, GrantFixture) and matches(SHA, grant.policy_commit)
            and matches(DIGEST, grant.policy_sha256) and type(grant.version) is int
            and 0 < grant.version < MAX_ID and exact_id(grant.attestor_id, REVIEWER_ID))
    return {"schema": 1, "policyCommit": grant.policy_commit,
            "policySha256": grant.policy_sha256, "policyVersion": grant.version,
            "attestorId": grant.attestor_id, "state": "active-scope-attested",
            "pr": pr_number, "base": shape["base"], "reviewedHead": shape["reviewedHeadClaim"],
            "tree": shape["tree"], "requestId": shape["requestId"],
            "requestSha256": shape["requestSha256"], "catalogRecordSha256": shape["catalogRecordSha256"],
            "image": shape["image"], "operation": OPERATION, "targetEnvironment": "test"}


def check_reviews(e, shape, grant, identity, merged_at):
    reviews = bounded_rows(e["reviews"])
    require(len({positive_id(x["id"]) for x in reviews}) == len(reviews))
    dates = []
    for r in reviews:
        require(r.get("state") in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED", "COMMENTED")
                and isinstance(r.get("body"), str) and len(r["body"].encode("utf-8")) <= MAX_BODY
                and matches(SHA, r.get("commit_id")))
        dates.append(instant(r["submitted_at"]))
        user = r["user"]
        # Narrow candidate policy. Other review identities or post-merge
        # review changes must be separately reconciled, not silently ignored.
        require(actor(user, REVIEWER, REVIEWER_ID)
                and r.get("author_association") == "COLLABORATOR")
    require(dates == sorted(dates) and all(d <= merged_at for d in dates))
    head, base = shape["reviewedHeadClaim"], shape["base"]
    require(formal_reviews(reviews, head, AUTHOR) == ([REVIEWER], []))
    review = independent_review(reviews, head, base, base, AUTHOR)
    require(review is not None)
    decisive = [r for r in reviews if r["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")]
    require(bool(decisive))
    final = decisive[-1]
    markers = ATTESTATION.findall(final["body"])
    require(len(markers) == 1)
    marker = json.loads(markers[0], object_pairs_hook=unique)
    expected = expected_attestation(grant, shape, identity[0])
    # Dict equality alone equates bool and int; compare canonical types.
    require(isinstance(marker, dict) and canonical(marker) == canonical(expected))
    require(e["permission"].get("permission") == "write"
            and actor(e["permission"].get("user"), REVIEWER, REVIEWER_ID))
    inline, discussion = bounded_rows(e["inline"]), bounded_rows(e["issue"])
    # Strict first-lane policy: uncertain inline/discussion objections
    # remain a hold. A future reviewed extension may admit separately
    # reconciled resolved threads instead of weakening this condition.
    require(inline == [])
    require(len({positive_id(c["id"]) for c in discussion}) == len(discussion))
    for c in discussion:
        user, body = c.get("user"), c.get("body")
        require(isinstance(user, dict) and user.get("login") == BOT and user.get("type") == "Bot"
                and isinstance(body, str) and len(body.encode("utf-8")) <= MAX_BODY
                and body.startswith("<!-- codex-pull-request-review-summary -->"))
        instant(c["updated_at"])
        states = MARKER.findall(body)
        require(len(states) == 1 and isinstance(json.loads(states[0], object_pairs_hook=unique), dict))
    require(native_objections(discussion, head) == [])
    envelope = e["threads"]
    require(isinstance(envelope, dict) and envelope.get("errors", []) == []
            and type(envelope.get("errors", [])) is list)
    repo = envelope["data"]["repository"]
    pr = repo["pullRequest"]
    threads = pr["reviewThreads"]
    require(repo.get("nameWithOwner") == REPO and exact_id(repo.get("databaseId"), REPO_ID)
            and pr.get("id") == identity[2] and exact_id(pr.get("number"), identity[0])
            and pr.get("merged") is True and pr["mergeCommit"]["oid"] == shape["merged"]
            and exact_id(threads.get("totalCount"), 0)
            and threads["pageInfo"]["hasNextPage"] is False and threads.get("nodes") == [])
    return final["id"], hash_bytes(canonical({"reviews": reviews, "inline": inline,
                                               "issue": discussion, "threads": envelope,
                                               "permission": e["permission"]}))


def check_origin(e, shape, merged_at):
    source = shape["merged"]
    branch = e["branch"]
    require(branch.get("name") == "main" and branch.get("protected") is True
            and branch["commit"]["sha"] == source)
    event, ci, parent = e["event"], e["ci"], e["parent"]
    origin, parent_id = positive_id(ci["id"]), positive_id(parent["id"])
    require(origin != parent_id and event.get("action") == "completed"
            and repository(event.get("repository")) and exact_id(event["workflow"].get("id"), VERIFY_ID)
            and event["workflow"].get("path") == VERIFY)
    triggered = event["workflow_run"]
    require(exact_id(triggered.get("id"), origin) and exact_id(triggered.get("run_attempt"), 1)
            and exact_id(triggered.get("workflow_id"), VERIFY_ID)
            and triggered.get("event") == "push" and triggered.get("head_branch") == "main"
            and triggered.get("head_sha") == source and triggered.get("path") == VERIFY
            and triggered.get("status") == "completed" and triggered.get("conclusion") == "success"
            and repository(triggered.get("repository")) and repository(triggered.get("head_repository")))
    require(exact_id(parent.get("run_attempt"), 1) and parent.get("event") == "workflow_run"
            and parent.get("head_branch") == "main" and parent.get("head_sha") == source
            and parent.get("path") == WORKFLOW and exact_id(parent.get("workflow_id"), WORKFLOW_ID)
            and parent.get("status") == "in_progress"
            and parent.get("conclusion") is None and repository(parent.get("repository"))
            and repository(parent.get("head_repository")))
    require(repository(ci.get("repository")) and repository(ci.get("head_repository"))
            and exact_id(ci.get("workflow_id"), VERIFY_ID)
            and merged_at <= instant(ci["created_at"]) <= instant(ci["updated_at"])
            <= instant(parent["created_at"]))
    custody = selected(ci, e["jobs"], e["artifacts"], source=source, run=origin, event="push")
    return origin, parent_id, custody


def check_metadata(shape, raw, pin, grant, evidence):
    """Fixture predicates before the singular derived CI receipt download."""
    require(isinstance(evidence, dict) and set(evidence) == EVIDENCE - {"receipt"})
    blob = checked_shape(shape, raw, pin)
    identity, merged_at, status = check_pr(evidence, shape, blob)
    review_id, ledger_hash = check_reviews(evidence, shape, grant, identity, merged_at)
    origin, parent, custody = check_origin(evidence, shape, merged_at)
    return blob, identity, status, review_id, ledger_hash, origin, parent, custody


def rehearse(shape, raw, pin, grant, evidence):
    """Validate a synthetic proof shape, with every authority flag false."""
    try:
        require(isinstance(evidence, dict) and set(evidence) == EVIDENCE)
        facts = {k: v for k, v in evidence.items() if k != "receipt"}
        blob, identity, status, review_id, ledger_hash, origin, parent, custody = check_metadata(
            shape, raw, pin, grant, facts)
        receipt = extract(evidence["receipt"], custody, source=shape["merged"], run=origin, event="push")
        fingerprint = hash_bytes(canonical({
            "shape": shape, "requestBlob": blob, "status": status, "pr": list(identity),
            "mergedAt": evidence["pr"]["merged_at"], "review": review_id, "ledgerSha256": ledger_hash,
            "grant": expected_attestation(grant, shape, identity[0]), "originCI": origin,
            "parent": parent, "selectedCiCustody": custody, "receipt": receipt}))
        return {"schema": 1, "classification": "stopped-test-preview-native-metadata-fixture-only",
                "proofSha256": fingerprint, "fixtureShapeVerified": True,
                "source": shape["merged"], "pr": identity[0], "review": review_id,
                "originCI": origin, "ciArtifactId": positive_id(custody["artifact_id"]),
                "parentRun": parent, "requestSha256": shape["requestSha256"],
                "recordSha256": shape["catalogRecordSha256"], "image": shape["image"],
                "nativeTransportVerified": False, "operationAuthorityVerified": False,
                "priorAttemptCustodyVerified": False, "installedStateVerified": False,
                "dispatchAuthorized": False}
    except (ValueError, TypeError, KeyError, AttributeError, RuntimeError, OSError,
            IndexError, RecursionError, zipfile.BadZipFile):
        raise Unconfirmed("Stopped TEST preview metadata fixture unconfirmed.") from None


def confirm_same(first, second):
    """Two matching claims are still claims; refuse changed material proof."""
    for proof in (first, second):
        require(isinstance(proof, dict) and set(proof) == {
            "schema", "classification", "proofSha256", "fixtureShapeVerified",
            "source", "pr", "review", "originCI", "ciArtifactId", "parentRun", "requestSha256", "recordSha256", "image",
            "nativeTransportVerified", "operationAuthorityVerified",
            "priorAttemptCustodyVerified", "installedStateVerified", "dispatchAuthorized"}
            and type(proof["schema"]) is int and proof["schema"] == 1
            and proof["classification"] == "stopped-test-preview-native-metadata-fixture-only"
            and proof["fixtureShapeVerified"] is True and matches(DIGEST, proof["proofSha256"])
            and matches(SHA,proof["source"]) and matches(IMAGE,proof["image"])
            and all(matches(DIGEST,proof[k]) for k in ("requestSha256","recordSha256"))
            and all(type(proof[k]) is int and 0<proof[k]<MAX_ID for k in ("pr","review","originCI","ciArtifactId","parentRun"))
            and proof["originCI"] != proof["parentRun"]
            and all(proof[k] is False for k in ("nativeTransportVerified", "operationAuthorityVerified",
                    "priorAttemptCustodyVerified", "installedStateVerified", "dispatchAuthorized")))
    require(first == second)
    return dict(second)
