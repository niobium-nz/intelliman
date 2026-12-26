"""One exact stopped Direct revision plan and prepared handoff.

Reuse the three existing protected, bounded deployment primitives. The
separate planning and writing jobs retain native environment approvals;
only the explicit prepare-stopped operation is permitted to install the
stopped sender and stage the private Edge handoff. No runtime activation,
actual account operation, provider or queue route is introduced.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from prepared_routing import identity, require, unique
from prepared_sender_standby import OPTIONAL_QUEUE_STATES, SENDER_ADMISSION_CODES, SENDER_WHAT_IF_CHANGES, CURRENT_MODEL_STATES, HASH
from standby_candidate import publication

ROOT=Path(__file__).resolve().parent
ACTIONS={
    "verify":("azure_prepared_routing.py",""),
    "sender-preview":("azure_prepared_sender.py","preview"),
    "edge-preview":("azure_edge_handoff.py","preview"),
    "sender-install":("azure_prepared_sender.py","install"),
    "edge-stage":("azure_edge_handoff.py","stage"),
}
PLAN=("verify","sender-preview","edge-preview")
MAX=64*1024
IMAGE=re.compile(r"docker\.io/niobiumnz/intelliman@sha256:[a-f0-9]{64}")


def source_id(value):
    require(isinstance(value,str) and re.fullmatch(r"[0-9a-f]{40}",value));return value


def n(value):
    require(type(value) is int and 0<=value<=10000);return value


def context(stage,revision,source,image,run):
    require(stage in ("TEST","PROD") and isinstance(image,str) and IMAGE.fullmatch(image)
            and type(run) is int and 0<run<10**18)
    return {"environment":stage,"revision":identity(revision),"source":source_id(source),"image":image,"run":run}


def verify_result(key,value,ctx):
    stage,revision,image=(ctx[k] for k in ("environment","revision","image"))
    require(isinstance(value,dict) and value.get("environment")==stage)
    if key=="verify":
        require(set(value)=={"environment","revision","state","sourceCount","routeCount","readerCount","destinationCount",
                            "runtimeStarted","activated","edgeProfiles","pageProfiles","queueRoutes","requiresInstalledPreprocessor",
                            "stoppedPlanPrepared"}
                and value["revision"]==revision and value["state"]=="PreparedBindingsVerified"
                and value["runtimeStarted"] is False and value["activated"] is False
                and value["stoppedPlanPrepared"] is True and value["requiresInstalledPreprocessor"] is False
                and n(value["queueRoutes"])==0 and n(value["sourceCount"])==n(value["routeCount"])>0
                and n(value["destinationCount"])>0 and n(value["readerCount"])==n(value["edgeProfiles"])-n(value["pageProfiles"])>-1)
    elif key in ("sender-preview","sender-install"):
        require(set(value)=={"environment","revision","change","dispatcherStoppedVerified","edgeStaged","destinationCount",
                            "sourceProfiles","deploymentAlreadyMatched","optionalPreprocessQueue","currentModel","currentFingerprint","activation"}
                and value["revision"]==revision and isinstance(value["change"],str) and value["change"] in SENDER_WHAT_IF_CHANGES
                and value["dispatcherStoppedVerified"] is (key=="sender-install") and value["edgeStaged"] is False
                and type(value["deploymentAlreadyMatched"]) is bool and value["activation"] is False
                and isinstance(value["optionalPreprocessQueue"],str) and value["optionalPreprocessQueue"] in OPTIONAL_QUEUE_STATES
                and isinstance(value["currentModel"],str) and value["currentModel"] in CURRENT_MODEL_STATES
                and isinstance(value["currentFingerprint"],str) and HASH.fullmatch(value["currentFingerprint"])
                and (value["change"] != "NoChange" or value["currentModel"] == "VerifiedMatched")
                and value["deploymentAlreadyMatched"] is (key=="sender-install" and value["currentModel"]=="VerifiedMatched")
                and n(value["destinationCount"])>0 and n(value["sourceProfiles"])>0)
    elif key in ("edge-preview","edge-stage"):
        require(set(value)=={"environment","routingRevision","serverImage","handoffDigest","profileCount",
                            "privateHandoffVerified","nativeStagingVerified","activated"}
                and value["routingRevision"]==revision and value["serverImage"]==image
                and isinstance(value["handoffDigest"],str) and re.fullmatch(r"[a-f0-9]{64}",value["handoffDigest"])
                and value["privateHandoffVerified"] is (key=="edge-stage")
                and value["nativeStagingVerified"] is False and value["activated"] is False and n(value["profileCount"])>0)
    else:raise ValueError("Unknown stopped routing operation.")
    return value


def coherent(results):
    verified,sender,edge=(results[x] for x in PLAN)
    require(verified["destinationCount"]==sender["destinationCount"]
            and verified["edgeProfiles"]==sender["sourceProfiles"]==edge["profileCount"])


def canonical(value):
    raw=(json.dumps(value,sort_keys=True,separators=(",",":"))+"\n").encode()
    require(0<len(raw)<=MAX);return raw


def write(path,value):
    path=Path(path);temp=path.with_suffix(".next")
    require(not path.is_symlink() and not temp.exists() and not temp.is_symlink())
    with temp.open("xb") as out:out.write(canonical(value));out.flush();os.fsync(out.fileno())
    os.replace(temp,path)
    fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)


def run_native(key,expected_optional_queue=None,expected_change=None,expected_model=None,expected_fingerprint=None):
    script,operation=ACTIONS[key]
    env=dict(os.environ)
    current=subprocess.run(["gh","api","repos/niobium-nz/intelliman/git/ref/heads/main","--jq",".object.sha"],
                           stdin=subprocess.DEVNULL,capture_output=True,timeout=30,check=False)
    require(current.returncode==0 and current.stdout.decode().strip()==env["GITHUB_SHA"])
    env.pop("GH_TOKEN",None)
    env.pop("APPROVED_OPTIONAL_PREPROCESS_QUEUE",None)
    env.pop("APPROVED_SENDER_WHAT_IF_CHANGE",None)
    env.pop("APPROVED_SENDER_CURRENT_MODEL",None)
    env.pop("APPROVED_SENDER_CURRENT_FINGERPRINT",None)
    if key=="sender-install":
        require(isinstance(expected_optional_queue,str) and expected_optional_queue in OPTIONAL_QUEUE_STATES)
        require(isinstance(expected_change,str) and expected_change in SENDER_WHAT_IF_CHANGES)
        env["APPROVED_OPTIONAL_PREPROCESS_QUEUE"]=expected_optional_queue
        require(isinstance(expected_model,str) and expected_model in CURRENT_MODEL_STATES
                and isinstance(expected_fingerprint,str) and HASH.fullmatch(expected_fingerprint))
        env["APPROVED_SENDER_WHAT_IF_CHANGE"]=expected_change
        env["APPROVED_SENDER_CURRENT_MODEL"]=expected_model
        env["APPROVED_SENDER_CURRENT_FINGERPRINT"]=expected_fingerprint
    else:require(expected_optional_queue is None and expected_change is None and expected_model is None and expected_fingerprint is None)
    if operation:env["OPERATION"]=operation
    else:env.pop("OPERATION",None)
    # Fixed checked source only; no provider credentials or arbitrary
    # process input, no captured private deployment diagnostic output.
    result=subprocess.run([sys.executable,"-B","-E","-s",str(ROOT/script)],env=env,
                          stdin=subprocess.DEVNULL,capture_output=True,timeout=900 if key=="sender-install" else 600,check=False)
    if result.returncode!=0:
        # Disclose only a fixed failing operation and an exact allowlisted
        # sender admission code emitted by the checked child. Never copy a
        # private child error or stdout into a public receipt or log.
        code="unconfirmed"
        if key in ("sender-preview","sender-install") and len(result.stderr)<=MAX:
            prefix=b"STOP - stopped sender admission: "
            candidates=[item[len(prefix):] for item in result.stderr.splitlines() if item.startswith(prefix)]
            if len(candidates)==1 and candidates[0] in {value.encode("ascii") for value in SENDER_ADMISSION_CODES}:
                code=candidates[0].decode("ascii")
        print("STOP - stopped routing substage: "+key+" / "+code,file=sys.stderr,flush=True)
    require(result.returncode==0 and 0<len(result.stdout)<=MAX)
    return json.loads(result.stdout,object_pairs_hook=unique)


def preview(ctx,execute):
    results={key:verify_result(key,execute(key),ctx) for key in PLAN}
    coherent(results)
    return {"schema":3,"context":ctx,"results":results,"activation":False}


def read_plan(raw,expected_digest,ctx):
    require(isinstance(raw,bytes) and 0<len(raw)<=MAX and isinstance(expected_digest,str)
            and expected_digest==hashlib.sha256(raw).hexdigest())
    value=json.loads(raw,object_pairs_hook=unique)
    require(isinstance(value,dict) and set(value)=={"schema","context","results","activation"}
            and type(value["schema"]) is int and value["schema"]==3 and value["context"]==ctx and value["activation"] is False
            and isinstance(value["results"],dict) and set(value["results"])==set(PLAN)
            and canonical(value)==raw)
    for key in PLAN:verify_result(key,value["results"][key],ctx)
    coherent(value["results"]);return value


def prepare(ctx,approved,execute,journal):
    path=Path(journal);require(not path.exists() and not path.is_symlink())
    state={"schema":3,"context":ctx,"stages":[],"activation":False}
    write(path,state)
    # The second native environment job repeats only the read-only plan
    # and demands exact content equality before any write. A changed
    # revision, binding, release, count or preview cannot advance.
    require(preview(ctx,execute)==approved)
    for key in ("sender-install","edge-stage","verify"):
        row={"stage":key,"status":"intent"}
        state["stages"].append(row);write(path,state)
        # A stable repeated parent plan is not enough: the child's FIRST
        # stopped boundary must match it before it can submit the exact PUT.
        if key=="sender-install":
            planned=approved["results"]["sender-preview"]
            receipt=verify_result(key,execute(key,planned["optionalPreprocessQueue"],planned["change"],planned["currentModel"],planned["currentFingerprint"]),ctx)
        else:receipt=verify_result(key,execute(key),ctx)
        if key=="sender-install":
            require(receipt["destinationCount"]==approved["results"]["sender-preview"]["destinationCount"]
                    and receipt["sourceProfiles"]==approved["results"]["sender-preview"]["sourceProfiles"]
                    and receipt["optionalPreprocessQueue"]==approved["results"]["sender-preview"]["optionalPreprocessQueue"]
                    and receipt["change"]==approved["results"]["sender-preview"]["change"]
                    and receipt["currentModel"]==approved["results"]["sender-preview"]["currentModel"]
                    and receipt["currentFingerprint"]==approved["results"]["sender-preview"]["currentFingerprint"])
        elif key=="edge-stage":
            planned=approved["results"]["edge-preview"]
            require(receipt["handoffDigest"]==planned["handoffDigest"] and receipt["profileCount"]==planned["profileCount"])
        else:require(receipt==approved["results"]["verify"])
        row.update(status="verified",receipt=receipt);write(path,state)
    return state


def main():
    env=os.environ
    require(env["GITHUB_REPOSITORY"]=="niobium-nz/intelliman" and env["GITHUB_REF"]=="refs/heads/main"
            and env["GITHUB_REF_PROTECTED"]=="true" and env["GITHUB_EVENT_NAME"]=="workflow_dispatch"
            and env["GITHUB_RUN_ATTEMPT"]=="1")
    pin=publication((ROOT/"catalog-release.json").read_bytes())
    ctx=context(env["STAGE"],env["PREPARED_REVISION"],env["GITHUB_SHA"],pin["image"],int(env["GITHUB_RUN_ID"]))
    if env["PHASE"]=="plan":
        require(env["REQUEST_OPERATION"] in ("preview","prepare-stopped"))
        path=Path(env["RUNNER_TEMP"])/"stopped-routing-plan.json"
        require(not path.exists());result=preview(ctx,run_native);write(path,result)
        with open(env["GITHUB_OUTPUT"],"a",encoding="ascii") as out:
            out.write("sha256="+hashlib.sha256(path.read_bytes()).hexdigest()+"\n")
    else:
        require(env["PHASE"]=="prepare" and env["REQUEST_OPERATION"]=="prepare-stopped")
        plan_path=Path(env["RUNNER_TEMP"])/"stopped-routing-approved"/"stopped-routing-plan.json"
        with plan_path.open("rb") as stream:raw=stream.read(MAX+1)
        plan=read_plan(raw,env["APPROVED_PLAN_SHA256"],ctx)
        result=prepare(ctx,plan,run_native,Path(env["RUNNER_TEMP"])/"stopped-routing-preparation.json")
    print(json.dumps(result,sort_keys=True))


if __name__=="__main__":
    try:main()
    except (KeyError,ValueError,TypeError,AttributeError,OSError,RuntimeError,subprocess.SubprocessError):
        sys.exit("STOP - exact stopped routing preview/preparation unconfirmed. Inspect the original run and existing private custody; do not repeat an uncertain write.")
