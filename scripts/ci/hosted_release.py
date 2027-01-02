"""Reopen a stopped hosted operator's installed release provenance.

The app-scope tags carry only public source/run/vendor hashes, not credentials.
The window controller trusts the authenticated exact successful install run and
immutable repository release record rather than manually maintained image pins.
"""
from base64 import b64decode
from dataclasses import dataclass, replace
import json
import re
import subprocess
from check_worker_parameters import unique
from onboarding_release_schema import LEGACY, source_schema
from onboarding_vendor_provenance import verified_vendor_sha256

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
    return json.loads(response.stdout, object_pairs_hook=unique)


def release_attempt(run_id, stage, fetch=gh, *, source=None, successful=True, operations=("install", "reconcile-stopped"),
                    report_phase=lambda _: None):
    """Verify the exact independently recorded protected workflow attempt.

    A failed attempt is useful only to identify the intended checked image
    for stopped reconciliation; it is never successful install provenance.
    """
    require(type(run_id) is int and run_id > 0 and stage in ("TEST", "PROD"))
    base = f"actions/runs/{run_id}/attempts/1"
    report_phase("installed-provenance-run")
    run = fetch(base)
    repos = [run.get("repository"), run.get("head_repository")]
    require(all(isinstance(repo, dict) and repo.get("full_name") == REPO and type(repo.get("id")) is int
                and repo["id"] > 0 for repo in repos) and repos[0]["id"] == repos[1]["id"])
    run_source = run.get("head_sha")
    require(isinstance(run_source, str) and re.fullmatch(r"[a-f0-9]{40}", run_source)
            and (source is None or source == run_source))
    modes = [operation for operation in operations
             if run.get("display_title") == f"Hosted operator installation ({stage.lower()} / {operation})"]
    require(len(modes) == 1)
    mode = modes[0]
    terminal = ("success",) if successful else ("failure", "cancelled", "timed_out")
    require(run.get("id") == run_id and run.get("run_attempt") == 1
            and run.get("head_branch") == "main" and run.get("event") == "workflow_dispatch"
            and run.get("path") == WORKFLOW and run.get("status") == "completed"
            and run.get("conclusion") in terminal)
    report_phase("installed-provenance-job")
    page = fetch(base + "/jobs?per_page=100")
    jobs = page.get("jobs")
    require(isinstance(jobs, list) and type(page.get("total_count")) is int and 0 < len(jobs) == page["total_count"] <= 100)
    install = [job for job in jobs if job.get("name") == "Install or verify exact stopped hosted operator"]
    require(len(install) == 1)
    job = install[0]
    # A workflow can fail/cancel after the actual job succeeded. That still
    # identifies an attempted target, never a qualified installation when
    # the overall run did not succeed.
    job_terminal = terminal if successful else (*terminal, "success")
    require(job.get("head_sha") == run_source and job.get("run_id") == run_id and job.get("run_attempt") == 1
            and job.get("status") == "completed" and job.get("conclusion") in job_terminal)
    for name, decisions in (
            ("Verify existing checked public image and one-time identity configuration", ("success",)),
            ("Apply only exact stopped operator upgrade", ("success",) if successful else
             ("success", "failure", "cancelled", "timed_out"))):
        steps = [step for step in job.get("steps", []) if step.get("name") == name]
        require(len(steps) == 1 and steps[0].get("conclusion") in decisions)
    report_phase("installed-provenance-publication")
    file = fetch("contents/scripts/ci/catalog-release.json?ref=" + run_source)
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
    return value, run_source, mode


def installed_release_metadata(tags, stage, fetch=gh, *, report_phase=lambda _: None):
    report_phase("installed-provenance-tags")
    require(isinstance(tags, dict) and stage in ("TEST", "PROD"))
    relevant = [key for key in tags if isinstance(key,str) and key.lower() in KEYS]
    if not relevant:
        return None
    require(set(relevant) == set(KEYS) and all(isinstance(tags[key], str) for key in KEYS))
    source, run_key, vendor = (tags[key] for key in KEYS)
    require(re.fullmatch(r"[a-f0-9]{40}", source) and re.fullmatch(r"[1-9][0-9]{0,17}/1", run_key)
            and re.fullmatch(r"[a-f0-9]{64}", vendor))
    run_id=int(run_key.split("/")[0])
    operations=("install","reconcile-stopped","reconcile-historical-stopped") if stage=="TEST" else ("install","reconcile-stopped")
    value, _, kind = release_attempt(run_id, stage, fetch, source=source, operations=operations, report_phase=report_phase)
    report_phase("installed-provenance-vendor")
    verified_vendor = verified_vendor_sha256(source,fetch)
    require(vendor == verified_vendor)
    if kind=="reconcile-historical-stopped":
        # Distinct fixed historical recovery does not identify its model
        # from the fresh checked catalog of the recovery run.
        require(stage=="TEST")
        from poc_operator_historical_reopen import reopen
        value=reopen(source,run_id,verified_vendor,value,fetch)
        kind="reconcile-stopped"
    return value, verified_vendor, kind


def failed_install_record(run_id, stage, target, vendor, fetch=gh):
    value, source, _ = release_attempt(run_id, stage, fetch, successful=False, operations=("install",))
    require(value == target and verified_vendor_sha256(source,fetch) == vendor)
    return source


def reconciliation_prior(tags, stage, target, vendor, failed_run, fetch=gh):
    """Verify old success or the exact failed-attempt tag; never bless it.

    The explicitly selected failed installation must name the current checked
    release. A successful prior reconciliation is idempotent. If the receipt
    write itself was uncertain, the failed exact install/reconcile tag can be
    reopened without treating it as a successfully installed release.
    """
    failed_source = failed_install_record(failed_run, stage, target, vendor, fetch)
    require(isinstance(tags,dict) and all(key in tags and isinstance(tags[key],str) for key in KEYS)
            and {key for key in tags if isinstance(key,str) and key.lower() in KEYS} == set(KEYS))
    try:
        prior = installed_release_record(tags,stage,fetch)
    except (ValueError, RuntimeError, KeyError, TypeError, OSError):
        source, run_key, tag_vendor = (tags[key] for key in KEYS)
        require(re.fullmatch(r"[a-f0-9]{40}",source) and re.fullmatch(r"[1-9][0-9]{0,17}/1",run_key)
                and tag_vendor == vendor)
        run_id=int(run_key.split("/")[0])
        if run_id == failed_run:
            require(source == failed_source)
        else:
            value, _, _ = release_attempt(run_id,stage,fetch,source=source,successful=False,
                                          operations=("reconcile-stopped",))
            require(value == target and verified_vendor_sha256(source,fetch) == vendor)
        return False
    require(prior is not None)
    if prior.image == target["image"]:
        require(prior.image_source == target["source"] and prior.image_id == target["image_id"]
                and prior.vendor == vendor and prior.install_kind == "reconcile-stopped")
        return True
    return False


@dataclass(frozen=True)
class VerifiedOnboardingRelease:
    image: str
    vendor: str
    image_source: str
    image_id: str
    schema: str
    install_kind: str = "install"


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


def installed_release_record(tags, stage, fetch=gh, *, report_phase=lambda _: None):
    installed = installed_release_metadata(tags, stage, fetch, report_phase=report_phase)
    if installed is None:
        return None
    record, vendor, kind = installed
    report_phase("installed-image-schema")
    return replace(resolve_release(record, vendor, fetch=fetch), install_kind=kind)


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
