"""Fixed private native TEST edge retention request and immutable phase receipts.

Storage transport is the already existing handoff (deployment writer/Edge
reader) and Edge receipt (Edge writer/deployment reader) containers. This
module has no signer, identity exchange, command, provider or runtime action.
"""
import hashlib
import http.client
import re
from datetime import timedelta

from edge_control import Mailbox,checked_controller,object_bytes
from edge_handoff import compact
from owner_retention_split import Binding,checked_candidate,encode,stamp,text_time,digest,NATIVE_PROTOCOL,MAX_BRACKET

REQUEST="/routing-edge-handoffs/control/retention-edge-current.json"
RECEIPTS="/edge-control-receipts/retention-edge/"
TTL=15*60
MIN_RESERVE=12_500_000_000
PHASES=("before","after")
REASONS=("native-unavailable","native-custody-drift","metadata-unavailable","budget-unavailable")


def require(ok):
    if not ok:raise ValueError("Native retention mailbox evidence refused.")


def identity(domain,value):
    return hashlib.sha256(("intelliman/native-retention-edge/"+domain+"/v1\n").encode()+compact(value)).hexdigest()


def binding(value):
    require(isinstance(value,dict) and set(value)=={"environment","role","source","run","attempt","nonce"})
    result=Binding(value["role"],value["source"],value["run"],value["environment"],value["attempt"])
    require(result.role=="edge-storage" and result.public()==value)
    return result


def make_request(review,controller,cloud_pre_id,cloud_pre_at,now):
    require(type(review) is Binding and review.role=="edge-storage")
    created=text_time(now)
    body={"schema":1,"binding":review.public(),"operation":"observe-owner-retention",
          "controller":checked_controller(controller,"TEST"),"cloudPreEvidenceId":digest(cloud_pre_id),
          "cloudPreObservedUtc":cloud_pre_at,"createdUtc":created,
          "expiresUtc":text_time(stamp(created)+timedelta(seconds=TTL))}
    result=compact({**body,"requestId":identity("request",body)})
    read_request(result,now,admit=True)
    return result


def read_request(body,now=None,*,admit=False):
    value=object_bytes(body)
    require(set(value)=={"schema","binding","operation","controller","cloudPreEvidenceId",
                        "cloudPreObservedUtc","createdUtc","expiresUtc","requestId"}
            and type(value["schema"]) is int and value["schema"]==1 and value["operation"]=="observe-owner-retention")
    binding(value["binding"]);checked_controller(value["controller"],"TEST");digest(value["cloudPreEvidenceId"])
    created,expires,pre=stamp(value["createdUtc"]),stamp(value["expiresUtc"]),stamp(value["cloudPreObservedUtc"])
    require((expires-created).total_seconds()==TTL and
            created-timedelta(seconds=120)<=pre<=created and
            value["requestId"]==identity("request",{k:v for k,v in value.items() if k!="requestId"}))
    if now is not None:
        current=stamp(text_time(now))
        require(created<=current+timedelta(seconds=30) and pre<=current<expires)
        if admit:require(current-pre<=timedelta(seconds=MAX_BRACKET))
    return value


def checked_proof(proof,request):
    keys={"protocol","controller","custodyDigest","graphCount","stopped","running","unconfirmed","additional",
          "ownedPods","ownedContainers","minimumGraphFreeBytes"}
    require(isinstance(proof,dict) and set(proof)==keys and proof["protocol"]==NATIVE_PROTOCOL
            and checked_controller(proof["controller"],"TEST")==request["controller"]
            and type(proof["graphCount"]) is int and proof["graphCount"]==2 and proof["stopped"] is True
            and all(type(proof[n]) is int and proof[n]==0 for n in ("running","unconfirmed","additional"))
            and all(type(proof[n]) is int and 0<=proof[n]<=4000 for n in ("ownedPods","ownedContainers"))
            and type(proof["minimumGraphFreeBytes"]) is int and MIN_RESERVE<=proof["minimumGraphFreeBytes"]<2**53)
    require(digest(proof["custodyDigest"])!=proof["controller"]["manifestSha256"])
    return proof


def make_phase(request,phase,proof,observed):
    require(phase in PHASES)
    read_request(compact(request),observed,admit=phase=="before")
    body={"schema":1,"requestId":request["requestId"],"binding":request["binding"],"request":request,
          "phase":phase,"observedUtc":text_time(observed),"proof":checked_proof(proof,request)}
    raw=compact({**body,"evidenceId":identity("phase",body)})
    read_phase(raw,request,phase)
    return raw


def read_phase(body,request,phase):
    require(phase in PHASES)
    value=object_bytes(body)
    require(set(value)=={"schema","requestId","binding","request","phase","observedUtc","proof","evidenceId"}
            and type(value["schema"]) is int and value["schema"]==1 and value["requestId"]==request["requestId"]
            and value["binding"]==request["binding"] and value["request"]==request and value["phase"]==phase)
    read_request(compact(request),stamp(value["observedUtc"]),admit=phase=="before");checked_proof(value["proof"],request)
    require(value["evidenceId"]==identity("phase",{k:v for k,v in value.items() if k!="evidenceId"})
            and value["evidenceId"]!=value["proof"]["custodyDigest"])
    return value


def checked_candidate_bracket(raw,request,before,after):
    require(before is not None and after is not None)
    a=read_phase(compact(before),request,"before")
    b=read_phase(compact(after),request,"after")
    require(a["evidenceId"]!=b["evidenceId"] and a["proof"]["custodyDigest"]==b["proof"]["custodyDigest"])
    candidate=checked_candidate(raw,binding(request["binding"]))
    require(stamp(a["observedUtc"])<=stamp(candidate["startedUtc"])<=stamp(candidate["completedUtc"])
            <=stamp(b["observedUtc"]))
    return candidate


def make_final(request,before,after,raw,observed,*,reason=None):
    read_request(compact(request),observed)
    if raw is not None:
        require(reason is None)
        candidate=checked_candidate_bracket(raw,request,before,after)
        state="candidate-ready"
    else:
        require(reason in REASONS);candidate=None;state="held"
    body={"schema":1,"binding":request["binding"],"requestId":request["requestId"],"request":request,"status":state,
          "reason":reason,"beforeEvidenceId":before["evidenceId"] if before is not None else None,
          "afterEvidenceId":after["evidenceId"] if after is not None else None,
          "candidate":candidate,"observedUtc":text_time(observed)}
    result=compact({**body,"evidenceId":identity("final",body)})
    read_final(result,request,before,after)
    return result


def read_final(raw,request,before,after):
    value=object_bytes(raw)
    keys={"schema","binding","requestId","request","status","reason","beforeEvidenceId","afterEvidenceId",
          "candidate","observedUtc","evidenceId"}
    require(set(value)==keys and type(value["schema"]) is int and value["schema"]==1
            and value["binding"]==request["binding"] and value["requestId"]==request["requestId"] and value["request"]==request)
    observed=stamp(value["observedUtc"]);read_request(compact(request),observed)
    require(value["evidenceId"]==identity("final",{k:v for k,v in value.items() if k!="evidenceId"}))
    for phase,evidence in (("before",before),("after",after)):
        key=phase+"EvidenceId"
        if evidence is None:require(value[key] is None)
        else:
            item=read_phase(compact(evidence),request,phase)
            require(value[key]==item["evidenceId"] and stamp(item["observedUtc"])<=observed)
    require(after is None or (before is not None and stamp(before["observedUtc"])<=stamp(after["observedUtc"])))
    if value["status"]=="candidate-ready":
        require(value["reason"] is None and isinstance(value["candidate"],dict))
        checked_candidate_bracket(encode(value["candidate"]),request,before,after)
    else:require(value["status"]=="held" and value["reason"] in REASONS and value["candidate"] is None)
    return value


class RetentionMailbox(Mailbox):
    """Only fixed TEST pointer and exact nonce-derived phase/final receipts."""
    def __init__(self,token,connect=http.client.HTTPSConnection):
        super().__init__("TEST",token,connect=connect)

    @staticmethod
    def allowed(path):
        return isinstance(path,str) and (path==REQUEST or bool(re.fullmatch(
            re.escape(RECEIPTS)+r"[a-f0-9]{64}/(?:before|after|final)\.json",path)))

    def get_blob(self,path):
        require(self.allowed(path))
        return super().get_blob(path)

    def put_blob(self,path,body,old_etag):
        require(self.allowed(path) and (path==REQUEST or old_etag is None))
        return super().put_blob(path,body,old_etag)

    def get_request(self):return self.get_blob(REQUEST)

    def path(self,request,phase):
        require(phase in (*PHASES,"final"))
        read_request(compact(request))
        return RECEIPTS+binding(request["binding"]).nonce+"/"+phase+".json"

    def phase(self,request,phase):
        raw=self.get_blob(self.path(request,phase))
        return None if raw is None else read_phase(raw[0],request,phase)

    def final(self,request,before,after):
        raw=self.get_blob(self.path(request,"final"))
        return None if raw is None else read_final(raw[0],request,before,after)

    def _put_once(self,request,phase,body):
        target=self.path(request,phase)
        # Exact immutable first receipt. After an uncertain response, only
        # reopen bytes; never repeat the conditional write.
        require(self.get_blob(target) is None)
        pointer=self.get_request()
        require(pointer is not None and pointer[0]==compact(request))
        try:self.put_blob(target,body,None)
        except (OSError,RuntimeError,http.client.HTTPException):pass
        row=self.get_blob(target)
        require(row is not None and row[0]==body)
        pointer_after=self.get_request()
        require(pointer_after is not None and pointer_after==pointer)

    def record_phase(self,request,phase,proof,observed):
        body=make_phase(request,phase,proof,observed)
        self._put_once(request,phase,body)
        return read_phase(body,request,phase)

    def record_final(self,request,before,after,raw,observed,*,reason=None):
        body=make_final(request,before,after,raw,observed,reason=reason)
        self._put_once(request,"final",body)
        return read_final(body,request,before,after)

    def publish(self,body,now):
        """Future protected deployment writer; no native action is inferred."""
        request=read_request(body,now,admit=True);prior=self.get_request()
        etag=None
        if prior:
            if prior[0]==body:return request
            old=read_request(prior[0])
            require(old["binding"]["nonce"]!=request["binding"]["nonce"])
            before=self.phase(old,"before");after=self.phase(old,"after")
            final=self.final(old,before,after)
            require(final is not None or stamp(old["expiresUtc"])<=stamp(text_time(now)))
            etag=prior[1]
        try:self.put_blob(REQUEST,body,etag)
        except (OSError,RuntimeError,http.client.HTTPException):pass
        fresh=self.get_request()
        require(fresh is not None and fresh[0]==body)
        return read_request(fresh[0],now,admit=True)
