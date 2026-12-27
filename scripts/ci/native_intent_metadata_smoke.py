"""One protected-main, first-attempt historical GitHub metadata smoke.

The job token is confined to the fixed GitHub repository and a read-only
GraphQL query. This entry point has no dispatch or cloud/provider caller.
A positive result is historical metadata access, never operation authority.
"""
import json
import os
import re
import selectors
import subprocess
import sys
import tempfile
import time

from intent_native_metadata_smoke import (
    CI_RUN, GET_PATHS, HISTORICAL_RECEIPT, PR, REPO, REPO_ID,
    THREAD_QUERY, Unconfirmed, check_pr, check_reviews, check_ci_metadata, rehearse, require,
)
from prepared_routing import unique

WORKFLOW = ".github/workflows/native-intent-metadata-smoke.yml"
WORKFLOW_REF = REPO + "/" + WORKFLOW + "@refs/heads/main"
MAX_JSON = 1024 * 1024
MAX_HEADER = 64 * 1024
API_VERSION = "2026-03-10"
SHA = re.compile(r"[0-9a-f]{40}")
RUN = re.compile(r"[1-9][0-9]{0,17}")
STAGES = frozenset({"native-source", "native-current-main", "native-self-run", "historical-evidence",
                    "completion-evidence", "metadata-threads"} |
                   {"metadata-" + key for key in GET_PATHS})


class Stop(ValueError):
    def __init__(self, stage, status=None):
        require(stage in STAGES)
        self.stage = stage
        self.status = status if type(status) is int and 100 <= status <= 599 else None
        super().__init__("Historical metadata smoke unconfirmed.")


def source_context(env, local_head):
    # All checks are before reading or using the step token.
    source = env.get("GITHUB_SHA")
    run = env.get("GITHUB_RUN_ID")
    require(env.get("GITHUB_ACTIONS") == "true" and env.get("RUNNER_KIND") == "github-hosted"
            and env.get("GITHUB_REPOSITORY") == REPO
            and env.get("GITHUB_REPOSITORY_ID") == str(REPO_ID)
            and env.get("GITHUB_REF") == "refs/heads/main" and env.get("GITHUB_REF_PROTECTED") == "true"
            and env.get("GITHUB_EVENT_NAME") == "push" and env.get("GITHUB_RUN_ATTEMPT") == "1"
            and env.get("GITHUB_WORKFLOW_REF") == WORKFLOW_REF
            and isinstance(source, str) and SHA.fullmatch(source)
            and env.get("GITHUB_WORKFLOW_SHA") == source and local_head == source
            and isinstance(run, str) and RUN.fullmatch(run))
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


def read_local_head():
    env = {"PATH": os.defpath, "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_GRAFT_FILE": os.devnull,
           "GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0",
           "GIT_OPTIONAL_LOCKS": "0"}
    rc, data = bounded_command(["git", "--no-replace-objects", "rev-parse", "HEAD"], env, 41, timeout=10)
    require(rc == 0 and re.fullmatch(rb"[0-9a-f]{40}\n", data))
    return data[:-1].decode("ascii")


def json_response(raw, rc, stage):
    """Require one successful single-page included-header JSON response.

    All list responses in this fixed historical sample must fit one page.
    An unexpected Link header, partial GraphQL page, or failure is held.
    """
    require(isinstance(raw, bytes) and len(raw) <= MAX_JSON + MAX_HEADER)
    split = re.search(rb"\r\n\r\n|\n\n", raw)
    if split is None or split.start() > MAX_HEADER:
        raise Stop(stage)
    header = raw[:split.start()]
    body = raw[split.end():]
    lines = header.splitlines()
    match = re.fullmatch(rb"HTTP/(?:1\.1|2(?:\.0)?|3(?:\.0)?) ([1-5][0-9]{2})(?: [\x20-\x7e]*)?", lines[0])
    if match is None:
        raise Stop(stage)
    status = int(match[1])
    if rc != 0 or status != 200:
        raise Stop(stage, status)
    headers = {}
    for line in lines[1:]:
        key, sep, value = line.partition(b":")
        require(sep == b":" and re.fullmatch(rb"[A-Za-z0-9!#$%&'*+.^_`|~-]+", key))
        headers.setdefault(key.lower(), []).append(value.strip())
    content = headers.get(b"content-type", [])
    require(len(content) == 1 and content[0].split(b";", 1)[0].strip().lower()
            in (b"application/json", b"application/graphql-response+json"))
    require(b"link" not in headers and 0 < len(body) <= MAX_JSON)
    return json.loads(body, object_pairs_hook=unique)


class ReadOnlyNative:
    """Only fixed same-repo metadata GETs and one fixed GraphQL query."""
    def __init__(self, target_run, token, config_directory, execute=bounded_command):
        require(type(target_run) is int and RUN.fullmatch(str(target_run))
                and isinstance(token, str) and bool(token))
        self.target_run = target_run
        self.execute = execute
        # Do not inherit another account, host, config or auth source.
        self.env = {"PATH": os.defpath, "LC_ALL": "C", "HOME": config_directory,
                    "GH_CONFIG_DIR": config_directory, "GH_TOKEN": token,
                    "GH_HOST": "github.com", "GH_PROMPT_DISABLED": "1",
                    "GH_NO_UPDATE_NOTIFIER": "1", "GH_PAGER": "cat", "PAGER": "cat"}

    def call(self, stage, path, *, raw=False, graphql=False):
        permitted = {
            **{"metadata-" + key: "/repos/" + REPO + "/" + value for key, value in GET_PATHS.items()},
            "native-current-main": "/repos/" + REPO + "/branches/main",
            "native-self-run": "/repos/" + REPO + f"/actions/runs/{self.target_run}/attempts/1",
            "metadata-threads": "graphql",
        }
        require(stage in permitted and permitted[stage] == path and raw == (stage == "metadata-receipt")
                and graphql == (stage == "metadata-threads"))
        prefix = ["gh", "api", "--hostname", "github.com", "-H", "X-GitHub-Api-Version: " + API_VERSION]
        if graphql:
            args = prefix + ["--method", "POST", "--include", "graphql", "-f", "query=" + THREAD_QUERY]
        else:
            args = prefix + ["--method", "GET"] + ([] if raw else ["--include"]) + [path]
        try:
            rc, data = self.execute(args, self.env, HISTORICAL_RECEIPT.size if raw else MAX_JSON + MAX_HEADER)
            if raw:
                require(rc == 0 and len(data) == HISTORICAL_RECEIPT.size)
                return data
            return json_response(data, rc, stage)
        except Stop:
            raise
        except (Unconfirmed, ValueError, TypeError, KeyError, AttributeError, OSError,
                RuntimeError, IndexError, RecursionError, subprocess.SubprocessError):
            raise Stop(stage) from None

    def get(self, key):
        require(key in GET_PATHS)
        return self.call("metadata-" + key, "/repos/" + REPO + "/" + GET_PATHS[key], raw=key == "receipt")

    def threads(self):
        return self.call("metadata-threads", "graphql", graphql=True)

    def current_main(self):
        return self.call("native-current-main", "/repos/" + REPO + "/branches/main")

    def self_run(self):
        return self.call("native-self-run", "/repos/" + REPO + f"/actions/runs/{self.target_run}/attempts/1")


def confirm_native_context(native, source, run):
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
            and row.get("path") == WORKFLOW and type(row.get("run_attempt")) is int
            and row["run_attempt"] == 1 and row.get("status") == "in_progress"):
        raise Stop("native-self-run")


def collect(native, stage, original_receipt=None):
    result = {key: native.get(key) for key in GET_PATHS if key != "receipt"}
    result["threads"] = native.threads()
    # Check PR/review and exact artifact ownership/size/digest before
    # fetching even the one explicitly allowed public receipt archive.
    try:
        check_reviews(result, check_pr(result))
        check_ci_metadata(result, HISTORICAL_RECEIPT)
    except (Unconfirmed, ValueError, TypeError, KeyError, AttributeError, RuntimeError,
            OSError, IndexError, RecursionError):
        raise Stop(stage) from None
    result["receipt"] = native.get("receipt") if original_receipt is None else original_receipt
    try:
        rehearse(result, HISTORICAL_RECEIPT)
    except Unconfirmed:
        raise Stop(stage) from None
    return result


def smoke(env, local_head, *, execute=bounded_command):
    try:
        source, run = source_context(env, local_head)
        token = env.get("GH_TOKEN")
        temp = env.get("RUNNER_TEMP")
        require(isinstance(token, str) and bool(token) and isinstance(temp, str)
                and os.path.isabs(temp) and os.path.isdir(temp))
    except (Unconfirmed, ValueError, TypeError):
        raise Stop("native-source") from None
    with tempfile.TemporaryDirectory(prefix="intelli-metadata-smoke-", dir=temp) as config:
        native = ReadOnlyNative(run, token, config, execute)
        confirm_native_context(native, source, run)
        initial = collect(native, "historical-evidence")
        # Reopen all dynamic metadata, including decision, threads and reviewer
        # eligibility. Keep only the original already verified bounded ZIP bytes.
        collect(native, "completion-evidence", initial["receipt"])
        confirm_native_context(native, source, run)
    # An explicitly injected transport is a local test seam. Only the
    # guarded CLI's default actual native transport can report a positive
    # access finding, and even that result is not operation authority.
    actual = execute is bounded_command
    return {"schema": 1, "classification": ("historical-public-native-metadata-smoke-only" if actual
                                          else "historical-native-metadata-transport-fixture-only"),
            "historicalPr": PR, "historicalCiRun": CI_RUN,
            "nativeTransportVerified": actual, "historicalMetadataVerified": actual,
            "fixtureShapeVerified": not actual,
            "operationAuthorityVerified": False, "installedStateVerified": False,
            "dispatchAuthorized": False}


def main():
    try:
        require(len(sys.argv) == 1)
        result = smoke(os.environ, read_local_head())
    except Stop as err:
        status = f" HTTP {err.status}" if err.status is not None else ""
        sys.exit(f"STOP: historical metadata smoke unconfirmed ({err.stage}{status}); no dispatch authorized.")
    except (Unconfirmed, ValueError, TypeError, AttributeError, OSError, subprocess.SubprocessError):
        sys.exit("STOP: historical metadata smoke unconfirmed (native-source); no dispatch authorized.")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
