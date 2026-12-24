"""Offline verification of the second-stage one-shot dashboard TEST job.

No Azure requests, deployment, identity attachment or job start here.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path
from dashboard_azure_fixture_model import expected, require

SDK_IMAGE = "mcr.microsoft.com/dotnet/sdk@sha256:cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17"


def expected_job(subscription, resource_group, nonce):
    plan = expected(subscription,resource_group,nonce)
    root = f"/subscriptions/{subscription}/resourceGroups/{resource_group}/providers/"
    return {"job": root + "Microsoft.App/jobs/imdashfx-"+nonce,
            "identity": plan["creates"][1],
            "environment": f"/subscriptions/{subscription}/resourceGroups/rg-intelliman-test/providers/Microsoft.App/managedEnvironments/intelliman-aca-test",
            "totalCreatesWithStorage": len(plan["creates"])+len(plan["roleScopes"])+1}


def check_compiled_job(model, fixture):
    resources = model["resources"]
    require(len(resources)==1 and resources[0]["type"]=="Microsoft.App/jobs","Only one job may be created.")
    variables=model["variables"]
    require(variables["sdkImage"]==SDK_IMAGE,"Official SDK pin differs.")
    startup=variables["startup"]
    require(hashlib.sha256(startup.encode()).hexdigest()==hashlib.sha256((fixture/"job-start.sh").read_bytes()).hexdigest(),
            "Embedded startup differs.")
    receipt=json.loads((fixture/"runner-receipt.json").read_text())
    alias=variables["receipt"]
    match=re.fullmatch(r"\[variables\('(\$fxv#[0-9]+)'\)\]",alias) if isinstance(alias,str) else None
    embedded=variables[match.group(1)] if match else alias
    require(receipt==embedded,"Embedded runner receipt differs.")
    for key, name in (("packagesSha256","packages.sha256"),("locksSha256","locks.sha256"),("restoreBuildSha256","restore-build.sh"),("downloaderSha256","downloader.sha256")):
        require(receipt[key] == hashlib.sha256((fixture/name).read_bytes()).hexdigest(),f"Runner receipt mismatch: {name}.")
    for name, permitted in (("downloader.sha256",r"downloader/RawPackages\.(cs|csproj)"),("locks.sha256",r"locks/(app|framework)/[A-Za-z0-9._/-]+/packages\.lock\.json")):
        paths=set()
        for line in (fixture/name).read_text().splitlines():
            digest,relative=line.split("  ",1)
            require(re.fullmatch(r"[0-9a-f]{64}",digest) and re.fullmatch(permitted,relative) and relative not in paths
                    and all(piece not in (".","..") for piece in relative.split("/")),"Unsafe receipt path.")
            require(hashlib.sha256((fixture/relative).read_bytes()).hexdigest()==digest,"Pinned source/lock digest differs.")
            paths.add(relative)
    raw_names=set()
    for line in (fixture/"packages.sha256").read_text().splitlines():
        digest,relative=line.split("  ",1)
        file=relative.rsplit("/",1)[-1]
        require(re.fullmatch(r"[0-9a-f]{64}",digest) and re.fullmatch(r"\./[a-z0-9._-]+/[a-z0-9._-]+/[a-z0-9._-]+\.nupkg",relative)
                and file not in raw_names,"Unsafe raw package receipt.")
        raw_names.add(file)
    require(receipt["packageCount"]==len((fixture/"packages.sha256").read_text().splitlines())
            and receipt["lockCount"]==len((fixture/"locks.sha256").read_text().splitlines())
            and receipt["packageCount"]+receipt["unusedEvaluationCandidates"]==receipt["evaluatedCandidateCount"],"Receipt counts differ.")
    require(receipt["sdk"]=="10.0.405" and receipt["frameworkCommit"]=="97a5384e5ebee254d0b79418cc7a8bad0aa54234"
            and receipt["applicationCommit"]=="82928a2a3a71c6b560dc000def56a84ad035dc77" and receipt["applicationTree"]=="fe42cd14c1507a7e061dcc09f67562387a1dcdbd","Runner source refs differ.")
    job=resources[0]
    require(job["name"]=="[variables('fixture')]" and job["location"]=="westus2","Job identity or location differs.")
    require(variables["fixture"]=="[format('imdashfx-{0}', parameters('nonce'))]" and variables["storageName"]=="[format('imdashfx{0}', parameters('nonce'))]",
            "Fixture names differ.")
    identity=job["identity"]
    require(identity["type"]=="UserAssigned" and len(identity["userAssignedIdentities"])==1
            and "Microsoft.ManagedIdentity/userAssignedIdentities" in next(iter(identity["userAssignedIdentities"]))
            and "variables('fixture')" in next(iter(identity["userAssignedIdentities"])), "Job identity differs.")
    properties=job["properties"]
    require("rg-intelliman-test" in properties["environmentId"] and "intelliman-aca-test" in properties["environmentId"]
            and properties["workloadProfileName"]=="Consumption","Only existing TEST Consumption environment allowed.")
    config=properties["configuration"]
    require(config["triggerType"]=="Manual" and config["replicaTimeout"]==900 and config["replicaRetryLimit"]==0
            and config["manualTriggerConfig"]=={"parallelism":1,"replicaCompletionCount":1}
            and "scheduleTriggerConfig" not in config and len(config["identitySettings"])==1
            and config["identitySettings"][0]["lifecycle"]=="Main","Job execution bound differs.")
    require("secrets" not in config and "registries" not in config and "ingress" not in config, "Unexpected job configuration.")
    containers=properties["template"]["containers"]
    require(len(containers)==1 and containers[0]["name"]=="dashboard-proof","Unexpected runner container.")
    container=containers[0]
    require(container["image"]=="[variables('sdkImage')]" and container["command"]==["/bin/bash","-c"]
            and len(container["args"])==11
            and container["args"][:4]==["[variables('startup')]","imdashfx","[parameters('runnerRevision')]","[parameters('runnerTree')]"]
            and container["args"][4:8]==["[variables('receipt').packagesSha256]","[variables('receipt').locksSha256]","[variables('receipt').restoreBuildSha256]","[variables('receipt').downloaderSha256]"]
            and container["args"][8:10]==["[variables('storageName')]","[parameters('nonce')]"]
            and container["args"][10]=="[reference(resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', variables('fixture')), '2024-11-30').clientId]"
            and container["resources"]=={"cpu":"[json('1.0')]","memory":"2Gi"}
            and "identity" not in container and "env" not in container
            and "volumeMounts" not in container,"Runner invocation differs.")
    return {"newJobResources":1,"maximumReplicaSeconds":900,"maximumLiveTestSeconds":270,
            "parallelism":1,"retries":0,"packageCount":receipt["packageCount"],"lockCount":receipt["lockCount"]}


def check_job_what_if(receipt, plan):
    changes=receipt.get("changes")
    require(isinstance(changes,list) and len(changes)==1,"Exactly one job Create required.")
    change=changes[0]
    require(change.get("changeType")=="Create" and change.get("resourceId","").lower()==plan["job"].lower(),"Unexpected job What-if change.")
    # What-if may not resolve runtime values; the separately compiled strict
    # model and post-provision identity/profile readback remain mandatory.
    after=change.get("after",{})
    if "identity" in after:
        ident=after["identity"]
        require(ident.get("type")=="UserAssigned" and {i.lower() for i in ident.get("userAssignedIdentities",{})}=={plan["identity"].lower()},
                "What-if identity differs.")
    if "properties" in after and "environmentId" in after["properties"]:
        require(after["properties"]["environmentId"].lower()==plan["environment"].lower(),"What-if environment differs.")
    return {"newJobResources":1,"totalCreatesWithStorage":plan["totalCreatesWithStorage"]}


def check_provisioned_job(job, executions, plan, fixture, runner_revision, runner_tree, client, nonce):
    """Actual Azure readbacks supplied by an authorized operator, not fetched here."""
    require(re.fullmatch(r"[0-9a-f]{40}",runner_revision or "") and re.fullmatch(r"[0-9a-f]{40}",runner_tree or ""),
            "Exact runner commit/tree required.")
    require(re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",client or "")
            and client!="00000000-0000-0000-0000-000000000000","Exact UAMI client ID required.")
    require(job.get("id","").lower()==plan["job"].lower() and job.get("location")=="westus2","Provisioned job identity differs.")
    identity=job.get("identity",{})
    identities=identity.get("userAssignedIdentities",{})
    require(identity.get("type")=="UserAssigned" and {k.lower() for k in identities}=={plan["identity"].lower()},
            "Provisioned job identity differs.")
    assigned=next(iter(identities.values()))
    require(assigned.get("clientId","").lower()==client.lower(),"Provisioned UAMI client ID differs.")
    props=job["properties"]
    require(props.get("provisioningState")=="Succeeded" and props.get("environmentId","").lower()==plan["environment"].lower()
            and props.get("workloadProfileName")=="Consumption","Provisioned job environment differs.")
    cfg=props["configuration"]
    require(cfg.get("triggerType")=="Manual" and cfg.get("replicaTimeout")==900 and cfg.get("replicaRetryLimit")==0
            and cfg.get("manualTriggerConfig")=={"parallelism":1,"replicaCompletionCount":1}
            and not cfg.get("scheduleTriggerConfig") and not cfg.get("eventTriggerConfig")
            and not cfg.get("secrets") and not cfg.get("registries"),"Provisioned job is not bounded manual.")
    lifecycle=cfg.get("identitySettings",[])
    require(len(lifecycle)==1 and lifecycle[0].get("identity","").lower()==plan["identity"].lower()
            and lifecycle[0].get("lifecycle")=="Main","Provisioned UAMI lifecycle differs.")
    template=props["template"]
    containers=template.get("containers",[])
    require(len(containers)==1 and not template.get("initContainers") and not template.get("volumes"),"Unexpected job containers or storage mounts.")
    item=containers[0]
    receipt=json.loads((fixture/"runner-receipt.json").read_text())
    args=[(fixture/"job-start.sh").read_text(),"imdashfx",runner_revision,runner_tree,receipt["packagesSha256"],
          receipt["locksSha256"],receipt["restoreBuildSha256"],receipt["downloaderSha256"],"imdashfx"+nonce,nonce,client]
    require(item.get("name")=="dashboard-proof" and item.get("image")==SDK_IMAGE and item.get("command")==["/bin/bash","-c"]
            and item.get("args")==args and not item.get("env") and not item.get("volumeMounts")
            and item.get("resources",{}).get("cpu")==1 and item.get("resources",{}).get("memory")=="2Gi",
            "Provisioned job executable or resources differ.")
    rows=executions.get("value") if isinstance(executions,dict) else executions
    require(rows==[],"A previous or unexpected job execution exists.")
    return {"manualJobVerified":True,"priorExecutions":0,"totalCreatesWithStorage":plan["totalCreatesWithStorage"]}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiled",type=Path)
    parser.add_argument("fixture",type=Path)
    parser.add_argument("--subscription")
    parser.add_argument("--resource-group")
    parser.add_argument("--nonce")
    parser.add_argument("--what-if",type=Path)
    parser.add_argument("--readback",type=Path)
    parser.add_argument("--executions",type=Path)
    parser.add_argument("--runner-revision")
    parser.add_argument("--runner-tree")
    parser.add_argument("--client-id")
    args=parser.parse_args()
    print(json.dumps(check_compiled_job(json.loads(args.compiled.read_text()),args.fixture),indent=2))
    if any((args.subscription,args.resource_group,args.nonce,args.what_if,args.readback,args.executions)):
        plan=expected_job(args.subscription,args.resource_group,args.nonce)
        if args.readback:
            require(args.executions is not None,"Supply independent execution list.")
            result=check_provisioned_job(json.loads(args.readback.read_text()),json.loads(args.executions.read_text()),plan,args.fixture,
                args.runner_revision,args.runner_tree,args.client_id,args.nonce)
        else:
            result=check_job_what_if(json.loads(args.what_if.read_text()),plan) if args.what_if else plan
        print(json.dumps(result,indent=2))
