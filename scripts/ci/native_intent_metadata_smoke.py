"""One protected-main, first-attempt historical GitHub metadata smoke.

The job token is confined to the exact GitHub API HTTPS origin and a fixed
read-only GraphQL query. No client follows redirects automatically. The
one known public CI receipt can follow one validated token-free storage
redirect. This never grants operation authority.
"""
import hashlib
import http.client
import json
import os
import re
import selectors
import subprocess
import sys
import time
import zipfile
from urllib.parse import urlsplit

from intent_native_metadata_smoke import (
    CI_RUN, GET_PATHS, HISTORICAL_RECEIPT, PR, REPO, REPO_ID,
    THREAD_QUERY, Unconfirmed, check_pr, check_review_ledger, check_reviewer_permission,
    check_graphql_envelope, check_graphql_identity, check_graphql_threads, check_ci_metadata, check_ci, rehearse, require,
)
from prepared_routing import unique

WORKFLOW = ".github/workflows/native-intent-metadata-smoke.yml"
WORKFLOW_REF = REPO + "/" + WORKFLOW + "@refs/heads/main"
ACTIVATION_BASE = "ba1cac866923aea576b1095b9f6ceb246f62d727"
# One exact seven-path source PR, not a retained/edited permanent switch.
ACTIVATION_PATHS = frozenset({
    WORKFLOW, "docs/development/reviewed-test-promotion-intent-proposal.md",
    "docs/development/reviewed-test-promotion-native-smoke-plan.md",
    "scripts/ci/intent_native_metadata_smoke.py", "scripts/ci/native_intent_metadata_smoke.py",
    "scripts/ci/test_intent_native_metadata_smoke.py", "scripts/ci/test_native_intent_metadata_smoke.py",
})
# Separate reviewed diagnostic addition; the original failed workflow and
# its exact admitted parent are immutable history, not a rerun mechanism.
DIAGNOSTIC_WORKFLOW = ".github/workflows/native-intent-metadata-diagnostic.yml"
DIAGNOSTIC_BASE = "2aaa2781b1ce77d84ede3df8a89691d3bfa475dd"
DIAGNOSTIC_PATHS = frozenset({
    DIAGNOSTIC_WORKFLOW, "docs/development/reviewed-test-promotion-native-smoke-plan.md",
    "scripts/ci/intent_native_metadata_smoke.py", "scripts/ci/native_intent_metadata_smoke.py",
    "scripts/ci/test_native_intent_metadata_smoke.py",
})


# One independently reviewed new qualification after the diagnostic revealed
# a documented REST-version incompatibility, not a rerun of either prior job.
QUALIFICATION_WORKFLOW = ".github/workflows/native-intent-metadata-qualification.yml"
QUALIFICATION_BASE = "e9040df682ffe43ac480602c1db452d5a9cdab53"
QUALIFICATION_PATHS = frozenset({
    QUALIFICATION_WORKFLOW, "docs/development/reviewed-test-promotion-native-smoke-plan.md",
    "scripts/ci/native_intent_metadata_smoke.py", "scripts/ci/test_native_intent_metadata_smoke.py",
})


def activation(diagnostic=False, qualification=False):
    require(type(diagnostic) is bool and type(qualification) is bool and not (diagnostic and qualification))
    if qualification:
        return QUALIFICATION_WORKFLOW, QUALIFICATION_BASE, QUALIFICATION_PATHS
    return ((DIAGNOSTIC_WORKFLOW, DIAGNOSTIC_BASE, DIAGNOSTIC_PATHS) if diagnostic
            else (WORKFLOW, ACTIVATION_BASE, ACTIVATION_PATHS))


MAX_JSON = 1024 * 1024
MAX_HEADER = 64 * 1024
MAX_LOCATION = 8192
API_HOST = "api.github.com"
API_VERSION = "2026-03-10"
# GitHub removed merge_commit_sha from REST pull-request responses in this
# API version. Preserve our independent REST proof of the merge commit with
# the still-supported version ONLY for the fixed GET pull request endpoint.
# No fallback, permission expansion or GraphQL/commit predicate relaxation.
PR_API_VERSION = "2022-11-28"
USER_AGENT = "Intelliman-historical-metadata-smoke"
SHA = re.compile(r"[0-9a-f]{40}")
RUN = re.compile(r"[1-9][0-9]{0,17}")
PROOF_STAGES = frozenset({"pr", "review-ledger", "reviewer-eligibility", "graphql-envelope",
                          "graphql-reported-errors", "graphql-forbidden", "graphql-not-found",
                          "graphql-identity", "graphql-threads", "ci-metadata", "archive-sha",
                          "receipt-content", "aggregate", "changed-review"})
STAGES = frozenset({"native-source", "native-current-main", "native-self-run", "metadata-threads"} |
                   {"metadata-" + key for key in GET_PATHS} |
                   {phase + "-" + check for phase in ("historical", "completion") for check in PROOF_STAGES})


class Stop(ValueError):
    def __init__(self, stage, status=None):
        require(stage in STAGES)
        self.stage = stage
        self.status = status if type(status) is int and 100 <= status <= 599 else None
        super().__init__("Historical metadata smoke unconfirmed.")


def source_context(env, local_head, *, diagnostic=False, qualification=False):
    # All checks are before reading or using the step token. Explicit
    # before/after checks are necessary even with a native paths filter.
    workflow, base, _ = activation(diagnostic, qualification)
    source = env.get("GITHUB_SHA")
    run = env.get("GITHUB_RUN_ID")
    require(env.get("GITHUB_ACTIONS") == "true" and env.get("RUNNER_KIND") == "github-hosted"
            and env.get("GITHUB_REPOSITORY") == REPO
            and env.get("GITHUB_REPOSITORY_ID") == str(REPO_ID)
            and env.get("GITHUB_REF") == "refs/heads/main" and env.get("GITHUB_REF_PROTECTED") == "true"
            and env.get("GITHUB_EVENT_NAME") == "push" and env.get("GITHUB_RUN_ATTEMPT") == "1"
            and env.get("GITHUB_WORKFLOW_REF") == REPO + "/" + workflow + "@refs/heads/main"
            and isinstance(source, str) and SHA.fullmatch(source)
            and env.get("GITHUB_WORKFLOW_SHA") == source and local_head == source
            and isinstance(run, str) and RUN.fullmatch(run)
            and env.get("PUSH_BEFORE") == base and env.get("PUSH_AFTER") == source
            and env.get("PUSH_REF") == "refs/heads/main"
            and all(env.get(key) == "false" for key in ("PUSH_CREATED", "PUSH_DELETED", "PUSH_FORCED")))
    return source, int(run)


def bounded_command(args, env, limit, timeout=30):
    """Read bounded stdout; discard stderr, kill on overflow or timeout."""
    deadline = time.monotonic() + timeout
    with subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            out = bytearray()
            with selectors.DefaultSelector() as poll:
                poll.register(proc.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    require(remaining > 0 and bool(poll.select(remaining)))
                    chunk = os.read(proc.stdout.fileno(), min(64 * 1024, limit + 1 - len(out)))
                    if not chunk:
                        break
                    out.extend(chunk)
                    require(len(out) <= limit)
            remaining = deadline - time.monotonic()
            require(remaining > 0)
            return proc.wait(timeout=remaining), bytes(out)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def git_read(*args, limit):
    env = {"PATH": os.defpath, "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_GRAFT_FILE": os.devnull,
           "GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0",
           "GIT_OPTIONAL_LOCKS": "0"}
    rc, data = bounded_command(["git", "--no-replace-objects", *args], env, limit, timeout=10)
    require(rc == 0)
    return data


def read_local_head():
    data = git_read("rev-parse", "HEAD", limit=41)
    require(re.fullmatch(rb"[0-9a-f]{40}\n", data))
    return data[:-1].decode("ascii")


def confirm_activation_delta(source, read=git_read, *, diagnostic=False, qualification=False):
    # Check the immutable original squash parent and exact expected tree
    # delta, not the server path filter or candidate-supplied commit list.
    workflow, base, expected_paths = activation(diagnostic, qualification)
    require(SHA.fullmatch(source) and SHA.fullmatch(base))
    for ref in (source, base):
        require(read("cat-file", "-t", ref, limit=16) == b"commit\n")
    raw = read("cat-file", "-p", source, limit=64*1024)
    header = raw.split(b"\n\n", 1)[0].splitlines()
    require(header and re.fullmatch(rb"tree [a-f0-9]{40}", header[0]))
    parents = [line[7:] for line in header[1:] if line.startswith(b"parent ")]
    require(parents == [base.encode("ascii")])
    paths = read("diff-tree", "-r", "--no-commit-id", "--name-only", "-z",
                 "--no-renames", "--no-ext-diff", "--no-textconv", "--ignore-submodules=none",
                 base, source, limit=8192)
    expected = [path.encode("ascii") for path in expected_paths]
    require(paths.endswith(b"\0") and sorted(paths[:-1].split(b"\0")) == sorted(expected))
    require(read("ls-tree", "-z", base, "--", workflow, limit=256) == b"")
    row = read("ls-tree", "-z", source, "--", workflow, limit=256)
    require(re.fullmatch(rb"100644 blob [a-f0-9]{40}\t" + re.escape(workflow.encode("ascii")) + rb"\0", row))


def response_headers(response):
    rows = response.getheaders()
    require(isinstance(rows, list) and len(rows) <= 100)
    headers = {}
    size = 0
    for key, value in rows:
        require(isinstance(key, str) and isinstance(value, str)
                and re.fullmatch(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+", key)
                and "\r" not in value and "\n" not in value)
        size += len(key) + len(value)
        require(size <= MAX_HEADER)
        headers.setdefault(key.lower(), []).append(value.strip())
    return headers


def bounded_body(response, headers, limit):
    encoding = headers.get("content-encoding", [])
    require(encoding in ([], ["identity"]))
    length = headers.get("content-length", [])
    transfer = headers.get("transfer-encoding", [])
    require(transfer in ([], ["chunked"]) and not (length and transfer))
    if length:
        require(len(length) == 1 and re.fullmatch(r"[0-9]{1,18}", length[0])
                and 0 < int(length[0]) <= limit)
    raw = response.read(limit + 1)
    require(isinstance(raw, bytes) and 0 < len(raw) <= limit and (not length or len(raw) == int(length[0])))
    return raw


def storage_destination(location):
    # GitHub documents the one artifact redirect and the artifact-storage
    # domains. The exact signed URL is never logged, and no credential
    # accompanies its single GET. Unknown hosts/ports/redirects refuse.
    require(isinstance(location, str) and 0 < len(location) <= MAX_LOCATION
            and all(0x21 <= ord(c) <= 0x7e for c in location)
            and "\\" not in location and "#" not in location)
    url = urlsplit(location)
    host = url.hostname
    require(url.scheme == "https" and isinstance(host, str)
            and (host == "results-receiver.actions.githubusercontent.com"
                 or re.fullmatch(r"[a-z0-9]{3,24}\.blob\.core\.windows\.net", host))
            and url.netloc in (host, host + ":443") and url.port in (None, 443)
            and url.username is None and url.password is None
            and url.path.startswith("/") and not url.path.startswith("//") and bool(url.query)
            and not url.fragment)
    return host, url.path + "?" + url.query


class ReadOnlyNative:
    """Fixed API origin and paths, no automatic redirects or telemetry."""
    def __init__(self, target_run, token, connect=http.client.HTTPSConnection):
        require(type(target_run) is int and RUN.fullmatch(str(target_run))
                and isinstance(token, str) and bool(token)
                and "\r" not in token and "\n" not in token)
        self.target_run = target_run
        self.token = token
        self.connect = connect

    def request(self, stage, host, method, path, headers, *, body=None, expect=200, limit=MAX_JSON, redirect=False):
        conn = self.connect(host, timeout=20)
        try:
            conn.request(method, path, body=body, headers=headers)
            with conn.getresponse() as response:
                if response.status != expect:
                    raise Stop(stage, response.status)
                metadata = response_headers(response)
                if redirect:
                    require(expect == 302 and len(metadata.get("location", [])) == 1)
                    # Do not read any redirect body.
                    return storage_destination(metadata["location"][0])
                require("location" not in metadata and "link" not in metadata)
                if stage != "metadata-receipt":
                    content = metadata.get("content-type", [])
                    require(len(content) == 1 and content[0].split(";", 1)[0].strip().lower()
                            in ("application/json", "application/vnd.github+json", "application/graphql-response+json"))
                return bounded_body(response, metadata, limit)
        finally:
            conn.close()

    def call(self, stage, path, *, raw=False, graphql=False):
        permitted = {
            **{"metadata-" + key: "/repos/" + REPO + "/" + value for key, value in GET_PATHS.items()},
            "native-current-main": "/repos/" + REPO + "/branches/main",
            "native-self-run": "/repos/" + REPO + f"/actions/runs/{self.target_run}/attempts/1",
            "metadata-threads": "/graphql",
        }
        require(stage in permitted and permitted[stage] == path and raw == (stage == "metadata-receipt")
                and graphql == (stage == "metadata-threads"))
        common = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}
        api_headers = {**common, "Authorization": "Bearer " + self.token,
                       "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": PR_API_VERSION if stage == "metadata-pr" else API_VERSION}
        try:
            if raw:
                host, storage_path = self.request(stage, API_HOST, "GET", path, api_headers,
                                                  expect=302, redirect=True)
                # Never convey the GitHub token, API headers or private
                # metadata beyond the API origin; no second redirect.
                data = self.request(stage, host, "GET", storage_path,
                                    {**common, "Accept": "application/octet-stream"},
                                    limit=HISTORICAL_RECEIPT.size)
                require(len(data) == HISTORICAL_RECEIPT.size)
                return data
            if graphql:
                body = json.dumps({"query": THREAD_QUERY}, separators=(",", ":")).encode("utf-8")
                data = self.request(stage, API_HOST, "POST", path,
                                    {**api_headers, "Content-Type": "application/json"}, body=body)
            else:
                data = self.request(stage, API_HOST, "GET", path, api_headers)
            return json.loads(data, object_pairs_hook=unique)
        except Stop:
            raise
        except (Unconfirmed, ValueError, TypeError, KeyError, AttributeError, OSError,
                RuntimeError, IndexError, RecursionError, http.client.HTTPException):
            raise Stop(stage) from None

    def get(self, key):
        require(key in GET_PATHS)
        return self.call("metadata-" + key, "/repos/" + REPO + "/" + GET_PATHS[key], raw=key == "receipt")

    def threads(self):
        return self.call("metadata-threads", "/graphql", graphql=True)

    def current_main(self):
        return self.call("native-current-main", "/repos/" + REPO + "/branches/main")

    def self_run(self):
        return self.call("native-self-run", "/repos/" + REPO + f"/actions/runs/{self.target_run}/attempts/1")


def confirm_native_context(native, source, run, *, diagnostic=False, qualification=False):
    workflow, _, _ = activation(diagnostic, qualification)
    branch = native.current_main()
    if not (isinstance(branch, dict) and branch.get("name") == "main"
            and branch.get("protected") is True and isinstance(branch.get("commit"), dict)
            and branch["commit"].get("sha") == source):
        raise Stop("native-current-main")
    row = native.self_run()
    repos = (row.get("repository"), row.get("head_repository")) if isinstance(row, dict) else ()
    if not (isinstance(row, dict) and len(repos) == 2 and all(isinstance(i, dict) and i.get("full_name") == REPO
            and type(i.get("id")) is int and i["id"] == REPO_ID for i in repos)
            and type(row.get("id")) is int and row["id"] == run and row.get("head_sha") == source
            and row.get("head_branch") == "main" and row.get("event") == "push"
            and row.get("path") == workflow and type(row.get("run_attempt")) is int
            and row["run_attempt"] == 1 and row.get("status") == "in_progress"):
        raise Stop("native-self-run")


def checked_proof(phase, check, function):
    try:
        return function()
    except (Unconfirmed, ValueError, TypeError, KeyError, AttributeError, RuntimeError,
            OSError, IndexError, RecursionError, zipfile.BadZipFile):
        raise Stop(phase + "-" + check) from None


def collect(native, phase, original_receipt=None):
    result = {key: native.get(key) for key in GET_PATHS if key != "receipt"}
    result["threads"] = native.threads()
    # No proof requirement is relaxed: report only fixed substage codes.
    merged_at = checked_proof(phase, "pr", lambda: check_pr(result))
    checked_proof(phase, "review-ledger", lambda: check_review_ledger(result, merged_at))
    checked_proof(phase, "reviewer-eligibility", lambda: check_reviewer_permission(result))
    errors = checked_proof(phase, "graphql-envelope", lambda: check_graphql_envelope(result))
    if errors:
        # A recognized fixed error category is evidence of a refused query,
        # never an assertion about the hidden message or a permission grant.
        kind = "graphql-reported-errors"
        for label, code in (("graphql-forbidden", "FORBIDDEN"), ("graphql-not-found", "NOT_FOUND")):
            if all(isinstance(error, dict) and error.get("type") == code for error in errors):
                kind = label
        raise Stop(phase + "-" + kind)
    checked_proof(phase, "graphql-identity", lambda: check_graphql_identity(result))
    checked_proof(phase, "graphql-threads", lambda: check_graphql_threads(result))
    checked_proof(phase, "ci-metadata", lambda: check_ci_metadata(result, HISTORICAL_RECEIPT))
    result["receipt"] = native.get("receipt") if original_receipt is None else original_receipt
    def archive_sha():
        raw = result["receipt"]
        require(isinstance(raw, bytes) and len(raw) == HISTORICAL_RECEIPT.size
                and "sha256:" + hashlib.sha256(raw).hexdigest() == HISTORICAL_RECEIPT.archive_digest)
    checked_proof(phase, "archive-sha", archive_sha)
    # The pure aggregate parser retains its complete original proof. Check
    # inner content separately first, then revalidate all supplied claims.
    checked_proof(phase, "receipt-content", lambda: check_ci(result, HISTORICAL_RECEIPT))
    checked_proof(phase, "aggregate", lambda: rehearse(result, HISTORICAL_RECEIPT))
    return result


def local_admission(env, local_head, read=git_read, *, diagnostic=False, qualification=False):
    try:
        source, run = source_context(env, local_head, diagnostic=diagnostic, qualification=qualification)
        confirm_activation_delta(source, read, diagnostic=diagnostic, qualification=qualification)
        return source, run
    except (Unconfirmed, ValueError, TypeError, OSError, subprocess.SubprocessError):
        raise Stop("native-source") from None


def smoke(env, local_head, *, connect=http.client.HTTPSConnection, read=git_read, diagnostic=False, qualification=False):
    source, run = local_admission(env, local_head, read, diagnostic=diagnostic, qualification=qualification)
    token = env.get("SMOKE_READ_TOKEN")
    if not isinstance(token, str) or not token or "\r" in token or "\n" in token:
        raise Stop("native-source")
    native = ReadOnlyNative(run, token, connect)
    confirm_native_context(native, source, run, diagnostic=diagnostic, qualification=qualification)
    initial = collect(native, "historical")
    # Reopen all dynamic metadata. Keep just the previously authenticated
    # exact bounded archive bytes in memory for independent revalidation.
    final = collect(native, "completion", initial["receipt"])
    # Even different otherwise-valid text/model on the same review ID
    # changes its material proof. Do not silently accept the new decision.
    if final["reviews"] != initial["reviews"] or final["pr"]["merged_at"] != initial["pr"]["merged_at"]:
        raise Stop("completion-changed-review")
    confirm_native_context(native, source, run, diagnostic=diagnostic, qualification=qualification)
    actual = connect is http.client.HTTPSConnection and read is git_read
    return {"schema": 1, "classification": ("historical-public-native-metadata-smoke-only" if actual
                                          else "historical-native-metadata-transport-fixture-only"),
            "historicalPr": PR, "historicalCiRun": CI_RUN,
            "nativeTransportVerified": actual, "historicalMetadataVerified": actual,
            "fixtureShapeVerified": not actual,
            "operationAuthorityVerified": False, "installedStateVerified": False,
            "dispatchAuthorized": False}


def main():
    try:
        args = sys.argv[1:]
        diagnostic = args in (["--diagnostic"], ["--diagnostic", "--check-push-source"])
        qualification = args in (["--qualification"], ["--qualification", "--check-push-source"])
        if diagnostic or qualification:
            args = args[1:]
        head = read_local_head()
        if args == ["--check-push-source"]:
            # The separate workflow step supplies no token to this path.
            local_admission(os.environ, head, diagnostic=diagnostic, qualification=qualification)
            print("Exact one-time local source admission verified; no native token or dispatch used.")
            return
        require(not args)
        result = smoke(os.environ, head, diagnostic=diagnostic, qualification=qualification)
    except Stop as err:
        status = f" HTTP {err.status}" if err.status is not None else ""
        sys.exit(f"STOP: historical metadata smoke unconfirmed ({err.stage}{status}); no dispatch authorized.")
    except (Unconfirmed, ValueError, TypeError, AttributeError, OSError, subprocess.SubprocessError):
        sys.exit("STOP: historical metadata smoke unconfirmed (native-source); no dispatch authorized.")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
