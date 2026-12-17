"""IM-103 #9. One protected TEST command for an already approved, isolated Direct worker."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import azure_activation as activation
import azure_sender as sender
import azure_test as host
import azure_worker as worker
from azure_test import require

REPO = "niobium-nz/intelliman"
WORKFLOW = "azure-test-direct.yml"


def fixture(run_id):
    run_id = sender.queue_id(run_id)
    return {"schemaVersion": 1, "jobId": run_id, "routeId": "direct-test", "configurationVersion": "poc-v1",
            "post": {"sourceId": "synthetic", "providerPostId": run_id.replace("-", ""),
                     "text": "Intelliman TEST · " + run_id + "\nKia ora 🌿"},
            "destinations": [{"destinationId": "selected-test-group"}]}


def inputs():
    operation = os.environ["OPERATION"]
    require(operation in ("inspect", "publish") and os.environ["GITHUB_RUN_ATTEMPT"] == "1"
            and os.environ["GITHUB_REPOSITORY"] == REPO and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and os.environ["GITHUB_REF"] == "refs/heads/main" and os.environ["GITHUB_REF_PROTECTED"] == "true",
            "Expected a fresh manual operation on protected main.")
    return operation, sender.queue_id(os.environ["QUEUE_RUN"])


def preflight(operation, run_id):
    if operation == "inspect":
        return
    # The retained Actions history is an additional tripwire. Only the private worker can consume the permit.
    url = f"repos/{REPO}/actions/workflows/{WORKFLOW}/runs?event=workflow_dispatch&branch=main&per_page=100"
    response = subprocess.run(["gh", "api", "--paginate", "--jq", "@json", url], capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=45)
    require(response.returncode == 0, "Cannot check the TEST publication history.")
    pages = [json.loads(line) for line in response.stdout.splitlines() if line.strip()]
    rows = [run for page in pages for run in page["workflow_runs"]]
    require(0 < len(rows) < 1000 and len({r["id"] for r in rows}) == len(rows)
            and all(page["total_count"] == len(rows) for page in pages)
            and all(r["event"] == "workflow_dispatch" and r["head_branch"] == "main"
                    and isinstance(r["display_title"], str) and r["display_title"] for r in rows),
            "Incomplete or ambiguous TEST history. Do not publish.")
    matches = [r for r in rows if r["display_title"] == "F05 publish " + run_id]
    require(len(matches) == 1 and str(matches[0]["id"]) == os.environ["GITHUB_RUN_ID"]
            and matches[0]["head_sha"] == os.environ["GITHUB_SHA"] and matches[0]["run_attempt"] == 1,
            "Missing or repeated TEST publication attempt. Do not replay.")
    print("PASS — only this publish attempt found in retained workflow history.")


def baseline(scope, domain, identity, run_id):
    worker.guard(scope, identity, True)
    item, count = worker.snapshot(scope, domain, identity, worker.WORKER, run_id)
    require(count == 0, "Expected an idle paired worker. No command submitted.")
    print("PASS — isolated paired TEST worker at zero with no HTTP ingress.")
    return item["properties"]["latestReadyRevisionName"]


def evidence(logs, run_id):
    """Accept a single ordered receipt. Never print console content, identifiers or exception text."""
    run = re.escape(sender.queue_id(run_id))
    patterns = [rf"callback {run} reported delivery 1 initial lock remaining ([0-9]{{1,5}}) ms",
                r"startup WORKING after ([0-9]{1,5}) ms",
                rf"handoff {run} confirmed True after ([0-9]{{1,5}}) ms",
                rf"decision {run} SUCCESS after ([0-9]{{1,5}}) ms"]
    records = re.findall(r"\bF05 Direct ((?:callback|startup|handoff|decision)\b.*)", logs)
    require(len(records) <= len(patterns), "Multiple TEST callback records. Inspect before proceeding.")
    values = []
    for pattern, line in zip(patterns, records):
        match = re.fullmatch(pattern, line.rstrip())
        require(match, "Unconfirmed delivery, lock, readiness, handoff or callback. Inspect without replay.")
        values.append(int(match[1]))
    if len(values) < len(patterns):
        return None
    remaining, wait, handoff, elapsed = values
    require(0 < remaining <= 60000 and wait < 30000 and wait + handoff <= elapsed < remaining,
            "Timing or initial lock inconclusive. Check renewal and settlement separately.")
    return remaining, wait, handoff, elapsed


def console(revision, replica, run_id):
    require(re.fullmatch(re.escape(revision) + r"-[a-z0-9-]+", replica), "Unexpected TEST replica.")
    try:
        result = subprocess.run(["az", "containerapp", "logs", "show", "--resource-group", host.GROUP,
                                 "--name", sender.APP, "--revision", revision, "--replica", replica,
                                 "--container", "dispatcher", "--type", "console", "--format", "text", "--tail", "200",
                                 "--only-show-errors"], capture_output=True, text=True, timeout=24,
                                stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return None
    return evidence(result.stdout, run_id) if result.returncode == 0 else None


def observe(scope, domain, identity, run_id, revision, start):
    path = scope + sender.RESOURCE + "/revisions/" + revision + "/replicas"
    replica = None
    while time.monotonic() - start < 360:
        require(all(activation.running(scope, role) == "Stopped" for role in host.ROLES),
                "Unexpected competing TEST app. Do not replay.")
        rows = host.get_list(path)
        if rows:
            row, = rows
            name = row["name"]
            require(row["id"].lower() == (path + "/" + name).lower() and replica in (None, name),
                    "Unexpected TEST replica change. Do not replay.")
            if not replica:
                print(f"One worker replica observed by +{time.monotonic() - start:.1f}s.")
                replica = name
            receipt = console(revision, replica, run_id)
            if receipt and activation.queues_empty(scope):
                worker.guard(scope, identity, True)
                item, count = worker.snapshot(scope, domain, identity, worker.WORKER, run_id)
                require(count == 1 and item["properties"]["latestReadyRevisionName"] == revision
                        and [r["id"] for r in host.get_list(path)] == [row["id"]]
                        and console(revision, replica, run_id) == receipt,
                        "Worker or evidence changed. Do not replay.")
                remaining, wait, handoff, elapsed = receipt
                print(f"Reported delivery 1, initial lock remaining {remaining} ms. WORKING after {wait} ms.")
                print(f"Confirmed handoff in {handoff} ms. Callback SUCCESS after {elapsed} ms.")
                print(f"Same worker and empty TEST queues confirmed by +{time.monotonic() - start:.1f}s.")
                print("Check broker settlement, runtime versions and recipient separately. No renewal claim.")
                return
        time.sleep(5)
    raise RuntimeError("Missing worker activation, callback or queue evidence. Inspect without replay.")


def run(operation, run_id, binary):
    scope = host.checked_scope()
    domain, identity = sender.context(scope)
    revision = baseline(scope, domain, identity, run_id)
    if operation == "inspect":
        print("Inspection only. No sender request or publication.")
        return
    require(operation == "publish", "Unrecognized TEST operation.")
    with activation.publisher(binary, direct=True) as key:
        require(baseline(scope, domain, identity, run_id) == revision, "Worker changed before publication.")
        print("Submitting one approved TEST fixture. Never retry an uncertain result.", flush=True)
        start = time.monotonic()
        activation.exchange(key, fixture(run_id), direct=True)
        print(f"Publisher HTTP 204 at +{time.monotonic() - start:.1f}s.")
    observe(scope, domain, identity, run_id, revision, start)


if __name__ == "__main__":
    try:
        request = inputs()
        if sys.argv[1:] == ["preflight"]:
            preflight(*request)
        elif sys.argv[1:] == ["run"]:
            run(*request, Path(os.environ["RUNNER_TEMP"]) / "daprd")
        else:
            raise RuntimeError("Unrecognized TEST stage.")
    except RuntimeError as problem:
        sys.exit(str(problem))
    except Exception as problem:
        sys.exit(f"Direct check incomplete ({type(problem).__name__}). Never replay a possible publication.")
