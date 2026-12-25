"""Protected TEST-only stable native health update orchestrator (#176).

Select the exact current-main checked candidate, independently identify the
already installed compatible source, stage in private storage and native
inactive version, then request one bounded guarded update. No commands,
account/route/provider operation, host credential or unit change is exposed.
"""
from contextlib import contextmanager
from datetime import datetime,timezone
import http.client
import json
import os
import subprocess
import sys
import time
import zipfile

import azure_test as azure
from azure_onboarding_window import require_scope
from azure_native_edge_health import verify_controller,ancestor,git_blob
from azure_native_health_handoff import api, report
from edge_control import Mailbox,make_request,read_receipt,stamp
from edge_handoff import compact
from native_health_handoff import REPO,PackageStore,reopen,select,sha,verify_source_files
from native_health_stage_control import StageMailbox,make_request as make_stage_request,read_receipt as read_stage_receipt
from native_health_guardian_mailbox import TransitionMailbox,read_request,HELD
from native_health_transition_guard import make_plan,version,FLOOR
from operations_health import collect,ROLES,QUEUES,COUNT_FIELDS
from package_native_health import MANIFEST,checked_files,digest,require


PHASES={"trusted-source","scope","cloud-standby","fresh-native-health","active-enrollment-archive",
        "candidate-source-archive","inactive-stage","fresh-before-transition","transition-submit",
        "transition-terminal","final-independent-health","pointer-inspection"}


class TransitionRefusal(ValueError):
    def __init__(self,phase,error):
        require(phase in PHASES)
        super().__init__("Exact native TEST transition unconfirmed.")
        self.phase=phase
        self.error_type=type(error).__name__ if type(error) in (
            ValueError,TypeError,KeyError,RuntimeError,OSError,http.client.HTTPException,
            zipfile.BadZipFile,subprocess.CalledProcessError,subprocess.TimeoutExpired) else "unclassified"

    def public(self):
        return {"status":"native-transition-unconfirmed","phase":self.phase,"errorType":self.error_type,
                "transitionMayBeSubmitted":self.phase in ("transition-submit","transition-terminal","final-independent-health"),
                "runtimeActivated":False}


@contextmanager
def phase(name):
    require(name in PHASES)
    try:yield
    except TransitionRefusal:raise
    except (ValueError,TypeError,KeyError,RuntimeError,OSError,http.client.HTTPException,zipfile.BadZipFile,subprocess.SubprocessError) as error:
        raise TransitionRefusal(name,error) from None


def current_source(env,read_api=api):
    require(env["GITHUB_REPOSITORY"]==REPO and env["GITHUB_REF"]=="refs/heads/main" and env["GITHUB_REF_PROTECTED"]=="true"
            and env["GITHUB_RUN_ATTEMPT"]=="1" and env["GITHUB_EVENT_NAME"]=="workflow_dispatch"
            and env["RUNNER_KIND"]=="github-hosted" and env["OPERATION"] in ("preview","update","rollback","inspect"))
    source=sha(env["GITHUB_SHA"])
    result=subprocess.run(["git","rev-parse","HEAD"],capture_output=True,timeout=10,check=False)
    require(result.returncode==0 and result.stdout.decode().strip()==source
            and read_api("git/ref/heads/main")["object"]["sha"]==source)
    return source


def fingerprint(body,source,package_digest):
    files=checked_files(body,source,package_digest)
    return version({"source":source,"packageSha256":package_digest,"manifestSha256":digest(files[MANIFEST])})


def selected_candidate(source,read_api=api):
    selection=select(read_api,source)
    body,receipt=reopen(read_api(f"actions/artifacts/{selection['artifactId']}/zip",raw=True),selection)
    verify_source_files(read_api,body,receipt)
    return body,receipt,fingerprint(body,source,receipt["packageSha256"])


def cloud_standby(scope,read=azure.read_resource,listing=azure.get_list):
    h=collect(scope,"TEST",True,read=read,listing=listing)
    require(h["status"]=="observed" and not h["findings"] and h["otherAppCount"]==0
            and set(h["apps"])==set(ROLES) and set(h["queues"])==set(QUEUES))
    require(all(a["power"]=="Stopped" and a["replicas"]==0 and a["provisioning"]=="Succeeded" for a in h["apps"].values())
            and all(q["status"]=="Active" and q["messageCount"]==0 and all(q["countDetails"][k]==0 for k in COUNT_FIELDS)
                    for q in h["queues"].values()))
    return h


def fresh_native(token,run,source,now,*,mailbox=Mailbox,sleep=time.sleep,check=verify_controller):
    store=mailbox("TEST",token);created=now()
    req=store.publish(make_request("TEST",run,source,created),created)
    while now()<stamp(req["expiresUtc"]):
        raw=store.get_receipt(req)
        if raw is not None:
            reply=read_receipt(raw,req)
            custody=check(reply,source,ancestor,git_blob)
            h=reply["health"]
            require(custody["sourceVerified"] is True and h["allOwnedPodsStopped"]
                    and h["additionalPodCount"]==0 and h["graphFreeBytes"]>=FLOOR)
            return custody
        sleep(30)
    raise RuntimeError("Fresh exact stopped native health receipt not reported.")


def active_fingerprint(store,packages,custody,requester,read_api=api,is_ancestor=ancestor,
                       *,allow_initial_public=False,reconcile_initial=False,details=None,
                       initial_reader=selected_candidate):
    require(type(allow_initial_public) is bool and type(reconcile_initial) is bool
            and (not reconcile_initial or allow_initial_public))
    pointer=store.get_request();enrollment=None
    if pointer is None:
        enrollment=store.enrollment(custody["source"])
        require(enrollment is not None)
        active=enrollment["initialVersion"]
    else:
        request=read_request(pointer[0]);terminal=store.terminal(request)
        require(terminal is not None)
        active=terminal["result"]["current"]
    active=version(active)
    require(active["source"]==custody["source"] and active["manifestSha256"]==custody["manifestSha256"]
            and is_ancestor(active["source"],requester))
    body=packages.get(active["source"],active["packageSha256"])
    state="private-verified"
    if body is None:
        # The one-time local bootstrap deliberately consumes a public-source
        # artifact without copying credentials or requiring a private
        # package upload. Only the independently attested, pointer-free
        # initial enrollment can repair this missing immutable copy.
        require(pointer is None and enrollment is not None and allow_initial_public)
        body,receipt,actual=initial_reader(active["source"],read_api=read_api)
        require(actual==active and receipt["source"]==active["source"]
                and receipt["packageSha256"]==active["packageSha256"]
                and fingerprint(body,active["source"],active["packageSha256"])==active)
        verify_source_files(read_api,body,active)
        require(store.get_request() is None and store.enrollment(active["source"])==enrollment)
        state="public-initial-verified-not-staged"
        if reconcile_initial:
            # Existing private source-package key, one conditional write;
            # independently reopen exact bytes and enrollment before stage.
            staged=packages.stage(body,receipt)
            require(staged["privatePackageVerified"] is True
                    and packages.get(active["source"],active["packageSha256"])==body
                    and store.get_request() is None and store.enrollment(active["source"])==enrollment)
            state="initial-private-reconciled"
    require(body is not None and fingerprint(body,active["source"],active["packageSha256"])==active)
    verify_source_files(read_api,body,active)
    if details is not None:details["priorPackageState"]=state
    return active


def exact_rollback_candidate(store,packages,active,requester,read_api=api,is_ancestor=ancestor):
    pointer=store.get_request();require(pointer is not None)
    original=read_request(pointer[0]);terminal=store.terminal(original)
    require(original["operation"]=="switch-health-controller" and original["rollbackOfRequest"] is None
            and terminal is not None and terminal["result"]["status"]=="candidate-verified"
            and terminal["result"]["current"]==active==original["candidate"])
    target=original["prior"]
    require(is_ancestor(target["source"],requester))
    body=packages.get(target["source"],target["packageSha256"])
    require(body is not None and fingerprint(body,target["source"],target["packageSha256"])==target)
    verify_source_files(read_api,body,target)
    return target,original["requestId"]


def observe_stage(token,run,candidate,now,*,mailbox=StageMailbox,sleep=time.sleep):
    store=mailbox(token);created=now()
    req=store.publish(make_stage_request(run,candidate["source"],candidate["packageSha256"],created),created)
    while now()<stamp(req["expiresUtc"]):
        body=store.get_receipt(req)
        if body is not None:
            result=read_stage_receipt(body,req)["result"]
            require(result["staged"] is True and result["activation"] is False and result["serviceChanged"] is False)
            return result
        sleep(30)
    raise RuntimeError("Exact inactive native stage receipt not reported.")


def inspect_pointer(store):
    pointer=store.get_request()
    if pointer is None:return {"transition":"no-request","runtimeActivated":False}
    plan=read_request(pointer[0])
    final=store.terminal(plan)
    if final is not None:return {"transition":"verified-terminal","result":final["result"],"runtimeActivated":False}
    held=[r for status in HELD if (r:=store.find(plan,status)) is not None]
    result=max(held,key=lambda x:stamp(x["observedUtc"]))["result"] if held else None
    return {"transition":"unconfirmed","requestId":plan["requestId"],"observed":result,"runtimeActivated":False}


def await_transition(store,plan,now,*,sleep=time.sleep):
    while now()<stamp(plan["expiresUtc"]):
        pointer=store.get_request()
        require(pointer is not None and read_request(pointer[0])==plan)
        result=store.terminal(plan)
        if result is not None:return result["result"]
        sleep(30)
    pointer=store.get_request()
    require(pointer is not None and read_request(pointer[0])==plan)
    result=store.terminal(plan)
    if result is not None:return result["result"]
    report(inspect_pointer(store))
    raise RuntimeError("Exact transition has no independently verified terminal receipt.")


def main():
    with phase("trusted-source"):
        source=current_source(os.environ)
        mode=os.environ["OPERATION"]
    with phase("scope"):
        scope=require_scope("TEST")
        token=azure.az("account","get-access-token","--resource","https://storage.azure.com/",
                       "--subscription",os.environ["EXPECTED_SUBSCRIPTION"],"--query","accessToken")
        store=TransitionMailbox(token);packages=PackageStore(token)
        now=lambda:datetime.now(timezone.utc);run=os.environ["GITHUB_RUN_ID"]
    if mode=="inspect":
        with phase("pointer-inspection"):report(inspect_pointer(store))
        return

    with phase("cloud-standby"):cloud_standby(scope)
    with phase("fresh-native-health"):prior_health=fresh_native(token,run,source,now)
    details={}
    with phase("active-enrollment-archive"):
        if mode=="update":
            # An immutable archive may be repaired only under the actual
            # explicit update path, after a fresh stopped source/host check.
            current_source(os.environ);cloud_standby(scope)
        prior=active_fingerprint(store,packages,prior_health,source,
            allow_initial_public=mode in ("preview","update"),reconcile_initial=mode=="update",details=details)
    rollback_of=None
    with phase("candidate-source-archive"):
        if mode=="rollback":
            candidate,rollback_of=exact_rollback_candidate(store,packages,prior,source)
        else:body,receipt,candidate=selected_candidate(source)
    report({"operation":mode,"prior":prior,"candidate":candidate,"rollbackOfRequest":rollback_of,"freshStoppedNative":True,
            "cloudStopped":True,"stageRequested":False,"transitionRequested":False,"runtimeActivated":False,**details})
    if mode=="preview" or prior==candidate:return
    with phase("inactive-stage"):
        require(mode in ("update","rollback") and prior["source"]!=candidate["source"])
        current_source(os.environ);cloud_standby(scope)
        if mode=="update":report(packages.stage(body,receipt))
        report({"inactiveStage":observe_stage(token,run,candidate,now),"runtimeActivated":False})
    # Independent fresh standby/controller readback after staging.
    with phase("fresh-before-transition"):
        current_source(os.environ);cloud_standby(scope)
        fresh=fresh_native(token,run,source,now)
        require(active_fingerprint(store,packages,fresh,source)==prior)
        current_source(os.environ)
        if mode=="rollback":
            require(exact_rollback_candidate(store,packages,prior,source)==(candidate,rollback_of))
    with phase("transition-submit"):
        created=now();plan=make_plan(run,prior,candidate,created,rollback_of=rollback_of)
        require(store.publish(compact(plan),created)==plan)
        report({"transitionRequested":True,"requestId":plan["requestId"],"expiresUtc":plan["expiresUtc"],"runtimeActivated":False})
    with phase("transition-terminal"):final=await_transition(store,plan,now)
    with phase("final-independent-health"):
        receipt=fresh_native(token,run,source,now)
        require(receipt["source"]==final["current"]["source"] and receipt["manifestSha256"]==final["current"]["manifestSha256"]
                and active_fingerprint(store,packages,receipt,source)==final["current"])
        cloud_standby(scope)
        report({"result":final,"independentOrdinaryHealthVerified":True,"cloudStopped":True,"runtimeActivated":False})
        require(final["status"]==("explicit-rollback-verified" if mode=="rollback" else "candidate-verified"))


if __name__=="__main__":
    try:main()
    except TransitionRefusal as error:
        report(error.public())
        sys.exit("STOP - exact native TEST health transition/receipt unconfirmed or verified restored. Inspect; never repeat an uncertain request.")
    except (ValueError,TypeError,KeyError,RuntimeError,OSError,http.client.HTTPException,zipfile.BadZipFile,subprocess.SubprocessError):
        sys.exit("STOP - exact native TEST health transition/receipt unconfirmed or verified restored. Inspect; never repeat an uncertain request.")
