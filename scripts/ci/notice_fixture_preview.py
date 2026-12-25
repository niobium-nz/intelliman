"""Read-only ARM admission for the retained synthetic hosted-notice fixture.

The same workflow's successful offline package/model verification precedes
this optional TEST preview. No deployment, role creation, job start, real
account or provider operation is implemented here.
"""
from contextlib import contextmanager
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


# Public diagnostics contain only fixed phase/cause names and bounded
# counts. The Azure helper's raw response, exception text, resource names,
# addresses and identities are never returned.
PREVIEW_PHASES={"workflow-source","artifact","test-scope","storage-baseline","environment-profile",
                "provider-validation","provider-what-if","exact-four-create"}
KNOWN_CODES={"AuthorizationFailed","InvalidTemplate","InvalidTemplateDeployment","InvalidRequestContent",
             "InvalidResourceType","NoRegisteredProviderFound","MissingSubscriptionRegistration",
             "ResourceNotFound","InvalidResourceReference","InvalidResourceLocation","InvalidParameter",
             "RoleAssignmentExists","RoleAssignmentUpdateNotPermitted","DeploymentFailed",
             "RequestDisallowedByPolicy","Conflict","Forbidden","BadRequest","ValidationFailed"}


class PreviewRefusal(ValueError):
    def __init__(self,phase,facts):
        require(phase in PREVIEW_PHASES)
        super().__init__("Exact isolated TEST notice preview unconfirmed.")
        self.phase,self.facts=phase,facts

    def public(self):
        return {"status":"notice-preview-unconfirmed","phase":self.phase,**self.facts,
                "deploymentSubmitted":False,"runtimeStarted":False,"providerCall":False}


@contextmanager
def preview_phase(phase):
    require(phase in PREVIEW_PHASES)
    try:
        yield
    except PreviewRefusal:
        raise
    except (ValueError,KeyError,TypeError,OSError,RuntimeError,subprocess.SubprocessError) as error:
        # Only recognize fixed Azure codes from the already filtered
        # first-party helper error; never forward arbitrary error text.
        message=str(error) if isinstance(error,RuntimeError) else ""
        cli_failure=message.startswith("Azure CLI failed during ")
        codes=sorted(c for c in KNOWN_CODES if re.search(r"\b"+c+r"\b",message)) if cli_failure else []
        raise PreviewRefusal(phase,{"azureCliFailure":cli_failure,"errorType":type(error).__name__ if type(error) in
            (ValueError,KeyError,TypeError,OSError,RuntimeError,subprocess.CalledProcessError,
             subprocess.TimeoutExpired) else "unclassified","azureCodes":codes}) from None


def check_environment(environment):
    props=environment.get("properties") if isinstance(environment,dict) else None
    profiles=props.get("workloadProfiles") if isinstance(props,dict) else None
    facts={"provisioningSucceeded":isinstance(props,dict) and props.get("provisioningState")=="Succeeded",
           "profilesList":isinstance(profiles,list),
           "consumptionProfilePresent":isinstance(profiles,list) and any(
               isinstance(p,dict) and p.get("workloadProfileType")=="Consumption" for p in profiles)}
    if not all(facts.values()) or not all(isinstance(p,dict) and isinstance(p.get("workloadProfileType"),str) for p in profiles):
        raise PreviewRefusal("environment-profile",facts)
    return facts


def preview_shape(value,scope,trial):
    expected,prefix=scope_paths(scope,trial)
    rows=value.get("changes") if isinstance(value,dict) else None
    facts={"statusSucceeded":isinstance(value,dict) and value.get("status")=="Succeeded",
           "errorPresent":isinstance(value,dict) and bool(value.get("error")),
           "changesList":isinstance(rows,list),"changeCount":0,"expectedCreates":0,
           "scopedGrantCreates":0,"unmodified":0,"unexpectedRows":0}
    if not isinstance(rows,list) or len(rows)>10000:return facts
    facts["changeCount"]=len(rows);seen=set()
    for row in rows:
        resource=row.get("resourceId") if isinstance(row,dict) else None
        typ=row.get("changeType") if isinstance(row,dict) else None
        if not isinstance(resource,str) or resource.lower() in seen or not resource.lower().startswith(scope.lower()):
            facts["unexpectedRows"]+=1;continue
        resource=resource.lower();seen.add(resource)
        if typ=="Create" and resource in expected:facts["expectedCreates"]+=1
        elif typ=="Create" and resource.startswith(prefix) and re.fullmatch(GUID,resource[len(prefix):]):
            facts["scopedGrantCreates"]+=1
        elif typ in ("Ignore","NoChange") and resource not in expected and not resource.startswith(prefix):
            facts["unmodified"]+=1
        else:facts["unexpectedRows"]+=1
    return facts


def provider_preview(arm,digest,args):
    with preview_phase("provider-validation"):
        validation=azure.az("deployment","group","validate",*args)
        props=validation.get("properties") if isinstance(validation,dict) else None
        facts={"responseObject":isinstance(validation,dict),"propertiesObject":isinstance(props,dict),
               "topErrorPresent":isinstance(validation,dict) and bool(validation.get("error")),
               "nestedErrorPresent":isinstance(props,dict) and bool(props.get("error")),
               "provisioningStateAccepted":isinstance(props,dict) and props.get("provisioningState") in (None,"Succeeded")}
        if not (facts["responseObject"] and facts["propertiesObject"] and not facts["topErrorPresent"]
                and not facts["nestedErrorPresent"] and facts["provisioningStateAccepted"]):
            errors=[x.get("error") for x in (validation,props) if isinstance(x,dict)]
            facts["azureCodes"]=sorted({x["code"] for x in errors if isinstance(x,dict)
                                        and isinstance(x.get("code"),str) and x["code"] in KNOWN_CODES})
            raise PreviewRefusal("provider-validation",facts)
        require(hashlib.sha256(arm.read_bytes()).hexdigest()==digest)
    with preview_phase("provider-what-if"):
        return azure.az("deployment","group","what-if",*args,"--no-pretty-print","--no-prompt","--result-format","FullResourcePayloads")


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


def _checked_preview(value,scope,trial):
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


def checked_preview(value,scope,trial):
    try:
        return _checked_preview(value,scope,trial)
    except (ValueError,KeyError,TypeError) as error:
        raise PreviewRefusal("exact-four-create",preview_shape(value,scope,trial)) from None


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
    with preview_phase("workflow-source"):
        require(os.environ.get("GITHUB_REPOSITORY")==REPO and os.environ.get("GITHUB_REF")=="refs/heads/main"
                and os.environ.get("GITHUB_REF_PROTECTED")=="true" and os.environ.get("GITHUB_RUN_ATTEMPT")=="1"
                and os.environ.get("GITHUB_EVENT_NAME")=="workflow_dispatch" and os.environ.get("PREVIEW_NATIVE")=="true"
                and os.environ.get("RUNNER_KIND")=="github-hosted")
        source=os.environ["GITHUB_SHA"];run=os.environ["GITHUB_RUN_ID"];trial=nonce(run,source)
        first=subprocess.run(["git","rev-parse","HEAD"],capture_output=True,check=False,timeout=10)
        require(first.returncode==0 and first.stdout.decode().strip()==source)
    with preview_phase("artifact"):
        real_clock=os.environ["REAL_CLOCK"];require(real_clock in ("true","false"))
        arm,digest=checked_artifact(Path(sys.argv[1]),source,real_clock=="true")
        verified=subprocess.run([sys.executable,"-B","-E","-s",str(ROOT/"scripts/direct/notice-hosted-fixture/verify-job.py"),str(arm)],
                                capture_output=True,check=False,timeout=15)
        require(verified.returncode==0 and digest in verified.stdout.decode())
    with preview_phase("test-scope"):
        scope=require_scope("TEST")
    with preview_phase("storage-baseline"):
        azure.verify(scope+azure.STORAGE,azure.STORAGE)
    with preview_phase("environment-profile"):
        environment=azure.read_resource(scope+azure.ENVIRONMENT,azure.APP_VERSION)
        check_environment(environment)
    # No create/provision/start/delete path. Provider validation and
    # what-if still use the exact same-run artifact and unique nonce.
    args=("--resource-group",azure.GROUP,"--name","im124h-"+trial,"--mode","Incremental",
          "--validation-level","Provider","--template-file",str(arm),"--parameters","nonce="+trial)
    whatif=provider_preview(arm,digest,args)
    receipt={"scenario":"notice-hosted","source":source,"pinnedFixtureSource":PIN,"run":run,
             "compiledArmSha256":digest,"preview":checked_preview(whatif,scope,trial),
             "requestedServiceSecondsBound":600,"requestedVcpuSecondsBound":600,"requestedGiBSecondsBound":1200}
    value=json.dumps(receipt,sort_keys=True)
    print(value,flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as stream:stream.write("\n~~~json\n"+value+"\n~~~\n")


if __name__=="__main__":
    try:main()
    except PreviewRefusal as error:
        print(json.dumps(error.public(),sort_keys=True),flush=True)
        sys.exit("STOP - exact four-create isolated TEST hosted notice preview unconfirmed. No deployment or start requested.")
    except (ValueError,KeyError,TypeError,OSError,RuntimeError,subprocess.SubprocessError):
        sys.exit("STOP - exact four-create isolated TEST hosted notice preview unconfirmed. No deployment or start requested.")
