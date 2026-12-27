"""IM-111 / #220. Authenticate the halted preparation before Azure sign-in.

All GitHub reads are GETs in the owning repository. Never execute historical
code or extract an archive to disk. Only the validated aggregate files cross
the boundary into the existing read-only Azure step.
"""
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import zipfile
import zlib

from checked_release_pin import Native, exec_checked
from edge_handoff_reconciliation import (
    HALTED_IMAGE, HALTED_PUBLICATION, HALTED_RUN, HALTED_SOURCE, MAX, NUMBER, REPOSITORY, SHA,
    canonical, checked_record, digest, require, unique, validate_origin, workflow_context,
)
from release_freshness import Result, compare
from release_receipt import MAX_ARCHIVE, complete_page, prepare_archive, selected_publication
from standby_candidate import publication

REPOSITORY_ID = 1495945697
# Original GitHub artifact identities and ZIP SHA-256 values. The uncompressed
# plan and journal are independently pinned by the readback consumer.
HALTED_ARTIFACTS = {
    "stopped-routing-plan": (17914050825, "35a118bee2a99dd887a05d186e88a97609d87522bf9882dbb11e69b8031621a2"),
    "stopped-routing-preparation": (17913942147, "851be72a2363d6bdb8ffc9c801e1c9ee4989f49400971f5ee9fd989995abbcba"),
    "publication-receipt": (17906871637, "e4c21ff7fd4d57f61757a013f4c3cc13e6ab1a9b88690e3ae904ecb8afde7772"),
}


class MissingArtifact(ValueError):
    pass


class ExpiredArtifact(ValueError):
    pass


def metadata(api, path):
    return json.loads(api(path, raw=True), object_pairs_hook=unique)


def origin(api, prior_run, stage):
    require(NUMBER.fullmatch(prior_run) and stage in ("TEST", "PROD"))
    run = metadata(api, f"actions/runs/{prior_run}")
    require(run["display_title"] == f"Stopped routing revision ({stage.lower()} / prepare-stopped)")
    result = {key: run[key] for key in ("id", "run_attempt", "event", "head_branch", "head_sha",
                                        "status", "conclusion", "path", "workflow_id")}
    for field in ("repository", "head_repository"):
        require(type(run[field]["id"]) is int and run[field]["id"] == REPOSITORY_ID)
        result[field] = run[field]["full_name"]
    validate_origin(result, prior_run)
    return result


def archive(api, page, name, run, source, *, expected=None):
    items = [row for row in complete_page(page, "artifacts") if row.get("name") == name]
    if not items:
        raise MissingArtifact()
    require(len(items) == 1)
    item = items[0]
    if item.get("expired") is True:
        raise ExpiredArtifact()
    aid, size, bound = item["id"], item["size_in_bytes"], item["workflow_run"]
    require(item["expired"] is False and type(aid) is int and 0 < aid < 10**18
            and type(size) is int and 0 < size <= MAX_ARCHIVE
            and type(bound["id"]) is int and bound["id"] == run
            and bound["head_sha"] == source and bound["head_branch"] == "main"
            and all(type(bound[k]) is int and bound[k] == REPOSITORY_ID
                    for k in ("repository_id", "head_repository_id")))
    if expected is not None:
        require(aid == expected[0] and item["digest"] == "sha256:" + expected[1])
    raw = api(f"actions/artifacts/{aid}/zip", raw=True)
    require(len(raw) == size and item["digest"] == "sha256:" + digest(raw))
    return raw


def aggregate(raw, filename):
    with zipfile.ZipFile(io.BytesIO(raw)) as bundle:
        member, = bundle.infolist()
        require(member.orig_filename == member.filename == filename
                and stat.S_IFMT(member.external_attr >> 16) in (0, stat.S_IFREG)
                and member.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                and 0 < member.file_size <= MAX)
        with bundle.open(member) as stream:
            value = stream.read(MAX + 1)
        require(len(value) == member.file_size)
        return value


def historical_publication(api):
    # Parse exactly one known historical Git blob as data. The current
    # catalog still passes the normal independent workflow gate.
    pin = publication(exec_checked(["git", "--no-replace-objects", "cat-file", "blob",
                                    HALTED_SOURCE + ":scripts/ci/catalog-release.json"]))
    require(pin["run"] == HALTED_PUBLICATION and pin["attempt"] == 1 and pin["image"] == HALTED_IMAGE
            and compare(pin["source"], HALTED_SOURCE) is Result.MATCH)
    base = f"actions/runs/{HALTED_PUBLICATION}"
    run = metadata(api, base)
    require(type(run["workflow_id"]) is int and run["workflow_id"] == 454829223)
    jobs = metadata(api, base + "/attempts/1/jobs?per_page=100")
    page = metadata(api, base + "/artifacts?per_page=100")
    expected = HALTED_ARTIFACTS["publication-receipt"]
    raw = archive(api, page, "publication-receipt-1", pin["run"], pin["source"], expected=expected)
    selection = selected_publication(run, jobs, page, repository=REPOSITORY, source=pin["source"],
                                     run=str(pin["run"]), attempt="1")
    require(selection["ready"] and selection["artifact_id"] == expected[0])
    receipt = prepare_archive(raw, expected_digest=selection["artifact_digest"],
                              source=pin["source"], run=pin["run"], attempt=1)
    require(receipt == {"profile": "optional", "record": pin})
    # A rerun during receipt retrieval invalidates first-attempt custody.
    latest = metadata(api, base)
    require(type(latest["workflow_id"]) is int and latest["workflow_id"] == run["workflow_id"])
    require(selected_publication(latest, jobs, page, repository=REPOSITORY, source=pin["source"],
                                 run=str(pin["run"]), attempt="1") == selection)


def collect(api, prior_run, stage, head, root):
    meta = origin(api, prior_run, stage)
    source = meta["head_sha"]
    require(SHA.fullmatch(head) and source.encode() in exec_checked(
        ["git", "--no-replace-objects", "rev-list", "--first-parent", head]).splitlines())
    historical = prior_run == HALTED_RUN
    if historical:
        require(source == HALTED_SOURCE)
    page = metadata(api, f"actions/runs/{prior_run}/artifacts?per_page=100")

    def artifact(prefix):
        raw = archive(api, page, f"{prefix}-{prior_run}-1", int(prior_run), source,
                      expected=HALTED_ARTIFACTS[prefix] if historical else None)
        return aggregate(raw, prefix + ".json")

    plan = artifact("stopped-routing-plan")
    journal = artifact("stopped-routing-preparation")
    record = checked_record(meta, plan, journal, stage, prior_run)
    if historical:
        historical_publication(api)
    # Reconcile attempt changes during download before handing off to Azure.
    require(origin(api, prior_run, stage) == meta)
    root.mkdir(mode=0o700)
    for folder, name, body in (("metadata", "run.json", canonical(meta)),
                               ("plan", "stopped-routing-plan.json", plan),
                               ("journal", "stopped-routing-preparation.json", journal)):
        (root / folder).mkdir(mode=0o700)
        with (root / folder / name).open("xb") as output:
            output.write(body)
    return digest(canonical(record))


def main():
    env = os.environ
    _, prior_run, stage = workflow_context(env)
    native = Native()
    head = env["GITHUB_SHA"]
    root = Path(env["RUNNER_TEMP"]).resolve(strict=True) / "edge-reconciliation"
    checksum = collect(native.api, prior_run, stage, head, root)
    require(native.current_head() == head)
    with open(env["GITHUB_OUTPUT"], "a", encoding="ascii") as output:
        output.write("sha256=" + checksum + "\n")


if __name__ == "__main__":
    try:
        main()
    except MissingArtifact:
        sys.exit("STOP - required original GitHub artifact missing. No Azure inspection or retry.")
    except ExpiredArtifact:
        sys.exit("STOP - required original GitHub artifact expired. No Azure inspection or retry.")
    except (KeyError, TypeError, AttributeError, ValueError, RuntimeError, OSError, OverflowError, EOFError,
            subprocess.SubprocessError, zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error):
        sys.exit("STOP - prior GitHub evidence unavailable or inconsistent. No Azure inspection or retry.")
