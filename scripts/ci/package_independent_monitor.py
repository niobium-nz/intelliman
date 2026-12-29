"""Public-source-only independent TEST monitor package, never native installation."""
from copy import deepcopy
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
import zlib

ROOT = Path(__file__).resolve().parents[2]
PIN = "scripts/ci/monitor-release-test.json"
FILES = (
    "scripts/ci/check_worker_parameters.py",
    "scripts/ci/package_independent_monitor.py",
    PIN,
    "scripts/direct/edge/independent_monitor_native_admission.py",
    "scripts/direct/edge/stage_edge.py",
    "scripts/direct/edge/test/queues.yaml",
)
MANIFEST = "independent-monitor-test-package.json"
MAX_FILE = 128 * 1024
MAX_ARCHIVE = 1024 * 1024
MAX_TAR = 1024 * 1024 + 64 * 1024
CONTRACT = "SourcePublicationV3"


def require(ok):
    if not ok:
        raise ValueError("Exact independent monitor source package is unconfirmed.")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sha(value, length):
    require(isinstance(value, str) and re.fullmatch("[0-9a-f]{" + str(length) + "}", value))
    return value


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result)
        result[key] = value
    return result


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")


def monitor_pin(data):
    ensure = {"source", "run", "attempt", "image", "image_id", "role", "environment", "queueContract"}
    require(isinstance(data, bytes) and 0 < len(data) <= 65536)
    record = json.loads(data, object_pairs_hook=unique)
    require(isinstance(record, dict) and set(record) == ensure and record["role"] == "monitor"
            and record["environment"] == "TEST" and record["queueContract"] == CONTRACT
            and type(record["run"]) is int and 0 < record["run"] < 10**15
            and type(record["attempt"]) is int and record["attempt"] == 1)
    sha(record["source"], 40)
    require(isinstance(record["image"], str) and re.fullmatch(r"docker[.]io/niobiumnz/intelliman@sha256:[a-f0-9]{64}", record["image"])
            and isinstance(record["image_id"], str) and re.fullmatch(r"sha256:[a-f0-9]{64}", record["image_id"]))
    require(data == (json.dumps(record, indent=2, sort_keys=True) + "\n").encode())
    return record


def epoch(meta):
    return (meta.st_dev, meta.st_ino, meta.st_mode, meta.st_uid, meta.st_nlink,
            meta.st_size, meta.st_mtime_ns, meta.st_ctime_ns)


def held_checked_leaf(parent_fd, leaf, *, owner_uid=None):
    fd = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
    try:
        before = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1
                and stat.S_IMODE(before.st_mode) == 0o644 and 0 < before.st_size <= MAX_FILE
                and (owner_uid is None or before.st_uid == owner_uid))
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(MAX_FILE + 1)
        identity = epoch(before)
        require(epoch(os.fstat(fd)) == identity
                == epoch(os.stat(leaf, dir_fd=parent_fd, follow_symlinks=False)) and len(raw) == before.st_size)
        return fd, identity, raw
    except BaseException:
        os.close(fd)
        raise


def checked_leaf(parent_fd, leaf, *, owner_uid=None):
    fd, _, raw = held_checked_leaf(parent_fd, leaf, owner_uid=owner_uid)
    os.close(fd)
    return raw


def checked_file(root, name):
    require(name in FILES or name == MANIFEST)
    root = Path(root)
    require(root.is_absolute() and root.resolve(strict=True) == root)
    parts = name.split("/")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptors = [os.open(root, directory_flags)]
    try:
        for part in parts[:-1]:
            descriptors.append(os.open(part, directory_flags, dir_fd=descriptors[-1]))
        return checked_leaf(descriptors[-1], parts[-1])
    finally:
        for fd in reversed(descriptors):
            os.close(fd)


def manifest(files, source, tree, fixture_run):
    require(set(files) == set(FILES) and type(fixture_run) is int and 0 < fixture_run < 10**15)
    for raw in files.values():
        require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_FILE)
    record = monitor_pin(files[PIN])
    return {"schema": 1, "role": "monitor", "environment": "TEST", "queueContract": CONTRACT,
            "source": sha(source, 40), "tree": sha(tree, 40), "fixtureRun": fixture_run, "fixtureAttempt": 1,
            "monitorRecordSha256": digest(files[PIN]), "monitorRecord": record,
            "files": {name: {"sha256": digest(content), "bytes": len(content), "mode": "100644"}
                      for name, content in files.items()}}


def canonical_tar(files):
    blob = io.BytesIO()
    with tarfile.open(fileobj=blob, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, content in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.mode = 0o644
            info.uid = info.gid = info.mtime = 0
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    return blob.getvalue()


def create(files, source, tree, fixture_run):
    selected = deepcopy(files)
    selected[MANIFEST] = canonical(manifest(files, source, tree, fixture_run))
    tar = canonical_tar(selected)
    require(len(tar) <= MAX_TAR)
    blob = io.BytesIO()
    with gzip.GzipFile(fileobj=blob, mode="wb", filename="", mtime=0, compresslevel=9) as out:
        out.write(tar)
    result = blob.getvalue()
    require(len(result) <= MAX_ARCHIVE)
    return result


def verify(body, *, expected_source, expected_tree, expected_fixture_run, expected_record_sha256, expected_package_sha256):
    """Verify supplied public bytes, not acquire or authorize a trusted package."""
    require(isinstance(body, bytes) and 0 < len(body) <= MAX_ARCHIVE
            and digest(body) == sha(expected_package_sha256, 64))
    # A single bounded gzip member, no trailing members/data, and exactly the
    # canonical uncompressed USTAR form. Do not depend on identical zlib builds.
    require(body.startswith(b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\xff"))
    stream = zlib.decompressobj(31)
    try:
        tar = stream.decompress(body, MAX_TAR + 1)
    except zlib.error:
        raise ValueError("Exact independent monitor source package is unconfirmed.") from None
    require(len(tar) <= MAX_TAR and stream.eof and not stream.unused_data and not stream.unconsumed_tail)
    selected = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(tar), mode="r:") as archive:
            for member in archive:
                require(member.name in set(FILES) | {MANIFEST} and member.name not in selected
                        and member.isfile() and member.mode == 0o644 and member.uid == member.gid == member.mtime == 0
                        and not member.pax_headers and 0 < member.size <= MAX_FILE)
                with archive.extractfile(member) as content:
                    data = content.read(MAX_FILE + 1)
                require(len(data) == member.size)
                selected[member.name] = data
    except (tarfile.TarError, OSError, TypeError):
        raise ValueError("Exact independent monitor source package is unconfirmed.") from None
    require(set(selected) == set(FILES) | {MANIFEST} and canonical_tar(selected) == tar)
    fields = selected.pop(MANIFEST)
    expected = manifest(selected, expected_source, expected_tree, expected_fixture_run)
    require(canonical(expected) == fields and expected["monitorRecordSha256"] == sha(expected_record_sha256, 64))
    return {**expected, "packageSha256": expected_package_sha256, "sourceOnly": True,
            "actualNativeRegistrationVerified": False, "actualInstallation": False, "activation": False}, selected


class VerifiedLocalPackage:
    """Check an already placed owner-local package against supplied public evidence.

    Does not extract anything or establish where the package/expected digest
    came from. A separate authenticated intake and exact native admission are
    prerequisites; this checks sampled local custody before use.
    """
    def __init__(self, root, body, **expected):
        self.root = Path(root)
        self._summary, self._files = verify(body, **expected)
        self._files[MANIFEST] = canonical({
            key: value for key, value in self._summary.items()
            if key not in ("packageSha256", "sourceOnly", "actualNativeRegistrationVerified", "actualInstallation", "activation")
        })
        self.check()

    @property
    def summary(self):
        return deepcopy(self._summary)

    def check(self):
        # Sample one fixed complete tree using held no-follow descriptors.
        # No arbitrary directory walk: each directory may expose exactly
        # its bounded expected children before and after all member reads.
        uid = os.getuid()
        require(uid == os.geteuid() and self.root.is_absolute() and self.root.resolve(strict=True) == self.root)
        children = {"": {}}
        for name in self._files:
            parts = name.split("/")
            parent = ""
            for part in parts[:-1]:
                existing = children[parent].get(part, "directory")
                require(existing == "directory")
                children[parent][part] = "directory"
                parent = (parent + "/" + part).lstrip("/")
                children.setdefault(parent, {})
            require(parts[-1] not in children[parent])
            children[parent][parts[-1]] = "file"

        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        descriptors = {}
        epochs = {}
        held_leaves = {}

        def directory_identity(fd, *, root=False):
            value = os.fstat(fd)
            require(stat.S_ISDIR(value.st_mode) and value.st_uid == uid
                    and (stat.S_IMODE(value.st_mode) == 0o700 if root else not value.st_mode & 0o022))
            return epoch(value)

        def membership(relative):
            expected = children[relative]
            observed = set()
            with os.scandir(descriptors[relative]) as entries:
                for entry in entries:
                    require(entry.name in expected and entry.name not in observed and len(observed) < len(expected))
                    observed.add(entry.name)
            require(observed == set(expected))

        try:
            descriptors[""] = os.open(self.root, flags)
            epochs[""] = directory_identity(descriptors[""], root=True)
            require(epoch(self.root.lstat()) == epochs[""])
            for relative in sorted((name for name in children if name), key=lambda name: (name.count("/"), name)):
                parent, _, leaf = relative.rpartition("/")
                descriptors[relative] = os.open(leaf, flags, dir_fd=descriptors[parent])
                epochs[relative] = directory_identity(descriptors[relative])
                require(epoch(os.stat(leaf, dir_fd=descriptors[parent], follow_symlinks=False)) == epochs[relative])
            for relative in children:
                membership(relative)
            for name, expected in self._files.items():
                parent, _, leaf = name.rpartition("/")
                fd, identity, raw = held_checked_leaf(descriptors[parent], leaf, owner_uid=uid)
                held_leaves[name] = (fd, identity)
                require(raw == expected)
            # Both attachment to the held parent and directory contents must
            # still agree. These are sampled observations, not an atomic
            # filesystem transaction or authority over other host processes.
            for relative in reversed(list(descriptors)):
                membership(relative)
                require(directory_identity(descriptors[relative], root=not relative) == epochs[relative])
                if relative:
                    parent, _, leaf = relative.rpartition("/")
                    require(epoch(os.stat(leaf, dir_fd=descriptors[parent], follow_symlinks=False)) == epochs[relative])
            # The last member must not make an earlier member's positive byte
            # observation stale. In-place writes need not change a parent
            # directory's epoch, so retain and recheck every selected leaf.
            for name, (fd, identity) in held_leaves.items():
                parent, _, leaf = name.rpartition("/")
                require(epoch(os.fstat(fd)) == identity
                        == epoch(os.stat(leaf, dir_fd=descriptors[parent], follow_symlinks=False)))
            require(self.root.resolve(strict=True) == self.root and epoch(self.root.lstat()) == epochs[""])
        finally:
            for fd, _ in reversed(list(held_leaves.values())):
                os.close(fd)
            for fd in reversed(list(descriptors.values())):
                os.close(fd)


def git_read(root, *args):
    result = subprocess.run(["git", "--no-replace-objects", *args], cwd=root,
                            stdin=subprocess.DEVNULL, capture_output=True, check=False, timeout=20)
    require(result.returncode == 0 and len(result.stdout) <= 65536)
    return result.stdout


def checked_checkout(root, source, tree):
    require(git_read(root, "rev-parse", "HEAD") == (source + "\n").encode()
            and git_read(root, "cat-file", "-t", source) == b"commit\n"
            and git_read(root, "rev-parse", source + "^{tree}") == (tree + "\n").encode())
    files = {}
    for name in FILES:
        entry = git_read(root, "ls-tree", "-z", "--full-tree", source, "--", name)
        found = re.fullmatch(rb"100644 blob ([a-f0-9]{40})\t" + re.escape(name.encode()) + rb"\x00", entry)
        require(found is not None and git_read(root, "ls-files", "--stage", "-z", "--", name)
                == b"100644 " + found.group(1) + b" 0\t" + name.encode() + b"\x00")
        raw = checked_file(root, name)
        require(hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\x00" + raw).hexdigest().encode() == found.group(1))
        files[name] = raw
    return files


def main(output):
    # This is a protected, post-success hosted synthetic fixture artifact job.
    # It only emits public source, not an authorized native intake/installation.
    require(os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("GITHUB_REPOSITORY") == "niobium-nz/intelliman"
            and os.environ.get("GITHUB_REF") == "refs/heads/main"
            and os.environ.get("GITHUB_REF_PROTECTED") == "true"
            and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and os.environ.get("GITHUB_RUN_ATTEMPT") == "1"
            and os.environ.get("GITHUB_WORKFLOW_REF") == "niobium-nz/intelliman/.github/workflows/edge-staging.yml@refs/heads/main"
            and os.environ.get("GITHUB_WORKFLOW_SHA") == os.environ.get("GITHUB_SHA")
            and os.environ.get("INDEPENDENT_MONITOR_PACKAGE") == "true"
            and Path.cwd().resolve() == ROOT)
    source = sha(os.environ.get("GITHUB_SHA"), 40)
    tree = sha(git_read(ROOT, "rev-parse", source + "^{tree}").decode().strip(), 40)
    fixture_run = int(os.environ["GITHUB_RUN_ID"])
    files = checked_checkout(ROOT, source, tree)
    from release_freshness import Result, compare
    require(compare(monitor_pin(files[PIN])["source"], source) is Result.MATCH)
    body = create(files, source, tree, fixture_run)
    summary, _ = verify(body, expected_source=source, expected_tree=tree, expected_fixture_run=fixture_run,
                        expected_record_sha256=digest(files[PIN]), expected_package_sha256=digest(body))
    with Path(output).open("xb") as stream:
        stream.write(body)
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 2)
        main(sys.argv[1])
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError):
        sys.exit("STOP - independent monitor TEST public source package unconfirmed. No installation.")
