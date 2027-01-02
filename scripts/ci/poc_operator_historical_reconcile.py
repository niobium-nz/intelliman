"""Distinct fixed protected TEST recovery-only source; no standalone entry.

Only a future explicitly activated, independently qualified native installer
job may invoke this private operation. Never an install or retry of the old
failed operation, a service power action, account access or new authority.
"""
from dataclasses import dataclass
import http.client
import json
import os
import ssl
import uuid

import poc_operator_native_caller as native
import poc_operator_native_inventory as inventory
import poc_operator_historical_prior as prior
from hosted_operator_policy import Expected
from onboarding_release_schema import COMMON

_FAILURE = "Fixed historical TEST stopped reconciliation is unconfirmed."
_ATTEMPTED=set()


def _need(v):
    if not v:
        raise ValueError(_FAILURE)


@dataclass(frozen=True, slots=True)
class _RecoveryResult:
    source_commit: str
    run_id: int
    revision_count: int

    @property
    def status(self): return "reconciled-stopped-only"

    @property
    def observed_replica_count(self): return 0

    @property
    def recovery_receipt_written(self): return True

    @property
    def install_qualified(self): return False

    @property
    def promotion_qualified(self): return False

    @property
    def operator_start_requested(self): return False

    @property
    def actual_continuity_verified(self): return False

    @property
    def actual_binding_verified(self): return False

    @property
    def authority_verified(self): return False


def _current_publication(plan,record):
    path=f"/actions/runs/{record['run']}"
    def exact(value):
        _need(type(value) is dict and native._id(value.get("id")) and value["id"]==record["run"]
              and native._id(value.get("workflow_id")) and value["workflow_id"]==prior._PREDECESSOR.publication_workflow_id
              and value.get("head_sha")==record["source"] and value.get("head_branch")=="main"
              and value.get("event")=="workflow_dispatch" and value.get("path")==native._PUBLICATION
              and type(value.get("run_attempt")) is int and value["run_attempt"]==1
              and value.get("status")=="completed" and value.get("conclusion")=="success"
              and native._same_repo(value.get("repository")) and native._same_repo(value.get("head_repository")))
        return (value["id"],value["workflow_id"],value["head_sha"],1)
    _need(exact(plan.get(path))==exact(plan.get(path+"/attempts/1")))
    return native._checked_publication(plan,record)


def _tag_point(scope,bearer,deadline,seen):
    request=inventory._request(scope,"tags-after",1)
    client=str(uuid.uuid4())
    raw,provider=inventory._https_read(scope,request,bearer,client,deadline,inventory._MAX_BODY_BYTES)
    _need(type(raw) is bytes and 0<len(raw)<=inventory._MAX_BODY_BYTES and type(provider) is str
          and inventory._PROVIDER_ID.fullmatch(provider) and provider.casefold()!=client.casefold())
    ids=frozenset((inventory._digest("client-id",client),inventory._digest("native-id",provider.casefold())))
    _need(len(ids)==2 and not ids&seen)
    native._preflight(raw)
    value=native._parse_raw(raw);inventory._clean_tree(value)
    return inventory._tag_map(value,scope.expected),ids


def _merge_tags(scope,bearer,expected,deadline,seen):
    """One fixed app-level selective tag Merge, no alternate method/retry."""
    model=scope.expected
    request=inventory._request(scope,"tags-after",1)
    _need(type(expected) is native._ExpectedInvocation and native._hex(expected.source_commit,40)
          and native._id(expected.run_id) and native._hex(expected.vendor_sha256,64)
          and expected.workflow_id==prior._PREDECESSOR.install_workflow_id
          and expected.vendor_sha256==model.vendor_bootstrap_sha256
          and model.scope==f"/subscriptions/{expected.subscription}/resourceGroups/{native._GROUP}/providers/"
          and model.tenant==expected.tenant and model.application_client==expected.application_client
          and model.operator_principals==expected.operator_principals
          and type(bearer) is str and 0<len(bearer)<=16384 and native._BEARER.fullmatch(bearer))
    receipt=dict(zip(native.KEYS,(expected.source_commit,str(expected.run_id)+"/1",expected.vendor_sha256)))
    _need("SSL_CERT_FILE" not in os.environ and "SSL_CERT_DIR" not in os.environ)
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT);context.load_default_certs(ssl.Purpose.SERVER_AUTH)
    _need(context.check_hostname and context.verify_mode==ssl.CERT_REQUIRED and context.keylog_filename is None)
    payload=json.dumps({"operation":"Merge","properties":{"tags":receipt}},separators=(",",":"),allow_nan=False).encode("ascii")
    client=str(uuid.uuid4())
    _need(inventory._digest("client-id",client) not in seen)
    connection=http.client.HTTPSConnection(inventory._HOST,timeout=native._remaining(deadline),context=context)
    try:
        connection.set_debuglevel(0)
        # Exactly this one fixed request, even if its response is lost.
        connection.request("PATCH",request.target,payload,{"Authorization":"Bearer "+bearer,
            "Accept":"application/json","Accept-Encoding":"identity","Content-Type":"application/json",
            "x-ms-client-request-id":client})
        socket=connection.sock
        _need(socket is not None);socket.settimeout(native._remaining(deadline))
        with connection.getresponse() as response:
            size,provider=inventory._headers(response,client,inventory._MAX_BODY_BYTES)
            ids=frozenset((inventory._digest("client-id",client),inventory._digest("native-id",provider.casefold())))
            _need(len(ids)==2 and not ids&seen)
            data=bytearray()
            while len(data)<size:
                socket.settimeout(native._remaining(deadline))
                piece=response.read1(min(inventory._READ_BLOCK,size-len(data)))
                _need(type(piece) is bytes and 0<len(piece)<=min(inventory._READ_BLOCK,size-len(data)))
                data.extend(piece)
            _need(response.length==0 and response.isclosed())
        native._remaining(deadline)
        raw=bytes(data);native._preflight(raw)
        value=native._parse_raw(raw);inventory._clean_tree(value)
        tags=inventory._tag_map(value,model)
        return tags,ids
    finally:
        connection.close()


def _execute(expected,raw,token,deadline,fence):
    """Private fixed bootstrap caller only; prior/current native source gates.

    The same exact admitted native job owns the only invocation. 'fence'
    comes from the immutable bootstrap and rechecks its actual event/source,
    current native step, actor, approvals and OIDC private directories.
    """
    try:
        current=native._check_expected(expected,raw)
        _need(expected.workflow_id==prior._PREDECESSOR.install_workflow_id and expected.run_id not in _ATTEMPTED)
        _ATTEMPTED.add(expected.run_id)
        plan=native._RecoveryMetadata(expected,current,token,deadline)
        def original_records():
            historical_raw,historical=native._historical_checkout(expected,current,deadline)
            predecessor_raw,predecessor=prior._checkout_prior(expected,current,historical,deadline)
            return historical_raw,historical,predecessor_raw,predecessor
        original=original_records()
        historical_raw,historical,predecessor_raw,_=original
        published=_current_publication(plan,current)
        _need(native.verified_vendor_sha256(expected.source_commit,plan.fetch)==expected.vendor_sha256)
        metadata=plan.anchors()
        fence()
        account=native._account(expected,deadline)
        bearer=native._az(expected,"bearer",deadline)
        _need(type(bearer) is str and 0<len(bearer)<=16384 and native._BEARER.fullmatch(bearer))
        identity=native._identity(expected,bearer,deadline)
        model=Expected(f"/subscriptions/{expected.subscription}/resourceGroups/{native._GROUP}/providers/",
             "TEST",historical["image"],expected.tenant,expected.application_client,expected.operator_principals,
             identity[0],expected.vendor_sha256,schema=COMMON,configured_stable_host=native._STABLE)
        caller_ref=native._digest("historical-recovery-caller",[expected.source_commit,expected.run_id,
                 expected.workflow_blob_sha,expected.job_id,published])
        record_ref=native._digest("historical-recovery-target",[native._sha(historical_raw),
                 native._sha(predecessor_raw),expected.release_record_sha256])
        account_ref=native._digest("historical-recovery-account",[caller_ref,account,identity])
        def scope(role):
            return inventory._ReadScope(model,native._digest("historical-recovery-observation",
                   [expected.observation_identity_sha256,role,uuid.uuid4().hex]),caller_ref,account_ref,record_ref)
        first=scope("before");fence()
        _need(native._account(expected,deadline)==account)
        before=inventory._capture(first,bearer)
        before_tags,projection,seen=native._replay_receipts(first,before)
        candidate=prior._qualify(expected,raw,historical_raw,predecessor_raw,metadata,before_tags)
        _need(candidate.authority_verified is False and candidate.actual_prior_tags_verified is False)
        # Exactly the existing independent successful predecessor tag trio
        # was observed. It was not synthesized from the old public failure.
        receipt=dict(zip(native.KEYS,(expected.source_commit,str(expected.run_id)+"/1",expected.vendor_sha256)))
        wanted=dict(before_tags);wanted.update(receipt)
        _need(wanted!=before_tags)
        fence();_need(native._account(expected,deadline)==account)
        last_tags,tag_ids=_tag_point(first,bearer,deadline,seen)
        _need(last_tags==before_tags);seen=seen|tag_ids
        # Do not repeat the mutation after any ambiguous or contradictory
        # return. A bounded same-scope post-observation is still useful, but
        # cannot promote an unconfirmed write to a successful receipt.
        written=False
        try:
            response_tags,write_ids=_merge_tags(first,bearer,expected,deadline,seen)
            seen=seen|write_ids
            written=response_tags==wanted
        except Exception:
            pass
        fence()
        after=scope("after")
        result=inventory._capture(after,bearer)
        after_tags,after_projection,after_ids=native._replay_receipts(after,result)
        _need(not after_ids&seen and after_tags==wanted and after_projection==projection
              and result.revision_count==before.revision_count and result.selected_revision_sha256==before.selected_revision_sha256)
        end_identity=native._identity(expected,bearer,deadline)
        del bearer
        _need(end_identity[:2]==identity[:2] and end_identity[2]!=identity[2] and end_identity[3]!=identity[3]
              and native._account(expected,deadline)==account)
        # Reopen original actual prior sample against the second independent
        # fixed-anchor native fence, not the newly written tags as precursor.
        _need(original_records()==original and _current_publication(plan,current)==published
              and native.verified_vendor_sha256(expected.source_commit,plan.fetch)==expected.vendor_sha256
              and prior._qualify(expected,raw,historical_raw,predecessor_raw,plan.anchors(),before_tags)==candidate)
        fence()
        _need(written)
        return _RecoveryResult(expected.source_commit,expected.run_id,result.revision_count)
    except Exception:
        pass
    del expected,raw,token,fence
    raise ValueError(_FAILURE) from None
