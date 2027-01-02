"""Prospective private fixed protected TEST sender catalog source caller.

No executable entrypoint, active workflow or actual role/owner approval. A
future independently qualified source loader and native TEST bootstrap must
establish the actor, exact owner intent, source, event, isolated OIDC and
private custody before invoking this single role-specific seam. All actual
proof and authority flags are deliberately false even for a matching capture.
"""
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import signal
import stat
import threading
import time

from checked_release_pin import MAX_RECORD, sender_record
from independent_sender_evidence_contract import _Selection, _valid_selection
from independent_sender_native_receipts import _resource_identity, _sha
from independent_sender_native_producer import _BEARER
import independent_sender_native_caller as native
import independent_sender_catalog_checkout as checkout
import independent_sender_catalog_native as catalog_native
import independent_sender_catalog_binding as binding
import independent_sender_catalog_role as role
import independent_sender_catalog_transport as transport

_FAILURE = "Independent protected TEST sender catalog caller is unconfirmed."
_OPERATION = "collect-sender-catalog"
_STEPS = catalog_native._STEPS
_EXTRA_ENV = ("GITHUB_REF_TYPE", "GITHUB_ACTOR", "GITHUB_ACTOR_ID", "GITHUB_TRIGGERING_ACTOR",
              "GITHUB_WORKSPACE", "RUNNER_TEMP", "GITHUB_EVENT_PATH", "INTELLIMAN_SENDER_NATIVE_OPERATION",
              "INTELLIMAN_SENDER_CATALOG_INTENT_SHA256")
_attempted = set()


@dataclass(frozen=True, slots=True)
class _ExpectedCatalogInvocation:
    # Separate from the old management-only observation reference. These
    # are independently qualified expected coordinates, not a caller-owned
    # admission issuer. No observation ID or old model is invented.
    source_commit: str
    workflow_blob_sha: str
    workflow_id: int
    run_id: int
    job_id: int
    selection: _Selection = field(repr=False)
    actor_id: int = field(repr=False)
    actor_login: str = field(repr=False)
    event_sha256: str = field(repr=False)
    # Opaque audit association to separately retained actual authorization;
    # the native event and fixed env must match, but the hash is not approval.
    owner_intent_sha256: str = field(repr=False)
    historical_selection: binding.ExpectedHistoricalSelection = field(repr=False)
    tenant: str = field(repr=False)
    subscription: str = field(repr=False)
    client: str = field(repr=False)
    azure_config_dir: str = field(repr=False)
    isolated_home: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class _UnqualifiedCatalogResult:
    # The future separately qualified same-role private custodian may use
    # these originals in process. No printing, persistence or export here.
    _expected: _ExpectedCatalogInvocation = field(repr=False)
    _native: tuple = field(repr=False)
    _account: tuple = field(repr=False)
    _historical: tuple[role.SuppliedMetadata, role.SuppliedMetadata] = field(repr=False)
    _permissions: tuple[role.SuppliedMetadata, role.SuppliedMetadata] = field(repr=False)
    _capture: transport._CatalogCapture = field(repr=False)

    def private_binding(self):
        return self._capture.binding.private_binding()

    @property
    def actual_provenance_verified(self): return False

    @property
    def actual_completeness_verified(self): return False

    @property
    def actual_currentness_verified(self): return False

    @property
    def actual_continuity_verified(self): return False

    @property
    def actual_permission_verified(self): return False

    @property
    def actual_approval_verified(self): return False

    @property
    def actual_custody_verified(self): return False

    @property
    def actual_provider_membership_verified(self): return False

    @property
    def authority_verified(self): return False


def _require(value):
    if not value:
        raise ValueError(_FAILURE)


def _expected(expected, raw):
    _require(type(expected) is _ExpectedCatalogInvocation and native._hex(expected.source_commit,40)
             and native._hex(expected.workflow_blob_sha,40)
             and all(native._id(v) for v in (expected.workflow_id,expected.run_id,expected.job_id,expected.actor_id))
             and type(expected.actor_login) is str and re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?",expected.actor_login)
             and all(native._hex(v,64) and v != "0"*64 for v in (expected.event_sha256,expected.owner_intent_sha256))
             and all(native._guid(v) and v != "00000000-0000-0000-0000-000000000000" for v in (expected.tenant,expected.subscription,expected.client))
             and _valid_selection(expected.selection) and transport._expected(expected.historical_selection)==expected.historical_selection)
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_RECORD and _sha(raw)==expected.selection.release_record_sha256)
    record=sender_record(raw,"sender-test")
    app=(f"/subscriptions/{expected.subscription}/resourceGroups/{native._GROUP}"
         "/providers/Microsoft.App/containerApps/intelliman-sender-test")
    _require(expected.selection==_Selection("TEST","sender","SourcePublicationV3",record["source"],_sha(raw),
             record["image"].split("@")[1],_resource_identity(app)) and record["run"]!=expected.run_id)
    return record["source"]


def _snapshot(env):
    _require(type(env) is dict)
    return {key:env.get(key) for key in (*native._ENV_KEYS,*_EXTRA_ENV)}


def _validate_env(expected,env):
    # Same fixed existing protected TEST role, not the old management-only
    # observation identity. Native caller validates the ordinary role fields.
    base={key:env.get(key) for key in native._ENV_KEYS}
    role_token,home_id,config_id=native._validate_env(expected,base)
    root=native._ROOT;temp=root.parents[1]/"_temp"
    private=Path(expected.isolated_home);config=Path(expected.azure_config_dir)
    values={"GITHUB_REF_TYPE":"branch","GITHUB_ACTOR":expected.actor_login,
            "GITHUB_ACTOR_ID":str(expected.actor_id),"GITHUB_TRIGGERING_ACTOR":expected.actor_login,
            "GITHUB_WORKSPACE":str(root),"RUNNER_TEMP":str(temp),"GITHUB_EVENT_PATH":str(temp/"_github_workflow/event.json"),
            "INTELLIMAN_SENDER_NATIVE_OPERATION":_OPERATION,"INTELLIMAN_SENDER_CATALOG_INTENT_SHA256":expected.owner_intent_sha256}
    _require(root.name==root.parent.name=="intelliman" and all(env.get(k)==v for k,v in values.items())
             and private.parent==temp and re.fullmatch(r"intelliman-sender-catalog-"+str(expected.run_id)+r"-[a-f0-9]{32}",private.name)
             and config==private/"azure")
    directories=tuple(checkout._directory(p) for p in (root,temp,temp/"_github_workflow",private,config))
    _require(len({v[:2] for v in directories})==len(directories) and directories[3:]==(home_id,config_id))
    return role_token,directories


def _event_raw(env,context):
    # Read only the owning runner's fixed event file, pin original bytes and
    # stable inode/epoch. Actual native event/intent authority is still a
    # separate requirement on the future protected bootstrap.
    path=Path(env["GITHUB_EVENT_PATH"]);directory_epoch=context[1][2]
    def epoch(info):
        return (info.st_dev,info.st_ino,info.st_uid,info.st_mode,info.st_nlink,info.st_size,info.st_mtime_ns,info.st_ctime_ns)
    directory=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        info=os.fstat(directory);_require((info.st_dev,info.st_ino,info.st_uid,info.st_mode)==directory_epoch)
        fd=os.open("event.json",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=directory)
        try:
            before=os.fstat(fd)
            _require(stat.S_ISREG(before.st_mode) and before.st_uid==os.geteuid() and before.st_nlink==1
                     and not before.st_mode&0o022 and 0<before.st_size<=native._MAX_METADATA)
            raw=bytearray()
            while len(raw)<before.st_size:
                block=os.read(fd,min(65536,before.st_size-len(raw)));_require(bool(block));raw.extend(block)
            _require(os.read(fd,1)==b"" and epoch(before)==epoch(os.fstat(fd))==epoch(os.stat("event.json",dir_fd=directory,follow_symlinks=False)))
        finally:os.close(fd)
    finally:os.close(directory)
    _require(checkout._directory(path.parent)==directory_epoch)
    return bytes(raw),epoch(before)


def _event(expected,env,context):
    raw,observed=_event_raw(env,context);_require(_sha(raw)==expected.event_sha256)
    value=native._json(raw);sender=value.get("sender") if type(value) is dict else None
    _require(type(value) is dict and value.get("ref") in ("main","refs/heads/main") and value.get("workflow")==native._WORKFLOW
             and native._same_repo(value.get("repository")) and type(sender) is dict and native._id(sender.get("id"))
             and sender["id"]==expected.actor_id and sender.get("login")==expected.actor_login and sender.get("type")=="User"
             and value.get("inputs")=={"target_environment":"test","operation":_OPERATION,"expected_source":expected.source_commit,
                                          "owner_intent_sha256":expected.owner_intent_sha256})
    return expected.event_sha256,observed


def _process_guard():
    # Existing bounded local command group cleanup assumes its own unreaped
    # child/session, not an ambient competing native reaper or SIGCHLD ignore.
    _require(threading.current_thread() is threading.main_thread() and threading.active_count()==1
             and os.listdir("/proc/self/task")==[str(os.getpid())]
             and signal.getsignal(signal.SIGCHLD)==signal.SIG_DFL)


def _bound(deadline):
    transport._remaining(deadline)
    return min(deadline,time.monotonic()+30)


def _native(expected,token,deadline):
    return catalog_native._native(expected,token,deadline)


def _storage_bearer(expected,deadline):
    env=native._basic_env(expected.isolated_home) | {"AZURE_CONFIG_DIR":expected.azure_config_dir,
        "AZURE_EXTENSION_USE_DYNAMIC_INSTALL":"no","AZURE_CORE_COLLECT_TELEMETRY":"no","AZURE_CORE_ONLY_SHOW_ERRORS":"yes"}
    args=(native._trusted_executable(native._AZ),"account","get-access-token","--resource","https://storage.azure.com/",
          "--subscription",expected.subscription,"--query","accessToken","--only-show-errors","--output","json")
    return transport._token(native._json(native._bounded_command(args,env,_bound(deadline))),16384)


def _observe(expected,release_bytes,env,deadline=None):
    maximum=time.monotonic()+transport._MAX_DEADLINE
    if deadline is not None:_require(type(deadline) is float and 0 < deadline <= maximum)
    deadline=maximum if deadline is None else deadline
    transport._remaining(deadline)
    release_source=_expected(expected,release_bytes);snapshot=_snapshot(env);context=_validate_env(expected,snapshot)
    event=_event(expected,snapshot,context);gh_token=context[0]
    key=(expected.workflow_id,expected.run_id,expected.job_id);_require(key not in _attempted);_attempted.add(key)
    def unchanged(event_required=False):
        _process_guard();_require(_snapshot(env)==snapshot and _validate_env(expected,snapshot)==context)
        if event_required:_require(_event(expected,snapshot,context)==event)
        transport._remaining(deadline)
    def source(local=False):
        # The current mutable native actor/environment policy is reopened at
        # every source fence. The complete immutable local checkout is also
        # rehashed initially, immediately before the one data-plane capture,
        # and at final return, not redundantly for each metadata-only read.
        unchanged(True)
        if local:_require(checkout._verify_checkout(expected.source_commit,expected.workflow_blob_sha,release_bytes,expected.isolated_home,deadline)==release_source)
        unchanged();result=_native(expected,gh_token,deadline);unchanged(True);return result
    def account():
        unchanged();value=native._account(expected,_bound(deadline));unchanged();return value
    native_identity=source(local=True);account_identity=account()
    def stable(local=False):
        _require(account()==account_identity and source(local=local)==native_identity)
    def historical():
        unchanged();raw=transport._historical(gh_token,deadline)
        item=role.derive_supplied_historical_selection(raw)
        _require(type(item) is role.HistoricalCandidate and item.private_expected_selection()==expected.historical_selection
                 and not item.authority_verified and not item.actual_provenance_verified and not item.actual_approval_verified)
        unchanged();return raw,item
    original_history,history=historical();stable()
    bearer=transport._token(native._az(expected,"bearer",_bound(deadline)),16384)
    def permissions():
        unchanged();raw=transport._permission(expected.subscription,bearer,deadline)
        item=role.derive_supplied_permission(expected.subscription,raw)
        _require(type(item) is role.PermissionCandidate and item.explicit_table_read_reported
                 and not item.actual_permission_verified and not item.actual_data_access_verified and not item.authority_verified)
        unchanged();return raw,item
    original_permission,permission=permissions();stable()
    # Only after explicit same-scope reported entity read and fresh exact
    # native/account/source checks may the fixed Storage token be obtained.
    storage=_storage_bearer(expected,deadline);stable(local=True)
    captured=transport._collect(expected.historical_selection,storage,deadline);del storage
    _require(type(captured) is transport._CatalogCapture and type(captured.binding) is binding.BindingCandidate
             and captured.binding==binding.derive_candidate(expected.historical_selection,captured.original_responses)
             and not captured.actual_provenance_verified and not captured.actual_completeness_verified
             and not captured.actual_currentness_verified and not captured.actual_custody_verified and not captured.authority_verified)
    stable();final_history,last_history=historical();final_permission,last_permission=permissions();del bearer
    _require(last_history==history and last_permission==permission)
    stable(local=True);unchanged()
    return _UnqualifiedCatalogResult(expected,native_identity,account_identity,(original_history,final_history),
                                     (original_permission,final_permission),captured)


def _call(expected,release_bytes,env,*,deadline=None):
    """Private source seam only; no actual invocation or source authority."""
    try:
        return _observe(expected,release_bytes,env,deadline)
    except Exception:
        pass
    del expected,release_bytes,env
    raise ValueError(_FAILURE) from None
