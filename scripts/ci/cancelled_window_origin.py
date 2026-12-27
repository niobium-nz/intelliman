"""IM-111 / #210. Admit only a cancelled interactive open on this protected source."""
from datetime import timedelta
import re

from onboarding_window import parse_deadline

REPO = "niobium-nz/intelliman"
WORKFLOW = ".github/workflows/onboarding-operator-window.yml"
CLOSE = "close-completed-owner-window"
JOB = "Manage only the same-environment authenticated operator window"
CHECKOUT = "Run actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803"
CONFIRM = "Confirm exact source and installed hosted-operator inputs"
LOGIN = "Run azure/login@a641126d1b8aa4d1fa005f4f92df94a3a4c4c906"
MANAGE = "Inspect or manage the exact operator window"


def require(condition):
    if not condition:
        raise ValueError("Cancelled operator open provenance is unconfirmed.")


def positive(value):
    return type(value) is int and 0 < value < 10**18


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,17}", value)


def verify_origin(stage, run_id, *, env, fetch):
    """Verify the latest run, not just a superseded cancelled first attempt.

    Use the same protected source for both operations. The pinned job and
    successful setup bind the environment, branch gate and login. An older
    source, ambiguous run, or different job must wait for normal reconciliation.
    """
    source = env.get("GITHUB_SHA")
    require(stage in ("TEST", "PROD") and env.get("STAGE") == stage
            and identifier(run_id) and identifier(env.get("GITHUB_RUN_ID")) and run_id != env["GITHUB_RUN_ID"]
            and env.get("GITHUB_REPOSITORY") == REPO and identifier(env.get("GITHUB_REPOSITORY_ID"))
            and env.get("GITHUB_REF") == "refs/heads/main" and env.get("GITHUB_REF_PROTECTED") == "true"
            and env.get("GITHUB_WORKFLOW_REF") == f"{REPO}/{WORKFLOW}@refs/heads/main"
            and isinstance(source, str) and re.fullmatch("[a-f0-9]{40}", source)
            and env.get("GITHUB_WORKFLOW_SHA") == source and env.get("GITHUB_RUN_ATTEMPT") == "1"
            and env.get("GITHUB_EVENT_NAME") == "workflow_dispatch")
    workflow = fetch("actions/workflows/onboarding-operator-window.yml")
    require(isinstance(workflow, dict) and workflow.get("path") == WORKFLOW and workflow.get("state") == "active"
            and positive(workflow.get("id")))
    path = "actions/runs/" + run_id
    title = f"Onboarding operator ({stage.lower()} / open)"
    run = fetch(path)
    require(isinstance(run, dict) and positive(run.get("id")) and run["id"] == int(run_id)
            and positive(run.get("workflow_id")) and run["workflow_id"] == workflow["id"]
            and positive(run.get("run_attempt")) and run["run_attempt"] == 1 and run.get("path") == WORKFLOW
            and run.get("event") == "workflow_dispatch" and run.get("display_title") == run.get("name") == title
            and run.get("head_branch") == "main" and run.get("head_sha") == source
            and isinstance(run.get("head_commit"), dict) and run["head_commit"].get("id") == source
            and run.get("status") == "completed" and run.get("conclusion") == "cancelled")
    for repo in (run.get("repository"), run.get("head_repository")):
        require(isinstance(repo, dict) and repo.get("full_name") == REPO and positive(repo.get("id"))
                and repo["id"] == int(env["GITHUB_REPOSITORY_ID"]))
    actor = run.get("actor")
    trigger = run.get("triggering_actor")
    require(isinstance(actor, dict) and positive(actor.get("id")) and isinstance(trigger, dict)
            and positive(trigger.get("id")) and trigger["id"] == actor["id"])
    # TEST uses the main-only policy. PROD also requires distinct native
    # review. The closing job is independently gated by its own environment.
    reviews = fetch(path + "/approvals")
    require(isinstance(reviews, list) and len(reviews) == (1 if stage == "PROD" else 0))
    for review in reviews:
        require(isinstance(review, dict) and review.get("state") == "approved"
                and isinstance(review.get("user"), dict) and positive(review["user"].get("id"))
                and review["user"]["id"] != actor["id"])
        targets = review.get("environments")
        require(isinstance(targets, list) and len(targets) == 1 and isinstance(targets[0], dict)
                and targets[0].get("name") == stage.lower() and positive(targets[0].get("id")))

    page = fetch(path + "/attempts/1/jobs?per_page=100")
    require(isinstance(page, dict) and positive(page.get("total_count")) and page["total_count"] == 1
            and isinstance(page.get("jobs"), list) and len(page["jobs"]) == 1)
    job = page["jobs"][0]
    require(isinstance(job, dict) and positive(job.get("id")) and job.get("name") == JOB
            and positive(job.get("run_id")) and job["run_id"] == int(run_id)
            and positive(job.get("run_attempt")) and job["run_attempt"] == 1
            and job.get("head_sha") == source and job.get("head_branch") == "main"
            and job.get("workflow_name") == title and job.get("status") == "completed"
            and job.get("conclusion") == "cancelled")
    steps = job.get("steps")
    require(isinstance(steps, list) and all(isinstance(step, dict) for step in steps))
    previous = 0
    for name, result in ((CHECKOUT, "success"), (CONFIRM, "success"), (LOGIN, "success"), (MANAGE, "cancelled")):
        matched = [step for step in steps if step.get("name") == name]
        require(len(matched) == 1)
        step = matched[0]
        require(step.get("status") == "completed" and step.get("conclusion") == result
                and positive(step.get("number")) and step["number"] > previous)
        previous = step["number"]
    start = parse_deadline(step.get("started_at"))
    end = parse_deadline(step.get("completed_at"))
    require(start <= end <= start + timedelta(minutes=42))
    ref = fetch("git/ref/heads/main")
    require(isinstance(ref, dict) and ref.get("ref") == "refs/heads/main" and isinstance(ref.get("object"), dict)
            and ref["object"].get("type") == "commit" and ref["object"].get("sha") == source)
    return start, end
