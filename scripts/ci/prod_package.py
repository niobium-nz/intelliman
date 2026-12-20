"""IM-111 (#17). Prepare the reviewed standby and PROD prerequisites without Azure access."""
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import zipfile

from azure_test import require
from check_direct_model import check_hosting
from check_worker_parameters import matches, unique
import standby_candidate as standby


# Reviewed AppHost exports with Linux Bicep 0.49.2. Keep grants and issuer trust separate.
PREREQUISITES = {
    "direct-state/intelliman-servicebus.json": "7b12ddece536985d04950e22377c1547335a2075b32d5fc7b23fe36e2a19519e",
    "direct-state/intelliman-storage.json": "0fcfe42a4e5e0d01250c97a2e241200a621aa3a0d53657d5f53d0d530897db97",
    "direct-state/intelliman-state.json": "8c2ecbae1ad96fb7ea59981b90f47984a01091be4797f3fbbe8cac8af300eb7b",
    "edge-identities/intelliman-edge-identities.json": "de9719717125b32e35f2e2d149f7ea9357f9b290ec431b8e5c9a80240746a249",
    "hosting/intelliman-prod-hosting.json": "77097fa4f0c945dfa3e29663211792eef3c7fa21aec64addfa45d85b4683a1b1",
}
# The last job is exclusive to a first-attempt inspect-release with all three predecessors successful.
PACKAGING = "Package the inspected image for PROD standby without Azure access"
ARCHIVE = {f"Archive standby after TEST inspection ({kind})": kind for kind in ("preview", "installed")}
CHECKS = {
    "Compile AppHost TEST templates": {"Export TEST services and optional hosting definitions"},
    "Inspect the published TEST image without Azure access": {
        "Match the publication and Server inputs",
        "Pull the reviewed digest anonymously and exercise it without networking",
    },
    "Validate and check TEST services": {
        "Sign in to TEST with GitHub OIDC", "Check scope, validate all missing services and run the selected operation",
    },
    PACKAGING: {
        "Compile the pinned standby and compare with the inspected TEST template",
    },
}
LIMIT = 1024 * 1024


def prerequisites(root):
    files = {}
    for path, digest in PREREQUISITES.items():
        source = root / path
        require(source.resolve(strict=True) == source.absolute() and source.is_file(), "Unexpected template.")
        content = source.read_bytes()
        require(standby.sha(content) == digest, "Unexpected PROD prerequisites.")
        files[source.name] = content
    return files


def github(path):
    # All paths are pinned to this repository. Never follow a URL from the input or archive.
    return subprocess.run(["gh", "api", f"repos/{standby.REPO}/{path}"], stdin=subprocess.DEVNULL,
                          capture_output=True, check=True, timeout=60).stdout


def api(path):
    return json.loads(github(path), object_pairs_hook=unique)


def completed(run, revision, workflow, event):
    require(run["repository"]["full_name"] == run["head_repository"]["full_name"] == standby.REPO
            and run["head_sha"] == revision and run["head_branch"] == "main"
            and run["path"] == ".github/workflows/" + workflow and run["event"] == event
            and run["status"] == "completed" and run["conclusion"] == "success", "Unexpected workflow run.")


def inspection(revision, number):
    branch = api("branches/main")
    require(branch["protected"] is True and branch["commit"]["sha"] == revision, "Expected current main.")
    ci = api("actions/workflows/verify.yml/runs?event=push&branch=main&head_sha=" + revision)
    require(ci["total_count"] == 1, "Expected main verification.")
    verification, = ci["workflow_runs"]
    completed(verification, revision, "verify.yml", "push")
    path = f"actions/runs/{number}"
    run = api(path)
    completed(run, revision, "azure-test-services.yml", "workflow_dispatch")
    require(run["id"] == number and run["run_attempt"] == 1, "Expected a first inspection.")
    jobs = api(path + "/jobs")
    require(jobs["total_count"] == len(jobs["jobs"]) == len(CHECKS)
            and {job["name"] for job in jobs["jobs"]} == set(CHECKS), "Unexpected inspection jobs.")
    for job in jobs["jobs"]:
        passed = {step["name"] for step in job["steps"] if step["conclusion"] == "success"}
        require(job["conclusion"] == "success" and CHECKS[job["name"]] <= passed, "Missing inspection step.")

    # The trusted packaging step records the TEST job output independently of the ZIP.
    packaging, = [job for job in jobs["jobs"] if job["name"] == PACKAGING]
    step, = [s for s in packaging["steps"] if s["name"] in ARCHIVE]
    require(step["conclusion"] == "success", "Missing TEST evidence.")
    result = api(path + "/artifacts")
    name = f"standby-candidate-{revision}-1"
    require(result["total_count"] == len(result["artifacts"]), "Incomplete artifact list.")
    item, = [a for a in result["artifacts"] if a["name"] == name]
    origin = item["workflow_run"]
    require(origin["id"] == number and origin["head_sha"] == revision and origin["head_branch"] == "main"
            and origin["head_repository_id"] == origin["repository_id"] == run["repository"]["id"]
            and item["expired"] is False and type(item["id"]) is int and item["id"] > 0
            and 0 < item["size_in_bytes"] <= LIMIT and matches("sha256:[0-9a-f]{64}", item["digest"]),
            "Unexpected artifact metadata.")
    return {"testEvidence": ARCHIVE[step["name"]],
            "verificationRun": verification["id"], "verificationAttempt": verification["run_attempt"],
            "artifact": item["id"], "size": item["size_in_bytes"], "digest": item["digest"]}


def archive_files(source, names):
    data = github(f"actions/artifacts/{source['artifact']}/zip")
    require(len(data) == source["size"] and "sha256:" + standby.sha(data) == source["digest"],
            "Unexpected artifact bytes.")
    # Read only the expected files. No path from a ZIP is used on disk.
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        items = archive.infolist()
        require(len(items) == len(names) and set(archive.namelist()) == names,
                "Unexpected archive layout.")
        for item in items:
            require(item.orig_filename == item.filename and 0 < item.file_size <= LIMIT
                    and stat.S_ISREG(item.external_attr >> 16)
                    and item.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED), "Unexpected member.")
        return {name: archive.read(name) for name in names}


def download(source):
    files = archive_files(source, {"candidate.json", standby.WORKER})
    return files["candidate.json"], files[standby.WORKER]


def context(env):
    require(env["GITHUB_REPOSITORY"] == standby.REPO and env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and env["GITHUB_REF"] == "refs/heads/main" and env["GITHUB_REF_PROTECTED"] == "true"
            and env["GITHUB_WORKFLOW_REF"] == standby.REPO + "/.github/workflows/azure-prod.yml@refs/heads/main"
            and env["GITHUB_RUN_ATTEMPT"] == "1" and matches("[0-9a-f]{40}", env["GITHUB_SHA"])
            and all(matches("[1-9][0-9]{0,17}", env[k]) for k in ("INSPECTION_RUN", "GITHUB_RUN_ID")),
            "Expected first protected package run.")
    return env["GITHUB_SHA"], int(env["INSPECTION_RUN"])


def manifest_bytes(files, env, record, source):
    revision, number = context(env)
    manifest = {"environment": "PROD", "mode": "standby", "revision": revision, "image": record["image"],
                "packageRun": int(env["GITHUB_RUN_ID"]), "inspectionRun": number, "source": source,
                "files": {name: standby.sha(content) for name, content in files.items()}}
    return (standby.canonical(manifest) + "\n").encode("utf-8")


def prepare(root, destination, files, env):
    revision, number = context(env)
    record = standby.publication(Path(__file__).with_name("direct-release.json").read_bytes())
    source = inspection(revision, number)
    receipt, worker = download(source)
    expected = standby.receipt(worker, record, revision, number, source["testEvidence"])
    require(receipt == expected, "Unmatched release receipt.")
    standby.compare((root / "TEST" / standby.WORKER).read_bytes(), worker, record)
    check_hosting(json.loads(files["intelliman-prod-hosting.json"]), json.loads(worker))
    require(inspection(revision, number) == source, "Source changed during preparation.")

    files.update({"candidate.json": receipt, standby.WORKER: worker})
    files["manifest.json"] = manifest_bytes(files, env, record, source)
    destination.mkdir(mode=0o700)
    for name, content in files.items():
        (destination / name).write_bytes(content)
    print(f"Prepared PROD standby for `{revision}` from TEST inspection {number}.")
    print(f"TEST evidence: {source['testEvidence']}. Verified image `{record['image']}`.")
    print("No Azure login, deployment or release approval.")


def main(args):
    try:
        require(len(args) in (1, 2), "Expected model root and optional package directory.")
        root = Path(args[0])
        files = prerequisites(root)
        if len(args) == 2:
            prepare(root, Path(args[1]), files, os.environ)
        else:
            print("PASS - five PROD prerequisite templates match the reviewed Direct topology.")
        return 0
    except Exception:
        print("STOP - PROD package unverified. Inspect the main revision, TEST run and templates privately.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
