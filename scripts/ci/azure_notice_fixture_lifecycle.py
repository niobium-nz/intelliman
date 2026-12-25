"""Protected TEST-only native hosted-notice fixture adapter (#178).

No generic Azure resource command, external provider credential, sender or
queue operation is accepted. The exact historical signed SDK/model fixture
is the only allowed execution. Normal operation and recovery are separate.
"""
from datetime import datetime, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

import azure_test as azure
from azure_onboarding_window import require_scope
from edge_control import Mailbox, object_bytes
from edge_handoff import compact
from notice_fixture_lifecycle import (ACTIVE, TERMINAL, ORDER, Spec, admission, checked_created,
    checked_identity, checked_execution, run_fixture, reconcile_fixture, normalized_guid)
from notice_fixture_preview import (REPO, PIN, SHA, NUMBER, ROOT, checked_artifact, nonce)
from operations_health import collect, ROLES, QUEUES, COUNT_FIELDS
from prepared_routing import require, unique

WORKFLOW=".github/workflows/isolated-fixture-proof.yml"
API={"job":"2025-07-01","identity":"2024-11-30","table":"2024-01-01","assignment":"2022-04-01"}
DEPLOY_API="2022-09-01"
MISSING={"ResourceNotFound","ParentResourceNotFound","NotFound","RoleAssignmentNotFound",
         "TableNotFound","ManagedIdentityNotFound","ContainerAppJobNotFound","JobNotFound","DeploymentNotFound"}
EVENTS={"plan","created","start-intent","terminal","cleanup",*("delete-"+name for name in ORDER)}
MAX_ARM=2*1024*1024


class PrivateJournal:
    # Retention of exact private fixture custody facts only. The storage role
    # already owns this private TEST container. No new grant/resource or key.
    def __init__(self,token,run,connect=http.client.HTTPSConnection):
        require(isinstance(run,str) and NUMBER.fullmatch(run))
        self.run=run;self.store=Mailbox("TEST",token,connect=connect)

    def path(self,event):
        require(event in EVENTS)
        return "/routing-edge-handoffs/test-fixtures/notice-hosted/"+self.run+"-1/"+event+".json"

    def get(self,event):
        row=self.store.get_blob(self.path(event))
        return None if row is None else object_bytes(row[0])

    def create(self,event,value):
        require(self.get(event) is None)
        # Mailbox enforces one conditional If-None-Match write. The lifecycle
        # independently opens this exact event after any lost response.
        try:self.store.put_blob(self.path(event),compact(value),None)
        except (OSError,http.client.HTTPException):
            # The pure driver independently reopens this exact immutable event.
            raise RuntimeError("Private fixture journal response unconfirmed.") from None


class NativeArm:
    def __init__(self,spec,token,connect=http.client.HTTPSConnection):
        require(isinstance(token,str) and bool(token))
        self.spec=spec;self.token=token;self.connect=connect
        self.deployment=spec.scope+"Microsoft.Resources/deployments/"+spec.name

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

    def request(self,method,path,version,body=None):
        require(self.allowed(method,path,version))
        require((method=="PUT") is (body is not None))
        headers={"Authorization":"Bearer "+self.token,"Accept":"application/json"}
        payload=None
        if body is not None:
            headers["Content-Type"]="application/json";payload=compact(body);require(len(payload)<=MAX_ARM)
        conn=self.connect("management.azure.com",timeout=45)
        try:
            conn.request(method,path+"?api-version="+version,payload,headers)
            with conn.getresponse() as response:
                raw=response.read(MAX_ARM+1)
                require(len(raw)<=MAX_ARM)
                if method=="GET":
                    if response.status==404:
                        require(isinstance(raw,bytes) and json.loads(raw,object_pairs_hook=unique).get("error",{}).get("code") in MISSING)
                        return None
                    require(response.status==200)
                    value=json.loads(raw,object_pairs_hook=unique);require(isinstance(value,dict))
                    return value
                if method in ("PUT","POST"):
                    require(response.status in (200,201,202))
                else:
                    require(response.status in (200,202,204))
                # Never parse or print raw management error/response bodies.
                return response.status
        except (OSError,http.client.HTTPException):
            raise RuntimeError("Exact synthetic fixture ARM response unconfirmed.") from None
        finally:conn.close()

    def get(self,name):
        if name=="deployment":return self.request("GET",self.deployment,DEPLOY_API)
        require(name in ORDER)
        item=self.request("GET",self.spec.ids[name],API[name])
        if item is not None:require(item.get("id","").lower()==self.spec.ids[name].lower())
        return item

    def executions(self):
        result=self.request("GET",self.spec.ids["job"]+"/executions",API["job"])
        require(isinstance(result,dict) and not result.get("nextLink") and isinstance(result.get("value"),list))
        require(len(result["value"])<=1)
        return result["value"]

    def execution(self,name):
        require(isinstance(name,str))
        result=self.request("GET",self.spec.ids["job"]+"/executions/"+name,API["job"])
        require(isinstance(result,dict) and result.get("name")==name)
        return result


def stable_baseline(scope,spec):
    health=collect(scope,"TEST",True,read=azure.read_resource,listing=azure.get_list)
    require(health["status"]=="observed" and not health["findings"] and health["otherAppCount"]==0
            and set(health["apps"])==set(ROLES) and set(health["queues"])==set(QUEUES))
    require(all(a["power"]=="Stopped" and a["replicas"]==0 and a["provisioning"]=="Succeeded"
                for a in health["apps"].values()))
    require(all(q["status"]=="Active" and q["messageCount"]==0 and all(q["countDetails"][k]==0 for k in COUNT_FIELDS)
                for q in health["queues"].values()))
    # Stable metadata only; exact own fixture IDs are excluded, not a prefix or
    # arbitrary resource names. Retained ARM deployment history is excluded.
    excluded={value.lower() for value in spec.ids.values()}|{(scope+"Microsoft.Resources/deployments/"+spec.name).lower()}
    observed=azure.inventory()
    require(all(isinstance(item,str) and item.startswith(scope.lower()) for item in observed))
    inventory=sorted(observed-excluded)
    roles=azure.az("role","assignment","list","--resource-group",azure.GROUP,"--all",
                   "--fill-principal-name","false","--fill-role-definition-name","false")
    require(isinstance(roles,list))
    records=[]
    for row in roles:
        require(isinstance(row,dict) and isinstance(row.get("id"),str) and isinstance(row.get("scope"),str)
                and row["id"].lower().startswith(row["scope"].lower().rstrip("/")+"/providers/microsoft.authorization/roleassignments/"))
        if row["id"].lower()==spec.ids["assignment"].lower():continue
        records.append({"id":row["id"].lower(),"scope":row["scope"].lower(),
            "principal":normalized_guid(row["principalId"]),"role":row["roleDefinitionId"].lower(),
            "conditionSha256":hashlib.sha256(str(row.get("condition") or "").encode()).hexdigest()})
    require(len({row["id"] for row in records})==len(records))
    records.sort(key=lambda row:row["id"])
    storage=azure.verify(scope+azure.STORAGE,azure.STORAGE)
    environment=azure.read_resource(scope+azure.ENVIRONMENT,azure.APP_VERSION)
    require(environment["location"].lower().replace(" ","")=="westus2"
            and environment["properties"]["provisioningState"]=="Succeeded")
    profiles=environment["properties"]["workloadProfiles"]
    require(isinstance(profiles,list) and any(p["workloadProfileType"]=="Consumption" for p in profiles))
    profiles=sorted(({"name":p["name"],"type":p["workloadProfileType"],"minimum":p.get("minimumCount"),
                      "maximum":p.get("maximumCount")} for p in profiles),key=lambda p:p["name"])
    stable={"health":health,"resources":inventory,"roles":records,
        "storage":{k:storage.get(k) for k in ("allowBlobPublicAccess","allowSharedKeyAccess","minimumTlsVersion",
            "supportsHttpsTrafficOnly","publicNetworkAccess")},
        "environment":{"profiles":profiles,"logDestination":(environment["properties"].get("appLogsConfiguration") or {}).get("destination")}}
    return hashlib.sha256(compact(stable)).hexdigest()


class ProtectedPort:
    def __init__(self,spec,model,tenant,token,connect=http.client.HTTPSConnection):
        self.spec=spec;self.model=model;self.tenant=tenant;self.arm=NativeArm(spec,token,connect)

    def resources(self):return {name:self.arm.get(name) for name in ORDER}
    def deployment_absent(self):return self.arm.get("deployment") is None
    def baseline_digest(self):return stable_baseline(self.spec.scope,self.spec)

    def deploy_once(self):
        self.arm.request("PUT",self.arm.deployment,DEPLOY_API,
            {"properties":{"mode":"Incremental","template":self.model,
                           "parameters":{"nonce":{"value":self.spec.trial}}}})

    def await_exact_deployment(self,ids):
        require(ids==self.spec.ids)
        until=time.monotonic()+300
        while time.monotonic()<until:
            row=self.arm.get("deployment")
            if row is not None:
                require(row.get("id","").lower()==self.arm.deployment.lower())
                props=row["properties"]
                require(props.get("mode")=="Incremental" and props.get("parameters",{}).get("nonce",{}).get("value")==self.spec.trial)
                state=props["provisioningState"]
                if state=="Succeeded":
                    outputs=props["outputs"]["cleanupIds"]["value"]
                    require(set(outputs)==set(ORDER) and all(outputs[name].lower()==ids[name].lower() for name in ORDER))
                    if "outputResources" in props:
                        require({item["id"].lower() for item in props["outputResources"]}=={i.lower() for i in ids.values()})
                    return
                require(state in ("Accepted","Running","Creating","Deploying","Updating"))
            time.sleep(5)
        raise RuntimeError("Exact fixture deployment not verified before deadline.")

    def roles(self,principal):
        normalized_guid(principal)
        rows=azure.az("role","assignment","list","--assignee-object-id",principal,"--all",
                     "--fill-principal-name","false","--fill-role-definition-name","false")
        require(isinstance(rows,list))
        return rows

    def roles_for_new_identity(self):
        identity=checked_identity(self.arm.get("identity"),self.spec,self.tenant)
        return self.roles(identity["principal"])

    def executions(self):
        # No execution inference until the exact isolated job absence itself is verified.
        return [] if self.arm.get("job") is None else self.arm.executions()
    def execution(self,name):return self.arm.execution(name)

    def start_once(self):
        # A newly created Table-scoped role needs bounded propagation time;
        # wait rather than repeatedly launching the job. A fresh exact read
        # checks same job/identity/role/empty execution immediately afterwards.
        time.sleep(45)
        checked_created(self.resources(),self.spec,self.tenant,self.roles_for_new_identity())
        require(self.executions()==[])
        self.arm.request("POST",self.spec.ids["job"]+"/start",API["job"])

    def await_terminal(self,attempted):
        until=time.monotonic()+720
        identity=checked_identity(self.arm.get("identity"),self.spec,self.tenant)
        while time.monotonic()<until:
            listed=self.arm.executions()
            if listed:
                props=listed[0].get("properties",{})
                # A processing observation without complete execution
                # metadata cannot qualify; continue only reading until it is
                # observable, not launching another execution.
                if props.get("status") in ACTIVE and (not props.get("startTime") or not props.get("template")):
                    time.sleep(6);continue
                first=checked_execution(listed[0],self.spec,identity,attempted)
                if first["state"] in TERMINAL:
                    point=self.arm.execution(first["name"])
                    second=checked_execution(point,self.spec,identity,attempted)
                    if first==second:return listed,point
            time.sleep(6)
        raise RuntimeError("Exact synthetic fixture execution not verified terminal.")

    def delete_once(self,name):
        require(name in ORDER)
        self.arm.request("DELETE",self.spec.ids[name],API[name])

    def await_absent(self,name):
        require(name in ORDER)
        until=time.monotonic()+120
        while time.monotonic()<until:
            if self.arm.get(name) is None:return
            time.sleep(3)
        raise RuntimeError("Exact synthetic fixture resource absence unconfirmed.")


def originating(run):
    require(isinstance(run,str) and NUMBER.fullmatch(run))
    data=subprocess.run(["gh","api",f"repos/{REPO}/actions/runs/{run}/attempts/1"],
                        capture_output=True,check=False,timeout=30)
    require(data.returncode==0 and 0<len(data.stdout)<=512*1024)
    value=json.loads(data.stdout,object_pairs_hook=unique)
    repos=[value.get("repository",{}),value.get("head_repository",{})]
    require(all(r.get("full_name")==REPO and type(r.get("id")) is int for r in repos)
            and repos[0]["id"]==repos[1]["id"] and value.get("id")==int(run)
            and value.get("run_attempt")==1 and value.get("head_branch")=="main"
            and value.get("event")=="workflow_dispatch" and value.get("path")==WORKFLOW
            and value.get("status")=="completed" and value.get("conclusion") in ("success","failure","cancelled","timed_out")
            and value.get("display_title") in ("Notice fixture (run)","Notice fixture (interrupt-after-readback)"))
    source=value["head_sha"];require(SHA.fullmatch(source))
    for args in (["git","merge-base","--is-ancestor",source,"HEAD"],
        ["git","diff","--exit-code","--quiet",source,"HEAD","--",
        "scripts/ci/notice_fixture_lifecycle.py","scripts/ci/azure_notice_fixture_lifecycle.py",
        "scripts/ci/notice_fixture_preview.py","scripts/direct/notice-hosted-fixture"]):
        require(subprocess.run(args,capture_output=True,check=False,timeout=20).returncode==0)
    return source


def artifact(directory,source):
    proof_path=directory/"fixture-proof.json"
    require(proof_path.is_file() and not proof_path.is_symlink() and 0<proof_path.stat().st_size<=1024*1024)
    proof=json.loads(proof_path.read_bytes(),object_pairs_hook=unique)
    real_clock=proof.get("realClockOffline");require(type(real_clock) is bool)
    arm,digest=checked_artifact(directory,source,real_clock)
    result=subprocess.run([sys.executable,"-B","-E","-s",str(ROOT/"scripts/direct/notice-hosted-fixture/verify-job.py"),str(arm)],
                          capture_output=True,check=False,timeout=15)
    require(result.returncode==0 and digest in result.stdout.decode())
    raw=arm.read_bytes()
    require(hashlib.sha256(raw).hexdigest()==digest)
    model=json.loads(raw,object_pairs_hook=unique)
    return arm,digest,model


def preview(scope,run,source,arm,digest,model):
    trial=nonce(run,source)
    args=("--resource-group",azure.GROUP,"--name","im124h-"+trial,"--mode","Incremental",
          "--validation-level","Provider","--template-file",str(arm),"--parameters","nonce="+trial)
    validation=azure.az("deployment","group","validate",*args)
    require(isinstance(validation,dict) and not validation.get("error") and not validation["properties"].get("error")
            and validation["properties"].get("provisioningState") in (None,"Succeeded"))
    require(hashlib.sha256(arm.read_bytes()).hexdigest()==digest)
    whatif=azure.az("deployment","group","what-if",*args,"--no-pretty-print","--no-prompt","--result-format","FullResourcePayloads")
    return admission(scope,run,source,digest,model["variables"]["startup"],whatif)


def main():
    require(os.environ["GITHUB_REPOSITORY"]==REPO and os.environ["GITHUB_REF"]=="refs/heads/main"
            and os.environ["GITHUB_REF_PROTECTED"]=="true" and os.environ["GITHUB_RUN_ATTEMPT"]=="1"
            and os.environ["GITHUB_EVENT_NAME"]=="workflow_dispatch" and os.environ["RUNNER_KIND"]=="github-hosted")
    operation=os.environ["NATIVE_OPERATION"];require(operation in ("run","interrupt-after-readback","inspect","reconcile"))
    if operation in ("run","interrupt-after-readback"):
        require(os.environ["FIXTURE_RUN"]=="")
        run,source=os.environ["GITHUB_RUN_ID"],os.environ["GITHUB_SHA"]
    else:
        run=os.environ["FIXTURE_RUN"];source=originating(run)
    require(NUMBER.fullmatch(run) and SHA.fullmatch(source))
    arm,digest,model=artifact(Path(sys.argv[1]),source)
    scope=require_scope("TEST")
    token=azure.az("account","get-access-token","--resource","https://management.azure.com/",
                     "--subscription",os.environ["EXPECTED_SUBSCRIPTION"],"--query","accessToken")
    storage=azure.az("account","get-access-token","--resource","https://storage.azure.com/",
                     "--subscription",os.environ["EXPECTED_SUBSCRIPTION"],"--query","accessToken")
    journal=PrivateJournal(storage,run)
    if operation in ("run","interrupt-after-readback"):
        spec=preview(scope,run,source,arm,digest,model)
    else:
        plan=journal.get("plan");require(isinstance(plan,dict) and isinstance(plan.get("ids"),dict))
        spec=Spec(scope,run,source,digest,model["variables"]["startup"],plan["ids"]["assignment"])
    port=ProtectedPort(spec,model,os.environ["EXPECTED_TENANT"],token)
    if operation in ("run","interrupt-after-readback"):
        # The pure lifecycle finally path handles verified owned cleanup;
        # an unconfirmed active job remains for terminal reconciliation.
        def cancel(_signum,_frame):raise InterruptedError("Synthetic native fixture interrupted.")
        signal.signal(signal.SIGTERM,cancel);signal.signal(signal.SIGINT,cancel)
        report=run_fixture(journal,port,spec,os.environ["EXPECTED_TENANT"],lambda:datetime.now(timezone.utc),
                           interrupt_after_readback=operation=="interrupt-after-readback")
    else:
        report=reconcile_fixture(journal,port,spec,os.environ["EXPECTED_TENANT"],apply=operation=="reconcile")
        # Inspection may truthfully report remaining ownership/drift. A
        # mutating reconciliation is complete only after final absence and
        # unrelated standby metadata readback agree.
        if operation=="reconcile":require(report["finalAbsent"] and report["baselineUnchanged"])
    public=json.dumps(report,sort_keys=True)
    print(public,flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as out:out.write("\n~~~json\n"+public+"\n~~~\n")


if __name__=="__main__":
    try:main()
    except (ValueError,KeyError,TypeError,OSError,RuntimeError,http.client.HTTPException,subprocess.SubprocessError):
        sys.exit("STOP - exact isolated notice fixture/readback/cleanup is unconfirmed. Inspect original run; no uncertain mutation was retried.")
