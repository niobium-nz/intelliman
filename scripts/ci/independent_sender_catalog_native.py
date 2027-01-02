"""Fixed prospective catalog-only native actor/source/approval scope.

The original management-only native caller is an immutable historical recovery
source dependency. Do not change it or its original receipt pins for this new
role. Reuse only its original fixed read-only validators, not that old operation.
"""
import base64
import hashlib

from azure_test_source_admission import verify_branch
from independent_sender_native_caller import (_require, _remaining, _same_repo, _id, _digest,
    _WORKFLOW, _WORKFLOW_NAME, _JOB, _STEPS as _ORIGINAL_STEPS)
import independent_sender_catalog_transport as transport

_STEPS=(*_ORIGINAL_STEPS[:2],"Collect independent TEST sender catalog readback")


def _native(expected, token, deadline, *, prelogin=False):
    # Separate fixed catalog-only path. No modification, fallback or new
    # execution in the original management-only historical dependency.
    _require(type(prelogin) is bool)
    catalog_actor=(expected.actor_id,expected.actor_login)
    def get(path):
        _remaining(deadline)
        return transport._native_metadata(path, token, deadline)
    repo = get("")
    _require(_same_repo(repo) and repo.get("default_branch") == "main")
    branch = get("/branches/main")
    verify_branch(expected.source_commit, branch)
    _require(branch.get("name") == "main")
    blob = get("/contents/" + _WORKFLOW + "?ref=" + expected.source_commit)
    _require(type(blob) is dict and blob.get("type") == "file" and blob.get("path") == _WORKFLOW
             and blob.get("name") == "independent-sender-native-readback.yml"
             and blob.get("sha") == expected.workflow_blob_sha and blob.get("encoding") == "base64"
             and type(blob.get("size")) is int and 0 < blob["size"] <= 8192 and type(blob.get("content")) is str)
    encoded = blob["content"].replace("\n", "")
    body = base64.b64decode(encoded, validate=True)
    _require(len(body) == blob["size"] and base64.b64encode(body).decode("ascii") == encoded
             and hashlib.sha1(b"blob " + str(len(body)).encode("ascii") + b"\0" + body).hexdigest() == expected.workflow_blob_sha)
    workflow = get("/actions/workflows/independent-sender-native-readback.yml")
    _require(type(workflow) is dict and _id(workflow.get("id")) and workflow["id"] == expected.workflow_id
             and workflow.get("path") == _WORKFLOW and workflow.get("name") == _WORKFLOW_NAME and workflow.get("state") == "active")
    current_run_path = f"/actions/runs/{expected.run_id}"
    run_path = current_run_path + "/attempts/1"
    def exact_run(run):
        _require(type(run) is dict and _id(run.get("id")) and run["id"] == expected.run_id
                 and _id(run.get("workflow_id")) and run["workflow_id"] == expected.workflow_id
                 and run.get("path") == _WORKFLOW and run.get("head_branch") == "main"
                 and run.get("head_sha") == expected.source_commit and run.get("event") == "workflow_dispatch"
                 and type(run.get("run_attempt")) is int and run["run_attempt"] == 1
                 and run.get("status") == "in_progress" and "conclusion" in run and run["conclusion"] is None
                 and _same_repo(run.get("repository")) and _same_repo(run.get("head_repository")))
        _require(run.get("display_title") == run.get("name") == "Independent TEST sender catalog readback"
                 and type(run.get("head_commit")) is dict and run["head_commit"].get("id")==expected.source_commit)
        for actor in (run.get("actor"), run.get("triggering_actor")):
            _require(type(actor) is dict and _id(actor.get("id")) and actor["id"] == catalog_actor[0]
                     and actor.get("login") == catalog_actor[1] and actor.get("type") == "User")
    # A historical attempt alone cannot establish the currently active run.
    # Both fixed routes must attest the same independently expected first
    # attempt, source and active context at every native fence.
    exact_run(get(current_run_path))
    exact_run(get(run_path))
    listing = get(run_path + "/jobs?per_page=100")
    _require(type(listing) is dict and type(listing.get("total_count")) is int and listing["total_count"] == 1
             and type(listing.get("jobs")) is list and len(listing["jobs"]) == 1)
    job = listing["jobs"][0]
    _require(type(job) is dict and _id(job.get("id")) and job["id"] == expected.job_id
             and _id(job.get("run_id")) and job["run_id"] == expected.run_id
             and type(job.get("run_attempt")) is int and job["run_attempt"] == 1
             and job.get("head_sha") == expected.source_commit and job.get("head_branch") == "main" and job.get("name") == _JOB
             and job.get("status") == "in_progress" and "conclusion" in job and job["conclusion"] is None
             and type(job.get("steps")) is list and 0 < len(job["steps"]) <= 32)
    steps = job["steps"]
    _require(all(type(item) is dict and type(item.get("name")) is str and _id(item.get("number")) for item in steps)
             and len({item["number"] for item in steps}) == len(steps))
    matches = [[step for step in steps if step["name"] == name] for name in _STEPS]
    _require([item["number"] for item in steps] == sorted(item["number"] for item in steps) and len(matches[0])==1)
    pre=matches[0][0]
    # The new catalog workflow independently requires the exact pinned
    # actual checkout step before its own fixed source preflight.
    checked=[step for step in steps if step["name"]=="Run actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803"]
    _require(len(checked)==1 and checked[0]["number"]<pre["number"] and checked[0].get("status")=="completed" and checked[0].get("conclusion")=="success")
    if prelogin:
        # Later pending steps may not yet have native entries; the exact
        # original workflow blob and current actual preflight are required.
        _require(pre.get("status")=="in_progress" and "conclusion" in pre and pre["conclusion"] is None
                 and [step for step in steps if step.get("status")=="in_progress"]==[pre]
                 and all(len(items)<=1 for items in matches[1:]))
        for items in matches[1:]:
            if items:_require(items[0]["number"]>pre["number"] and items[0].get("status") in ("queued","pending") and items[0].get("conclusion") is None)
        if matches[1] and matches[2]:_require(matches[1][0]["number"]<matches[2][0]["number"])
        login=matches[1][0] if matches[1] else None;current=matches[2][0] if matches[2] else None
    else:
        _require(all(len(items) == 1 for items in matches))
        login, current = matches[1][0],matches[2][0]
        _require(pre["number"] < login["number"] < current["number"]
                 and steps.index(pre) < steps.index(login) < steps.index(current)
                 and all(item.get("status") == "completed" and item.get("conclusion") == "success" for item in (pre, login))
                 and current.get("status") == "in_progress" and "conclusion" in current and current["conclusion"] is None
                 and [item for item in steps if item.get("status") == "in_progress"] == [current])
    # The new catalog route also independently re-observes the actual
    # existing protected TEST native environment policy and exact current
    # first-attempt approval rows at each fence. Never a role grant or
    # substitute for the independently retained actual owner decision.
    from cancelled_window_origin import verify_approvals
    _require(job.get("workflow_name")=="Independent TEST sender catalog readback")
    reviews=get(current_run_path+"/approvals")
    target=get("/environments/test")
    branches=get("/environments/test/deployment-branch-policies")
    def approval_fetch(path):
        _require(path in ("environments/test","environments/test/deployment-branch-policies"))
        return target if path=="environments/test" else branches
    verify_approvals("TEST",((catalog_actor[0],reviews),),approval_fetch)
    policy=_digest("catalog-native-policy",(target,branches,reviews))
    # Only exact stable public identity, not an independently qualified receipt.
    exact_run(get(current_run_path))
    final_branch = get("/branches/main")
    verify_branch(expected.source_commit, final_branch)
    _require(final_branch.get("name") == "main")
    identity=(expected.workflow_id, expected.run_id, expected.job_id, pre["number"], login["number"] if login else None, current["number"] if current else None)
    return identity+(policy,)
