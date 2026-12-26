"""Reopen a stopped hosted operator's installed release provenance.

The app-scope tags carry only public source/run/vendor hashes, not credentials.
The window controller trusts the authenticated exact successful install run and
immutable repository release record rather than manually maintained image pins.
"""
from base64 import b64decode
from dataclasses import dataclass
import json
import re
import subprocess
from onboarding_release_schema import LEGACY, source_schema

REPO = "niobium-nz/intelliman"
WORKFLOW = ".github/workflows/install-hosted-operator.yml"
KEYS = ("intelliman-hosted-release-record", "intelliman-hosted-install-run", "intelliman-hosted-vendor-sha256")


def require(condition):
    if not condition:
        raise ValueError("The installed hosted operator release provenance was not verified.")


def gh(path):
    response = subprocess.run(["gh", "api", f"/repos/{REPO}/" + path], capture_output=True,
                              check=False, timeout=35)
    require(response.returncode == 0 and 0 < len(response.stdout) <= 512 * 1024)
    return json.loads(response.stdout)


def installed_release_metadata(tags, stage, fetch=gh):
    require(isinstance(tags, dict) and stage in ("TEST", "PROD"))
    if not any(key in tags for key in KEYS):
        return None
    require(all(key in tags and isinstance(tags[key], str) for key in KEYS))
    source, run_key, vendor = (tags[key] for key in KEYS)
    require(re.fullmatch(r"[a-f0-9]{40}", source) and re.fullmatch(r"[1-9][0-9]{0,17}/1", run_key)
            and re.fullmatch(r"[a-f0-9]{64}", vendor))
    run_id = int(run_key.split("/")[0])
    base = f"actions/runs/{run_id}/attempts/1"
    run = fetch(base)
    repos = [run.get("repository"), run.get("head_repository")]
    require(all(isinstance(repo, dict) and repo.get("full_name") == REPO and type(repo.get("id")) is int
                and repo["id"] > 0 for repo in repos) and repos[0]["id"] == repos[1]["id"])
    require(run.get("id") == run_id and run.get("run_attempt") == 1 and run.get("head_sha") == source
            and run.get("head_branch") == "main" and run.get("event") == "workflow_dispatch"
            and run.get("path") == WORKFLOW and run.get("status") == "completed" and run.get("conclusion") == "success"
            and run.get("display_title") == f"Hosted operator installation ({stage.lower()} / install)")
    page = fetch(base + "/jobs?per_page=100")
    jobs = page.get("jobs")
    require(isinstance(jobs, list) and type(page.get("total_count")) is int and 0 < len(jobs) == page["total_count"] <= 100)
    install = [job for job in jobs if job.get("name") == "Install or verify exact stopped hosted operator"]
    require(len(install) == 1)
    job = install[0]
    require(job.get("head_sha") == source and job.get("run_id") == run_id and job.get("run_attempt") == 1
            and job.get("status") == "completed" and job.get("conclusion") == "success")
    for name in ("Verify existing checked public image and one-time identity configuration", "Apply only exact stopped operator upgrade"):
        steps = [step for step in job.get("steps", []) if step.get("name") == name]
        require(len(steps) == 1 and steps[0].get("conclusion") == "success")
    file = fetch("contents/scripts/ci/catalog-release.json?ref=" + source)
    require(file.get("path") == "scripts/ci/catalog-release.json" and file.get("type") == "file"
            and file.get("encoding") == "base64" and type(file.get("size")) is int and 0 < file["size"] <= 65536)
    encoded = file.get("content")
    require(isinstance(encoded, str) and len(encoded) <= 100000)
    body = b64decode("".join(encoded.splitlines()), validate=True)
    require(len(body) == file["size"])
    value = json.loads(body)
    require(isinstance(value, dict) and set(value) == {"source", "run", "attempt", "image", "image_id"}
            and isinstance(value["source"], str) and re.fullmatch(r"[a-f0-9]{40}", value["source"])
            and isinstance(value["image"], str) and re.fullmatch(r"docker\.io/niobiumnz/intelliman@sha256:[a-f0-9]{64}", value["image"])
            and isinstance(value["image_id"], str) and re.fullmatch(r"sha256:[a-f0-9]{64}", value["image_id"])
            and all(type(value[key]) is int and value[key] > 0 for key in ("run", "attempt")))
    return value, vendor


@dataclass(frozen=True)
class VerifiedOnboardingRelease:
    image: str
    vendor: str
    image_source: str
    image_id: str
    schema: str


def resolve_release(record, vendor, fetch=gh):
    """Resolve schema from the already-verified immutable publication source.

    Caller must first verify the exact checked-publication / successful protected
    install provenance. No mutable app variable can select the schema.
    """
    require(isinstance(record, dict) and set(record) == {"source", "run", "attempt", "image", "image_id"}
            and isinstance(record.get("image"), str) and re.fullmatch(r"docker\.io/niobiumnz/intelliman@sha256:[a-f0-9]{64}", record["image"])
            and isinstance(record.get("image_id"), str) and re.fullmatch(r"sha256:[a-f0-9]{64}", record["image_id"])
            and isinstance(vendor, str) and re.fullmatch(r"[a-f0-9]{64}", vendor)
            and all(type(record.get(key)) is int and record[key] > 0 for key in ("run", "attempt")))
    disposition = source_schema(record["source"], fetch)
    return VerifiedOnboardingRelease(record["image"], vendor, record["source"], record["image_id"], disposition)


def installed_release_record(tags, stage, fetch=gh):
    installed = installed_release_metadata(tags, stage, fetch)
    return None if installed is None else resolve_release(*installed, fetch=fetch)


def installed_release(tags, stage, fetch=gh):
    # Historical readback callers retain their two-field compatibility while the
    # controller migration adopts immutable installed_release_record.
    installed = installed_release_metadata(tags, stage, fetch)
    return None if installed is None else (installed[0]["image"], installed[1])


def legacy_bootstrap_image(record, fetch=gh):
    # Historical pre-hosted bootstrap/smoke templates contain the old staged
    # configuration. They must not create a resource with a common-only image
    # until the representative shared fresh-host model has been reviewed.
    require(source_schema(record["source"], fetch) == LEGACY)
    return record["image"]
