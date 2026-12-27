"""Prepare a reviewable record for one already-authorized public Server image.

Read-only GitHub and public registry custody checks. Never create a Git
object/ref, dispatch a write, submit a review, merge or deploy. Agents submit
the exact proposed record through the normal independently reviewed PR process.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import zipfile

from release_freshness import Result, compare
from release_receipt import IMAGE, MAX_ARCHIVE, REPOSITORY, WORKFLOW, prepare_archive, selected_publication
from standby_candidate import publication

FILES = {"ordinary": "scripts/ci/direct-release.json", "optional": "scripts/ci/catalog-release.json"}
MAX_API = 4 * 1024 * 1024


class UnverifiedCandidateSource(ValueError):
    """Not enough trustworthy local history to choose or skip this candidate."""


class AllCandidateInputsStale(ValueError):
    """All sources in the bounded successful workflow inventory differ."""


def require(ok):
    if not ok:
        raise ValueError("Exact eligible checked release pin is unconfirmed.")


def sha(value):
    require(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value))
    return value


def normalized(record):
    return (json.dumps(publication(json.dumps(record).encode()), indent=2, sort_keys=True) + "\n").encode()


def digest(record):
    return hashlib.sha256(normalized(record)).hexdigest()


def exec_checked(args, *, body=None, timeout=45):
    result = subprocess.run(args, input=body, stdin=subprocess.DEVNULL if body is None else None,
                            capture_output=True, check=False, timeout=timeout)
    require(result.returncode == 0 and len(result.stdout) <= MAX_API)
    return result.stdout


class Native:
    def api(self, path, *, raw=False):
        value = exec_checked(["gh", "api", "--method", "GET", f"/repos/{REPOSITORY}/" + path])
        return value if raw else (json.loads(value) if value else None)

    def compatible(self, source, head):
        result = compare(sha(source), sha(head))
        if result is Result.UNKNOWN:
            # Never select another candidate from an unreadable comparison.
            raise UnverifiedCandidateSource()
        return result is Result.MATCH

    def registry(self, record):
        tag = f"{IMAGE}:poc-{record['source']}-{record['run']}-{record['attempt']}"
        image = record["image"]
        manifest = json.loads(exec_checked(["docker", "buildx", "imagetools", "inspect", "--format", "{{json .Manifest}}", tag]))
        pinned = json.loads(exec_checked(["docker", "buildx", "imagetools", "inspect", "--raw", image]))
        require(manifest["digest"] == image.split("@", 1)[1] and pinned["config"]["digest"] == record["image_id"])

    def current_head(self):
        return sha(self.api("git/ref/heads/main")["object"]["sha"])

    def source_ancestor(self, old, new):
        return subprocess.run(["git", "merge-base", "--is-ancestor", sha(old), sha(new)],
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=15).returncode == 0


def choose(profile, head, native):
    require(profile in FILES)
    path = FILES[profile]
    current = publication(Path(path).read_bytes())
    page = native.api("actions/workflows/server-image.yml/runs?branch=main&event=workflow_dispatch&status=success&per_page=30")
    runs = page.get("workflow_runs")
    require(isinstance(runs, list) and 0 < len(runs) <= 30)
    # Newest successful run first; no user-provided run/artifact identifiers.
    ids = set()
    for row in runs:
        require(type(row.get("id")) is int and type(row.get("run_number")) is int and type(row.get("run_attempt")) is int
                and row["id"] not in ids and min(row["id"], row["run_number"], row["run_attempt"]) > 0)
        ids.add(row["id"])
    matched_inputs = False
    for row in sorted(runs, key=lambda x: (x["run_number"], x["run_attempt"]), reverse=True):
        source, run, attempt = sha(row["head_sha"]), str(row["id"]), str(row["run_attempt"])
        if not native.compatible(source, head):
            continue
        matched_inputs = True
        base = f"actions/runs/{run}"
        original = native.api(f"{base}/attempts/{attempt}")
        selected = selected_publication(original, native.api(f"{base}/attempts/{attempt}/jobs?per_page=100"),
                                        native.api(f"{base}/artifacts?per_page=100"), repository=REPOSITORY,
                                        source=source, run=run, attempt=attempt)
        if not selected["ready"]:
            continue
        raw = native.api(f"actions/artifacts/{selected['artifact_id']}/zip", raw=True)
        require(len(raw) <= MAX_ARCHIVE)
        prepared = prepare_archive(raw, expected_digest=selected["artifact_digest"], source=source,
                                   run=int(run), attempt=int(attempt))
        if prepared["profile"] != profile:
            continue
        candidate = prepared["record"]
        require(native.source_ancestor(current["source"], candidate["source"]))
        if current != candidate:
            # No downgrade to an older exact run even if both source trees match.
            previous = native.api(f"actions/runs/{current['run']}/attempts/{current['attempt']}")
            require(previous.get("path") == WORKFLOW and previous.get("id") == current["run"]
                    and previous.get("head_sha") == current["source"]
                    and type(previous.get("run_number")) is int and type(original.get("run_number")) is int
                    and (original["run_number"], candidate["attempt"]) > (previous["run_number"], current["attempt"]))
        native.registry(candidate)
        return {"profile": profile, "path": path, "base": head, "record": candidate,
                "recordSha256": digest(candidate), "changed": candidate != current}
    if not matched_inputs:
        raise AllCandidateInputsStale()
    raise ValueError("No compatible checked public receipt in the bounded recent main run inventory.")


def proposal(plan, head, *, origin_run="", origin_source=""):
    require(plan["base"] == sha(head) and plan["path"] == FILES[plan["profile"]]
            and plan["recordSha256"] == digest(plan["record"]))
    require(bool(origin_run) == bool(origin_source))
    if origin_run:
        from release_receipt import identifier
        require(plan["record"]["run"] == identifier(origin_run)
                and plan["record"]["source"] == sha(origin_source)
                and plan["record"]["attempt"] == 1)
    return {"schema": 1, "base": head, "profile": plan["profile"], "path": plan["path"],
            "record": plan["record"], "recordSha256": plan["recordSha256"],
            "changed": plan["changed"], "activation": False, "repositoryMutation": False}


def main():
    require(os.environ["GITHUB_REPOSITORY"] == REPOSITORY and os.environ["GITHUB_REF"] == "refs/heads/main"
            and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch" and os.environ["GITHUB_RUN_ATTEMPT"] == "1"
            and os.environ["GITHUB_REF_PROTECTED"] == "true")
    head = sha(os.environ["GITHUB_SHA"])
    require(exec_checked(["git", "rev-parse", "HEAD"]).decode().strip() == head)
    native = Native()
    require(native.current_head() == head)
    plan = choose(os.environ["PROFILE"], head, native)
    report = proposal(plan, head, origin_run=os.environ.get("BOUND_ORIGIN_RUN", ""),
                      origin_source=os.environ.get("BOUND_ORIGIN_SOURCE", ""))
    require(native.current_head() == head)
    # Exclusive create; only an immutable metadata artifact, never Git state.
    target = Path(os.environ["RUNNER_TEMP"]) / "checked-release-proposal.json"
    raw = (json.dumps(report, indent=2, sort_keys=True) + "\n").encode()
    require(0 < len(raw) <= 64 * 1024)
    with target.open("xb") as output:
        output.write(raw)
    print(json.dumps(report, sort_keys=True), flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as output:
        output.write("\n~~~json\n" + raw.decode() + "~~~\n")


if __name__ == "__main__":
    try:
        main()
    except (UnverifiedCandidateSource, AllCandidateInputsStale) as error:
        # Never interpolate a Git, API, registry or candidate-supplied message.
        prefix = "::error::" if os.environ.get("GITHUB_ACTIONS") == "true" else ""
        if isinstance(error, UnverifiedCandidateSource):
            sys.exit(prefix + "STOP: Cannot verify candidate source ancestry/build inputs. Check the exact "
                     "source and full commit history. No older candidate was selected.")
        sys.exit(prefix + "STOP: All candidate sources in the bounded successful main-run inventory have "
                 "stale Server build inputs. Select an independently checked matching publication "
                 "or obtain authorization for a successor; no release was selected.")
    except (KeyError, ValueError, TypeError, OSError, RuntimeError, zipfile.BadZipFile, subprocess.SubprocessError):
        sys.exit("STOP - reconcile exact current main/publication/verification; no record merge or publication attempted. No deployment requested.")
