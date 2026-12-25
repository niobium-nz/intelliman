"""Read-only ARM admission for the retained synthetic hosted-notice fixture.

The same workflow's successful offline package/model verification precedes
this optional TEST preview. No deployment, role creation, job start, real
account or provider operation is implemented here.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import azure_test as azure
from azure_onboarding_window import require_scope
from prepared_routing import require, unique

REPO="niobium-nz/intelliman"
PIN="877519124673b841866806610d5dc0b76f76b5df"
TREE="16912be3b1a053adc451a7fbd80ba29ed6c42787"
SHA=re.compile(r"[a-f0-9]{40}")
NUMBER=re.compile(r"[1-9][0-9]{0,17}")
GUID=r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}"
ROOT=Path(__file__).resolve().parents[2]


def nonce(run,source):
    require(isinstance(run,str) and NUMBER.fullmatch(run) and isinstance(source,str) and SHA.fullmatch(source))
    return hashlib.sha256(("intelliman/hosted-notice-fixture/v1\n"+run+"\n"+source).encode("ascii")).hexdigest()[:16]


def scope_paths(scope,trial):
    require(isinstance(scope,str) and re.fullmatch("/subscriptions/"+GUID+r"/resourceGroups/rg-intelliman-test/providers/",scope,
                                                 flags=re.IGNORECASE)
            and isinstance(trial,str) and re.fullmatch(r"[a-f0-9]{16}",trial))
    table=scope+"Microsoft.Storage/storageAccounts/intellimanstdtest/tableServices/default/tables/im124h"+trial
    identity=scope+"Microsoft.ManagedIdentity/userAssignedIdentities/im124h-"+trial+"-mi"
    job=scope+"Microsoft.App/jobs/im124h-"+trial
    return {table.lower(),identity.lower(),job.lower()},table.lower()+"/providers/microsoft.authorization/roleassignments/"


def checked_preview(value,scope,trial):
    expected,grant_prefix=scope_paths(scope,trial)
    require(isinstance(value,dict) and value.get("status")=="Succeeded" and not value.get("error")
            and isinstance(value.get("changes"),list))
    seen=set();creates=set();unmodified=0;grants=set()
    for change in value["changes"]:
        require(isinstance(change,dict) and isinstance(change.get("resourceId"),str))
        resource=change["resourceId"].lower()
        require(resource not in seen and resource.startswith(scope.lower()))
        seen.add(resource)
        if change.get("changeType")=="Create":
            require(resource in expected or (resource.startswith(grant_prefix)
                    and re.fullmatch(GUID,resource[len(grant_prefix):])))
            if resource.startswith(grant_prefix):grants.add(resource)
            else:creates.add(resource)
        else:
            require(change.get("changeType") in ("Ignore","NoChange")
                    and resource not in expected and not resource.startswith(grant_prefix))
            unmodified+=1
    require(creates==expected and len(grants)==1)
    return {"tableCreates":1,"identityCreates":1,"tableScopedGrantCreates":1,"manualJobCreates":1,
            "unmodifiedResources":unmodified,"otherChanges":0,"deploymentSubmitted":False,
            "runtimeStarted":False,"providerCall":False}


def checked_artifact(directory,source,real_clock):
    require(directory.is_dir() and not directory.is_symlink() and
            {x.name for x in directory.iterdir()}=={"compiled-arm.json","fixture-proof.json"})
    arm=directory/"compiled-arm.json";proof_path=directory/"fixture-proof.json"
    require(all(p.is_file() and not p.is_symlink() and 0<p.stat().st_size<=1024*1024 for p in (arm,proof_path)))
    raw=arm.read_bytes();proof=json.loads(proof_path.read_bytes(),object_pairs_hook=unique)
    digest=hashlib.sha256(raw).hexdigest()
    require(proof=={"scenario":"notice-hosted","pinnedSource":PIN,"pinnedSourceTree":TREE,"workflowSource":source,
                    "compiledArmSha256":digest,"verifiedPublicPackages":34,"offlineHostedLoop":True,
                    "realClockOffline":real_clock,"modelFourCreateOnly":True,"nativeAzureExecution":False,
                    "providerCalls":False})
    return arm,digest


def main():
    require(os.environ.get("GITHUB_REPOSITORY")==REPO and os.environ.get("GITHUB_REF")=="refs/heads/main"
            and os.environ.get("GITHUB_REF_PROTECTED")=="true" and os.environ.get("GITHUB_RUN_ATTEMPT")=="1"
            and os.environ.get("GITHUB_EVENT_NAME")=="workflow_dispatch" and os.environ.get("PREVIEW_NATIVE")=="true"
            and os.environ.get("RUNNER_KIND")=="github-hosted")
    source=os.environ["GITHUB_SHA"];run=os.environ["GITHUB_RUN_ID"];trial=nonce(run,source)
    first=subprocess.run(["git","rev-parse","HEAD"],capture_output=True,check=False,timeout=10)
    require(first.returncode==0 and first.stdout.decode().strip()==source)
    real_clock=os.environ["REAL_CLOCK"];require(real_clock in ("true","false"))
    arm,digest=checked_artifact(Path(sys.argv[1]),source,real_clock=="true")
    verified=subprocess.run([sys.executable,"-B","-E","-s",str(ROOT/"scripts/direct/notice-hosted-fixture/verify-job.py"),str(arm)],
                            capture_output=True,check=False,timeout=15)
    require(verified.returncode==0 and digest in verified.stdout.decode())
    scope=require_scope("TEST")
    azure.verify(scope+azure.STORAGE,azure.STORAGE)
    environment=azure.read_resource(scope+azure.ENVIRONMENT,azure.APP_VERSION)
    require(environment["properties"]["provisioningState"]=="Succeeded"
            and any(p["workloadProfileType"]=="Consumption" for p in environment["properties"]["workloadProfiles"]))
    # No create/provision/start/delete path. Azure provider validation and
    # what-if use the verified same-run artifact and a generated unique nonce.
    args=("--resource-group",azure.GROUP,"--name","im124h-"+trial,"--mode","Incremental",
          "--validation-level","Provider","--template-file",str(arm),"--parameters","nonce="+trial)
    validation=azure.az("deployment","group","validate",*args)
    require(isinstance(validation,dict) and not validation.get("error") and
            isinstance(validation.get("properties"),dict) and not validation["properties"].get("error")
            and validation["properties"].get("provisioningState") in (None,"Succeeded"))
    require(hashlib.sha256(arm.read_bytes()).hexdigest()==digest)
    whatif=azure.az("deployment","group","what-if",*args,"--no-pretty-print","--no-prompt","--result-format","FullResourcePayloads")
    receipt={"scenario":"notice-hosted","source":source,"pinnedFixtureSource":PIN,"run":run,
             "compiledArmSha256":digest,"preview":checked_preview(whatif,scope,trial),
             "requestedServiceSecondsBound":600,"requestedVcpuSecondsBound":600,"requestedGiBSecondsBound":1200}
    value=json.dumps(receipt,sort_keys=True)
    print(value,flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as stream:stream.write("\n~~~json\n"+value+"\n~~~\n")


if __name__=="__main__":
    try:main()
    except (ValueError,KeyError,TypeError,OSError,RuntimeError,subprocess.SubprocessError):
        sys.exit("STOP - exact four-create isolated TEST hosted notice preview unconfirmed. No deployment or start requested.")
