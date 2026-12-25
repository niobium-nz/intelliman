"""Select and optionally pin one already-authorized checked public Server image.

No publication, Azure login, account/route inputs or deployment. Native Git
non-force update can change one known release-record file only. A stale head,
unknown receipt or ambiguous result stops rather than re-publishing/retrying.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import zipfile

from release_receipt import IMAGE, MAX_ARCHIVE, REPOSITORY, WORKFLOW, prepare_archive, selected_publication
from standby_candidate import publication

FILES = {"ordinary": "scripts/ci/direct-release.json", "optional": "scripts/ci/catalog-release.json"}
MAX_API = 4 * 1024 * 1024
VERIFY_EVENT = "checked-release-pin"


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
    def api(self, path, *, method="GET", payload=None, raw=False):
        args = ["gh", "api", "--method", method, f"/repos/{REPOSITORY}/" + path]
        if payload is not None:
            args += ["--input", "-"]
        value = exec_checked(args, body=None if payload is None else json.dumps(payload).encode())
        return value if raw else (json.loads(value) if value else None)

    def compatible(self, source, head):
        if subprocess.run(["git", "merge-base", "--is-ancestor", sha(source), sha(head)],
                          stdin=subprocess.DEVNULL, capture_output=True, timeout=15).returncode != 0:
            return False
        return subprocess.run(["git", "diff", "--exit-code", "--quiet", source, head, "--", "src",
                               ":!src/Intelliman.AppHost", ":(top,glob)*.props", ":(top,glob)*.targets",
                               "NuGet.Config", "global.json", ".gitattributes"], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=20).returncode == 0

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
    for row in sorted(runs, key=lambda x: (x["run_number"], x["run_attempt"]), reverse=True):
        source, run, attempt = sha(row["head_sha"]), str(row["id"]), str(row["run_attempt"])
        if not native.compatible(source, head):
            continue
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
    raise ValueError("No compatible checked public receipt in the bounded recent main run inventory.")


def apply(plan, native, *, approved_record):
    require(plan["recordSha256"] == approved_record and plan["path"] == FILES[plan["profile"]])
    old = sha(plan["base"])
    require(native.current_head() == old)
    if not plan["changed"]:
        return {"status": "already-pinned", "source": old, "activation": False}
    tree = sha(native.api(f"git/commits/{old}")["tree"]["sha"])
    content = normalized(plan["record"]).decode()
    updated = sha(native.api("git/trees", method="POST", payload={"base_tree": tree, "tree": [
        {"path": plan["path"], "mode": "100644", "type": "blob", "content": content}]} )["sha"])
    new = sha(native.api("git/commits", method="POST", payload={"tree": updated, "parents": [old],
        "message": "Pin one independently checked public Server release (#175)"})["sha"])
    delta = native.api(f"compare/{old}...{new}")
    require(delta["behind_by"] == 0 and delta["ahead_by"] == 1 and len(delta["files"]) == 1
            and delta["files"][0]["filename"] == plan["path"] and delta["files"][0]["status"] == "modified")
    import base64
    readback = native.api(f"contents/{plan['path']}?ref={new}")
    require(base64.b64decode(readback["content"]) == content.encode() and native.current_head() == old)
    # The platform must admit the exact normal fast-forward. Never force or retry an uncertain write.
    result = native.api("git/refs/heads/main", method="PATCH", payload={"sha": new, "force": False})
    require(result["object"]["sha"] == new and native.current_head() == new)
    # GITHUB_TOKEN pushes do not trigger ordinary workflows. Explicit dispatch is a
    # supported exception, and the verifier independently admits the exact main SHA.
    native.api("dispatches", method="POST", payload={"event_type": VERIFY_EVENT,
                                                       "client_payload": {"sha": new}})
    return {"status": "pinned-verification-dispatched", "source": new, "activation": False}


def main():
    require(os.environ["GITHUB_REPOSITORY"] == REPOSITORY and os.environ["GITHUB_REF"] == "refs/heads/main"
            and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch" and os.environ["GITHUB_RUN_ATTEMPT"] == "1"
            and os.environ["GITHUB_REF_PROTECTED"] == "true")
    head = sha(os.environ["GITHUB_SHA"])
    require(exec_checked(["git", "rev-parse", "HEAD"]).decode().strip() == head)
    native = Native()
    require(native.current_head() == head)
    origin_run = os.environ.get("BOUND_ORIGIN_RUN", "")
    origin_source = os.environ.get("BOUND_ORIGIN_SOURCE", "")
    require(bool(origin_run) == bool(origin_source))
    if origin_run:
        from checked_publication_pin_handoff import verify_bound_origin
        from release_receipt import identifier
        require(origin_source == head and os.environ["REQUESTED_OPERATION"] == "pin")
        # The originating server-image publication submits this exact child
        # before its own run is terminal. Wait read-only; failure, lost
        # response or another child identity cannot authorize a pin.
        verify_bound_origin(native, identifier(origin_run), head, os.environ["PROFILE"],
                            identifier(os.environ["GITHUB_RUN_ID"]))
    plan = choose(os.environ["PROFILE"], head, native)
    if origin_run:
        require(plan["record"]["run"] == int(origin_run) and plan["record"]["source"] == head
                and plan["record"]["attempt"] == 1)
    operation = os.environ["PIN_OPERATION"]
    require(operation in ("preview", "apply"))
    if operation == "preview":
        report = {"profile": plan["profile"], "base": plan["base"], "record": plan["record"], "changed": plan["changed"],
                  "recordSha256": plan["recordSha256"], "activation": False}
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="ascii") as output:
            output.write(f"record_digest={plan['recordSha256']}\nchanged={str(plan['changed']).lower()}\n")
    else:
        report = apply(plan, native, approved_record=os.environ["EXPECTED_RECORD_DIGEST"])
    print(json.dumps(report, sort_keys=True), flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as output:
        output.write("\n~~~json\n" + json.dumps(report, indent=2, sort_keys=True) + "\n~~~\n")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, TypeError, OSError, RuntimeError, zipfile.BadZipFile, subprocess.SubprocessError):
        sys.exit("STOP - reconcile exact current main/publication/verification; do not repeat an uncertain publication or pin. No deployment requested.")
