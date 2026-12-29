"""Prepare a reviewable record for one already-authorized public Server image.

Read-only GitHub and public registry custody checks. Never create a Git
object/ref, dispatch a write, submit a review, merge or deploy. Agents submit
the exact proposed record through the normal independently reviewed PR process.
"""
import hashlib
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import stat
import sys
import zipfile
import xml.etree.ElementTree as ET

from release_freshness import Result, compare
from release_receipt import (IMAGE, MAX_ARCHIVE, REPOSITORY, WORKFLOW, identifier,
                             prepare_archive, selected_publication)
from standby_candidate import publication
from check_worker_parameters import unique

FILES = {"ordinary": "scripts/ci/direct-release.json", "optional": "scripts/ci/catalog-release.json"}
MONITOR_FILES = {
    "monitor-test": ("scripts/ci/monitor-release-test.json", "TEST"),
    "monitor-prod": ("scripts/ci/monitor-release-prod.json", "PROD"),
}
SENDER_FILES = {
    "sender-test": ("scripts/ci/sender-release-test.json", "TEST"),
    "sender-prod": ("scripts/ci/sender-release-prod.json", "PROD"),
}
ROLE_FILES = MONITOR_FILES | SENDER_FILES
INDEPENDENT_CONTRACT = "SourcePublicationV3"
MONITOR_CONTRACT = INDEPENDENT_CONTRACT
SERVER_PROJECT = "src/Intelliman.Server/Intelliman.Server.csproj"
INDEPENDENT_LABEL = "nz.co.niobium.intelliman.independent-source-publication"
CORE_FIELDS = {"source", "run", "attempt", "image", "image_id"}
MAX_RECORD = 64 * 1024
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


def role_record(data, target):
    require(target in ROLE_FILES and isinstance(data, bytes) and 0 < len(data) <= MAX_RECORD)
    role = "monitor" if target in MONITOR_FILES else "sender"
    environment = ROLE_FILES[target][1]
    record = json.loads(data, object_pairs_hook=unique)
    require(isinstance(record, dict) and set(record) == CORE_FIELDS | {"role", "environment", "queueContract"}
            and record["role"] == role and record["environment"] == environment
            and record["queueContract"] == INDEPENDENT_CONTRACT)
    try:
        core = publication(json.dumps({key: record[key] for key in CORE_FIELDS}).encode())
    except RuntimeError:
        raise ValueError("Exact eligible checked release pin is unconfirmed.") from None
    require(core["attempt"] == 1 and core["run"] < 10**15)
    return core | {"role": role, "environment": environment, "queueContract": INDEPENDENT_CONTRACT}


def role_normalized(record, target):
    value = role_record(json.dumps(record).encode(), target)
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def role_digest(record, target):
    return hashlib.sha256(role_normalized(record, target)).hexdigest()


def monitor_record(data, target):
    require(target in MONITOR_FILES)
    return role_record(data, target)


def monitor_normalized(record, target):
    require(target in MONITOR_FILES)
    return role_normalized(record, target)


def monitor_digest(record, target):
    require(target in MONITOR_FILES)
    return role_digest(record, target)


def sender_record(data, target):
    require(target in SENDER_FILES)
    record = role_record(data, target)
    # The reviewed sender proposal's canonical bytes must be the supplied
    # exact record. Semantic equivalence alone is not selected byte custody.
    require(data == role_normalized(record, target))
    return record


def sender_origin(profile, run, source):
    require(profile == "optional")
    origin = identifier(run)
    require(origin < 10**15)
    return origin, sha(source)


def declares_independent_contract(raw):
    # A bounded original project source declaration, not an evaluated
    # MSBuild graph or observed OCI config/runtime capability.
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_RECORD)
    source = raw.decode("utf-8")
    require("<!DOCTYPE" not in source.upper() and "<!ENTITY" not in source.upper() and "\0" not in source)
    try:
        root = ET.fromstring(source)
    except ET.ParseError:
        raise ValueError("Exact independent Server declaration is unconfirmed.") from None
    require(root.tag == "Project" and not any(key.casefold() == "condition" for key in root.attrib))
    # MSBuild item selectors may be wildcard, list, property/item/metadata
    # expressions, or implicit updates inside targets. None gives a static
    # same-document proof that another ContainerLabel cannot affect this
    # exact label. Accept only distinct fixed literal item selectors here.
    literal = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,255}")
    matches = []
    for group in root.iter():
        for item in group:
            if item.tag.rsplit("}", 1)[-1].casefold() != "containerlabel":
                continue
            require(item.tag == "ContainerLabel" and group.tag == "ItemGroup")
            selectors = [key for key in item.attrib
                         if key.rsplit("}", 1)[-1].casefold() in {"include", "remove", "update"}]
            require(len(selectors) == 1 and selectors[0] in ("Include", "Remove", "Update"))
            selector = selectors[0]
            address = item.attrib[selector]
            require(literal.fullmatch(address))
            # Exclude may only scope a fixed Include, never provide an
            # unresolved competing selector. Other operation metadata is
            # outside this deliberately narrow static source contract.
            require(set(item.attrib) <= {selector, "Value", "Condition", "Exclude"})
            if "Exclude" in item.attrib:
                require(selector == "Include" and literal.fullmatch(item.attrib["Exclude"])
                        and item.attrib["Exclude"].casefold() != INDEPENDENT_LABEL.casefold())
            if address.casefold() == INDEPENDENT_LABEL.casefold():
                matches.append((group, item))
    require(len(matches) == 1)
    group, item = matches[0]
    require(group in list(root) and group.tag == "ItemGroup" and not group.attrib
            and item.tag == "ContainerLabel" and item.attrib == {"Include": INDEPENDENT_LABEL, "Value": "3"}
            and len(item) == 0 and not (item.text or "").strip())
    return True


def exec_checked(args, *, body=None, timeout=45):
    result = subprocess.run(args, input=body, stdin=subprocess.DEVNULL if body is None else None,
                            capture_output=True, check=False, timeout=timeout)
    require(result.returncode == 0 and len(result.stdout) <= MAX_API)
    return result.stdout


@contextmanager
def _directory(path, flags, *, dir_fd=None):
    fd = os.open(path, flags, dir_fd=dir_fd)
    try:
        yield fd
    finally:
        os.close(fd)


def _epoch(value):
    return (value.st_dev, value.st_ino, value.st_mode, value.st_size, value.st_mtime_ns, value.st_ctime_ns)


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

    def role_pin(self, path, head):
        # The selected role's exact protected tree (not a filesystem miss or
        # a legacy record) determines whether a first record is possible.
        require(path in {item[0] for item in ROLE_FILES.values()})
        require(exec_checked(["git", "--no-replace-objects", "rev-parse", "HEAD"]).decode().strip() == sha(head))
        parent = exec_checked(["git", "--no-replace-objects", "ls-tree", "-z", "--full-tree", head, "--", "scripts/ci"])
        require(re.fullmatch(rb"040000 tree [0-9a-f]{40}\tscripts/ci\x00", parent))
        tree = exec_checked(["git", "--no-replace-objects", "ls-tree", "-z", "--full-tree", head, "--", path])
        named = re.fullmatch(rb"100644 blob ([0-9a-f]{40})\t" + re.escape(path.encode()) + rb"\x00", tree)
        require(tree == b"" or named is not None)
        # A staged-only addition/deletion or unresolved merge is not a clean
        # selected checkout, even if the on-disk name happens to match HEAD.
        index = exec_checked(["git", "--no-replace-objects", "ls-files", "--stage", "-z", "--", path])
        expected_index = (b"" if named is None else
                          b"100644 " + named.group(1) + b" 0\t" + path.encode() + b"\x00")
        require(index == expected_index)
        # Bind only the known checkout directory and leaf, never follow an
        # alias or interpret an unexpected local file as a first record.
        directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        filename = Path(path).name
        with _directory("scripts", directory_flags) as scripts:
            with _directory("ci", directory_flags, dir_fd=scripts) as ci:
                if tree == b"":
                    try:
                        os.stat(filename, dir_fd=ci, follow_symlinks=False)
                    except FileNotFoundError:
                        return None
                    require(False)
                flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                with os.fdopen(os.open(filename, flags, dir_fd=ci), "rb") as stream:
                    before = os.fstat(stream.fileno())
                    require(stat.S_ISREG(before.st_mode) and not before.st_mode & 0o111
                            and 0 < before.st_size <= MAX_RECORD)
                    raw = stream.read(MAX_RECORD + 1)
                    after = os.fstat(stream.fileno())
                    current = os.stat(filename, dir_fd=ci, follow_symlinks=False)
                    require(_epoch(before) == _epoch(after) == _epoch(current)
                            and len(raw) == before.st_size)
                    identity = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\x00" + raw).hexdigest()
                    require(identity == named.group(1).decode())
                    return raw

    def monitor_pin(self, path, head):
        require(path in {item[0] for item in MONITOR_FILES.values()})
        return self.role_pin(path, head)

    def sender_pin(self, path, head):
        require(path in {item[0] for item in SENDER_FILES.values()})
        return self.role_pin(path, head)

    def sender_contract_declared(self, source, head):
        for commit in (source, head):
            require(exec_checked(["git", "--no-replace-objects", "cat-file", "-t", sha(commit)]) == b"commit\n")
            leaf = exec_checked(["git", "--no-replace-objects", "ls-tree", "-z", "--full-tree", commit,
                                 "--", SERVER_PROJECT])
            entry = re.fullmatch(rb"100644 blob ([0-9a-f]{40})\t" + re.escape(SERVER_PROJECT.encode()) + rb"\x00", leaf)
            require(entry is not None)
            oid = entry.group(1).decode()
            size = exec_checked(["git", "--no-replace-objects", "cat-file", "-s", oid])
            require(re.fullmatch(rb"[1-9][0-9]{0,5}\n", size) and int(size) <= MAX_RECORD)
            raw = exec_checked(["git", "--no-replace-objects", "cat-file", "blob", oid])
            require(len(raw) == int(size) and hashlib.sha1(
                b"blob " + str(len(raw)).encode() + b"\x00" + raw).hexdigest() == oid)
            require(declares_independent_contract(raw))
        return True

    def current_head(self):
        return sha(self.api("git/ref/heads/main")["object"]["sha"])

    def source_ancestor(self, old, new):
        return subprocess.run(["git", "merge-base", "--is-ancestor", sha(old), sha(new)],
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=15).returncode == 0

    def role_source_ancestor(self, old, new):
        # A role-local pin is an exact original Git history claim, not a
        # history view affected by local replacement refs or tag peeling.
        old, new = sha(old), sha(new)
        for commit in (old, new):
            require(exec_checked(["git", "--no-replace-objects", "cat-file", "-t", commit]) == b"commit\n")
        return subprocess.run(["git", "--no-replace-objects", "merge-base", "--is-ancestor", old, new],
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=15).returncode == 0

    def monitor_source_ancestor(self, old, new):
        return self.role_source_ancestor(old, new)

    def sender_source_ancestor(self, old, new):
        return self.role_source_ancestor(old, new)


def choose(profile, head, native, *, target="legacy", origin_run="", origin_source=""):
    require(profile in FILES and (target == "legacy" or target in ROLE_FILES))
    role_local = target != "legacy"
    sender = target in SENDER_FILES
    if sender:
        bound_run, bound_source = sender_origin(profile, origin_run, origin_source)
    if role_local:
        path = ROLE_FILES[target][0]
        current_raw = native.sender_pin(path, head) if sender else native.monitor_pin(path, head)
        parse = sender_record if sender else monitor_record
        current = None if current_raw is None else parse(current_raw, target)
        current_core = None if current is None else {key: current[key] for key in CORE_FIELDS}
    else:
        path = FILES[profile]
        current = current_core = publication(Path(path).read_bytes())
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
        if role_local:
            # Same existing authenticated checked-image receipt and runtime
            # source comparison. A role-specific record never proves install.
            require(candidate["attempt"] == 1 and candidate["run"] < 10**15)
        if sender:
            # Bound origin is a positive check of the selected newest eligible
            # candidate, never a search override or an older-release fallback.
            require(candidate["run"] == bound_run and candidate["source"] == bound_source
                    and native.sender_contract_declared(candidate["source"], head) is True)
        if current_core is not None:
            ancestry = (native.sender_source_ancestor if sender else
                        native.monitor_source_ancestor if role_local else native.source_ancestor)
            require(ancestry(current_core["source"], candidate["source"]))
            if current_core != candidate:
                # No downgrade to an older exact run even if both source trees match.
                previous = native.api(f"actions/runs/{current_core['run']}/attempts/{current_core['attempt']}")
                require(previous.get("path") == WORKFLOW and previous.get("id") == current_core["run"]
                        and previous.get("head_sha") == current_core["source"]
                        and type(previous.get("run_number")) is int and type(original.get("run_number")) is int
                        and (original["run_number"], candidate["attempt"]) > (previous["run_number"], current_core["attempt"]))
                if role_local:
                    require(type(previous.get("run_attempt")) is int and previous["run_attempt"] == current_core["attempt"]
                            and previous.get("head_branch") == "main" and previous.get("status") == "completed"
                            and previous.get("conclusion") == "success")
        if not role_local:
            native.registry(candidate)
            return {"profile": profile, "path": path, "base": head, "record": candidate,
                    "recordSha256": digest(candidate), "changed": candidate != current}
        role = "sender" if sender else "monitor"
        record = role_record(json.dumps(candidate | {"role": role, "environment": ROLE_FILES[target][1],
                             "queueContract": INDEPENDENT_CONTRACT}).encode(), target)
        native.registry(candidate)
        return {"target": target, "profile": profile, "path": path, "base": head, "record": record,
                "recordSha256": role_digest(record, target), "currentRecordPresent": current is not None,
                "currentRecordSha256": None if current is None else role_digest(current, target),
                "changed": record != current}
    if not matched_inputs:
        raise AllCandidateInputsStale()
    raise ValueError("No compatible checked public receipt in the bounded recent main run inventory.")


def proposal(plan, head, *, origin_run="", origin_source=""):
    target = plan.get("target", "legacy")
    require(plan["base"] == sha(head) and plan["profile"] in FILES)
    if target == "legacy":
        require(plan["path"] == FILES[plan["profile"]] and plan["recordSha256"] == digest(plan["record"]))
    else:
        require(target in ROLE_FILES and plan["path"] == ROLE_FILES[target][0]
                and plan["recordSha256"] == role_digest(plan["record"], target)
                and type(plan["currentRecordPresent"]) is bool and type(plan["changed"]) is bool)
        prior = plan["currentRecordSha256"]
        require((plan["currentRecordPresent"] and isinstance(prior, str) and re.fullmatch(r"[0-9a-f]{64}", prior))
                or (not plan["currentRecordPresent"] and prior is None))
        require(plan["changed"] == (prior != plan["recordSha256"]))
    if target in SENDER_FILES:
        sender_origin(plan["profile"], origin_run, origin_source)
    require(bool(origin_run) == bool(origin_source))
    if origin_run:
        require(plan["record"]["run"] == identifier(origin_run)
                and plan["record"]["source"] == sha(origin_source)
                and plan["record"]["attempt"] == 1)
    report = {"schema": 1, "base": head, "profile": plan["profile"], "path": plan["path"],
              "record": plan["record"], "recordSha256": plan["recordSha256"],
              "changed": plan["changed"], "activation": False, "repositoryMutation": False}
    if target != "legacy":
        report.update(schema=2, target=target, currentRecordPresent=plan["currentRecordPresent"],
                      currentRecordSha256=plan["currentRecordSha256"])
    return report


def main():
    require(os.environ["GITHUB_REPOSITORY"] == REPOSITORY and os.environ["GITHUB_REF"] == "refs/heads/main"
            and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch" and os.environ["GITHUB_RUN_ATTEMPT"] == "1"
            and os.environ["GITHUB_REF_PROTECTED"] == "true")
    head = sha(os.environ["GITHUB_SHA"])
    require(exec_checked(["git", "rev-parse", "HEAD"]).decode().strip() == head)
    native = Native()
    require(native.current_head() == head)
    target = os.environ.get("TARGET", "legacy")
    profile = os.environ["PROFILE"]
    origin_run, origin_source = os.environ.get("BOUND_ORIGIN_RUN", ""), os.environ.get("BOUND_ORIGIN_SOURCE", "")
    if target in SENDER_FILES:
        sender_origin(profile, origin_run, origin_source)
        plan = choose(profile, head, native, target=target, origin_run=origin_run, origin_source=origin_source)
    else:
        plan = (choose(profile, head, native) if target == "legacy"
                else choose(profile, head, native, target=target))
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
