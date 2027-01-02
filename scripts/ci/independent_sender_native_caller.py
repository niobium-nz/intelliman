"""Private fixed protected TEST sender caller source; no workflow or entry point.

The future protected role integration must independently qualify this checkout,
its reviewed workflow, authorized isolated Azure CLI context and same-role
private custody. Native metadata matches do not establish actual authority.
No real invocation is provided here; tests intercept invented inputs only.
"""
from dataclasses import asdict, dataclass, field
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import selectors
import signal
import ssl
import stat
import subprocess
import time

from azure_test_source_admission import protected_context, verify_branch
from checked_release_pin import MAX_RECORD, sender_record
from independent_sender_evidence_contract import _Selection, _hex, _valid_selection
from independent_sender_native_receipts import _parse_raw, _preflight, _resource_identity, _sha
from independent_sender_native_producer import _BEARER, _ReadScope, _UnqualifiedCapture, _capture, _scope_digest

_REPOSITORY = "niobium-nz/intelliman"
_REPOSITORY_ID = 1495945697
_PREFIX = "/repos/" + _REPOSITORY
_WORKFLOW = ".github/workflows/independent-sender-native-readback.yml"
_WORKFLOW_NAME = "Independent TEST sender native readback"
_JOB = "sender-native-readback"
_STEPS = ("Verify exact protected TEST sender source", "Sign in to TEST with GitHub OIDC",
          "Collect independent TEST sender management readback")
_GROUP = "rg-intelliman-test"
_REGION = "westus2"
_HOST = "api.github.com"
_GIT = "/usr/bin/git"
_AZ = "/usr/bin/az"
_ROOT = Path(__file__).resolve().parents[2]
_GUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_MAX_METADATA = 512 * 1024
_MAX_COMMAND = 128 * 1024
_TIMEOUT = 30
_DEADLINE = 300
_FAILURE = "Independent protected TEST sender caller is unconfirmed."
_ENV_KEYS = ("GITHUB_ACTIONS", "GITHUB_REPOSITORY", "GITHUB_REPOSITORY_ID", "GITHUB_REF",
             "GITHUB_REF_PROTECTED", "GITHUB_SHA", "GITHUB_WORKFLOW_SHA", "GITHUB_WORKFLOW_REF",
             "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_EVENT_NAME", "GITHUB_JOB",
             "GITHUB_SERVER_URL", "GITHUB_API_URL", "STAGE", "RESOURCE_GROUP", "LOCATION",
             "AZURE_RESOURCE_PREFIX", "EXPECTED_TENANT", "EXPECTED_SUBSCRIPTION", "EXPECTED_CLIENT",
             "AZURE_CONFIG_DIR", "HOME", "GH_TOKEN", "TEST_CANDIDATE_SHA")


@dataclass(frozen=True, slots=True)
class _ExpectedInvocation:
    source_commit: str
    workflow_blob_sha: str
    workflow_id: int
    run_id: int
    job_id: int
    selection: _Selection
    observation_identity_sha256: str
    tenant: str = field(repr=False)
    subscription: str = field(repr=False)
    client: str = field(repr=False)
    azure_config_dir: str = field(repr=False)
    isolated_home: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class _UnqualifiedCallerResult:
    selection: _Selection
    observation_identity_sha256: str
    caller_scope_sha256: str
    account_scope_sha256: str
    candidate_sha256: str
    response_count: int
    # Only the independently qualified future role-private custodian may
    # retain this same-process result. Never serialize it to public output.
    native: _UnqualifiedCapture = field(repr=False)

    @property
    def actual_provenance_verified(self): return False

    @property
    def actual_completeness_verified(self): return False

    @property
    def actual_currentness_verified(self): return False

    @property
    def actual_continuity_verified(self): return False

    @property
    def authority_verified(self): return False


def _require(value):
    if not value:
        raise ValueError(_FAILURE)


def _id(value):
    return type(value) is int and 0 < value < 10**18


def _guid(value):
    return type(value) is str and _GUID.fullmatch(value) is not None


def _digest(role, value):
    return _sha(b"intelliman-sender-native-caller-v1\0" + role.encode("ascii") + b"\0"
                + json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                             separators=(",", ":")).encode("ascii"))


def _remaining(deadline):
    seconds = deadline - time.monotonic()
    _require(seconds > 0)
    return min(seconds, _TIMEOUT)


def _directory(value):
    # Already isolated and owned by the future qualified runner. Never
    # discover/create another CLI home, read credential files or adjust modes.
    _require(type(value) is str and value.startswith("/") and 0 < len(value) <= 4096
             and Path(value).resolve(strict=True).as_posix() == value)
    info = os.stat(value, follow_symlinks=False)
    _require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()
             and stat.S_IMODE(info.st_mode) in (0o700, 0o500))
    return (info.st_dev, info.st_ino, info.st_uid, info.st_mode)


def _check_expected(expected, raw):
    _require(type(expected) is _ExpectedInvocation and _hex(expected.source_commit, 40)
             and _hex(expected.workflow_blob_sha, 40)
             and all(_id(v) for v in (expected.workflow_id, expected.run_id, expected.job_id))
             and _valid_selection(expected.selection) and _hex(expected.observation_identity_sha256, 64)
             and all(_guid(v) for v in (expected.tenant, expected.subscription, expected.client)))
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_RECORD
             and _sha(raw) == expected.selection.release_record_sha256)
    record = sender_record(raw, "sender-test")
    app = (f"/subscriptions/{expected.subscription}/resourceGroups/{_GROUP}"
           "/providers/Microsoft.App/containerApps/intelliman-sender-test")
    _require(expected.selection == _Selection("TEST", "sender", "SourcePublicationV3",
             record["source"], _sha(raw), record["image"].split("@")[1], _resource_identity(app)))
    return app


def _snapshot(env):
    # Only the exact private caller fields, not arbitrary unrelated ambient
    # environment values or credentials. The future caller owns this snapshot.
    _require(type(env) is dict)
    return {key: env.get(key) for key in _ENV_KEYS}


def _validate_env(expected, env):
    _require(all(type(v) is str or (k == "TEST_CANDIDATE_SHA" and v is None) for k, v in env.items()))
    values = {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": _REPOSITORY,
              "GITHUB_REPOSITORY_ID": str(_REPOSITORY_ID), "GITHUB_REF": "refs/heads/main",
              "GITHUB_REF_PROTECTED": "true", "GITHUB_SHA": expected.source_commit,
              "GITHUB_WORKFLOW_SHA": expected.source_commit,
              "GITHUB_WORKFLOW_REF": _REPOSITORY + "/" + _WORKFLOW + "@refs/heads/main",
              "GITHUB_RUN_ID": str(expected.run_id), "GITHUB_RUN_ATTEMPT": "1",
              "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_JOB": _JOB,
              "GITHUB_SERVER_URL": "https://github.com", "GITHUB_API_URL": "https://" + _HOST,
              "STAGE": "TEST", "RESOURCE_GROUP": _GROUP, "LOCATION": _REGION,
              "AZURE_RESOURCE_PREFIX": "intelliman", "EXPECTED_TENANT": expected.tenant,
              "EXPECTED_SUBSCRIPTION": expected.subscription, "EXPECTED_CLIENT": expected.client,
              "AZURE_CONFIG_DIR": expected.azure_config_dir, "HOME": expected.isolated_home}
    _require(all(env.get(k) == v for k, v in values.items()) and not env.get("TEST_CANDIDATE_SHA")
             and protected_context(env) == expected.source_commit)
    token = env.get("GH_TOKEN")
    _require(type(token) is str and 0 < len(token) <= 4096 and _BEARER.fullmatch(token) is not None)
    home = _directory(expected.isolated_home)
    config = _directory(expected.azure_config_dir)
    _require(config != home and expected.azure_config_dir != expected.isolated_home
             and Path(expected.azure_config_dir).is_relative_to(expected.isolated_home))
    return token, home, config


def _trusted_executable(path):
    # The runner's separately qualified ordinary system executable only.
    # Root-owned immutable-to-the-role path and target; no PATH resolution of
    # az/git, extension install, alternate loader or inherited PYTHONPATH.
    _require(path in (_GIT, _AZ))
    resolved = Path(path).resolve(strict=True)
    def check(candidate, directory):
        value = candidate.stat()
        _require(value.st_uid == 0 and not value.st_mode & 0o022
                 and (stat.S_ISDIR(value.st_mode) if directory else
                      stat.S_ISREG(value.st_mode) and value.st_mode & 0o111))
    check(resolved, False)
    for parent in set(resolved.parents) | set(Path(path).parents):
        check(parent, True)
    return path


def _child_status(proc):
    # Do not reap/poll the leader before group cleanup. An exited unreaped
    # child still pins its PID; waitid also refuses an unrelated/reaped PID.
    result = os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    _require(result is None or result.si_pid == proc.pid)
    return result


def _dispose_command(proc):
    # The new session belongs to this child even if the leader has exited
    # while descendants hold its pipes. Prove our child is still unreaped,
    # then check its exact group before terminating. No lookup by name and
    # no signal to a reaped or merely guessed PID/group.
    _child_status(proc)
    _require(os.getpgid(proc.pid) == proc.pid)
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait(timeout=5)


def _bounded_command(argv, env, deadline):
    # Only fixed internal command constructors call this helper. No shell,
    # inherited credential environment, unbounded communicate or raw errors.
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, cwd=_ROOT, env=env, start_new_session=True)
    buffers = {proc.stdout: bytearray(), proc.stderr: bytearray()}
    try:
        with selectors.DefaultSelector() as selector:
            for pipe in buffers:
                selector.register(pipe, selectors.EVENT_READ)
            while selector.get_map():
                events = selector.select(_remaining(deadline))
                _require(bool(events))
                for key, _ in events:
                    pipe = key.fileobj
                    block = os.read(pipe.fileno(), 16384)
                    if not block:
                        selector.unregister(pipe)
                        continue
                    buffers[pipe].extend(block)
                    _require(len(buffers[pipe]) <= _MAX_COMMAND
                             and sum(map(len, buffers.values())) <= _MAX_COMMAND)
        _require(not buffers[proc.stderr])
        while (status := _child_status(proc)) is None:
            time.sleep(min(0.02, _remaining(deadline)))
        _require(status.si_code == os.CLD_EXITED and status.si_status == 0)
        _remaining(deadline)
        return bytes(buffers[proc.stdout])
    finally:
        try:
            _dispose_command(proc)
        finally:
            for pipe in buffers:
                pipe.close()


def _basic_env(home):
    return {"PATH": "/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}


def _verify_checkout(expected, release_bytes, deadline):
    env = _basic_env(expected.isolated_home) | {"GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_OPTIONAL_LOCKS": "0"}
    git = _trusted_executable(_GIT)
    # Exact local source and same workflow object, not just supplied env bits.
    _require(_bounded_command((git, "rev-parse", "HEAD"), env, deadline)
             == (expected.source_commit + "\n").encode("ascii"))
    _require(_bounded_command((git, "rev-parse", "HEAD:" + _WORKFLOW), env, deadline)
             == (expected.workflow_blob_sha + "\n").encode("ascii"))
    _require(_bounded_command((git, "show", "HEAD:scripts/ci/sender-release-test.json"), env, deadline)
             == release_bytes)
    _require(_bounded_command((git, "-c", "core.fsmonitor=false", "status", "--porcelain=v1", "--untracked-files=all"),
                             env, deadline) == b"")


def _metadata(path, token, deadline):
    # Independently close the actual request boundary to the exact fixed
    # metadata family. No arbitrary path, user URL or data-plane route.
    _require(type(path) is str and (path in ("", "/branches/main",
              "/actions/workflows/independent-sender-native-readback.yml")
              or re.fullmatch(re.escape("/contents/" + _WORKFLOW + "?ref=") + r"[a-f0-9]{40}", path) is not None
              or re.fullmatch(r"/actions/runs/[1-9][0-9]{0,17}(?:/attempts/1(?:/jobs\?per_page=100)?)?", path) is not None)
             and type(token) is str and 0 < len(token) <= 4096 and _BEARER.fullmatch(token) is not None)
    _require("SSL_CERT_FILE" not in os.environ and "SSL_CERT_DIR" not in os.environ)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    connection = http.client.HTTPSConnection(_HOST, timeout=_remaining(deadline), context=context)
    try:
        connection.request("GET", _PREFIX + path, headers={"Authorization": "Bearer " + token,
                           "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                           "User-Agent": "intelliman-independent-sender", "Accept-Encoding": "identity"})
        if connection.sock is not None:
            connection.sock.settimeout(_remaining(deadline))
        with connection.getresponse() as response:
            _require(response.status == 200 and not response.headers.defects
                     and not response.headers.get_all("Link") and not response.headers.get_all("Content-Range"))
            lengths = response.headers.get_all("Content-Length", [])
            encodings = response.headers.get_all("Content-Encoding", [])
            transfers = response.headers.get_all("Transfer-Encoding", [])
            _require(encodings in ([], ["identity"]) and
                     (len(lengths) == 1 and not transfers and
                      re.fullmatch(r"[1-9][0-9]{0,6}", lengths[0]) is not None
                      and response.length == int(lengths[0]) <= _MAX_METADATA
                      and not response.chunked or not lengths and transfers == ["chunked"] and response.chunked))
            def fence():
                remaining = _remaining(deadline)
                if connection.sock is not None:
                    connection.sock.settimeout(remaining)
            raw = bytearray()
            if response.chunked:
                # HTTPResponse's built-in chunk reader can accept EOF in
                # trailers. Read the exact supported trailer-free framing
                # on its still-owned buffered stream; never reuse connection.
                _require(response.fp is not None and not response.headers.get_all("Trailer"))
                stream = response.fp
                for _ in range(4096):
                    fence()
                    line = stream.readline(16)
                    _require(re.fullmatch(rb"(?:0|[1-9a-fA-F][0-9a-fA-F]{0,5})\r\n", line) is not None)
                    size = int(line[:-2], 16)
                    _require(len(raw) + size <= _MAX_METADATA)
                    if size == 0:
                        fence()
                        _require(stream.read(2) == b"\r\n")
                        break
                    fence()
                    block = stream.read(size)
                    fence()
                    _require(len(block) == size and stream.read(2) == b"\r\n")
                    raw.extend(block)
                else:
                    _require(False)
            else:
                while True:
                    fence()
                    block = response.read(min(16384, _MAX_METADATA + 1 - len(raw)))
                    _require(time.monotonic() < deadline)
                    if not block:
                        break
                    raw.extend(block)
                    _require(len(raw) <= _MAX_METADATA)
            _remaining(deadline)
            _require(bool(raw) and (not lengths or len(raw) == int(lengths[0])))
        return _json(bytes(raw))
    finally:
        connection.close()


def _json(raw):
    _require(type(raw) is bytes and 0 < len(raw) <= _MAX_METADATA)
    _preflight(raw)
    return _parse_raw(raw)


def _same_repo(value):
    return type(value) is dict and type(value.get("id")) is int and value["id"] == _REPOSITORY_ID and value.get("full_name") == _REPOSITORY


def _native(expected, token, deadline):
    # Existing management-only path is unchanged. The separate catalog caller
    # has its own fixed step and actor/owner-intent source requirements.
    return _native_scope(expected, token, deadline, _STEPS, _metadata)


def _native_scope(expected, token, deadline, steps_expected, read_metadata, *, catalog_actor=None):
    _require(steps_expected in (_STEPS, (_STEPS[0], _STEPS[1], "Collect independent TEST sender catalog readback"))
             and (catalog_actor is None) == (steps_expected == _STEPS))
    def get(path):
        _remaining(deadline)
        return read_metadata(path, token, deadline)
    repo = get("")
    _require(_same_repo(repo) and repo.get("default_branch") == "main")
    branch = get("/branches/main")
    verify_branch(expected.source_commit, branch)
    _require(branch.get("name") == "main")
    blob = get("/contents/" + _WORKFLOW + "?ref=" + expected.source_commit)
    _require(type(blob) is dict and blob.get("type") == "file" and blob.get("path") == _WORKFLOW
             and blob.get("name") == "independent-sender-native-readback.yml"
             and blob.get("sha") == expected.workflow_blob_sha and blob.get("encoding") == "base64"
             and type(blob.get("size")) is int and 0 < blob["size"] <= 8192 and type(blob.get("content")) is str)
    encoded = blob["content"].replace("\n", "")
    body = base64.b64decode(encoded, validate=True)
    _require(len(body) == blob["size"] and base64.b64encode(body).decode("ascii") == encoded
             and hashlib.sha1(b"blob " + str(len(body)).encode("ascii") + b"\0" + body).hexdigest() == expected.workflow_blob_sha)
    workflow = get("/actions/workflows/independent-sender-native-readback.yml")
    _require(type(workflow) is dict and _id(workflow.get("id")) and workflow["id"] == expected.workflow_id
             and workflow.get("path") == _WORKFLOW and workflow.get("name") == _WORKFLOW_NAME and workflow.get("state") == "active")
    current_run_path = f"/actions/runs/{expected.run_id}"
    run_path = current_run_path + "/attempts/1"
    def exact_run(run):
        _require(type(run) is dict and _id(run.get("id")) and run["id"] == expected.run_id
                 and _id(run.get("workflow_id")) and run["workflow_id"] == expected.workflow_id
                 and run.get("path") == _WORKFLOW and run.get("head_branch") == "main"
                 and run.get("head_sha") == expected.source_commit and run.get("event") == "workflow_dispatch"
                 and type(run.get("run_attempt")) is int and run["run_attempt"] == 1
                 and run.get("status") == "in_progress" and "conclusion" in run and run["conclusion"] is None
                 and _same_repo(run.get("repository")) and _same_repo(run.get("head_repository")))
        if catalog_actor is not None:
            _require(run.get("display_title") == run.get("name") == "Independent TEST sender catalog readback"
                     and type(run.get("head_commit")) is dict and run["head_commit"].get("id")==expected.source_commit)
            for actor in (run.get("actor"), run.get("triggering_actor")):
                _require(type(actor) is dict and _id(actor.get("id")) and actor["id"] == catalog_actor[0]
                         and actor.get("login") == catalog_actor[1] and actor.get("type") == "User")
    # A historical attempt alone cannot establish the currently active run.
    # Both fixed routes must attest the same independently expected first
    # attempt, source and active context at every native fence.
    exact_run(get(current_run_path))
    exact_run(get(run_path))
    listing = get(run_path + "/jobs?per_page=100")
    _require(type(listing) is dict and type(listing.get("total_count")) is int and listing["total_count"] == 1
             and type(listing.get("jobs")) is list and len(listing["jobs"]) == 1)
    job = listing["jobs"][0]
    _require(type(job) is dict and _id(job.get("id")) and job["id"] == expected.job_id
             and _id(job.get("run_id")) and job["run_id"] == expected.run_id
             and type(job.get("run_attempt")) is int and job["run_attempt"] == 1
             and job.get("head_sha") == expected.source_commit and job.get("head_branch") == "main" and job.get("name") == _JOB
             and job.get("status") == "in_progress" and "conclusion" in job and job["conclusion"] is None
             and type(job.get("steps")) is list and 0 < len(job["steps"]) <= 32)
    steps = job["steps"]
    _require(all(type(item) is dict and type(item.get("name")) is str and _id(item.get("number")) for item in steps)
             and len({item["number"] for item in steps}) == len(steps))
    matches = [[step for step in steps if step["name"] == name] for name in steps_expected]
    _require(all(len(items) == 1 for items in matches))
    pre, login, current = (items[0] for items in matches)
    _require([item["number"] for item in steps] == sorted(item["number"] for item in steps)
             and pre["number"] < login["number"] < current["number"]
             and steps.index(pre) < steps.index(login) < steps.index(current)
             and all(item.get("status") == "completed" and item.get("conclusion") == "success" for item in (pre, login))
             and current.get("status") == "in_progress" and "conclusion" in current and current["conclusion"] is None
             and [item for item in steps if item.get("status") == "in_progress"] == [current])
    policy=None
    if catalog_actor is not None:
        # The new catalog route also independently re-observes the actual
        # existing protected TEST native environment policy and exact current
        # first-attempt approval rows at each fence. Never a role grant or
        # substitute for the independently retained actual owner decision.
        from cancelled_window_origin import verify_approvals
        _require(job.get("workflow_name")=="Independent TEST sender catalog readback")
        reviews=get(current_run_path+"/approvals")
        target=get("/environments/test")
        branches=get("/environments/test/deployment-branch-policies")
        def approval_fetch(path):
            _require(path in ("environments/test","environments/test/deployment-branch-policies"))
            return target if path=="environments/test" else branches
        verify_approvals("TEST",((catalog_actor[0],reviews),),approval_fetch)
        policy=_digest("catalog-native-policy",(target,branches,reviews))
    # Only exact stable public identity, not an independently qualified receipt.
    exact_run(get(current_run_path))
    final_branch = get("/branches/main")
    verify_branch(expected.source_commit, final_branch)
    _require(final_branch.get("name") == "main")
    identity=(expected.workflow_id, expected.run_id, expected.job_id, pre["number"], login["number"], current["number"])
    return identity if catalog_actor is None else identity+(policy,)


def _az(expected, operation, deadline):
    env = _basic_env(expected.isolated_home) | {"AZURE_CONFIG_DIR": expected.azure_config_dir,
           "AZURE_EXTENSION_USE_DYNAMIC_INSTALL": "no", "AZURE_CORE_COLLECT_TELEMETRY": "no",
           "AZURE_CORE_ONLY_SHOW_ERRORS": "yes"}
    # No GH_TOKEN, proxy, alternate executable, inherited auth provider,
    # Python import, remote extension or trust-control environment.
    args = {
        "account": ("account", "show"),
        "group": ("group", "show", "--name", _GROUP, "--subscription", expected.subscription),
        "bearer": ("account", "get-access-token", "--resource", "https://management.azure.com/",
                   "--subscription", expected.subscription, "--query", "accessToken"),
    }
    _require(operation in args)
    raw = _bounded_command((_trusted_executable(_AZ), *args[operation], "--only-show-errors", "--output", "json"),
                           env, deadline)
    return _json(raw)


def _account(expected, deadline):
    account = _az(expected, "account", deadline)
    _require(type(account) is dict and account.get("environmentName") == "AzureCloud"
             and account.get("state") == "Enabled" and account.get("tenantId") == expected.tenant
             and account.get("id") == expected.subscription and type(account.get("user")) is dict
             and account["user"].get("type") == "servicePrincipal" and account["user"].get("name") == expected.client)
    group = _az(expected, "group", deadline)
    group_id = f"/subscriptions/{expected.subscription}/resourceGroups/{_GROUP}"
    _require(type(group) is dict and type(group.get("id")) is str and group["id"].lower() == group_id.lower()
             and group.get("name") == _GROUP and group.get("location") == _REGION)
    return ("AzureCloud", "Enabled", "servicePrincipal", expected.tenant, expected.subscription,
            expected.client, group_id, _REGION)


def _observe(expected, release_bytes, env):
    deadline = time.monotonic() + _DEADLINE
    snapshot = _snapshot(env)
    app = _check_expected(expected, release_bytes)
    checked = _validate_env(expected, snapshot)
    gh_token = checked[0]
    def unchanged():
        _require(_snapshot(env) == snapshot and _validate_env(expected, snapshot) == checked)
        _remaining(deadline)
    unchanged()
    _verify_checkout(expected, release_bytes, deadline)
    native = _native(expected, gh_token, deadline)
    unchanged()
    account = _account(expected, deadline)
    caller_ref = _digest("caller", (_REPOSITORY_ID, expected.source_commit, expected.workflow_blob_sha,
                          native, asdict(expected.selection), expected.observation_identity_sha256))
    account_ref = _digest("account", (caller_ref, account))
    scope = _ReadScope(expected.selection, app, expected.observation_identity_sha256, caller_ref, account_ref)
    scope_digest = _scope_digest(scope)
    unchanged()
    # This ordinary signed-in CLI command may contact Entra to obtain/renew
    # the ARM bearer under the already admitted OIDC context. No new login,
    # alternate route or separate refresh operation. Do not print the token.
    bearer = _az(expected, "bearer", deadline)
    _require(type(bearer) is str and 0 < len(bearer) <= 16384 and _BEARER.fullmatch(bearer) is not None)
    unchanged()
    _require(_account(expected, deadline) == account and _native(expected, gh_token, deadline) == native)
    unchanged()
    result = _capture(scope, bearer)
    del bearer
    _require(type(result) is _UnqualifiedCapture and result.observation_scope_sha256 == scope_digest
             and not result.actual_provenance_verified and not result.actual_completeness_verified
             and not result.actual_currentness_verified and not result.actual_continuity_verified and not result.authority_verified)
    unchanged()
    _require(_account(expected, deadline) == account and _native(expected, gh_token, deadline) == native)
    _verify_checkout(expected, release_bytes, deadline)
    unchanged()
    response_count = 2 + len(result.revision_pages) + len(result.replica_collections)
    candidate = _digest("candidate", (caller_ref, account_ref, expected.observation_identity_sha256,
                                      result.observation_candidate_sha256, response_count))
    return _UnqualifiedCallerResult(expected.selection, expected.observation_identity_sha256,
                                    caller_ref, account_ref, candidate, response_count, result)


def _call(expected, release_bytes, env):
    """Private source seam; no caller, workflow, authority or acquisition now."""
    try:
        return _observe(expected, release_bytes, env)
    except Exception:
        # Fixed refusal; do not chain credential, private path, provider JSON,
        # subprocess output or a partial result.
        pass
    del expected, release_bytes, env
    raise ValueError(_FAILURE) from None
