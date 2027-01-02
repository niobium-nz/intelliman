"""Private prospective protected TEST sender catalog bootstrap source only.

No executable entry point, workflow, approval issuer, native dispatch, or
private result export. Only a separately reviewed immutable source loader in
the owning native role can establish the required isolated runner context.
"""
from dataclasses import dataclass, field, replace
import hashlib
import re
import time

from checked_release_pin import MAX_RECORD, sender_record
from independent_sender_evidence_contract import _Selection, _valid_selection
from independent_sender_native_receipts import _resource_identity, _sha
import independent_sender_catalog_caller as caller
import independent_sender_catalog_checkout as checkout
import independent_sender_catalog_native as catalog_native
import independent_sender_catalog_role as role
import independent_sender_catalog_transport as transport
import independent_sender_native_caller as native

_FAILURE = "Independent protected TEST sender catalog bootstrap is unconfirmed."
_attempted = set()
_FLAGS = ("actual_provenance_verified", "actual_completeness_verified", "actual_currentness_verified",
          "actual_continuity_verified", "actual_permission_verified", "actual_approval_verified",
          "actual_custody_verified", "actual_provider_membership_verified", "authority_verified")


@dataclass(frozen=True, slots=True)
class _Context:
    source_commit: str
    run_id: int
    actor_id: int = field(repr=False)
    actor_login: str = field(repr=False)
    owner_intent_sha256: str = field(repr=False)
    tenant: str = field(repr=False)
    subscription: str = field(repr=False)
    client: str = field(repr=False)
    azure_config_dir: str = field(repr=False)
    isolated_home: str = field(repr=False)
    event_sha256: str = field(default="", repr=False)
    workflow_blob_sha: str = ""
    workflow_id: int = 0
    job_id: int = 0


def _require(value):
    if not value: raise ValueError(_FAILURE)


def _integer(value):
    _require(type(value) is str and re.fullmatch(r"[1-9][0-9]{0,17}",value) is not None)
    return int(value)


def _context(snapshot):
    ctx=_Context(snapshot["GITHUB_SHA"],_integer(snapshot["GITHUB_RUN_ID"]),
        _integer(snapshot["GITHUB_ACTOR_ID"]),snapshot["GITHUB_ACTOR"],
        snapshot["INTELLIMAN_SENDER_CATALOG_INTENT_SHA256"],snapshot["EXPECTED_TENANT"],
        snapshot["EXPECTED_SUBSCRIPTION"],snapshot["EXPECTED_CLIENT"],
        snapshot["AZURE_CONFIG_DIR"],snapshot["HOME"])
    _require(native._hex(ctx.source_commit,40) and ctx.source_commit!="0"*40
             and type(ctx.actor_login) is str and re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?",ctx.actor_login)
             and native._hex(ctx.owner_intent_sha256,64) and ctx.owner_intent_sha256!="0"*64
             and all(native._guid(v) and v!="00000000-0000-0000-0000-000000000000" for v in (ctx.tenant,ctx.subscription,ctx.client)))
    return ctx


def _source(ctx,deadline):
    # Fixed local Git blob reads, no ref selection by data/service evidence.
    env=native._basic_env(ctx.isolated_home)|checkout._GIT_ENV
    git=native._trusted_executable(native._GIT)
    def blob(path,cap):
        raw=native._bounded_command((git,"--no-replace-objects","-c","core.untrackedCache=false","show",ctx.source_commit+":"+path),env,caller._bound(deadline))
        _require(type(raw) is bytes and 0<len(raw)<=cap)
        return raw
    workflow=blob(native._WORKFLOW,8192);release=blob(checkout._RELEASE,MAX_RECORD)
    workflow_sha=hashlib.sha1(b"blob "+str(len(workflow)).encode("ascii")+b"\0"+workflow).hexdigest()
    record=sender_record(release,"sender-test")
    app=(f"/subscriptions/{ctx.subscription}/resourceGroups/{native._GROUP}"
         "/providers/Microsoft.App/containerApps/intelliman-sender-test")
    selection=_Selection("TEST","sender","SourcePublicationV3",record["source"],_sha(release),
                         record["image"].split("@")[1],_resource_identity(app))
    _require(_valid_selection(selection) and record["run"]!=ctx.run_id
             and checkout._verify_checkout(ctx.source_commit,workflow_sha,release,ctx.isolated_home,deadline)==record["source"])
    return workflow_sha,release,selection


def _discover(ctx,token,deadline):
    # Discover native IDs only from the fixed current source/run routes. The
    # shared exact native admission immediately reopens all these coordinates.
    workflow=transport._native_metadata("/actions/workflows/independent-sender-native-readback.yml",token,deadline)
    listing=transport._native_metadata(f"/actions/runs/{ctx.run_id}/attempts/1/jobs?per_page=100",token,deadline)
    _require(type(workflow) is dict and native._id(workflow.get("id"))
             and type(listing) is dict and type(listing.get("total_count")) is int and listing["total_count"]==1
             and type(listing.get("jobs")) is list and len(listing["jobs"])==1
             and type(listing["jobs"][0]) is dict and native._id(listing["jobs"][0].get("id")))
    return workflow["id"],listing["jobs"][0]["id"]


def _admit(env,deadline,prelogin):
    caller._process_guard();snapshot=caller._snapshot(env);ctx=_context(snapshot)
    context=caller._validate_env(ctx,snapshot);token=context[0]
    raw,event_epoch=caller._event_raw(snapshot,context)
    ctx=replace(ctx,event_sha256=_sha(raw));del raw
    event=caller._event(ctx,snapshot,context)
    _require(event==(ctx.event_sha256,event_epoch))
    def unchanged():
        caller._process_guard();transport._remaining(deadline)
        _require(caller._snapshot(env)==snapshot and caller._validate_env(ctx,snapshot)==context
                 and caller._event(ctx,snapshot,context)==event)
    workflow_sha,release,selection=_source(ctx,deadline);unchanged()
    workflow_id,job_id=_discover(ctx,token,deadline)
    ctx=replace(ctx,workflow_blob_sha=workflow_sha,workflow_id=workflow_id,job_id=job_id)
    unchanged()
    current=catalog_native._native(ctx,token,deadline,prelogin=prelogin)
    unchanged()
    # Local checkout is mutable even with immutable HEAD. Its final strict
    # prelogin read must follow the intervening native policy observation.
    if prelogin:_require(_source(ctx,deadline)==(workflow_sha,release,selection));unchanged()
    return ctx,release,selection,token,current,unchanged


def _preflight(env):
    """No Azure or historical/data read during the owning prelogin step."""
    try:
        _admit(env,time.monotonic()+transport._MAX_DEADLINE,True)
        return {"stage":"protected-source-preflight-complete","authority_verified":False}
    except Exception:
        pass
    del env
    raise ValueError(_FAILURE) from None


def _run_once(env):
    deadline=time.monotonic()+transport._MAX_DEADLINE
    ctx,release,selection,token,current,unchanged=_admit(env,deadline,False)
    key=(ctx.workflow_id,ctx.run_id,ctx.job_id);_require(key not in _attempted);_attempted.add(key)
    history=role.derive_supplied_historical_selection(transport._historical(token,deadline))
    _require(type(history) is role.HistoricalCandidate and all(getattr(history,v) is False for v in
             ("actual_provenance_verified","actual_approval_verified","actual_currentness_verified","actual_provider_membership_verified","authority_verified")))
    unchanged()
    expected=caller._ExpectedCatalogInvocation(ctx.source_commit,ctx.workflow_blob_sha,ctx.workflow_id,ctx.run_id,ctx.job_id,
        selection,ctx.actor_id,ctx.actor_login,ctx.event_sha256,ctx.owner_intent_sha256,history.private_expected_selection(),
        ctx.tenant,ctx.subscription,ctx.client,ctx.azure_config_dir,ctx.isolated_home)
    # The private caller independently authenticates the same historical
    # selection and all mutable native/role/permission/current source.
    result=caller._call(expected,release,env,deadline=deadline)
    _require(type(result) is caller._UnqualifiedCatalogResult and result._expected==expected and result._native==current
             and all(getattr(result,flag) is False for flag in _FLAGS))
    unchanged()
    return result


def _run(env):
    """One exact current caller in-process; not a serialized or durable result."""
    try:
        return _run_once(env)
    except Exception:
        pass
    # Do not retain the original exception chain or private context in the
    # outward failure frame.
    del env
    raise ValueError(_FAILURE) from None


def _categorical(result):
    """Closed status only, never acceptance, custody or current provider proof."""
    _require(type(result) is caller._UnqualifiedCatalogResult and all(getattr(result,flag) is False for flag in _FLAGS))
    return {"stage":"private-catalog-candidate-derived",**{flag:False for flag in _FLAGS}}
