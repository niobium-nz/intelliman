"""Fixed outbound-only TEST guardian transition mailbox.

Separate from health and inactive stage. A successor cannot erase unknown
prior transition ownership; only an exact terminal receipt admits a new
pointer. Provider, arbitrary command and caller-supplied paths are absent.
"""
import http.client
import re

from edge_control import Mailbox, object_bytes, stamp, utc_stamp
from edge_handoff import compact
from native_health_transition_guard import checked_plan, admitted_time, outcome, version
from package_native_health import require

REQUEST="/routing-edge-handoffs/control/native-health-transition-current.json"
RECEIPTS="/edge-control-receipts/native-health-transition/"
ID=re.compile(r"g-[a-f0-9]{64}")
SOURCE=re.compile(r"[a-f0-9]{40}")
FINAL=("candidate-verified","explicit-rollback-verified","restored-verified","not-started-expired")
HELD=("switch-unconfirmed","candidate-unconfirmed","candidate-failed-held","rollback-unconfirmed",
      "restored-unconfirmed","restore-check-failed-held","switched-unverified","restored-unverified")
STATUSES=FINAL+HELD


def read_request(body):
    return checked_plan(object_bytes(body))


def checked_result(value,plan,status):
    require(status!="explicit-rollback-verified" or plan["rollbackOfRequest"] is not None)
    require(status!="candidate-verified" or plan["rollbackOfRequest"] is None)
    if plan["rollbackOfRequest"] is not None:
        require(status not in ("restored-verified","rollback-unconfirmed","restored-unconfirmed","restore-check-failed-held","restored-unverified"))
    expected=plan["candidate"] if status in ("candidate-verified","explicit-rollback-verified","candidate-unconfirmed","candidate-failed-held",
                 "rollback-unconfirmed","switched-unverified") else plan["prior"]
    require(status in STATUSES and value==outcome(plan,expected,status))
    return value


def make_receipt(plan,result,now):
    checked_plan(plan)
    status=result["status"];checked_result(result,plan,status)
    require(stamp(plan["createdUtc"])<=now)
    if status=="not-started-expired":require(now>=stamp(plan["expiresUtc"]))
    return compact({"schema":1,"environment":"TEST","requestId":plan["requestId"],"observedUtc":utc_stamp(now),
                    "result":result})


def read_receipt(body,plan,status):
    value=object_bytes(body)
    require(isinstance(value,dict) and set(value)=={"schema","environment","requestId","observedUtc","result"}
            and value["result"]["status"]==status and value["requestId"]==plan["requestId"])
    require(make_receipt(plan,value["result"],stamp(value["observedUtc"]))==body)
    return value


def enrollment_path(source):
    require(isinstance(source,str) and SOURCE.fullmatch(source))
    return RECEIPTS+"enrollment/"+source+".json"


def enrollment_receipt(initial,now):
    initial=version(initial)
    return compact({"schema":1,"environment":"TEST","initialVersion":initial,"guardianVersion":initial,
                    "observedUtc":utc_stamp(now),"unitChanged":False,"runtimeActivated":False})


def read_enrollment(body,source):
    value=object_bytes(body)
    require(value==object_bytes(enrollment_receipt(value["initialVersion"],stamp(value["observedUtc"])))
            and value["initialVersion"]["source"]==source)
    return value


class TransitionMailbox(Mailbox):
    def __init__(self,token,connect=http.client.HTTPSConnection):super().__init__("TEST",token,connect=connect)

    def get_request(self):return self.get_blob(REQUEST)

    def enrollment(self,source):
        row=self.get_blob(enrollment_path(source))
        return None if row is None else read_enrollment(row[0],source)

    def attest_enrollment(self,initial,now):
        initial=version(initial);source=initial["source"]
        previous=self.enrollment(source)
        if previous is not None:
            require(previous["initialVersion"]==initial);return previous
        require(self.get_request() is None)
        body=enrollment_receipt(initial,now);path=enrollment_path(source)
        try:self.put_blob(path,body,None)
        except InterruptedError:raise
        except (OSError,http.client.HTTPException):pass
        row=self.get_blob(path);require(row is not None and row[0]==body)
        return read_enrollment(row[0],source)

    def receipt_path(self,plan,status):
        value=plan["requestId"];require(isinstance(value,str) and ID.fullmatch(value) and status in STATUSES)
        return RECEIPTS+value+"/"+status+".json"

    def find(self,plan,status):
        row=self.get_blob(self.receipt_path(plan,status))
        return None if row is None else read_receipt(row[0],plan,status)

    def terminal(self,plan):
        rows=[x for status in FINAL if (x:=self.find(plan,status)) is not None]
        require(len(rows)<=1)
        return rows[0] if rows else None

    def publish(self,body,now):
        wanted=read_request(body);require(admitted_time(wanted,now))
        before=self.get_request();etag=None
        if before is not None:
            old,etag=before
            if old==body:return wanted
            prior=read_request(old)
            # Expiry by itself does not prove that a switch was never
            # attempted, or restore ownership of a held candidate. Preserve
            # the exact pointer until the stable guardian independently
            # reports verified success, restoration or never-started expiry.
            final=self.terminal(prior);require(final is not None)
            require(final["result"]["current"]==wanted["prior"])
            if wanted["rollbackOfRequest"] is not None:
                require(prior["requestId"]==wanted["rollbackOfRequest"] and prior["operation"]=="switch-health-controller"
                        and final["result"]["status"]=="candidate-verified" and wanted["prior"]==prior["candidate"]
                        and wanted["candidate"]==prior["prior"])
        else:require(wanted["rollbackOfRequest"] is None)
        try:self.put_blob(REQUEST,body,etag)
        except InterruptedError:raise
        except (OSError,http.client.HTTPException):pass
        after=self.get_request()
        require(after is not None and after[0]==body)
        return wanted

    def report(self,plan,result,now):
        status=result["status"];checked_result(result,plan,status)
        existing=self.find(plan,status)
        if existing is not None:
            require(existing["result"]==result);return existing
        if status in FINAL:
            require(self.terminal(plan) is None)
        body=make_receipt(plan,result,now);path=self.receipt_path(plan,status)
        try:self.put_blob(path,body,None)
        except InterruptedError:raise
        except (OSError,http.client.HTTPException):pass
        after=self.get_blob(path);require(after is not None and after[0]==body)
        read=read_receipt(after[0],plan,status)
        if status in FINAL:require(self.terminal(plan)==read)
        return read


def tick(store,now,controller):
    """One fixed guardian request, never a loop over queued caller work.

    Controller is the separately enrolled stable host adapter. It must call
    the local guard with a freshness/lock proof before every transition.
    Read-only inspection of expired ownership is allowed; no new update or
    rollback can start after the bounded request. Status receipts contain
    exact version fingerprints and ownership result, not host paths/data.
    """
    current=store.get_request()
    if current is None:return "no-request"
    plan=read_request(current[0])
    def fresh():
        after=store.get_request()
        return after is not None and after[0]==current[0]
    if store.terminal(plan) is not None:
        # Keep terminal receipt immutable. The ordinary periodic health
        # request independently inspects the real current version.
        return "already-verified"
    require(fresh())
    result=controller(plan,now,fresh)
    require(fresh())
    state=result["status"]
    if state=="not-started":
        if admitted_time(plan,now()):return "held-before-attempt"
        require(now()>=stamp(plan["expiresUtc"]))
        result=outcome(plan,plan["prior"],"not-started-expired")
    checked_result(result,plan,result["status"])
    store.report(plan,result,now())
    return result["status"]
