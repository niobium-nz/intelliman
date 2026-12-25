"""Protected TEST-only native reusable notice fixture port. No RBAC/data/provider writes."""
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
from types import SimpleNamespace

import azure_test as azure
from azure_onboarding_window import require_scope
from azure_notice_fixture_lifecycle import NativeArm, PrivateJournal, API, DEPLOY_API, stable_baseline
from notice_fixture_foundation import readback,check_grants,inventory,paths,child_inventory
from notice_fixture_preview import check_environment,NUMBER,REPO,preview_phase,PreviewRefusal
from notice_fixture_lifecycle import ACTIVE,TERMINAL,normalized_guid
from notice_reusable_model import artifact, SHA, SCENARIO
from notice_reusable_lifecycle import Spec,ORDER,require,preview_shape,remaining,execution,run_fixture,reconcile

WORKFLOW=".github/workflows/notice-hosted-reusable.yml"
EVENTS={"plan","created","start-intent","terminal","cleanup","delete-job","delete-table"}


class Journal(PrivateJournal):
    def path(self,event):
        require(event in EVENTS)
        return "/routing-edge-handoffs/test-fixtures/notice-hosted-reusable/"+self.run+"-1/"+event+".json"


class Arm(NativeArm):
    # Only two nonce-owned resources and one deployment record are accessible
    # through this mutable port, never the fixed identity/account/role.
    def allowed(self,method,path,version):
        ids=self.spec.ids
        if method=="PUT":return path==self.deployment and version==DEPLOY_API
        if method=="POST":return path==ids["job"]+"/start" and version==API["job"]
        if method=="DELETE":return any(path==ids[name] and version==API[name] for name in ORDER)
        if method=="GET":
            return (path==self.deployment and version==DEPLOY_API
                    or any(path==ids[name] and version==API[name] for name in ORDER)
                    or version==API["job"] and (path==ids["job"]+"/executions"
                        or bool(re.fullmatch(re.escape(ids["job"]+"/executions/"+self.spec.name+"-")+r"[A-Za-z0-9._()-]{1,96}",path))))
        return False


def foundation(spec):
    scope=spec.scope
    require(inventory(scope))
    child_inventory(scope,spec.ids["table"])
    other_jobs=[rid for rid in azure.inventory() if rid.startswith((scope+"Microsoft.App/jobs/").lower())
                and rid.rsplit("/",1)[-1].startswith(("im124h-","im124r-")) and rid!=spec.ids["job"].lower()]
    require(not other_jobs)
    principal=readback(scope)
    require(check_grants(scope,principal,True)==1)
    row=azure.read_resource(paths(scope)["identity"],"2024-11-30")
    props=row["properties"]
    require(normalized_guid(props["principalId"])==principal)
    return {"principal":principal,"client":normalized_guid(props["clientId"])}


class Port:
    def __init__(self,spec,model,token):
        self.spec,self.model=spec,model
        self.arm=Arm(spec,token)

    def foundation(self):return foundation(self.spec)
    def resources(self):return {name:self.arm.get(name) for name in ORDER}
    def deployment_absent(self):return self.arm.get("deployment") is None

    def baseline_digest(self):
        self.foundation()
        # No existing role assignment is excluded from baseline; the empty
        # sentinel can't match any real ARM identifier.
        return stable_baseline(self.spec.scope,SimpleNamespace(ids={**self.spec.ids,"assignment":""},name=self.spec.name))

    def deploy_once(self,identity):
        require(self.foundation()==identity)
        require(self.deployment_absent() and all(x is None for x in self.resources().values()))
        self.arm.request("PUT",self.arm.deployment,DEPLOY_API,
            {"properties":{"mode":"Incremental","template":self.model,
                           "parameters":{"nonce":{"value":self.spec.trial}}}})

    def await_exact_deployment(self,ids):
        require(ids==self.spec.ids)
        until=time.monotonic()+300
        while time.monotonic()<until:
            row=self.arm.get("deployment")
            if row is not None:
                require(row["id"].lower()==self.arm.deployment.lower())
                props=row["properties"]
                params=props.get("parameters",{})
                require(props.get("mode")=="Incremental" and set(params)=={"nonce"}
                        and params["nonce"].get("value")==self.spec.trial
                        and set(params["nonce"])<={"value","type"}
                        and params["nonce"].get("type","String").lower()=="string")
                state=props["provisioningState"]
                if state=="Succeeded":
                    output=props["outputs"]["cleanupIds"]["value"]
                    require(set(output)==set(ORDER) and all(output[n].lower()==ids[n].lower() for n in ORDER))
                    if "outputResources" in props:
                        require({r["id"].lower() for r in props["outputResources"]}=={v.lower() for v in ids.values()})
                    return
                require(state in ("Accepted","Running","Creating","Deploying","Updating"))
            time.sleep(5)
        raise RuntimeError("Reusable fixture deployment unconfirmed.")

    def executions(self):return [] if self.arm.get("job") is None else self.arm.executions()
    def execution(self,name):return self.arm.execution(name)

    def start_once(self,identity):
        require(self.foundation()==identity and remaining(self.resources(),self.spec,identity)==list(ORDER)
                and self.executions()==[])
        self.arm.request("POST",self.spec.ids["job"]+"/start",API["job"])

    def await_terminal(self,attempted,identity):
        until=time.monotonic()+720
        while time.monotonic()<until:
            rows=self.arm.executions()
            if rows:
                props=rows[0].get("properties",{})
                if props.get("status") in ACTIVE and (not props.get("startTime") or not props.get("template")):
                    time.sleep(6);continue
                first=execution(rows[0],self.spec,identity,attempted)
                if first["state"] in TERMINAL:
                    point=self.arm.execution(first["name"])
                    if execution(point,self.spec,identity,attempted)==first:return rows,point
            time.sleep(6)
        raise RuntimeError("Reusable fixture terminal evidence unconfirmed.")

    def delete_once(self,name,identity):
        require(name in ORDER and self.foundation()==identity)
        observed=remaining(self.resources(),self.spec,identity)
        require(observed and observed[0]==name)
        self.arm.request("DELETE",self.spec.ids[name],API[name])

    def await_absent(self,name):
        require(name in ORDER)
        until=time.monotonic()+120
        while time.monotonic()<until:
            if self.arm.get(name) is None:return
            time.sleep(3)
        raise RuntimeError("Reusable fixture exact absence unconfirmed.")


def originating(run):
    require(isinstance(run,str) and NUMBER.fullmatch(run))
    data=subprocess.run(["gh","api",f"repos/{REPO}/actions/runs/{run}/attempts/1"],
                        capture_output=True,check=False,timeout=30)
    require(data.returncode==0 and 0<len(data.stdout)<=512*1024)
    from prepared_routing import unique
    value=json.loads(data.stdout,object_pairs_hook=unique)
    repos=[value.get("repository",{}),value.get("head_repository",{})]
    require(all(r.get("full_name")==REPO and type(r.get("id")) is int for r in repos)
            and repos[0]["id"]==repos[1]["id"] and value.get("id")==int(run)
            and value.get("run_attempt")==1 and value.get("head_branch")=="main"
            and value.get("event")=="workflow_dispatch" and value.get("path")==WORKFLOW
            and value.get("status")=="completed" and value.get("conclusion") in ("success","failure","cancelled","timed_out")
            and value.get("display_title") in ("Reusable notice fixture (run)","Reusable notice fixture (interrupt-after-readback)"))
    source=value["head_sha"];require(SHA.fullmatch(source))
    protected=[WORKFLOW,"scripts/direct/notice-hosted-reusable/overlay.sh",
        "scripts/direct/notice-hosted-reusable/job-start.sh","scripts/ci/notice_reusable_model.py",
        "scripts/ci/notice_reusable_lifecycle.py","scripts/ci/azure_notice_reusable.py","scripts/ci/verify_notice_reusable.sh",
        "scripts/ci/notice_fixture_foundation.py","scripts/direct/notice-fixture-foundation/foundation.json",
        "scripts/ci/azure_test.py","scripts/ci/azure_onboarding_window.py","scripts/ci/hosted_operator_policy.py",
        "scripts/ci/azure_notice_fixture_lifecycle.py",
        "scripts/ci/notice_fixture_lifecycle.py","scripts/ci/notice_fixture_preview.py","scripts/ci/edge_control.py",
        "scripts/ci/edge_handoff.py","scripts/ci/prepared_routing.py","scripts/ci/operations_health.py"]
    for args in (["git","merge-base","--is-ancestor",source,"HEAD"],
                 ["git","diff","--exit-code","--quiet",source,"HEAD","--",*protected]):
        require(subprocess.run(args,capture_output=True,check=False,timeout=20).returncode==0)
    return source


def preview(spec,arm,port):
    require(port.deployment_absent() and all(v is None for v in port.resources().values()))
    original=port.foundation();baseline=port.baseline_digest()
    check_environment(azure.read_resource(spec.environment,azure.APP_VERSION))
    args=("--resource-group",azure.GROUP,"--name",spec.name,"--mode","Incremental",
          "--validation-level","Provider","--template-file",str(arm),"--parameters","nonce="+spec.trial)
    with preview_phase("provider-validation"):
        validation=azure.az("deployment","group","validate",*args)
        props=validation.get("properties")
        require(isinstance(props,dict) and not validation.get("error") and not props.get("error")
                and props.get("provisioningState") in (None,"Succeeded"))
    with preview_phase("provider-what-if"):
        preview_shape(azure.az("deployment","group","what-if",*args,"--no-pretty-print","--no-prompt",
                             "--result-format","FullResourcePayloads"),spec)
    require(port.foundation()==original and port.baseline_digest()==baseline
            and port.deployment_absent() and all(v is None for v in port.resources().values()))
    return original


def main():
    require(os.environ["GITHUB_REPOSITORY"]==REPO and os.environ["GITHUB_REF"]=="refs/heads/main"
            and os.environ["GITHUB_REF_PROTECTED"]=="true" and os.environ["GITHUB_RUN_ATTEMPT"]=="1"
            and os.environ["GITHUB_EVENT_NAME"]=="workflow_dispatch" and os.environ["RUNNER_KIND"]=="github-hosted")
    op=os.environ["NATIVE_OPERATION"];require(op in ("preview","run","interrupt-after-readback","inspect","reconcile"))
    if op in ("preview","run","interrupt-after-readback"):
        require(os.environ["FIXTURE_RUN"]=="")
        run,source=os.environ["GITHUB_RUN_ID"],os.environ["GITHUB_SHA"]
    else:
        run=os.environ["FIXTURE_RUN"];source=originating(run)
    path,sha,model=artifact(Path(sys.argv[1]),source)
    scope=require_scope("TEST");spec=Spec(scope,run,source,sha)
    token=azure.az("account","get-access-token","--resource","https://management.azure.com/",
                   "--subscription",os.environ["EXPECTED_SUBSCRIPTION"],"--query","accessToken")
    port=Port(spec,model,token)
    expected_foundation=None
    if op in ("preview","run","interrupt-after-readback"):expected_foundation=preview(spec,path,port)
    if op=="preview":
        report={"scenario":SCENARIO,"status":"preview-verified","expectedCreates":2,
                "foundationGrantVerified":True,"created":0,"runtimeActivated":False,"providerCall":False}
    else:
        storage=azure.az("account","get-access-token","--resource","https://storage.azure.com/",
                         "--subscription",os.environ["EXPECTED_SUBSCRIPTION"],"--query","accessToken")
        journal=Journal(storage,run)
        if op in ("run","interrupt-after-readback"):
            def cancel(_sig,_frame):raise InterruptedError("Reusable isolated fixture interrupted.")
            signal.signal(signal.SIGTERM,cancel);signal.signal(signal.SIGINT,cancel)
            report=run_fixture(journal,port,spec,lambda:datetime.now(timezone.utc),
                               expected_foundation=expected_foundation,interrupt_after_readback=op=="interrupt-after-readback")
        else:
            report=reconcile(journal,port,spec,apply=op=="reconcile")
            if op=="reconcile":require(report["finalAbsent"] and report["baselineUnchanged"])
    public=json.dumps(report,sort_keys=True)
    print(public,flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as out:out.write("\n~~~json\n"+public+"\n~~~\n")


if __name__=="__main__":
    try:main()
    except PreviewRefusal as error:
        print(json.dumps({**error.public(),"scenario":SCENARIO},sort_keys=True),flush=True)
        sys.exit("STOP - reusable fixture preview unconfirmed; no deployment or start.")
    except Exception:
        sys.exit("STOP - reusable fixture admission/readback unconfirmed. Inspect originating run; never retry uncertain writes.")
