"""Fixed outbound-only TEST request for *inactive* source package staging.

No command, caller path, current version switch, service operation, provider,
session or volume is accepted. The storage-only identity can read one exact
content-addressed public source package and report aggregate staging custody.
"""
from datetime import timedelta
import hashlib
import http.client
import re

from edge_control import Mailbox, NUMBER, TTL, checked_health, object_bytes, stamp, utc_stamp
from edge_handoff import compact
from native_health_package_store import key
from package_native_health import FILES, require, stage as stage_package

REQUEST="/routing-edge-handoffs/control/native-health-stage-current.json"
RECEIPTS="/edge-control-receipts/native-health-stage/"
ID=re.compile(r"n-[a-f0-9]{64}")


def identity(value):
    return "n-"+hashlib.sha256(b"intelliman/native-health-stage/v1\n"+compact(value)).hexdigest()


def make_request(run,source,package_digest,now):
    require(isinstance(run,str) and NUMBER.fullmatch(run))
    key(source,package_digest)
    value={"schema":1,"environment":"TEST","operation":"stage-native-health-source","run":run,"source":source,
           "packageSha256":package_digest,"createdUtc":utc_stamp(now),"expiresUtc":utc_stamp(now+timedelta(seconds=TTL))}
    return compact({**value,"requestId":identity(value)})


def read_request(body,now=None):
    value=object_bytes(body)
    require(set(value)=={"schema","environment","operation","run","source","packageSha256","createdUtc","expiresUtc","requestId"}
            and type(value["schema"]) is int and value["schema"]==1 and value["environment"]=="TEST"
            and value["operation"]=="stage-native-health-source" and isinstance(value["run"],str) and NUMBER.fullmatch(value["run"]))
    key(value["source"],value["packageSha256"])
    created,expires=stamp(value["createdUtc"]),stamp(value["expiresUtc"])
    require((expires-created).total_seconds()==TTL and value["requestId"]==identity({k:v for k,v in value.items() if k!="requestId"}))
    if now is not None:
        utc_stamp(now);require(created<=now+timedelta(seconds=30) and now<expires)
    return value


def checked_stage(result,request):
    require(isinstance(result,dict) and set(result)=={"source","packageSha256","filesVerified","alreadyStaged","freeBytes",
              "staged","activation","serviceChanged"} and result["source"]==request["source"]
            and result["packageSha256"]==request["packageSha256"] and type(result["filesVerified"]) is int
            and result["filesVerified"]==len(FILES)+1 and type(result["alreadyStaged"]) is bool
            and type(result["freeBytes"]) is int and result["freeBytes"]>=12_500_000_000
            and result["staged"] is True and result["activation"] is False and result["serviceChanged"] is False)
    return result


def make_receipt(request,result,observed):
    read_request(compact(request),observed)
    return compact({"schema":1,"environment":"TEST","requestId":request["requestId"],"run":request["run"],
                    "source":request["source"],"packageSha256":request["packageSha256"],"observedUtc":utc_stamp(observed),
                    "result":checked_stage(result,request)})


def read_receipt(body,request):
    value=object_bytes(body)
    require(set(value)=={"schema","environment","requestId","run","source","packageSha256","observedUtc","result"}
            and type(value["schema"]) is int and value["schema"]==1
            and all(value[k]==request[k] for k in ("environment","requestId","run","source","packageSha256")))
    read_request(compact(request),stamp(value["observedUtc"]));checked_stage(value["result"],request)
    return value


class StageMailbox(Mailbox):
    def __init__(self,token,connect=http.client.HTTPSConnection):super().__init__("TEST",token,connect=connect)

    def get_request(self):return self.get_blob(REQUEST)

    def receipt_path(self,request):
        value=request["requestId"]
        require(isinstance(value,str) and ID.fullmatch(value))
        return RECEIPTS+value+".json"

    def publish(self,body,now):
        wanted=read_request(body,now);previous=self.get_request();old_etag=None
        if previous is not None:
            prior_body,old_etag=previous
            if prior_body==body:return wanted
            prior=read_request(prior_body);receipt=self.get_receipt(prior)
            if receipt is None:require(stamp(prior["expiresUtc"])<=now)
            else:read_receipt(receipt,prior)
        try:self.put_blob(REQUEST,body,old_etag)
        except InterruptedError:raise
        except (OSError,http.client.HTTPException):pass
        after=self.get_request();require(after is not None and after[0]==body)
        return wanted

    def observe_once(self,request,result,observed):
        previous=self.get_receipt(request)
        if previous is not None:return read_receipt(previous,request)
        body=make_receipt(request,result,observed)
        try:self.put_blob(self.receipt_path(request),body,None)
        except InterruptedError:raise
        except (OSError,http.client.HTTPException):pass
        after=self.get_receipt(request);require(after==body)
        return read_receipt(after,request)


def tick(store,reader,root,now,observer,stager=stage_package):
    current=store.get_request()
    if current is None:return "no-request"
    request=read_request(current[0])
    if stamp(request["expiresUtc"])<=now():return "expired"
    read_request(current[0],now())
    previous=store.get_receipt(request)
    if previous is not None:
        read_receipt(previous,request)
        return "already-verified"
    health=checked_health(observer("TEST"),"TEST")
    require(health["allOwnedPodsStopped"] and health["additionalPodCount"]==0 and health["graphFreeBytes"]>=12_500_000_000)
    body=reader.get(request["source"],request["packageSha256"])
    require(body is not None)
    fresh=store.get_request();require(fresh is not None and fresh[0]==current[0]);read_request(fresh[0],now())
    result=checked_stage(stager(root,body,request["source"],request["packageSha256"]),request)
    fresh=store.get_request();require(fresh is not None and fresh[0]==current[0]);read_request(fresh[0],now())
    store.observe_once(request,result,now())
    return "receipt-verified"
