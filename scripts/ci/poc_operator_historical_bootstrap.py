"""Private prospective historical TEST workflow bootstrap; no installed caller.

Only the exact current protected manual job may provide the original event,
source, OIDC role and native policy context. A separately reviewed future
workflow/activation is still required. No alternate account or operation.
"""
import base64
import json
import os
from pathlib import Path
import re
import stat
import time
import uuid

import cancelled_window_origin as origin
import poc_operator_native_caller as caller
from independent_sender_native_caller import (
    _basic_env, _bounded_command, _directory, _guid, _id, _remaining,
    _same_repo, _trusted_executable,
)
from independent_sender_native_receipts import _sha
from onboarding_vendor_provenance import RECIPE, MODULES, git_digest, verified_vendor_sha256
from poc_operator_checkout_status import CheckoutStatusError, verify_historical_checkout_status

_ROOT = Path(__file__).resolve().parents[2]
_FAILURE = "Protected TEST historical operator bootstrap is unconfirmed."
_KEYS = caller._ENV_KEYS + ("GITHUB_WORKSPACE","RUNNER_TEMP","GITHUB_EVENT_PATH","GITHUB_ACTOR_ID",
                            "GITHUB_REF_TYPE","RECONCILE_FAILED_INSTALL_RUN")
_MAX_EVENT = 512*1024
_DEADLINE = 720


class _StageFailure(ValueError):
    def __init__(self, stage):
        super().__init__(_FAILURE)
        self.stage = stage


def _require(value):
    if not value:
        raise ValueError(_FAILURE)


def _snapshot(env):
    _require(type(env) is dict)
    return {key:env.get(key) for key in _KEYS}


def _dir(path, private=False):
    _require(path.is_absolute() and path.resolve(strict=True)==path)
    info = path.lstat()
    _require(stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid()
             and not info.st_mode&0o022 and (not private or stat.S_IMODE(info.st_mode)==0o700))
    return (info.st_dev,info.st_ino,info.st_uid,info.st_mode)


def _context(env,reconciliation=False):
    _require(type(reconciliation) is bool)
    source = env.get("GITHUB_SHA")
    workflow = caller._INSTALL if reconciliation else caller._WORKFLOW
    fixed = {"GITHUB_ACTIONS":"true","GITHUB_REPOSITORY":caller._REPO,
             "GITHUB_REPOSITORY_ID":str(caller._REPO_ID),"GITHUB_REF":"refs/heads/main",
             "GITHUB_REF_TYPE":"branch","GITHUB_REF_PROTECTED":"true","GITHUB_WORKFLOW_SHA":source,
             "GITHUB_WORKFLOW_REF":caller._REPO+"/"+workflow+"@refs/heads/main",
             "GITHUB_RUN_ATTEMPT":"1","GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_JOB":("install" if reconciliation else "window"),
             "GITHUB_SERVER_URL":"https://github.com","GITHUB_API_URL":"https://api.github.com",
             "STAGE":"TEST","RESOURCE_GROUP":caller._GROUP,"LOCATION":caller._REGION,
             "AZURE_RESOURCE_PREFIX":"intelliman","OPERATION":(caller._RECONCILE_OPERATION if reconciliation else caller._HISTORICAL_OPERATION),
             "EXPECTED_PARENT_SOURCE":source,"SELECTED_ENVIRONMENT":"test","ONBOARDING_STABLE_HOSTNAME":caller._STABLE}
    if reconciliation:
        fixed["RECONCILE_FAILED_INSTALL_RUN"]=""
    else:
        fixed.update(WINDOW_MINUTES="30",ORIGINATING_RUN_ID="")
    _require(caller._hex(source,40) and all(env.get(k)==v for k,v in fixed.items())
             and not env.get("TEST_CANDIDATE_SHA")
             and all(type(env.get(k)) is str and origin.identifier(env[k]) and _id(int(env[k]))
                     for k in ("GITHUB_RUN_ID","GITHUB_ACTOR_ID")))
    ids = tuple(env.get(k) for k in ("EXPECTED_TENANT","EXPECTED_SUBSCRIPTION","EXPECTED_CLIENT",
                                    "ONBOARDING_ENTRA_CLIENT_ID"))
    _require(all(_guid(v) and v!="00000000-0000-0000-0000-000000000000" for v in ids))
    operators = env.get("ONBOARDING_OPERATOR_OBJECT_IDS")
    _require(type(operators) is str and 0<len(operators)<=128*37)
    principals = caller.exact_operator_ids(operators.split(","))
    _require(len(principals)<=128 and all(_guid(v) and v!="00000000-0000-0000-0000-000000000000" for v in principals))
    token = env.get("GH_TOKEN")
    _require(type(token) is str and 0<len(token)<=4096 and caller._BEARER.fullmatch(token))
    temp = _ROOT.parents[1]/"_temp"
    _require(_ROOT.name=="intelliman" and _ROOT.parent.name=="intelliman"
             and env.get("GITHUB_WORKSPACE")==str(_ROOT) and env.get("RUNNER_TEMP")==str(temp)
             and env.get("GITHUB_EVENT_PATH")==str(temp/"_github_workflow"/"event.json"))
    run_id = int(env["GITHUB_RUN_ID"])
    home,config = env.get("HOME"),env.get("AZURE_CONFIG_DIR")
    _require(type(home) is str and type(config) is str)
    private = Path(home)
    _require(private.parent==temp and re.fullmatch(r"intelliman-operator-historical-"+str(run_id)+r"-[a-f0-9]{32}",private.name)
             and config==str(private/"azure") and home==str(private))
    dirs = (_dir(_ROOT),_dir(temp),_dir(temp/"_github_workflow"),_dir(private,True),_dir(Path(config),True))
    _require(len({v[:2] for v in dirs})==len(dirs) and _directory(home)==dirs[3] and _directory(config)==dirs[4])
    return source,run_id,int(env["GITHUB_ACTOR_ID"]),ids,principals,dirs


def _event(env,context,reconciliation=False):
    source,_,actor,_,_,dirs = context
    # Open only the fixed runner-owned event under its already verified
    # directory. No path substitution, symlink or private file discovery.
    path = Path(env["GITHUB_EVENT_PATH"])
    def epoch(info):
        return (info.st_dev,info.st_ino,info.st_uid,info.st_mode,info.st_nlink,
                info.st_size,info.st_mtime_ns,info.st_ctime_ns)
    directory = os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        d = os.fstat(directory)
        _require((d.st_dev,d.st_ino,d.st_uid,d.st_mode)==dirs[2])
        fd = os.open("event.json",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=directory)
        try:
            before = os.fstat(fd)
            _require(stat.S_ISREG(before.st_mode) and before.st_uid==os.geteuid() and before.st_nlink==1
                     and not before.st_mode&0o022 and 0<before.st_size<=_MAX_EVENT)
            data = bytearray()
            while len(data)<before.st_size:
                piece = os.read(fd,min(65536,before.st_size-len(data)))
                _require(bool(piece)); data.extend(piece)
            _require(os.read(fd,1)==b"" and epoch(before)==epoch(os.fstat(fd))==epoch(os.stat("event.json",dir_fd=directory,follow_symlinks=False)))
        finally:
            os.close(fd)
    finally:
        os.close(directory)
    _require(_dir(path.parent)==dirs[2])
    raw = bytes(data);value = caller._strict_json(raw)
    _require(type(value) is dict and value.get("ref") in ("main","refs/heads/main")
             and value.get("workflow")== (caller._INSTALL if reconciliation else caller._WORKFLOW) and _same_repo(value.get("repository"))
             and origin.user_id(value.get("sender"))==actor)
    inputs = value.get("inputs")
    fixed = {"target_environment":"test","operation":caller._RECONCILE_OPERATION if reconciliation else caller._HISTORICAL_OPERATION,
             "expected_source":source}
    omitted="failed_install_run" if reconciliation else "originating_run_id"
    if not reconciliation:
        fixed["window_minutes"]="30"
    _require(type(inputs) is dict and set(inputs) in (set(fixed),set(fixed)|{omitted})
             and all(inputs.get(k)==v for k,v in fixed.items()) and inputs.get(omitted,"")=="")
    return _sha(raw),epoch(before)


def _checkout(env,context,deadline,reconciliation=False):
    source = context[0]
    git = _trusted_executable("/usr/bin/git")
    _trusted_executable("/usr/bin/az")
    args_env = _basic_env(env["HOME"]) | {"GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":os.devnull,
                 "GIT_OPTIONAL_LOCKS":"0","GIT_NO_LAZY_FETCH":"1","GIT_ALLOW_PROTOCOL":"","GIT_ATTR_NOSYSTEM":"1","GIT_NO_REPLACE_OBJECTS":"1"}
    def run(*args):
        return _bounded_command((git,"--no-replace-objects",*args),args_env,deadline)
    gitdir = _ROOT/".git"
    for directory in (gitdir,gitdir/"objects",gitdir/"objects/info",gitdir/"objects/pack"):
        _dir(directory)
    config = gitdir/"config"
    info = config.lstat()
    _require(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and info.st_nlink==1 and not info.st_mode&0o022)
    # Inspect config key names, not credential values. Refuse command-bearing,
    # alternate, partial/sparse or replacement configuration, even if idle.
    names = run("config","--local","--no-includes","--null","--name-only","--list").decode("ascii").split("\0")
    _require(names[-1]=="" and all(name and len(name)<=512 for name in names[:-1]))
    for name in names[:-1]:
        key = name.casefold()
        _require(not key.startswith(("include","filter.","diff.","url."))
                 and key not in {"core.worktree","core.fsmonitor","core.ignorestat","core.sparsecheckoutcone",
                                 "extensions.partialclone","extensions.worktreeconfig","core.attributesfile"}
                 and not key.endswith((".promisor",".partialclonefilter",".extraheader")))
        if key=="core.sparsecheckout":
            _require(run("config","--local","--get-all","core.sparsecheckout")==b"false\n")
    _require(run("rev-parse","--show-toplevel")==str(_ROOT).encode()+b"\n"
             and run("rev-parse","--absolute-git-dir")==str(gitdir).encode()+b"\n"
             and run("rev-parse","HEAD")==source.encode()+b"\n"
             and run("rev-parse","--is-shallow-repository")==b"false\n")
    _require(all(not os.path.lexists(gitdir/path) for path in ("shallow","info/sparse-checkout",
              "objects/info/alternates","objects/info/http-alternates")) and
             not any((gitdir/"objects/pack").glob("*.promisor")) and
             run("for-each-ref","--format=%(refname)","refs/replace")==b"")
    verify_historical_checkout_status(_ROOT,source,run)
    def blob(path,maximum):
        body = run("show",source+":"+path)
        _require(type(body) is bytes and 0<len(body)<=maximum and run("rev-parse",source+":"+path)==(git_digest(body)+"\n").encode())
        return body
    workflow = blob(caller._INSTALL if reconciliation else caller._WORKFLOW,65536)
    raw = blob(caller._RELEASE,caller.MAX_RECORD)
    caller._strict_json(raw);record = caller.publication(raw)
    _require(raw==(json.dumps(record,indent=2,sort_keys=True)+"\n").encode() and record["attempt"]==1
             and _id(record["run"]) and record["run"]!=context[1] and caller._hex(record["source"],40)
             and record["image"].split("@")[1]!="sha256:"+"0"*64 and record["image_id"]!="sha256:"+"0"*64)
    refs=(source,record["source"],caller._HISTORY.install_source,caller._HISTORY.publication_source)
    if reconciliation:
        from poc_operator_historical_prior import _PREDECESSOR
        refs+=(_PREDECESSOR.install_source,_PREDECESSOR.publication_source)
    for ref in refs:
        _require(run("cat-file","-t",ref)==b"commit\n" and run("merge-base","--is-ancestor",ref,source)==b"")
    _require(run("diff","--quiet","--no-ext-diff","--no-textconv",record["source"],source,"--",*caller.INPUTS)==b"")
    files = {path:blob(path,256*1024) for path in (RECIPE,*(p for _,p in MODULES))}
    def fetch(path):
        matches = [file for file in files if path=="contents/"+file+"?ref="+source]
        _require(len(matches)==1)
        file = matches[0];body = files[file]
        return {"type":"file","path":file,"sha":git_digest(body),"encoding":"base64",
                "size":len(body),"content":base64.b64encode(body).decode("ascii")}
    vendor = verified_vendor_sha256(source,fetch)
    _require(caller._hex(vendor,64))
    return git_digest(workflow),raw,vendor


def _native(context,local,plan,prelogin=False):
    source,run_id,actor,_,_,_ = context
    workflow_blob,raw,vendor = local
    _require(type(plan) is caller._BootstrapMetadata and plan.source==source and plan.run_id==run_id)
    reconciliation=plan.reconciliation
    workflow_path=caller._INSTALL if reconciliation else caller._WORKFLOW
    workflow_name=caller._INSTALL_WORKFLOW_NAME if reconciliation else caller._WORKFLOW_NAME
    job_name=caller._INSTALL_JOB if reconciliation else caller._JOB
    title=caller._RECONCILE_TITLE if reconciliation else caller._HISTORICAL_TITLE
    required_steps=caller._INSTALL_STEPS if reconciliation else caller._STEPS
    repo = plan.get("")
    _require(_same_repo(repo) and repo.get("default_branch")=="main")
    def branch():
        value = plan.get("/branches/main")
        caller.verify_branch(source,value);_require(value.get("name")=="main")
    branch()
    _require(git_digest(caller._blob(plan,workflow_path,source,65536))==workflow_blob
             and caller._blob(plan,caller._RELEASE,source,caller.MAX_RECORD)==raw
             and verified_vendor_sha256(source,plan.fetch)==vendor)
    workflow = plan.get("/actions/workflows/"+workflow_path.rsplit("/",1)[1])
    _require(type(workflow) is dict and _id(workflow.get("id")) and workflow.get("name")==workflow_name
             and workflow.get("path")==workflow_path and workflow.get("state")=="active")
    workflow_id = workflow["id"]
    if reconciliation:
        _require(workflow_id==caller._HISTORY.install_workflow_id)
    path = f"/actions/runs/{run_id}"
    def run(value):
        _require(origin.dispatch_actor(value,run_id,workflow_id,title,source,caller._REPO_ID,workflow=workflow_path)==actor
                 and value.get("status")=="in_progress" and "conclusion" in value and value["conclusion"] is None)
    run(plan.get(path));run(plan.get(path+"/attempts/1"))
    jobs = caller._jobs(plan.get(path+"/attempts/1/jobs?per_page=100"))
    _require(len(jobs)==1)
    job = jobs[0]
    _require(_id(job.get("run_id")) and job["run_id"]==run_id and type(job.get("run_attempt")) is int and job["run_attempt"]==1
             and job.get("head_sha")==source and job.get("head_branch")=="main" and job.get("name")==job_name
             and job.get("workflow_name")==title and job.get("status")=="in_progress"
             and "conclusion" in job and job["conclusion"] is None)
    steps = caller._steps(job)
    expected = required_steps[:2] if prelogin else required_steps
    selected = [caller._one_step(steps,name) for name in expected]
    _require([s["number"] for s in selected]==sorted(s["number"] for s in selected)
             and all(s.get("status")=="completed" and s.get("conclusion")=="success" for s in selected[:-1])
             and selected[-1].get("status")=="in_progress" and "conclusion" in selected[-1] and selected[-1]["conclusion"] is None
             and [s for s in steps if s.get("status")=="in_progress"]==[selected[-1]])
    if prelogin:
        _require(all(s.get("status") in ("queued","pending") and s.get("conclusion") is None and s["number"]>selected[-1]["number"]
                     for s in steps if s["name"] in required_steps[2:]))
    reviews = plan.get(path+"/approvals")
    target = plan.get("/environments/test")
    branches = plan.get("/environments/test/deployment-branch-policies")
    def approval_fetch(route):
        _require(route in ("environments/test","environments/test/deployment-branch-policies"))
        return target if route=="environments/test" else branches
    origin.verify_approvals("TEST",((actor,reviews),),approval_fetch)
    run(plan.get(path));branch()
    return workflow_id,job["id"],tuple(s["number"] for s in selected),caller._digest("bootstrap-native-gate",[target,branches,reviews])


def _preflight(env,reconciliation=False):
    """Later workflow's pre-login check. No Azure command or read."""
    stage = "bootstrap-context"
    try:
        snapshot = _snapshot(env);deadline = time.monotonic()+_DEADLINE
        context = _context(snapshot,reconciliation)
        stage = "bootstrap-event";event = _event(snapshot,context,reconciliation)
        stage = "bootstrap-checkout";local = _checkout(snapshot,context,deadline,reconciliation)
        stage = "bootstrap-native";plan = caller._BootstrapMetadata(context[0],context[1],snapshot["GH_TOKEN"],deadline,reconciliation)
        _native(context,local,plan,prelogin=True)
        stage = "bootstrap-recheck"
        _require(_snapshot(env)==snapshot and _context(snapshot,reconciliation)==context and _event(snapshot,context,reconciliation)==event
                 and _checkout(snapshot,context,deadline,reconciliation)==local)
        return True
    except CheckoutStatusError:
        stage = "bootstrap-checkout-status"
    except Exception:
        pass
    del env
    raise _StageFailure(stage) from None


def _categorical(result,expected):
    h=caller._HISTORY
    _require(type(result) is caller._UnqualifiedHistoricalObservation and result.source_commit==expected.source_commit
             and _id(result.run_id) and result.run_id==expected.run_id and result.attempted_source_commit==h.install_source
             and _id(result.attempted_run_id) and result.attempted_run_id==h.install_run
             and result.terminal_category in ("nonempty-final","terminal-empty-after-full")
             and _id(result.revision_count) and result.revision_count<=caller.inventory._MAX_REVISIONS
             and type(result.observed_replica_count) is int and result.observed_replica_count==0
             and _id(result.response_count) and result.revision_count+8<=result.response_count<=result.revision_count+7+caller.inventory._MAX_PAGES
             and result.historical_receipt_category in ("matching-successful-install-candidate","reconciled-stopped-only","not-confirmed"))
    flags=("current_selected_model_candidate","actual_installed_receipt_verified","actual_continuity_verified",
           "actual_provenance_verified","actual_completeness_verified","actual_currentness_verified",
           "actual_stopped_release_verified","actual_binding_verified","authority_verified")
    _require(all(getattr(result,k) is False for k in flags) and result.sample_category=="historical-attempt-model-stopped-candidate")
    return {k:getattr(result,k) for k in ("source_commit","run_id","attempted_source_commit","attempted_run_id","sample_category",
              "terminal_category","revision_count","observed_replica_count","response_count","historical_receipt_category",*flags)}


def _run(env,reconciliation=False):
    """Later exact native management step, one private historical call only."""
    stage = "bootstrap-context"
    try:
        snapshot = _snapshot(env);deadline = time.monotonic()+_DEADLINE
        context = _context(snapshot,reconciliation)
        stage = "bootstrap-event";event = _event(snapshot,context,reconciliation)
        stage = "bootstrap-checkout";local = _checkout(snapshot,context,deadline,reconciliation)
        stage = "bootstrap-native";plan = caller._BootstrapMetadata(context[0],context[1],snapshot["GH_TOKEN"],deadline,reconciliation)
        first = _native(context,local,plan)
        source,run_id,actor,ids,principals,_ = context
        expected = caller._ExpectedInvocation(source,local[0],first[0],run_id,first[1],_sha(local[1]),local[2],
                caller._digest("bootstrap-observation",[source,run_id,first[0],first[1],uuid.uuid4().hex]),
                *ids,principals,snapshot["AZURE_CONFIG_DIR"],snapshot["HOME"])
        def unchanged():
            _remaining(deadline)
            _require(_snapshot(env)==snapshot and _context(snapshot,reconciliation)==context and _event(snapshot,context,reconciliation)==event)
        def fence():
            unchanged()
            _require(_checkout(snapshot,context,deadline,reconciliation)==local and _native(context,local,plan)==first)
            unchanged()
        stage = "bootstrap-recheck";fence()
        # No generic current model or retry. All protected source/actor/policy
        # and independent checked catalog pins remain separate from the sample.
        if reconciliation:
            from poc_operator_historical_reconcile import _execute,_RecoveryResult
            stage = "bootstrap-reconciliation"
            result = _execute(expected,local[1],snapshot["GH_TOKEN"],deadline,fence)
            stage = "bootstrap-recheck";fence()
            stage = "bootstrap-categorical"
            _require(type(result) is _RecoveryResult and result.source_commit==source and result.run_id==run_id
                     and _id(result.revision_count) and result.revision_count<=caller.inventory._MAX_REVISIONS)
            return {k:getattr(result,k) for k in ("source_commit","run_id","status","revision_count",
                    "observed_replica_count","recovery_receipt_written","install_qualified","promotion_qualified",
                    "operator_start_requested","actual_continuity_verified","actual_binding_verified","authority_verified")}
        stage = "bootstrap-observation";result = caller._call_historical(expected,local[1],dict(snapshot))
        stage = "bootstrap-recheck";fence()
        stage = "bootstrap-categorical";return _categorical(result,expected)
    except CheckoutStatusError:
        stage = "bootstrap-checkout-status"
    except Exception:
        pass
    del env
    raise _StageFailure(stage) from None
