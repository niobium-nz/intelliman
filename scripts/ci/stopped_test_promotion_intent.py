"""Offline-only provenance rehearsal for a future reviewed TEST promotion intent.

This command proves only local Git object shape. It has no API client, runner
token, dispatch, native review, admission or deployment authority.
"""
import hashlib
import json
import os
import re
import subprocess
import sys

from release_freshness import INPUTS
from standby_candidate import publication

REPO = "niobium-nz/intelliman"
REQUEST = "scripts/ci/stopped-test-promotion-request.json"
PIN = "scripts/ci/catalog-release.json"
OPERATION = "test-install-and-verify"
MAX_FILE = 2048
MAX_COMMIT = 64 * 1024
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
IMAGE = re.compile(r"docker\.io/niobiumnz/intelliman@sha256:[0-9a-f]{64}")
FIELDS = frozenset(("schema", "sourceBeforeIntent", "targetEnvironment", "operation",
                    "catalogRecordSha256", "image", "requestId"))


def require(ok):
    if not ok:
        raise ValueError("Local TEST intent provenance unconfirmed.")


def matches(regex, value):
    return isinstance(value, str) and regex.fullmatch(value) is not None


def canonical(value):
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii")


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result)
        result[key] = value
    return result


def request_id(request):
    # Fixed repository and domain separator; no arbitrary operation or target.
    # Different intent IDs do not authorize retry of a possibly executed action.
    payload = {key: request[key] for key in sorted(FIELDS - {"requestId"})}
    return hashlib.sha256(b"intelliman/stopped-test-promotion/v1\0" + REPO.encode("ascii")
                          + b"\0" + canonical(payload)).hexdigest()


def parse_request(raw):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_FILE)
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    require(isinstance(value, dict) and set(value) == FIELDS
            and type(value["schema"]) is int and value["schema"] == 1
            and value["operation"] == OPERATION and value["targetEnvironment"] == "test"
            and matches(SHA, value["sourceBeforeIntent"])
            and matches(DIGEST, value["catalogRecordSha256"])
            and matches(IMAGE, value["image"])
            and matches(DIGEST, value["requestId"]))
    require(raw == canonical(value) and value["requestId"] == request_id(value))
    return value


def parse_pin(raw):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_FILE)
    try:
        record = publication(raw)
    except RuntimeError:
        # The trusted shared release validator uses RuntimeError for an
        # invalid typed record. Normalize its refusal at this boundary.
        raise ValueError("Local TEST intent provenance unconfirmed.") from None
    require(record["attempt"] == 1 and record["run"] < 10**18 and raw == canonical(record))
    return record


# Read from known commit objects, never a checkout request, arbitrary path,
# replacement object, shell fragment, hook, user-supplied Git config or URL.
# No credentials inherited, and no transport/lazy fetch is permitted.
def git(*args, limit=MAX_COMMIT):
    env = {"PATH": os.defpath, "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_GRAFT_FILE": os.devnull, "GIT_ALLOW_PROTOCOL": "",
           "GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
    result = subprocess.run(["git", "--no-replace-objects", *args], env=env,
                            stdin=subprocess.DEVNULL, capture_output=True, check=False, timeout=20)
    require(result.returncode == 0 and len(result.stdout) <= limit)
    return result.stdout


def commit(value):
    require(matches(SHA, value) and git("cat-file", "-t", value, limit=16) == b"commit\n")
    size = git("cat-file", "-s", value, limit=20)
    require(size.strip().isdigit() and 0 < int(size) <= MAX_COMMIT)
    raw = git("cat-file", "-p", value)
    require(len(raw) == int(size))
    header = raw.split(b"\n\n", 1)[0]
    first, *rest = header.splitlines()
    require(first.startswith(b"tree "))
    tree = first[5:].decode("ascii")
    parents = [line[7:].decode("ascii") for line in rest if line.startswith(b"parent ")]
    require(matches(SHA, tree) and all(matches(SHA, parent) for parent in parents))
    return tree, parents


def read_regular(source, path):
    require(matches(SHA, source) and path in (REQUEST, PIN))
    row = git("ls-tree", "-z", source, "--", path, limit=256)
    match = re.fullmatch(rb"100644 blob ([a-f0-9]{40})\t" + re.escape(path.encode("ascii")) + rb"\0", row)
    require(match is not None)
    blob = match[1].decode("ascii")
    size = git("cat-file", "-s", blob, limit=20)
    require(size.strip().isdigit() and 0 < int(size) <= MAX_FILE)
    raw = git("cat-file", "blob", blob, limit=MAX_FILE)
    require(len(raw) == int(size))
    return raw


def rehearse(merged, reviewed_head):
    # This process is intentionally incapable of proving current protected main,
    # native PR/reviews/CI, prior attempt custody, or operational authorization.
    require(matches(SHA, merged) and matches(SHA, reviewed_head) and merged != reviewed_head)
    require(git("rev-parse", "--is-shallow-repository", limit=8) == b"false\n")
    tree, parents = commit(merged)
    require(len(parents) == 1)
    parent = parents[0]
    commit(parent)
    reviewed_tree, _ = commit(reviewed_head)
    require(reviewed_tree == tree)
    require(git("merge-base", "--all", parent, reviewed_head, limit=41) == (parent + "\n").encode("ascii"))
    changes = git("diff-tree", "-r", "--no-commit-id", "--no-renames", "--no-ext-diff",
                  "--no-textconv", "--ignore-submodules=none", "--name-only", "-z", parent, merged)
    require(changes == REQUEST.encode("ascii") + b"\0")
    raw = read_regular(merged, REQUEST)
    request = parse_request(raw)
    require(request["sourceBeforeIntent"] == parent)
    pin_raw = read_regular(parent, PIN)
    require(read_regular(merged, PIN) == pin_raw)
    pin = parse_pin(pin_raw)
    require(hashlib.sha256(pin_raw).hexdigest() == request["catalogRecordSha256"]
            and pin["image"] == request["image"])
    commit(pin["source"])
    git("merge-base", "--is-ancestor", pin["source"], parent, limit=0)
    git("diff", "--quiet", "--no-ext-diff", "--no-textconv", "--ignore-submodules=none", pin["source"], merged, "--", *INPUTS, limit=0)
    return {
        "schema": 1, "classification": "local-source-shape-only",
        "merged": merged, "base": parent, "reviewedHeadClaim": reviewed_head, "tree": tree,
        "requestId": request["requestId"], "requestSha256": hashlib.sha256(raw).hexdigest(),
        "catalogRecordSha256": request["catalogRecordSha256"], "image": pin["image"],
        "operation": OPERATION, "targetEnvironment": "test", "dispatchAuthorized": False,
        "nativeEvidenceVerified": False, "installedStateVerified": False,
    }


def main(args):
    try:
        require(len(args) == 2)
        print(json.dumps(rehearse(*args), sort_keys=True))
        return 0
    except (ValueError, TypeError, KeyError, RecursionError, OSError, subprocess.SubprocessError):
        # Never emit raw request data, Git diagnostics, paths, or credential values.
        print("STOP: Local TEST intent provenance unconfirmed; no dispatch is authorized.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
