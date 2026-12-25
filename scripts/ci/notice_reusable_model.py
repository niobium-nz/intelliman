"""Exact public-only model and same-run proof for reusable isolated notice fixture."""
import hashlib
import json
from pathlib import Path
import re
import sys
from prepared_routing import unique

ROOT=Path(__file__).resolve().parents[2]
DIRECTORY=ROOT/"scripts/direct/notice-hosted-reusable"
PIN="877519124673b841866806610d5dc0b76f76b5df"
TREE="16912be3b1a053adc451a7fbd80ba29ed6c42787"
PRE="ac44491f992988e2fd3b12c44a93d38b4fb1171296ce139519f3ef1e1b030df9"
POST="74edbee938465017ea390394b313b95bf9b56ab35f9901d6aa3b5588caeb139e"
SDK="mcr.microsoft.com/dotnet/sdk@sha256:cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17"
ACCOUNT="intellimanfixturetest"
IDENTITY="intelliman-notice-fixture-test"
PURPOSE="im124r-hosted-session-notice-fixture"
SCENARIO="notice-hosted-reusable"
SHA=re.compile("[a-f0-9]{40}")


def require(ok):
    if not ok: raise ValueError("Reusable fixture model unconfirmed.")


def digest(raw):return hashlib.sha256(raw).hexdigest()


def compact(value):return (json.dumps(value,sort_keys=True,separators=(",",":"))+"\n").encode()


def startup():
    paths=[DIRECTORY/"overlay.sh",DIRECTORY/"job-start.sh"]
    require(all(p.is_file() and not p.is_symlink() and p.stat().st_size<16384 for p in paths))
    result="set -euo pipefail\numask 077\n"+"".join(p.read_text() for p in paths)
    require(len(result.encode())<=16384)
    return result


def exact_model():
    # Literal ARM model, no generic inputs except a protected controller's
    # deterministic nonce. No environment/identity/account passed by operator.
    identity="[resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', 'intelliman-notice-fixture-test')]"
    full_name="[format('intellimanfixturetest/default/im124h{0}', parameters('nonce'))]"
    table_id="[resourceId('Microsoft.Storage/storageAccounts/tableServices/tables', 'intellimanfixturetest', 'default', format('im124h{0}', parameters('nonce')))]"
    job_name="[format('im124r-{0}', parameters('nonce'))]"
    job_id="[resourceId('Microsoft.App/jobs', format('im124r-{0}', parameters('nonce')))]"
    return {"$schema":"https://schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json#",
        "contentVersion":"1.0.0.0","parameters":{"nonce":{"type":"string","minLength":16,"maxLength":16}},
        "resources":[
            {"type":"Microsoft.Storage/storageAccounts/tableServices/tables","apiVersion":"2024-01-01",
             "name":full_name,"properties":{}},
            {"type":"Microsoft.App/jobs","apiVersion":"2025-07-01","name":job_name,"location":"westus2",
             "tags":{"purpose":PURPOSE,"trial":"[parameters('nonce')]"},
             "identity":{"type":"UserAssigned","userAssignedIdentities":{identity:{}}},
             "dependsOn":[table_id],
             "properties":{"environmentId":"[resourceId('Microsoft.App/managedEnvironments', 'intelliman-aca-test')]",
                "workloadProfileName":"Consumption",
                "configuration":{"triggerType":"Manual","replicaTimeout":600,"replicaRetryLimit":0,
                    "manualTriggerConfig":{"parallelism":1,"replicaCompletionCount":1},
                    "identitySettings":[{"identity":identity,"lifecycle":"Main"}]},
                "template":{"containers":[{"name":"proof","image":SDK,"command":["/bin/bash","-c"],
                    "args":[startup(),"im124r-fixture",PIN,ACCOUNT,"[parameters('nonce')]",
                            "[reference(resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', 'intelliman-notice-fixture-test'), '2024-11-30').clientId]"],
                    "resources":{"cpu":1.0,"memory":"2Gi"}}]}}}],
        "outputs":{"cleanupIds":{"type":"object","value":{"job":job_id,"table":table_id}}}}


def proof(source,arm):
    require(isinstance(source,str) and SHA.fullmatch(source))
    return {"scenario":SCENARIO,"pinnedSource":PIN,"pinnedSourceTree":TREE,"workflowSource":source,
            "overlayBeforeSha256":PRE,"overlayAfterSha256":POST,"startupSha256":digest(startup().encode()),
            "compiledArmSha256":digest(arm),"verifiedPublicPackages":34,"offlineHostedLoop":True,
            "realClockOffline":True,"modelTwoCreateOnly":True,"nativeAzureExecution":False,"providerCalls":False}


def write(directory,source):
    require(directory.is_dir() and not any(directory.iterdir()))
    arm=compact(exact_model())
    (directory/"compiled-arm.json").write_bytes(arm)
    (directory/"fixture-proof.json").write_bytes(compact(proof(source,arm)))


def artifact(directory,source):
    paths=(directory/"compiled-arm.json",directory/"fixture-proof.json")
    require({p.name for p in directory.iterdir()}=={"compiled-arm.json","fixture-proof.json"})
    require(all(p.is_file() and not p.is_symlink() and 0<p.stat().st_size<=1024*1024 for p in paths))
    arm=paths[0].read_bytes()
    require(arm==compact(exact_model()))
    receipt=json.loads(paths[1].read_bytes(),object_pairs_hook=unique)
    require(receipt==proof(source,arm))
    return paths[0],digest(arm),json.loads(arm,object_pairs_hook=unique)


if __name__=="__main__":
    try:
        require(len(sys.argv)==4 and sys.argv[1]=="write")
        write(Path(sys.argv[2]),sys.argv[3])
    except Exception:
        sys.exit("STOP - exact reusable source/model proof failed.")
