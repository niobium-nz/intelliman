"""Canonical public Server image publication receipt. No network or deployment."""
import hashlib
import io
import json
import os
import re
import sys
from pathlib import Path
import zipfile

REPOSITORY = "niobium-nz/intelliman"
WORKFLOW = ".github/workflows/server-image.yml"
IMAGE = "docker.io/niobiumnz/intelliman"
MAX_ARCHIVE = 128 * 1024
MAX_RECEIPT = 64 * 1024
MAX_METADATA = 1024 * 1024


def require(condition):
    if not condition:
        raise ValueError("Invalid or mismatched checked publication evidence.")


def digest(value):
    require(isinstance(value, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", value))
    return value


def artifact_digest(value):
    require(isinstance(value, str))
    return digest(value if value.startswith("sha256:") else "sha256:" + value)


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,17}", value))
    return int(value)


def create(*, repository, ref, event, source, run, attempt, profile,
           archive_id, archive_artifact_digest, archive_sha256, image_ref,
           checked_id, distribution_digest, pulled_id, qualifying_ci=None):
    require(repository == REPOSITORY and ref == "refs/heads/main" and event == "workflow_dispatch")
    require(isinstance(source, str) and re.fullmatch(r"[0-9a-f]{40}", source))
    run_id, attempt_id, artifact_id = (identifier(value) for value in (run, attempt, archive_id))
    require(profile in ("ordinary", "optional"))
    tag = f"poc-{source}-{run_id}-{attempt_id}"
    require(image_ref == f"{IMAGE}:{tag}")
    require(digest(checked_id) == digest(pulled_id))
    require(isinstance(archive_sha256, str) and re.fullmatch(r"[0-9a-f]{64}", archive_sha256))
    result = {
        "schema": 1,
        "repository": REPOSITORY,
        "workflow": WORKFLOW,
        "source": source,
        "run": run_id,
        "attempt": attempt_id,
        "profile": profile,
        "tag": tag,
        "image": f"{IMAGE}@{digest(distribution_digest)}",
        "image_id": checked_id,
        "checked_archive": {
            "artifact_id": artifact_id,
            "artifact_digest": artifact_digest(archive_artifact_digest),
            "sha256": digest("sha256:" + archive_sha256),
        },
        "anonymous_pull_image_id": pulled_id,
    }
    if qualifying_ci is not None:
        # Schema 2 records the exact independently qualified source CI and
        # the separately rebuilt/checked publication archive. These are
        # two proofs, not a claim that container builds are deterministic.
        require(attempt_id == 1)
        result["schema"] = 2
        result["qualifying_ci"] = checked_ci_reference(qualifying_ci,source)
    return result


def checked_ci_reference(value,source):
    require(isinstance(value, dict) and set(value) == {
        "source", "run", "attempt", "artifact_id", "artifact_digest", "receipt_sha256", "event"})
    require(isinstance(source,str) and re.fullmatch(r"[0-9a-f]{40}",source) and value["source"]==source)
    require(type(value["run"]) is int and type(value["artifact_id"]) is int
            and type(value["attempt"]) is int and value["attempt"] == 1
            and value["event"] in ("push", "repository_dispatch"))
    identifier(str(value["run"]))
    identifier(str(value["artifact_id"]))
    digest(value["artifact_digest"])
    digest(value["receipt_sha256"])
    return dict(value)


def deployment_record(receipt, *, source, run, attempt, profile):
    """Extract the prior five-field pin only after exact receipt identity match.

    This checks the receipt's shape and internal consistency. A consumer must
    still verify the authenticated GitHub run/attempt, jobs and artifact custody,
    exact source compatibility and the independently pulled registry image.
    """
    require(isinstance(receipt, dict) and type(receipt.get("schema")) is int and receipt["schema"] in (1, 2))
    qualifying_ci = checked_ci_reference(receipt.get("qualifying_ci"),source) if receipt["schema"] == 2 else None
    archive = receipt.get("checked_archive")
    require(isinstance(archive, dict) and set(archive) == {"artifact_id", "artifact_digest", "sha256"})
    require(receipt.get("source") == source and receipt.get("run") == run and
            receipt.get("attempt") == attempt and receipt.get("profile") == profile)
    require(type(run) is int and type(attempt) is int and type(archive.get("artifact_id")) is int)
    image = receipt.get("image")
    require(isinstance(image, str) and image.startswith(IMAGE + "@"))
    raw = archive.get("sha256")
    require(isinstance(raw, str))
    normalized = create(repository=receipt.get("repository"), ref="refs/heads/main",
                        event="workflow_dispatch", source=source, run=str(run), attempt=str(attempt),
                        profile=profile, archive_id=str(archive["artifact_id"]),
                        archive_artifact_digest=archive.get("artifact_digest"),
                        archive_sha256=digest(raw).removeprefix("sha256:"),
                        image_ref=f"{IMAGE}:{receipt.get('tag')}", checked_id=receipt.get("image_id"),
                        distribution_digest=image.removeprefix(IMAGE + "@"),
                        pulled_id=receipt.get("anonymous_pull_image_id"),
                        qualifying_ci=qualifying_ci)
    require(receipt == normalized)
    # Avoid Python's permissive equality for JSON booleans or floats in IDs.
    require(type(receipt.get("run")) is int and type(receipt.get("attempt")) is int)
    return {key: normalized[key] for key in ("source", "run", "attempt", "image", "image_id")}


def complete_page(page, field):
    require(isinstance(page, dict))
    values = page.get(field)
    count = page.get("total_count")
    require(isinstance(values, list) and type(count) is int and 0 <= count <= 100 and len(values) == count)
    require(all(isinstance(item, dict) for item in values))
    return values


def selected_publication(run_record, jobs_page, artifacts_page, *, repository, source, run, attempt):
    """Select exact native publication evidence; caller supplies authenticated API responses."""
    require(repository == REPOSITORY and isinstance(source, str) and re.fullmatch(r"[0-9a-f]{40}", source))
    run_id, attempt_id = identifier(run), identifier(attempt)
    require(isinstance(run_record, dict))
    repositories = [run_record.get(field) for field in ("repository", "head_repository")]
    require(all(isinstance(value, dict) and value.get("full_name") == repository
                and type(value.get("id")) is int and value["id"] > 0 for value in repositories))
    repo_id = repositories[0]["id"]
    require(repo_id == repositories[1]["id"])
    require(type(run_record.get("id")) is int and run_record["id"] == run_id
            and type(run_record.get("run_attempt")) is int and run_record["run_attempt"] == attempt_id
            and run_record.get("head_sha") == source and run_record.get("head_branch") == "main"
            and run_record.get("event") == "workflow_dispatch"
            and run_record.get("path") == WORKFLOW and run_record.get("status") == "completed"
            and run_record.get("conclusion") == "success")
    jobs = complete_page(jobs_page, "jobs")

    def succeeded(job, names):
        require(job.get("status") == "completed" and job.get("conclusion") == "success"
                and type(job.get("run_id")) is int and job["run_id"] == run_id
                and type(job.get("run_attempt")) is int and job["run_attempt"] == attempt_id
                and job.get("head_sha") == source)
        steps = job.get("steps")
        require(isinstance(steps, list) and all(isinstance(step, dict) for step in steps))
        for name in names:
            found = [step for step in steps if step.get("name") == name]
            require(len(found) == 1 and found[0].get("conclusion") == "success")

    builds = [job for job in jobs if job.get("name") == "Build and check all three roles"]
    require(len(builds) == 1)
    succeeded(builds[0], ("Build the release archive and check the exact image",))
    publishers = [job for job in jobs if job.get("name") == "Publish the tested image to Docker Hub"]
    if not publishers or (len(publishers) == 1 and publishers[0].get("conclusion") == "skipped"):
        return {"ready": False}
    require(len(publishers) == 1)
    succeeded(builds[0], ("Hash the exact tested archive before transfer",
                          "Transfer the tested archive only for a public release"))
    succeeded(publishers[0], ("Require the checked image and a public target", "Push one PoC tag",
                              "Pull anonymously by digest and compare with the checked image",
                              "Generate the machine-readable checked publication receipt",
                              "Retain the exact publication receipt for promotion"))

    name = f"publication-receipt-{attempt_id}"
    matches = [item for item in complete_page(artifacts_page, "artifacts") if item.get("name") == name]
    require(len(matches) == 1)
    item = matches[0]
    custody = item.get("workflow_run")
    size = item.get("size_in_bytes")
    require(item.get("expired") is False and type(item.get("id")) is int
            and type(size) is int and 0 < size <= MAX_ARCHIVE
            and isinstance(custody, dict) and type(custody.get("id")) is int and custody["id"] == run_id
            and custody.get("head_branch") == "main" and custody.get("head_sha") == source
            and type(custody.get("repository_id")) is int and custody["repository_id"] == repo_id
            and type(custody.get("head_repository_id")) is int and custody["head_repository_id"] == repo_id)
    return {"ready": True, "artifact_id": identifier(str(item["id"])),
            "artifact_digest": digest(item.get("digest"))}


def load_metadata(path):
    with Path(path).open("rb") as value:
        content = value.read(MAX_METADATA + 1)
    require(0 < len(content) <= MAX_METADATA)
    return json.loads(content)


def prepare_archive(body, *, expected_digest, source, run, attempt):
    """Read just the exact bounded receipt from its verified GitHub ZIP."""
    require(isinstance(body, bytes) and 0 < len(body) <= MAX_ARCHIVE)
    require(digest(expected_digest) == "sha256:" + hashlib.sha256(body).hexdigest())
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        files = archive.infolist()
        require(len(files) == 1)
        member = files[0]
        require(member.filename == "release-receipt.json" and not member.is_dir()
                and 0 < member.file_size <= MAX_RECEIPT)
        with archive.open(member) as value:
            content = value.read(MAX_RECEIPT + 1)
        require(len(content) == member.file_size)
    receipt = json.loads(content)
    require(isinstance(receipt, dict))
    profile = receipt.get("profile")
    return {"profile": profile,
            "record": deployment_record(receipt, source=source, run=run, attempt=attempt, profile=profile)}


def main():
    if len(sys.argv) == 5 and sys.argv[1] == "select":
        value = selected_publication(*(load_metadata(path) for path in sys.argv[2:]),
            repository=os.environ["GITHUB_REPOSITORY"], source=os.environ["SOURCE_SHA"],
            run=os.environ["RUN"], attempt=os.environ["ATTEMPT"])
        print(json.dumps(value, sort_keys=True))
        return
    if len(sys.argv) == 3 and sys.argv[1] == "prepare":
        with Path(sys.argv[2]).open("rb") as archive:
            body = archive.read(MAX_ARCHIVE + 1)
        value = prepare_archive(body, expected_digest=os.environ["RECEIPT_DIGEST"],
                                source=os.environ["SOURCE_SHA"], run=identifier(os.environ["RUN"]),
                                attempt=identifier(os.environ["ATTEMPT"]))
        print(json.dumps(value, sort_keys=True, indent=2))
        return
    require(len(sys.argv) == 1)
    names = {
        "repository": "GITHUB_REPOSITORY", "ref": "GITHUB_REF", "event": "GITHUB_EVENT_NAME",
        "source": "GITHUB_SHA", "run": "GITHUB_RUN_ID", "attempt": "GITHUB_RUN_ATTEMPT",
        "profile": "ADAPTER_PROFILE", "archive_id": "ARCHIVE_ID",
        "archive_artifact_digest": "ARCHIVE_ARTIFACT_DIGEST", "archive_sha256": "ARCHIVE_SHA256",
        "image_ref": "REF", "checked_id": "CHECKED_ID", "distribution_digest": "DISTRIBUTION_DIGEST",
        "pulled_id": "PULLED_ID",
    }
    args = {argument: os.environ[name] for argument, name in names.items()}
    # Historical schema 1 receipts remain readable. New workflow requires
    # a schema 2 qualification output and passes it through this environment.
    if os.environ.get("QUALIFYING_CI"):
        args["qualifying_ci"] = json.loads(os.environ["QUALIFYING_CI"])
    receipt = create(**args)
    print(json.dumps(receipt, sort_keys=True, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, TypeError, ValueError, zipfile.BadZipFile, RuntimeError):
        sys.exit("STOP - checked publication receipt unavailable. Reconcile the exact release run; do not repeat a push.")
