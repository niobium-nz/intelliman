"""Private prospective TEST operator inventory caller. No workflow or entry point.

The independently admitted protected caller, ordinary OIDC context and actual
native execution receipt remain separate. This module provides no invocation,
power, provider, account access, writes or permission to qualify actual state.
"""
from dataclasses import dataclass, field
import base64
import http.client
import json
import os
from pathlib import Path
import re
import ssl
import time
import uuid

from azure_test_source_admission import protected_context, verify_branch
from checked_release_pin import MAX_RECORD
from hosted_operator_policy import Expected, exact_operator_ids
from hosted_release import KEYS, failed_install_record, installed_release_record, release_attempt
from independent_sender_native_caller import (
    _account, _az, _basic_env, _bounded_command, _directory, _guid, _id,
    _remaining, _same_repo, _trusted_executable,
)
from independent_sender_native_receipts import _clean_metadata, _parse_raw, _preflight, _sha
from independent_sender_native_producer import _BEARER, _headers
from onboarding_release_schema import COMMON, source_schema, MARKER
from onboarding_vendor_provenance import RECIPE, MODULES, git_digest, verified_vendor_sha256
from release_freshness import INPUTS
from standby_candidate import publication
import poc_operator_native_inventory as inventory
from poc_operator_checkout_status import verify_historical_checkout_status

_REPO = "niobium-nz/intelliman"
_REPO_ID = 1495945697
_PREFIX = "/repos/" + _REPO
_HOST = "api.github.com"
_ARM = "management.azure.com"
_GROUP = "rg-intelliman-test"
_REGION = "westus2"
_WORKFLOW = ".github/workflows/onboarding-operator-window.yml"
_WORKFLOW_NAME = "Open or reconcile authenticated onboarding operator"
_JOB = "Manage only the same-environment authenticated operator window"
_TITLE = "Onboarding operator (test / inspect-native-inventory)"
_HISTORICAL_OPERATION = "inspect-historical-native-inventory"
_HISTORICAL_TITLE = "Onboarding operator (test / inspect-historical-native-inventory)"
_RECONCILE_OPERATION = "reconcile-historical-stopped"
_RECONCILE_TITLE = "Hosted operator installation (test / reconcile-historical-stopped)"
_INSTALL_WORKFLOW_NAME = "Install stopped hosted onboarding operator"
_INSTALL_JOB = "Install or verify exact stopped hosted operator"
_STEPS = ("Run actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803",
          "Confirm exact source and installed hosted-operator inputs",
          "Run azure/login@a641126d1b8aa4d1fa005f4f92df94a3a4c4c906",
          "Inspect or manage the exact operator window")
_INSTALL_STEPS = (_STEPS[0], "Verify existing checked public image and one-time identity configuration",
                  _STEPS[2], "Apply only exact stopped operator upgrade")
_RELEASE = "scripts/ci/catalog-release.json"
_PUBLICATION = ".github/workflows/server-image.yml"
_INSTALL = ".github/workflows/install-hosted-operator.yml"
_STABLE = "test.intelliman.niobium.co.nz"
_MAX_METADATA = 512 * 1024
_MAX_CALLS = 100
_DEADLINE = 420
_FAILURE = "Protected TEST operator native inventory caller is unconfirmed."
_ENV_KEYS = ("GITHUB_ACTIONS", "GITHUB_REPOSITORY", "GITHUB_REPOSITORY_ID", "GITHUB_REF",
             "GITHUB_REF_PROTECTED", "GITHUB_SHA", "GITHUB_WORKFLOW_SHA", "GITHUB_WORKFLOW_REF",
             "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_EVENT_NAME", "GITHUB_JOB",
             "GITHUB_SERVER_URL", "GITHUB_API_URL", "STAGE", "RESOURCE_GROUP", "LOCATION",
             "AZURE_RESOURCE_PREFIX", "EXPECTED_TENANT", "EXPECTED_SUBSCRIPTION", "EXPECTED_CLIENT",
             "AZURE_CONFIG_DIR", "HOME", "GH_TOKEN", "TEST_CANDIDATE_SHA", "OPERATION",
             "WINDOW_MINUTES", "EXPECTED_PARENT_SOURCE", "ORIGINATING_RUN_ID",
             "SELECTED_ENVIRONMENT", "ONBOARDING_STABLE_HOSTNAME", "ONBOARDING_ENTRA_CLIENT_ID",
             "ONBOARDING_OPERATOR_OBJECT_IDS")
_SOURCE_FILES = (_RELEASE, _WORKFLOW, MARKER, RECIPE, *(path for _, path in MODULES))
_GIT = "/usr/bin/git"


@dataclass(frozen=True, slots=True)
class _HistoricalAnchor:
    install_run: int
    install_source: str
    install_workflow_id: int
    install_job: int
    install_workflow_blob: str
    release_blob: str
    release_sha256: str
    publication_run: int
    publication_source: str
    publication_workflow_id: int
    publication_jobs: tuple[int, int]
    vendor_blobs: tuple[tuple[str, str], ...]


# Independent public metadata of the single original failed TEST attempt,
# not any origin or release selected by the caller or observed live tags.
_HISTORY = _HistoricalAnchor(
    52262432113, "0fc1b85a0fb610c34a55683a38a9dfefb4bb022c", 467796122, 161619371624,
    "3ffe0c7544b2aba415c35d8b078af4fa1d653e9d",
    "4819077b825e21b44fe73dffc89f5b484c2c26a9",
    "a56950b50c0fa88573d2dc10f69ad7f253238e3e8f070ff074b31122ec108a50",
    52256841238, "0cbd59b7efca74eb39ffa56456e3e63abb82ab45", 454829223,
    (161600925720, 161601950742),
    ((RECIPE, "b03c86424f285b04dde49cc9e5910d588b2b4020"),
     (MODULES[0][1], "3050aa47d42d677ab444c7c5892a13353ab5d048"),
     (MODULES[1][1], "78ac1a8f5acc35c535bc4fea6e90c39eb1c98271"),
     (MODULES[2][1], "d3d2fc07d53b320af53cb6ca0e73d33b7cb0f435")),
)


@dataclass(frozen=True, slots=True)
class _ExpectedInvocation:
    source_commit: str
    workflow_blob_sha: str
    workflow_id: int
    run_id: int
    job_id: int
    release_record_sha256: str
    vendor_sha256: str
    observation_identity_sha256: str
    tenant: str = field(repr=False)
    subscription: str = field(repr=False)
    client: str = field(repr=False)
    application_client: str = field(repr=False)
    operator_principals: tuple[str, ...] = field(repr=False)
    azure_config_dir: str = field(repr=False)
    isolated_home: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class _UnqualifiedObservation:
    source_commit: str
    run_id: int
    terminal_category: str
    revision_count: int
    observed_replica_count: int
    response_count: int
    stopped_model_candidate: bool
    installed_receipt_category: str

    @property
    def actual_provenance_verified(self): return False

    @property
    def actual_completeness_verified(self): return False

    @property
    def actual_currentness_verified(self): return False

    @property
    def actual_stopped_release_verified(self): return False

    @property
    def actual_binding_verified(self): return False

    @property
    def authority_verified(self): return False


@dataclass(frozen=True, slots=True)
class _UnqualifiedHistoricalObservation:
    source_commit: str
    run_id: int
    attempted_source_commit: str
    attempted_run_id: int
    terminal_category: str
    revision_count: int
    observed_replica_count: int
    response_count: int
    historical_receipt_category: str

    @property
    def sample_category(self): return "historical-attempt-model-stopped-candidate"

    @property
    def current_selected_model_candidate(self): return False

    @property
    def actual_installed_receipt_verified(self): return False

    @property
    def actual_continuity_verified(self): return False

    @property
    def actual_provenance_verified(self): return False

    @property
    def actual_completeness_verified(self): return False

    @property
    def actual_currentness_verified(self): return False

    @property
    def actual_stopped_release_verified(self): return False

    @property
    def actual_binding_verified(self): return False

    @property
    def authority_verified(self): return False


def _require(value):
    if not value:
        raise ValueError(_FAILURE)


def _hex(value, width):
    return type(value) is str and bool(re.fullmatch(r"[a-f0-9]{" + str(width) + "}", value)) and value != "0"*width


def _digest(role, value):
    return _sha(b"intelliman-poc-operator-native-caller-v1\0" + role.encode("ascii") + b"\0" +
                json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                           separators=(",", ":")).encode("ascii"))


def _check_expected(expected, raw):
    _require(type(expected) is _ExpectedInvocation and _hex(expected.source_commit, 40)
             and _hex(expected.workflow_blob_sha, 40)
             and all(_id(v) for v in (expected.run_id, expected.workflow_id, expected.job_id))
             and all(_hex(v,64) for v in (expected.release_record_sha256, expected.vendor_sha256,
                                        expected.observation_identity_sha256))
             and all(_guid(v) and v != "00000000-0000-0000-0000-000000000000" for v in (
                 expected.tenant, expected.subscription, expected.client, expected.application_client))
             and type(expected.operator_principals) is tuple
             and 0 < len(expected.operator_principals) <= 128
             and expected.operator_principals == exact_operator_ids(expected.operator_principals))
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_RECORD and _sha(raw) == expected.release_record_sha256)
    record = publication(raw)
    _require(record["attempt"] == 1 and type(record["attempt"]) is int and _id(record["run"])
             and _hex(record["source"],40) and record["run"] != expected.run_id
             and record["image"].split("@")[1] != "sha256:" + "0"*64
             and record["image_id"] != "sha256:" + "0"*64)
    return record


def _snapshot(env):
    _require(type(env) is dict)
    return {key: env.get(key) for key in _ENV_KEYS}


def _validate_env(expected, env, historical=False):
    _require(all(type(v) is str or (k == "TEST_CANDIDATE_SHA" and v is None) for k,v in env.items()))
    values = {"GITHUB_ACTIONS":"true", "GITHUB_REPOSITORY":_REPO, "GITHUB_REPOSITORY_ID":str(_REPO_ID),
              "GITHUB_REF":"refs/heads/main", "GITHUB_REF_PROTECTED":"true", "GITHUB_SHA":expected.source_commit,
              "GITHUB_WORKFLOW_SHA":expected.source_commit,
              "GITHUB_WORKFLOW_REF":_REPO+"/"+_WORKFLOW+"@refs/heads/main", "GITHUB_RUN_ID":str(expected.run_id),
              "GITHUB_RUN_ATTEMPT":"1", "GITHUB_EVENT_NAME":"workflow_dispatch", "GITHUB_JOB":"window",
              "GITHUB_SERVER_URL":"https://github.com", "GITHUB_API_URL":"https://"+_HOST,
              "STAGE":"TEST", "RESOURCE_GROUP":_GROUP, "LOCATION":_REGION, "AZURE_RESOURCE_PREFIX":"intelliman",
              "EXPECTED_TENANT":expected.tenant, "EXPECTED_SUBSCRIPTION":expected.subscription,
              "EXPECTED_CLIENT":expected.client, "AZURE_CONFIG_DIR":expected.azure_config_dir,
              "HOME":expected.isolated_home, "OPERATION":(_HISTORICAL_OPERATION if historical else "inspect-native-inventory"), "WINDOW_MINUTES":"30",
              "EXPECTED_PARENT_SOURCE":expected.source_commit, "ORIGINATING_RUN_ID":"",
              "SELECTED_ENVIRONMENT":"test", "ONBOARDING_STABLE_HOSTNAME":_STABLE,
              "ONBOARDING_ENTRA_CLIENT_ID":expected.application_client}
    _require(all(env.get(k) == v for k,v in values.items()) and not env.get("TEST_CANDIDATE_SHA")
             and protected_context(env) == expected.source_commit
             and exact_operator_ids(env["ONBOARDING_OPERATOR_OBJECT_IDS"].split(",")) == expected.operator_principals)
    token = env["GH_TOKEN"]
    _require(0 < len(token) <= 4096 and _BEARER.fullmatch(token) is not None)
    home = _directory(expected.isolated_home)
    config = _directory(expected.azure_config_dir)
    _require(home != config and expected.azure_config_dir != expected.isolated_home
             and Path(expected.azure_config_dir).is_relative_to(expected.isolated_home))
    return token, home, config


def _verify_checkout(expected, raw, record, deadline, historical=False):
    env = _basic_env(expected.isolated_home) | {"GIT_CONFIG_NOSYSTEM":"1",
           "GIT_CONFIG_GLOBAL":os.devnull, "GIT_OPTIONAL_LOCKS":"0",
           "GIT_NO_LAZY_FETCH":"1", "GIT_ALLOW_PROTOCOL":""}
    git = _trusted_executable(_GIT)
    def run(*args):
        return _bounded_command((git, "--no-replace-objects", *args), env, deadline)
    _require(run("rev-parse","HEAD") == (expected.source_commit+"\n").encode("ascii")
             and run("rev-parse","--is-shallow-repository") == b"false\n"
             and run("rev-parse","HEAD:"+_WORKFLOW) == (expected.workflow_blob_sha+"\n").encode("ascii")
             and run("show","HEAD:"+_RELEASE) == raw)
    for ref in (record["source"],expected.source_commit):
        _require(run("cat-file","-t",ref) == b"commit\n")
    # Exact existing release_freshness input boundary, but use the already
    # reviewed bounded trusted executable with no inherited environment.
    _require(run("merge-base","--is-ancestor",record["source"],expected.source_commit) == b"")
    _require(run("diff","--quiet","--no-ext-diff","--no-textconv",record["source"],
                 expected.source_commit,"--",*INPUTS) == b"")
    if historical:
        env["GIT_ATTR_NOSYSTEM"] = "1"
        env["GIT_NO_REPLACE_OBJECTS"] = "1"
        verify_historical_checkout_status(Path(__file__).resolve().parents[2],expected.source_commit,run)
    else:
        _require(run("-c","core.fsmonitor=false","status","--porcelain=v1","--untracked-files=all") == b"")


class _Metadata:
    """Private fixed-role request budget/set. No arbitrary repository or URLs."""
    def __init__(self, expected, record, token, deadline, historical=False):
        self.expected, self.record, self.token, self.deadline = expected, dict(record), token, deadline
        self.historical = historical
        self.count = 0
        self.installed = None

    def _allowed(self, path):
        e, r = self.expected, self.record
        exact = {"", "/branches/main", "/actions/workflows/onboarding-operator-window.yml"}
        for run_id,attempt in ((e.run_id,1),(r["run"],r["attempt"])):
            route = f"/actions/runs/{run_id}"
            exact.update((route,route+f"/attempts/{attempt}",route+f"/attempts/{attempt}/jobs?per_page=100"))
        for source in (e.source_commit,r["source"]):
            exact.add("/contents/scripts/ci?ref="+source)
            exact.update("/contents/"+f+"?ref="+source for f in _SOURCE_FILES)
        if self.historical:
            for run_id in (_HISTORY.install_run,_HISTORY.publication_run):
                route = f"/actions/runs/{run_id}"
                exact.update((route,route+"/attempts/1",route+"/attempts/1/jobs?per_page=100"))
            exact.update("/contents/"+f+"?ref="+_HISTORY.install_source
                         for f in (_RELEASE,_INSTALL,*(path for path,_ in _HISTORY.vendor_blobs)))
            exact.update(("/contents/scripts/ci?ref="+_HISTORY.publication_source,
                          "/contents/"+MARKER+"?ref="+_HISTORY.publication_source))
        if self.installed is not None:
            source,run_id = self.installed
            route = f"/actions/runs/{run_id}/attempts/1"
            exact.update((route,route+"/jobs?per_page=100"))
            exact.add("/contents/scripts/ci?ref="+source)
            exact.update("/contents/"+f+"?ref="+source for f in _SOURCE_FILES)
        return type(path) is str and path in exact

    def get(self, path):
        _require(self.count < _MAX_CALLS and self._allowed(path))
        self.count += 1
        return _metadata(path,self.token,self.deadline,self)

    def fetch(self, path):
        _require(type(path) is str and not path.startswith("/"))
        return self.get("/"+path)


class _BootstrapMetadata:
    """Separate closed current-job identity/approval discovery only."""
    def __init__(self, source, run_id, token, deadline, reconciliation=False):
        _require(type(reconciliation) is bool and _hex(source,40) and _id(run_id) and type(token) is str
                 and 0<len(token)<=4096 and _BEARER.fullmatch(token))
        self.source, self.run_id, self.token, self.deadline = source,run_id,token,deadline
        self.reconciliation = reconciliation
        self.count = 0

    def _allowed(self,path):
        route = f"/actions/runs/{self.run_id}"
        workflow = _INSTALL if self.reconciliation else _WORKFLOW
        exact = {"", "/branches/main", "/actions/workflows/"+workflow.rsplit("/",1)[1],
                 route,route+"/attempts/1",route+"/attempts/1/jobs?per_page=100",route+"/approvals",
                 "/environments/test","/environments/test/deployment-branch-policies"}
        exact.update("/contents/"+file+"?ref="+self.source for file in (_RELEASE,workflow,RECIPE,*(path for _,path in MODULES)))
        return type(path) is str and path in exact

    def get(self,path):
        _require(self.count<(180 if self.reconciliation else 60) and self._allowed(path))
        self.count += 1
        return _metadata(path,self.token,self.deadline,self)

    def fetch(self,path):
        _require(type(path) is str and not path.startswith("/"))
        return self.get("/"+path)


class _RecoveryMetadata:
    """Distinct exact current checked publication and two fixed anchor GETs."""
    def __init__(self, expected, record, token, deadline):
        from poc_operator_historical_prior import _PREDECESSOR, _routes
        self.expected,self.record,self.token,self.deadline=expected,dict(record),token,deadline
        route=f"/actions/runs/{record['run']}"
        current={route,route+"/attempts/1",route+"/attempts/1/jobs?per_page=100",
                 "/contents/scripts/ci?ref="+record["source"],
                 "/contents/"+MARKER+"?ref="+record["source"]}
        current.update("/contents/"+path+"?ref="+expected.source_commit for path in (RECIPE,*(p for _,p in MODULES)))
        self.anchor_paths=_routes(_PREDECESSOR)|_routes(_HISTORY)
        self.paths=frozenset(current)|self.anchor_paths
        self.count=0

    def _allowed(self,path):
        return type(path) is str and path in self.paths

    def get(self,path,*,original=False):
        _require(self.count<120 and self._allowed(path) and type(original) is bool
                 and (not original or path in self.anchor_paths))
        self.count+=1
        if original:
            return _metadata(path,self.token,self.deadline,self,original=True)
        return _metadata(path,self.token,self.deadline,self)

    def fetch(self,path):
        _require(type(path) is str and not path.startswith("/"))
        return self.get("/"+path)

    def anchors(self):
        # Exactly one acquired original body per named fixed route per fence.
        from poc_operator_historical_prior import _MAX_TOTAL,_MAX_NODES
        values={};total=nodes=0
        for path in sorted(self.anchor_paths):
            _require(total<_MAX_TOTAL and nodes<_MAX_NODES)
            raw=self.get(path,original=True);total+=len(raw);nodes+=_preflight(raw)
            _require(total<=_MAX_TOTAL and nodes<=_MAX_NODES)
            values[path]=raw
        return values


def _metadata(path, token, deadline, plan, *, original=False):
    _require(type(original) is bool and (not original or type(plan) is _RecoveryMetadata)
             and type(plan) in (_Metadata,_BootstrapMetadata,_RecoveryMetadata) and plan._allowed(path) and token == plan.token
             and type(token) is str and 0 < len(token) <= 4096 and _BEARER.fullmatch(token) is not None)
    _require("SSL_CERT_FILE" not in os.environ and "SSL_CERT_DIR" not in os.environ)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs(ssl.Purpose.SERVER_AUTH)
    _require(context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED and context.keylog_filename is None)
    connection = http.client.HTTPSConnection(_HOST, timeout=_remaining(deadline), context=context)
    try:
        connection.set_debuglevel(0)
        connection.request("GET", _PREFIX+path, headers={"Authorization":"Bearer "+token,
                           "Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28",
                           "User-Agent":"intelliman-test-operator","Accept-Encoding":"identity"})
        if connection.sock is not None:
            connection.sock.settimeout(_remaining(deadline))
        with connection.getresponse() as response:
            _require(response.status == 200 and not response.headers.defects
                     and not response.headers.get_all("Link") and not response.headers.get_all("Content-Range"))
            lengths = response.headers.get_all("Content-Length",[])
            encodings = response.headers.get_all("Content-Encoding",[])
            transfers = response.headers.get_all("Transfer-Encoding",[])
            _require(encodings in ([],["identity"]) and
                     (len(lengths)==1 and not transfers and
                      re.fullmatch(r"[1-9][0-9]{0,6}",lengths[0]) is not None
                      and response.length==int(lengths[0])<=_MAX_METADATA and not response.chunked
                      or not lengths and transfers==["chunked"] and response.chunked))
            def fence():
                remaining = _remaining(deadline)
                if connection.sock is not None:
                    connection.sock.settimeout(remaining)
            raw = bytearray()
            if response.chunked:
                # Same strict trailer-free terminal framing as the reviewed
                # sender caller; never widen that caller's fixed route.
                _require(response.fp is not None and not response.headers.get_all("Trailer"))
                stream = response.fp
                for _ in range(4096):
                    fence()
                    line = stream.readline(16)
                    _require(re.fullmatch(rb"(?:0|[1-9a-fA-F][0-9a-fA-F]{0,5})\r\n",line) is not None)
                    size = int(line[:-2],16)
                    _require(len(raw)+size<=_MAX_METADATA)
                    if size==0:
                        fence()
                        _require(stream.read(2)==b"\r\n")
                        break
                    fence()
                    block = stream.read(size)
                    fence()
                    _require(len(block)==size and stream.read(2)==b"\r\n")
                    raw.extend(block)
                else:
                    _require(False)
            else:
                while True:
                    fence()
                    block = response.read(min(16384,_MAX_METADATA+1-len(raw)))
                    _remaining(deadline)
                    if not block:
                        break
                    raw.extend(block)
                    _require(len(raw)<=_MAX_METADATA)
            _remaining(deadline)
            _require(bool(raw) and (not lengths or len(raw)==int(lengths[0])))
        return bytes(raw) if original else _strict_json(bytes(raw))
    finally:
        connection.close()


def _strict_json(raw):
    _require(type(raw) is bytes and 0<len(raw)<=_MAX_METADATA)
    _preflight(raw)
    value = _parse_raw(raw)
    pending = [value]
    while pending:
        item = pending.pop()
        if type(item) is dict:
            _require(len(item)==len({k.casefold() for k in item}))
            _clean_metadata(item,set(item))
            pending.extend(item.values())
        elif type(item) is list:
            pending.extend(item)
    return value


def _blob(plan, path, source, maximum):
    value = plan.get("/contents/"+path+"?ref="+source)
    _require(type(value) is dict and value.get("type")=="file" and value.get("path")==path
             and value.get("encoding")=="base64" and _hex(value.get("sha"),40)
             and type(value.get("size")) is int and 0<value["size"]<=maximum
             and type(value.get("content")) is str)
    encoded = value["content"].replace("\n","")
    _require(len(encoded)<=4*((maximum+2)//3))
    raw = base64.b64decode(encoded,validate=True)
    _require(base64.b64encode(raw).decode("ascii")==encoded
             and len(raw)==value["size"] and git_digest(raw)==value["sha"])
    return raw


def _native(expected,plan,raw):
    repo = plan.get("")
    _require(_same_repo(repo) and repo.get("default_branch")=="main")
    def branch():
        value = plan.get("/branches/main")
        verify_branch(expected.source_commit,value)
        _require(value.get("name")=="main")
    branch()
    _require(git_digest(_blob(plan,_WORKFLOW,expected.source_commit,65536))==expected.workflow_blob_sha
             and _blob(plan,_RELEASE,expected.source_commit,MAX_RECORD)==raw)
    workflow = plan.get("/actions/workflows/onboarding-operator-window.yml")
    _require(type(workflow) is dict and _id(workflow.get("id")) and workflow["id"]==expected.workflow_id
             and workflow.get("name")==_WORKFLOW_NAME and workflow.get("path")==_WORKFLOW
             and workflow.get("state")=="active")
    path = f"/actions/runs/{expected.run_id}"
    def current(value):
        _require(type(value) is dict and _id(value.get("id")) and value["id"]==expected.run_id
                 and _id(value.get("workflow_id")) and value["workflow_id"]==expected.workflow_id
                 and value.get("path")==_WORKFLOW and value.get("head_branch")=="main"
                 and value.get("head_sha")==expected.source_commit and value.get("event")=="workflow_dispatch"
                 and value.get("display_title")==(_HISTORICAL_TITLE if plan.historical else _TITLE) and type(value.get("run_attempt")) is int
                 and value["run_attempt"]==1 and value.get("status")=="in_progress"
                 and "conclusion" in value and value["conclusion"] is None
                 and _same_repo(value.get("repository")) and _same_repo(value.get("head_repository")))
    current(plan.get(path)); current(plan.get(path+"/attempts/1"))
    jobs = _jobs(plan.get(path+"/attempts/1/jobs?per_page=100"))
    _require(len(jobs)==1)
    job = jobs[0]
    _require(_id(job.get("id")) and job["id"]==expected.job_id
             and _id(job.get("run_id")) and job["run_id"]==expected.run_id
             and type(job.get("run_attempt")) is int and job["run_attempt"]==1
             and job.get("head_sha")==expected.source_commit and job.get("head_branch")=="main"
             and job.get("name")==_JOB and job.get("status")=="in_progress"
             and "conclusion" in job and job["conclusion"] is None)
    steps = _steps(job)
    selected = tuple(_one_step(steps,name) for name in _STEPS)
    _require(tuple(s["number"] for s in selected)==tuple(sorted(s["number"] for s in selected))
             and all(s.get("status")=="completed" and s.get("conclusion")=="success" for s in selected[:-1])
             and selected[-1].get("status")=="in_progress" and "conclusion" in selected[-1]
             and selected[-1]["conclusion"] is None
             and [s for s in steps if s.get("status")=="in_progress"]==[selected[-1]])
    current(plan.get(path)); branch()
    return (expected.run_id,expected.workflow_id,expected.job_id,tuple(s["number"] for s in selected))


def _jobs(page):
    _require(type(page) is dict and type(page.get("total_count")) is int and type(page.get("jobs")) is list
             and 0<len(page["jobs"])==page["total_count"]<=100
             and all(type(j) is dict and _id(j.get("id")) for j in page["jobs"])
             and len({j["id"] for j in page["jobs"]})==len(page["jobs"]))
    return page["jobs"]


def _steps(job):
    steps = job.get("steps")
    _require(type(steps) is list and 0<len(steps)<=64
             and all(type(s) is dict and _id(s.get("number")) and type(s.get("name")) is str for s in steps)
             and len({s["number"] for s in steps})==len(steps)
             and [s["number"] for s in steps]==sorted(s["number"] for s in steps))
    return steps


def _one_step(steps,name):
    found = [s for s in steps if s["name"]==name]
    _require(len(found)==1)
    return found[0]


def _checked_publication(plan,record):
    path = f"/actions/runs/{record['run']}/attempts/{record['attempt']}"
    value = plan.get(path)
    _require(type(value) is dict and _id(value.get("id")) and value["id"]==record["run"]
             and type(value.get("run_attempt")) is int and value["run_attempt"]==record["attempt"]
             and value.get("head_sha")==record["source"] and value.get("head_branch")=="main"
             and value.get("event")=="workflow_dispatch" and value.get("path")==_PUBLICATION
             and value.get("status")=="completed" and value.get("conclusion")=="success"
             and _same_repo(value.get("repository")) and _same_repo(value.get("head_repository")))
    jobs = _jobs(plan.get(path+"/jobs?per_page=100"))
    for name,required in (("Build and check all three roles",("Build the release archive and check the exact image",)),
          ("Publish the tested image to Docker Hub",("Pull anonymously by digest and compare with the checked image",))):
        selected = [j for j in jobs if j.get("name")==name]
        _require(len(selected)==1)
        job = selected[0]
        _require(_id(job.get("run_id")) and job["run_id"]==record["run"]
                 and type(job.get("run_attempt")) is int and job["run_attempt"]==record["attempt"]
                 and job.get("head_sha")==record["source"] and job.get("status")=="completed"
                 and job.get("conclusion")=="success")
        for step_name in required:
            step = _one_step(_steps(job),step_name)
            _require(step.get("status")=="completed" and step.get("conclusion")=="success")
    # Old images with no positive common schema cannot use this caller.
    _require(source_schema(record["source"],plan.fetch)==COMMON)
    return (record["source"],record["run"],record["attempt"],record["image"],record["image_id"])


def _historical_checkout(expected, current, deadline):
    return _anchored_checkout(expected,current,deadline,_HISTORY)


def _anchored_checkout(expected, current, deadline, h):
    # Independently reopen the exact fixed original Git objects, never
    # execute them. The ordinary current freshness check remains separate.
    _require(h.install_run not in (expected.run_id,current["run"],h.publication_run)
             and h.publication_run not in (expected.run_id,current["run"])
             and h.publication_source != current["source"])
    env = _basic_env(expected.isolated_home) | {"GIT_CONFIG_NOSYSTEM":"1",
           "GIT_CONFIG_GLOBAL":os.devnull, "GIT_OPTIONAL_LOCKS":"0",
           "GIT_NO_LAZY_FETCH":"1", "GIT_ALLOW_PROTOCOL":""}
    git = _trusted_executable(_GIT)
    def run(*args):
        return _bounded_command((git, "--no-replace-objects", *args), env, deadline)
    for ref in (h.install_source,h.publication_source):
        _require(run("cat-file","-t",ref)==b"commit\n"
                 and run("merge-base","--is-ancestor",ref,expected.source_commit)==b"")
    _require(run("merge-base","--is-ancestor",h.publication_source,h.install_source)==b""
             and run("diff","--quiet","--no-ext-diff","--no-textconv",h.publication_source,
                     h.install_source,"--",*INPUTS)==b"")
    raw = run("show",h.install_source+":"+_RELEASE)
    _require(type(raw) is bytes and 0<len(raw)<=MAX_RECORD and _sha(raw)==h.release_sha256
             and git_digest(raw)==h.release_blob
             and run("rev-parse",h.install_source+":"+_INSTALL)==(h.install_workflow_blob+"\n").encode("ascii"))
    record = publication(raw)
    _require(record["source"]==h.publication_source and record["run"]==h.publication_run
             and record["attempt"]==1 and record["image"]!=current["image"]
             and record["image_id"]!=current["image_id"])
    for path,blob in h.vendor_blobs:
        for source in (h.install_source,expected.source_commit):
            _require(run("rev-parse",source+":"+path)==(blob+"\n").encode("ascii"))
    return raw,record


def _historical_failed_run(value):
    return _anchored_run(value,_HISTORY,"failure")


def _anchored_run(value,h,decision):
    _require(type(value) is dict and _id(value.get("id")) and value["id"]==h.install_run
             and _id(value.get("workflow_id")) and value["workflow_id"]==h.install_workflow_id
             and value.get("path")==_INSTALL and value.get("head_branch")=="main"
             and value.get("head_sha")==h.install_source and value.get("event")=="workflow_dispatch"
             and value.get("display_title")=="Hosted operator installation (test / install)"
             and type(value.get("run_attempt")) is int and value["run_attempt"]==1
             and value.get("status")=="completed" and value.get("conclusion")==decision
             and _same_repo(value.get("repository")) and _same_repo(value.get("head_repository")))
    return (h.install_run,h.install_source,h.install_workflow_id,1,decision)


def _historical_metadata(expected,plan,raw,record):
    return _anchored_metadata(expected,plan,raw,record,_HISTORY,False)


def _anchored_metadata(expected,plan,raw,record,h,successful):
    _require(plan.historical and type(successful) is bool
             and _sha(raw)==h.release_sha256 and git_digest(raw)==h.release_blob)
    decision = "success" if successful else "failure"
    path = f"/actions/runs/{h.install_run}"
    original = _anchored_run(plan.get(path),h,decision)
    # This per-fence cache holds only independently fetched original public
    # metadata. Repeated semantic checks cannot add routes or re-observe ARM.
    seen = {}
    class Read:
        @staticmethod
        def get(path):
            if path not in seen:
                seen[path] = plan.get(path)
            return seen[path]
        @staticmethod
        def fetch(path):
            return Read.get("/"+path)
    _require(_anchored_run(Read.get(path+"/attempts/1"),h,decision)==original)
    jobs = _jobs(Read.get(path+"/attempts/1/jobs?per_page=100"))
    _require(len(jobs)==1)
    job = jobs[0]
    _require(job.get("id")==h.install_job and _id(job.get("run_id")) and job["run_id"]==h.install_run
             and job.get("name")=="Install or verify exact stopped hosted operator"
             and type(job.get("run_attempt")) is int and job["run_attempt"]==1
             and job.get("head_sha")==h.install_source and job.get("head_branch")=="main"
             and job.get("status")=="completed" and job.get("conclusion")==decision)
    steps = _steps(job)
    required = (_STEPS[0],"Verify existing checked public image and one-time identity configuration",
                _STEPS[2],"Apply only exact stopped operator upgrade")
    found = [_one_step(steps,name) for name in required]
    _require([step["number"] for step in found]==sorted(step["number"] for step in found)
             and all(step.get("status")=="completed" and step.get("conclusion")==decision
                     for step,decision in zip(found,("success","success","success",decision))))
    _require(_blob(Read,_RELEASE,h.install_source,MAX_RECORD)==raw
             and git_digest(_blob(Read,_INSTALL,h.install_source,65536))==h.install_workflow_blob)
    for file,blob in h.vendor_blobs:
        _require(git_digest(_blob(Read,file,h.install_source,256*1024))==blob)
    _require(verified_vendor_sha256(h.install_source,Read.fetch)==expected.vendor_sha256)
    if successful:
        _require(release_attempt(h.install_run,"TEST",Read.fetch,source=h.install_source,
                                 operations=("install",))==(record,h.install_source,"install"))
    else:
        _require(failed_install_record(h.install_run,"TEST",record,expected.vendor_sha256,Read.fetch)==h.install_source)
    published = _checked_publication(Read,record)
    publication_path = f"/actions/runs/{h.publication_run}"
    def prior_publication(value):
        _require(type(value) is dict and _id(value.get("id")) and value["id"]==h.publication_run
                 and _id(value.get("workflow_id")) and value["workflow_id"]==h.publication_workflow_id
                 and value.get("head_sha")==h.publication_source and value.get("head_branch")=="main"
                 and value.get("event")=="workflow_dispatch" and value.get("path")==_PUBLICATION
                 and type(value.get("run_attempt")) is int and value["run_attempt"]==1
                 and value.get("status")=="completed" and value.get("conclusion")=="success"
                 and _same_repo(value.get("repository")) and _same_repo(value.get("head_repository")))
    prior_publication(Read.get(publication_path+"/attempts/1"))
    prior_publication(plan.get(publication_path))
    published_jobs = _jobs(Read.get(publication_path+"/attempts/1/jobs?per_page=100"))
    _require(len(published_jobs)==2 and
             {j["id"] for j in published_jobs}==set(h.publication_jobs)
             and all(j.get("name")==name for j in published_jobs
                     for jid,name in zip(h.publication_jobs,("Build and check all three roles","Publish the tested image to Docker Hub"))
                     if j["id"]==jid))
    _require(_anchored_run(plan.get(path),h,decision)==original)
    return (original,h.install_job,tuple(step["number"] for step in found),h.install_workflow_blob,
            h.release_sha256,h.release_blob,published,h.publication_workflow_id,h.publication_jobs,
            expected.vendor_sha256)


def _identity(expected,bearer,deadline):
    # One independent fixed UAMI read per side of observation. Never derive
    # the expected managed client from the candidate app's own identity.
    scope = f"/subscriptions/{expected.subscription}/resourceGroups/{_GROUP}/providers/"
    resource = scope+"Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-test-identity"
    client_id = str(uuid.uuid4())
    _require(type(bearer) is str and 0<len(bearer)<=16384 and _BEARER.fullmatch(bearer)
             and _guid(client_id) and "SSL_CERT_FILE" not in os.environ and "SSL_CERT_DIR" not in os.environ)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs(ssl.Purpose.SERVER_AUTH)
    _require(context.check_hostname and context.verify_mode==ssl.CERT_REQUIRED and context.keylog_filename is None)
    connection = http.client.HTTPSConnection(_ARM,timeout=_remaining(deadline),context=context)
    try:
        connection.set_debuglevel(0)
        connection.request("GET",resource+"?api-version=2024-11-30",headers={"Authorization":"Bearer "+bearer,
            "Accept":"application/json","Accept-Encoding":"identity","x-ms-client-request-id":client_id})
        socket = connection.sock
        _require(socket is not None)
        socket.settimeout(_remaining(deadline))
        with connection.getresponse() as response:
            size,native_id = _headers(response,client_id,_MAX_METADATA)
            raw = bytearray()
            while len(raw)<size:
                socket.settimeout(_remaining(deadline))
                block = response.read1(min(65536,size-len(raw)))
                _remaining(deadline)
                _require(type(block) is bytes and 0<len(block)<=size-len(raw))
                raw.extend(block)
            _require(response.length==0 and response.isclosed())
        value = _strict_json(bytes(raw))
        _require(type(value) is dict and type(value.get("id")) is str and value["id"].isascii()
                 and value["id"].lower()==resource.lower() and value.get("name")=="intelliman-dispatcher-test-identity"
                 and type(value.get("type")) is str and value["type"].lower()=="microsoft.managedidentity/userassignedidentities"
                 and type(value.get("properties")) is dict and value.get("location")==_REGION)
        props = value["properties"]
        client = props.get("clientId")
        _require(_guid(client) and client!="00000000-0000-0000-0000-000000000000"
                 and props.get("tenantId")==expected.tenant)
        return (client,_sha(bytes(raw)),_digest("identity-native",native_id.casefold()),
                _digest("identity-client",client_id))
    finally:
        connection.close()


def _capture_receipts(scope,result):
    """Reconcile immutable in-process receipt identities, not a second GET."""
    return _replay_receipts(scope,result,False)


def _replay_receipts(scope,result,include_projection=True):
    _require(type(result) is inventory._UnqualifiedInventory
             and result.observation_scope_sha256==inventory._scope_digest(scope)
             and result.terminal_category in ("nonempty-final","terminal-empty-after-full")
             and type(result.revision_count) is int and 0<result.revision_count<=inventory._MAX_REVISIONS
             and type(result.observed_replica_count) is int and result.observed_replica_count==0
             and type(result.receipts) is tuple and
             not any((result.actual_provenance_verified,result.actual_completeness_verified,result.actual_currentness_verified,
                      result.actual_stopped_release_verified,result.actual_binding_verified,result.authority_verified)))
    refs,ids,position,total,nodes = [],set(),0,0,0
    def receipt(request):
        nonlocal position,total,nodes
        _require(position<len(result.receipts))
        r = result.receipts[position]; position += 1
        _require(type(r) is inventory._Response and (r.role,r.ordinal,r.parent_sha256,r.predecessor_sha256,r.route_sha256)==(
            request.role,request.ordinal,request.parent_sha256,request.predecessor_sha256,request.route_sha256)
            and type(r.raw) is bytes and type(r.length) is int and 0<r.length==len(r.raw)<=inventory._MAX_BODY_BYTES
            and type(r.status) is int and r.status==200 and r.sha256==_sha(r.raw)
            and all(_hex(v,64) and v not in ids for v in (r.client_request_sha256,r.native_request_sha256))
            and r.client_request_sha256!=r.native_request_sha256)
        total += r.length; nodes += _preflight(r.raw)
        _require(total<=inventory._MAX_TOTAL_BYTES and nodes<=inventory._MAX_NODES)
        ref = inventory._digest("response",[result.observation_scope_sha256,r.role,r.ordinal,r.parent_sha256,
                  r.predecessor_sha256,r.route_sha256,r.client_request_sha256,r.native_request_sha256,200,r.length,r.sha256])
        _require(r.response_reference_sha256==ref and ref not in refs)
        refs.append(ref); ids.update((r.client_request_sha256,r.native_request_sha256))
        value = _parse_raw(r.raw); inventory._clean_tree(value)
        return r,value
    def singleton(role):
        return receipt(inventory._request(scope,role,1))[1]
    app = singleton("desired-before")
    selected,projection = inventory._app_projection(app,scope.expected)
    auth = inventory._auth(singleton("auth-before"),scope.expected)
    tags = inventory._tag_map(singleton("tags-before"),scope.expected)
    # Reuse the exact current collector's pagination grammar on original
    # response bytes. This adapter has no transport capability.
    class Replay:
        read = staticmethod(receipt)
    rows,category = inventory._pages(Replay(),scope)
    _require(len(rows)==result.revision_count and category==result.terminal_category
             and [r["name"] for r in rows if inventory._row(scope.expected,r)[1]]==[selected])
    _,point = receipt(inventory._request(scope,"selected-point",1,name=selected))
    _require(inventory._row(scope.expected,point)==(selected,True))
    active = next(row for row in rows if row["name"]==selected)
    # Exactly the collector's existing checked list versus independent
    # point template comparison, including the read-only provider quantity.
    model = scope.expected
    a = inventory.checked_template(active["properties"]["template"],model,model.stable_host)
    b = inventory.checked_template(point["properties"]["template"],model,model.stable_host)
    _require(a[:2]==b[:2])
    for key in a[2]:
        left,right = a[2][key],b[2][key]
        _require(left[:2]==right[:2] and left[3:]==right[3:]
                 and left[2][:2]==right[2][:2]
                 and (left[2][2]==right[2][2] or None in (left[2][2],right[2][2])))
    for ordinal,row in enumerate(rows,1):
        name,_ = inventory._row(scope.expected,row)
        _,replicas = receipt(inventory._request(scope,"replica-collection",ordinal,name=name))
        _require(type(replicas) is dict and set(replicas)=={"value"} and type(replicas["value"]) is list and not replicas["value"])
    after = singleton("desired-after")
    selected_after,projection_after = inventory._app_projection(after,scope.expected)
    auth_after = inventory._auth(singleton("auth-after"),scope.expected)
    end_tags = inventory._tag_map(singleton("tags-after"),scope.expected)
    _require(selected_after==selected and
             inventory._exact_json(projection)==inventory._exact_json(projection_after)
             and inventory._exact_json(auth)==inventory._exact_json(auth_after)
             and inventory._exact_json(tags)==inventory._exact_json(end_tags) and position==len(result.receipts)
             and result.selected_revision_sha256==inventory._revision_identity(scope.expected,selected)
             and result.observation_candidate_sha256==inventory._digest("inventory",[result.observation_scope_sha256,
                 result.terminal_category,len(rows),result.selected_revision_sha256,refs]))
    # Reuse the exact unchanged pure final stopped and native policy
    # validation for each independent list/point and before/after pair.
    point_rows = [point if row["name"]==selected else row for row in rows]
    for desired,policy in ((app,auth),(after,auth_after)):
        for observed in (rows,point_rows):
            _require(inventory.power(desired,observed,model)==("Stopped",0,selected))
            validated = inventory.validate(desired,policy,observed,model,stopped=True)
            _require(validated["privateRevision"]==selected and validated["privateHost"]==model.stable_host)
    # Recovery-only caller additionally binds the full exact stopped model
    # across independent complete pre/post observations. The old diagnostic
    # still returns tags only and has no new route or operation.
    if not include_projection:
        return tags
    return tags, _digest("replayed-stopped-model",[projection,auth,rows,point]), frozenset(ids)


def _installed(plan,record,model,tags):
    try:
        found = {k for k in tags if k.lower() in KEYS}
        if not found:
            return "not-confirmed"
        _require(found==set(KEYS))
        source,run_key,vendor = (tags[k] for k in KEYS)
        _require(_hex(source,40) and type(run_key) is str and re.fullmatch(r"[1-9][0-9]{0,17}/1",run_key)
                 and vendor==model.vendor_bootstrap_sha256)
        run_id = int(run_key.split("/")[0])
        _require(run_id not in (plan.expected.run_id,record["run"])
                 and (not plan.historical or run_id!=_HISTORY.install_run))
        plan.installed = (source,run_id)
        # Verify exact immutable installed source record bytes as a blob and
        # match public selection, not the currently observed template alone.
        _require(publication(_blob(plan,_RELEASE,source,MAX_RECORD))==record)
        def installed_fetch(path):
            value = plan.fetch(path)
            if path==f"actions/runs/{run_id}/attempts/1":
                _require(type(value) is dict and _same_repo(value.get("repository"))
                         and _same_repo(value.get("head_repository"))
                         and value.get("path")==_INSTALL and value.get("head_sha")==source
                         and value.get("id")==run_id and type(value.get("run_attempt")) is int
                         and value["run_attempt"]==1)
            return value
        installed = installed_release_record(tags,"TEST",installed_fetch)
        _require(installed is not None and installed.image==model.server_image==record["image"]
                 and installed.image_source==record["source"] and installed.image_id==record["image_id"]
                 and installed.vendor==model.vendor_bootstrap_sha256 and installed.schema==COMMON)
        if installed.install_kind=="install":
            return "matching-successful-install-candidate"
        _require(installed.install_kind=="reconcile-stopped")
        return "reconciled-stopped-only"
    except Exception:
        return "not-confirmed"
    finally:
        plan.installed = None


def _observe(expected,raw,env,historical=False):
    deadline = time.monotonic()+_DEADLINE
    record = _check_expected(expected,raw)
    snapshot = _snapshot(env)
    checked = _validate_env(expected,snapshot,historical)
    def unchanged():
        _require(_snapshot(env)==snapshot and _validate_env(expected,snapshot,historical)==checked)
        _remaining(deadline)
    plan = _Metadata(expected,record,checked[0],deadline,historical)
    unchanged()
    _verify_checkout(expected,raw,record,deadline,historical)
    native = _native(expected,plan,raw)
    published = _checked_publication(plan,record)
    _require(verified_vendor_sha256(expected.source_commit,plan.fetch)==expected.vendor_sha256)
    selected, historical_raw, historical_native = record, None, None
    if historical:
        historical_raw,selected = _historical_checkout(expected,record,deadline)
        historical_native = _historical_metadata(expected,plan,historical_raw,selected)
    account = _account(expected,deadline)
    unchanged()
    bearer = _az(expected,"bearer",deadline)
    _require(type(bearer) is str and 0<len(bearer)<=16384 and _BEARER.fullmatch(bearer))
    identity = _identity(expected,bearer,deadline)
    model = Expected(f"/subscriptions/{expected.subscription}/resourceGroups/{_GROUP}/providers/",
                     "TEST",selected["image"],expected.tenant,expected.application_client,
                     expected.operator_principals,identity[0],expected.vendor_sha256,schema=COMMON,configured_stable_host=_STABLE)
    caller_ref = _digest("caller",(native,expected.source_commit,expected.workflow_blob_sha,
                                  expected.release_record_sha256,published,expected.observation_identity_sha256))
    observation,release_ref = expected.observation_identity_sha256,expected.release_record_sha256
    if historical:
        caller_ref = _digest("historical-caller",(caller_ref,historical_native))
        release_ref = _digest("historical-target",(expected.release_record_sha256,_sha(historical_raw),historical_native))
        observation = _digest("historical-observation",(observation,release_ref,caller_ref))
    account_ref = _digest("account",(caller_ref,account,identity))
    scope = inventory._ReadScope(model,observation,caller_ref,account_ref,release_ref)
    unchanged()
    _require(_account(expected,deadline)==account and _native(expected,plan,raw)==native)
    if historical:
        _require(_historical_failed_run(plan.get(f"/actions/runs/{_HISTORY.install_run}"))==historical_native[0])
    unchanged()
    result = inventory._capture(scope,bearer)
    tags = _capture_receipts(scope,result)
    installed = _installed(plan,selected,model,tags)
    end_identity = _identity(expected,bearer,deadline)
    del bearer
    _require(end_identity[0]==identity[0] and end_identity[2]!=identity[2] and end_identity[3]!=identity[3])
    unchanged()
    _require(_account(expected,deadline)==account and _native(expected,plan,raw)==native
             and _checked_publication(plan,record)==published
             and verified_vendor_sha256(expected.source_commit,plan.fetch)==expected.vendor_sha256)
    _verify_checkout(expected,raw,record,deadline,historical)
    if historical:
        _require(_historical_checkout(expected,record,deadline)==(historical_raw,selected)
                 and _historical_metadata(expected,plan,historical_raw,selected)==historical_native)
    unchanged()
    if historical:
        return _UnqualifiedHistoricalObservation(expected.source_commit,expected.run_id,_HISTORY.install_source,
                     _HISTORY.install_run,result.terminal_category,result.revision_count,
                     result.observed_replica_count,len(result.receipts),installed)
    return _UnqualifiedObservation(expected.source_commit,expected.run_id,result.terminal_category,result.revision_count,
                                   result.observed_replica_count,len(result.receipts),True,installed)


def _call(expected,raw,env):
    """Future private source seam only; no caller/workflow/admission today."""
    try:
        return _observe(expected,raw,env)
    except Exception:
        pass
    del expected,raw,env
    raise ValueError(_FAILURE) from None


def _call_historical(expected,raw,env):
    """Separate fixed historical diagnostic; never fall back from _call."""
    try:
        return _observe(expected,raw,env,True)
    except Exception:
        pass
    del expected,raw,env
    raise ValueError(_FAILURE) from None
