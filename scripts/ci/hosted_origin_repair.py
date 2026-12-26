"""Bind one separately protected origin recovery to an exact read-only preview.

No raw private observation, identifier, key or policy is emitted. The reviewed
repair workflow uses existing environment-scoped authority only; no native
worker, release, grant or state-resource operation is added.
"""
from dataclasses import asdict
import hashlib
import hmac
import json
import re

from hosted_release import REPO, WORKFLOW, gh

PAGE_SIZE = 20
MAX_RUNS = 1000


def require(condition):
    if not condition:
        raise ValueError("Exact stopped origin-repair admission not verified.")


def derive_commitment_key(secret):
    require(isinstance(secret, str) and re.fullmatch("[a-f0-9]{64}", secret))
    # Distinct from any live sender authentication protocol. No raw credential
    # or unkeyed hash of a low-entropy private identifier enters the receipt.
    return hmac.new(bytes.fromhex(secret), b"intelliman:hosted-origin-repair:commitment-key:v1",
                    hashlib.sha256).digest()


def observation_commitment(key, source, preview_run, model, current_model, observed, plan):
    require(isinstance(key, bytes) and len(key) == 32 and re.fullmatch("[a-f0-9]{40}", source)
            and type(preview_run) is int and preview_run > 0)
    payload = json.dumps({"schema": 1, "source": source, "previewRun": preview_run,
                          "targetModel": asdict(model), "currentModel": asdict(current_model),
                          "observed": asdict(observed), "plan": asdict(plan)},
                         sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def verify_commitment(expected, actual):
    require(isinstance(expected, str) and isinstance(actual, str)
            and re.fullmatch("[a-f0-9]{64}", expected) and re.fullmatch("[a-f0-9]{64}", actual)
            and hmac.compare_digest(expected, actual))


def repair_title(stage, preview_run):
    return f"Hosted operator installation ({stage.lower()} / repair-origin / preview {preview_run})"


def repair_attempt_once(run_id, stage, source, preview_run, fetch=gh):
    """Refuse any other native repair invocation for this one-time migration.

    The existing per-environment concurrency group serializes actual writes.
    Consume the invocation itself, not a receipt recording success: a queued,
    prior terminal failure/cancellation, or uncertain request must not be
    forgotten and automatically repeated on this environment. No app tag,
    crypto secret store, permission, or extra Azure write is used.
    """
    require(type(run_id) is int and run_id > 0 and type(preview_run) is int and preview_run > 0
            and run_id != preview_run and stage in ("TEST", "PROD") and re.fullmatch("[a-f0-9]{40}", source))
    current = fetch(f"actions/runs/{run_id}/attempts/1")
    repos = [current.get("repository"), current.get("head_repository")]
    require(all(isinstance(repo, dict) and repo.get("full_name") == REPO
                and type(repo.get("id")) is int and repo["id"] > 0 for repo in repos)
            and repos[0]["id"] == repos[1]["id"])
    expected_title = repair_title(stage, preview_run)
    require(current.get("id") == run_id and current.get("run_attempt") == 1
            and current.get("head_sha") == source and current.get("head_branch") == "main"
            and current.get("event") == "workflow_dispatch" and current.get("path") == WORKFLOW
            and current.get("status") == "in_progress" and current.get("display_title") == expected_title)
    seen = set()
    own = False
    total = None
    prefix = f"Hosted operator installation ({stage.lower()} / repair-origin"
    for page in range(1, MAX_RUNS // PAGE_SIZE + 1):
        response = fetch("actions/workflows/install-hosted-operator.yml/runs"
                         f"?branch=main&event=workflow_dispatch&per_page={PAGE_SIZE}&page={page}")
        count = response.get("total_count")
        rows = response.get("workflow_runs")
        require(type(count) is int and 0 < count <= MAX_RUNS
                and (total is None or total == count) and isinstance(rows, list)
                and len(rows) == min(PAGE_SIZE, count - len(seen)))
        total = count
        for row in rows:
            require(isinstance(row, dict) and type(row.get("id")) is int and row["id"] > 0
                    and isinstance(row.get("display_title"), str) and row["id"] not in seen)
            seen.add(row["id"])
            if row["id"] == run_id:
                require(row["display_title"] == expected_title and row.get("head_sha") == source
                        and row.get("run_attempt") == 1 and row.get("status") == "in_progress")
                own = True
            else:
                # Includes a pre-correction title without preview-run binding,
                # another preview, and any status. No claim of safe resubmission.
                require(not row["display_title"].startswith(prefix))
        if len(seen) == total:
            break
    require(total is not None and len(seen) == total and own)


def current_protected_main(source, fetch=gh):
    branch = fetch("branches/main")
    require(isinstance(branch, dict) and branch.get("protected") is True
            and isinstance(branch.get("commit"), dict) and branch["commit"].get("sha") == source)
