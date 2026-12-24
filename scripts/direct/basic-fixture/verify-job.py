#!/usr/bin/env python3
"""Offline inspection of the compiled model or independently exported ARM snapshots."""
import argparse
import collections
import json
import re

PREFIX = "im116-"
SOURCE = "8f3812fa323491b0b1101065893eec291c643ea9"
FRAMEWORK = "91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4"
IMAGE = "mcr.microsoft.com/dotnet/sdk@sha256:cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17"
SENDER = "69a216fc-b8fb-44d8-bc22-1f3c2cd27a39"
RECEIVER = "4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0"
def require(ok):
    if not ok:
        raise SystemExit("REFUSED: model/snapshot mismatch")
def load(path):
    with open(path, encoding="utf-8") as file:
        return json.load(file)
def check_queue(p):
    expected = {"status":"Active","defaultMessageTimeToLive":"PT30M","maxDeliveryCount":3,"lockDuration":"PT30S","deadLetteringOnMessageExpiration":False,"enablePartitioning":False,"requiresSession":False,"requiresDuplicateDetection":False,"maxSizeInMegabytes":1024}
    require(all(p.get(k) == v for k,v in expected.items()))
    require(not p.get("forwardTo") and not p.get("forwardDeadLetteredMessagesTo"))
def check_job(p, image=IMAGE):
    c = p["configuration"]
    require(c["triggerType"]=="Manual" and c["replicaTimeout"]==600 and c["replicaRetryLimit"]==0 and c["manualTriggerConfig"]=={"parallelism":1,"replicaCompletionCount":1})
    require(not c.get("scheduleTriggerConfig") and not c.get("eventTriggerConfig") and not c.get("secrets") and not c.get("registries"))
    require(p["workloadProfileName"]=="Consumption")
    t=p["template"]; require(not t.get("volumes") and not t.get("initContainers") and len(t["containers"])==1)
    container=t["containers"][0]
    require(container["image"]==image and container["command"]==["/bin/bash","-c"] and not container.get("volumeMounts") and not container.get("env"))
    require(container["resources"]["memory"]=="2Gi" and container["resources"]["cpu"]==(1 if image==IMAGE else "[json('1.0')]"))
    require(len(c["identitySettings"])==2 and all(x["lifecycle"]=="Main" for x in c["identitySettings"]))
def model(x):
    rs=x["resources"]
    require(collections.Counter(r["type"] for r in rs)=={"Microsoft.ServiceBus/namespaces/queues":1,"Microsoft.ManagedIdentity/userAssignedIdentities":2,"Microsoft.Authorization/roleAssignments":2,"Microsoft.App/jobs":1})
    q=next(r for r in rs if r["type"].endswith("/queues"))
    check_queue(q["properties"]); require("intelliman-sb-test" in q["name"] and "variables('fixture')" in q["name"])
    job=next(r for r in rs if r["type"]=="Microsoft.App/jobs")
    check_job(job["properties"], "[variables('sdkImage')]")
    require(x["variables"]["sdkImage"]==IMAGE and x["variables"]["sourceRevision"]==SOURCE and x["variables"]["frameworkRevision"]==FRAMEWORK)
    require(job["properties"]["template"]["containers"][0]["args"][-1]=="[variables('restoreBuild')]" and "local.NuGet.Config" in x["variables"]["restoreBuild"])
    require("intelliman-aca-test" in job["properties"]["environmentId"])
    roles=[r for r in rs if r["type"].endswith("/roleAssignments")]
    require(all("intelliman-sb-test" in r["scope"] and "variables('fixture')" in r["scope"] for r in roles))
    require({r["properties"]["roleDefinitionId"] for r in roles}=={"[variables('senderRole')]","[variables('receiverRole')]"})
    require(SENDER in x["variables"]["senderRole"] and RECEIVER in x["variables"]["receiverRole"])
    print("PASS: six-resource model; one manual job and only fixture-queue assignments")
def receipt(x,nonce,stage,compiled):
    require(re.fullmatch(r"[a-f0-9]{16}",nonce))
    q=PREFIX+nonce
    sub=x["subscriptionId"].lower()
    require(re.fullmatch(r"[a-f0-9-]{36}",sub))
    rg=f"/subscriptions/{sub}/resourcegroups/rg-intelliman-test"
    qid=f"{rg}/providers/microsoft.servicebus/namespaces/intelliman-sb-test/queues/{q}"
    jobid=f"{rg}/providers/microsoft.app/jobs/{q}"
    pubid=f"{rg}/providers/microsoft.managedidentity/userassignedidentities/{q}-pub"
    recid=f"{rg}/providers/microsoft.managedidentity/userassignedidentities/{q}-recv"
    env=f"{rg}/providers/microsoft.app/managedenvironments/intelliman-aca-test"
    require(x["namespace"]["id"].lower()==qid.rsplit("/queues/",1)[0] and x["namespace"]["sku"]["name"].lower()=="basic")
    require(x["queue"]["id"].lower()==qid and x["job"]["id"].lower()==jobid)
    for key,ident in (("publisher",pubid),("receiver",recid)):
        item=x[key]; require(item["id"].lower()==ident and item["tags"]=={"purpose":"im116-basic-fixture","trial":nonce})
    p=x["job"]["properties"]; check_job(p); require(p["environmentId"].lower()==env)
    args=p["template"]["containers"][0]["args"]
    vars=compiled["variables"]
    require(args[0]==vars["startup"] and args[1]=="im116-fixture" and args[3]==vars["inventory"] and args[4:]==[SOURCE,FRAMEWORK,vars["restoreBuild"]])
    manifest=json.loads(args[2])
    require(manifest["tenantId"].lower()==x["tenantId"].lower() and manifest["subscriptionId"].lower()==sub and manifest["queue"]==q and manifest["queueResourceId"].lower()==qid)
    for key in ("publisher","receiver"):
        require(manifest[key]=={k:x[key]["properties"][k] for k in ("clientId","principalId")})
    require(manifest["daprBinary"]=="/tmp/im116/bin/daprd" and manifest["daprBinarySha256"]==vars["binaryHash"])
    require(x["job"]["tags"]=={"purpose":"im116-basic-fixture","trial":nonce})
    require(x["job"]["identity"]["type"]=="UserAssigned")
    require(set(i.lower() for i in x["job"]["identity"]["userAssignedIdentities"])=={pubid,recid})
    require(set(i["identity"].lower() for i in p["configuration"]["identitySettings"])=={pubid,recid})
    principals={x["publisher"]["properties"]["principalId"].lower():SENDER,x["receiver"]["properties"]["principalId"].lower():RECEIVER}
    require(len(principals)==2)
    # Snapshot must be complete across inherited subscriptions/RG/namespace/queue scopes for both principals.
    assigned=x["principalAssignments"]; require(len(assigned)==2)
    require(all(a["scope"].lower()==qid and a["id"].lower().startswith(qid+"/providers/microsoft.authorization/roleassignments/") and not a.get("condition") and a["roleDefinitionId"].lower().endswith("/"+principals.get(a["principalId"].lower(),"invalid")) for a in assigned))
    require({a["principalId"].lower() for a in assigned}==set(principals))
    props=x["queue"]["properties"]; check_queue(props)
    counts=props["countDetails"]
    require(counts["activeMessageCount"]==0 and counts["deadLetterMessageCount"]==(0 if stage=="before" else 2))
    require(counts["scheduledMessageCount"]==0 and counts["transferMessageCount"]==0 and counts["transferDeadLetterMessageCount"]==0)
    require(len(x["executions"])==(0 if stage=="before" else 1))
    if stage=="after": require(x["executions"][0]["properties"]["status"]=="Succeeded")
    require(bool(x["originalBefore"]) and x["originalBefore"]==x["originalAfter"])
    print("PASS: fixture ARM identity/queue/job/count snapshot, original configuration unchanged")
def main():
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=["model","before","after"]);p.add_argument("input");p.add_argument("--nonce");p.add_argument("--compiled")
    a=p.parse_args();x=load(a.input)
    if a.mode=="model": model(x)
    else:
        require(bool(a.compiled)); compiled=load(a.compiled); model(compiled); receipt(x,a.nonce or "",a.mode,compiled)
if __name__=="__main__": main()
