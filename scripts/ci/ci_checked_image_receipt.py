"""Qualify automatically checked main images without publishing them.

The CI job exports only the image IDs and checksums of its locally tested
archives. The qualification consumer independently verifies an exact first
attempt, native jobs, artifact origin, complete bounded inventory and bytes.
No archive, registry credential, provider or Azure identity is transferred.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import zipfile

from release_receipt import (REPOSITORY, WORKFLOW, IMAGE, digest, artifact_digest, identifier, complete_page,
                             require, checked_ci_reference, MAX_ARCHIVE, MAX_RECEIPT)
from prepared_routing import unique

VERIFY=".github/workflows/verify.yml"
NAME="Retain checked CI image receipt"
JOBS={
    "Verify Intelliman": ("Check the Linux Server image with external networking disabled", "Hash the tested ordinary archive"),
    "Verify signed optional adapter graph": ("Check the optional Linux image and Direct regression without networking", "Hash the tested optional archive"),
    NAME: ("Compose exact main CI image receipt", "Retain only the checked CI image metadata"),
}


def source_sha(value):
    require(isinstance(value,str) and re.fullmatch(r"[0-9a-f]{40}",value));return value


def checked_digest(value):
    require(isinstance(value,str) and re.fullmatch(r"[0-9a-f]{64}",value));return digest("sha256:"+value)


def create(*,repository,ref,source,event,run,attempt,ordinary,ordinary_archive,optional,optional_archive):
    require(repository==REPOSITORY and ref=="refs/heads/main" and event in ("push","repository_dispatch"))
    require(identifier(attempt)==1)
    return {"schema":1,"repository":repository,"workflow":VERIFY,"source":source_sha(source),
            "event":event,"run":identifier(run),"attempt":1,"profiles":{
                "ordinary":{"image_id":digest(ordinary),"archive_sha256":checked_digest(ordinary_archive)},
                "optional":{"image_id":digest(optional),"archive_sha256":checked_digest(optional_archive)}},
            "publication":False,"activation":False}


def parse(value,*,source,run,event):
    require(isinstance(value,dict) and type(value.get("schema")) is int and value["schema"]==1
            and type(value.get("run")) is int and type(value.get("attempt")) is int)
    profiles=value["profiles"]
    require(isinstance(profiles,dict) and set(profiles)=={"ordinary","optional"})
    for profile in profiles.values():require(isinstance(profile,dict) and set(profile)=={"image_id","archive_sha256"})
    expected=create(repository=REPOSITORY,ref="refs/heads/main",source=source,event=event,run=str(run),attempt="1",
        ordinary=profiles["ordinary"]["image_id"],ordinary_archive=digest(profiles["ordinary"]["archive_sha256"]).removeprefix("sha256:"),
        optional=profiles["optional"]["image_id"],optional_archive=digest(profiles["optional"]["archive_sha256"]).removeprefix("sha256:"))
    require(value==expected and value.get("publication") is False and value.get("activation") is False)
    return expected


def selected(run_record,jobs_page,artifacts_page,*,source,run,event):
    i=identifier(str(run));source=source_sha(source)
    require(event in ("push","repository_dispatch"))
    repos=[run_record.get(k) for k in ("repository","head_repository")]
    require(all(isinstance(v,dict) and v.get("full_name")==REPOSITORY and type(v.get("id")) is int and v["id"]>0 for v in repos)
            and repos[0]["id"]==repos[1]["id"])
    require(type(run_record.get("id")) is int and run_record["id"]==i
            and type(run_record.get("run_attempt")) is int and run_record["run_attempt"]==1
            and run_record.get("head_branch")=="main" and run_record.get("head_sha")==source
            and run_record.get("event")==event and run_record.get("path")==VERIFY
            and run_record.get("status")=="completed" and run_record.get("conclusion")=="success")
    jobs=complete_page(jobs_page,"jobs")
    for name,step_names in JOBS.items():
        matches=[j for j in jobs if j.get("name")==name];require(len(matches)==1);job=matches[0]
        require(job.get("head_sha")==source and type(job.get("run_id")) is int and job["run_id"]==i
                and type(job.get("run_attempt")) is int and job["run_attempt"]==1
                and job.get("status")=="completed" and job.get("conclusion")=="success")
        steps=job.get("steps");require(isinstance(steps,list) and all(isinstance(s,dict) for s in steps))
        for step_name in step_names:
            found=[s for s in steps if s.get("name")==step_name]
            require(len(found)==1 and found[0].get("conclusion")=="success")
    candidates=[a for a in complete_page(artifacts_page,"artifacts") if a.get("name")==f"checked-image-ci-receipt-{source}-1"]
    require(len(candidates)==1);a=candidates[0];custody=a.get("workflow_run");repo_id=repos[0]["id"]
    require(type(a.get("id")) is int and a["id"]>0 and a.get("expired") is False
            and type(a.get("size_in_bytes")) is int and 0<a["size_in_bytes"]<=MAX_ARCHIVE and isinstance(custody,dict)
            and type(custody.get("id")) is int and custody["id"]==i
            and custody.get("head_branch")=="main" and custody.get("head_sha")==source
            and type(custody.get("repository_id")) is int and custody["repository_id"]==repo_id
            and type(custody.get("head_repository_id")) is int and custody["head_repository_id"]==repo_id)
    return {"artifact_id":a["id"],"artifact_digest":digest(a["digest"]),"size":a["size_in_bytes"]}


def extract(body,custody,*,source,run,event):
    require(isinstance(body,bytes) and 0<len(body)==custody["size"]<=MAX_ARCHIVE
            and digest(custody["artifact_digest"])=="sha256:"+hashlib.sha256(body).hexdigest())
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        entries=archive.infolist()
        require(len(entries)==1 and entries[0].filename=="checked-image-ci-receipt.json"
                and not entries[0].is_dir() and 0<entries[0].file_size<=MAX_RECEIPT)
        with archive.open(entries[0]) as stream:raw=stream.read(MAX_RECEIPT+1)
        require(len(raw)==entries[0].file_size)
    result=parse(json.loads(raw,object_pairs_hook=unique),source=source,run=run,event=event)
    return {"source":source,"run":run,"attempt":1,"artifact_id":custody["artifact_id"],
            "artifact_digest":custody["artifact_digest"],"receipt_sha256":"sha256:"+hashlib.sha256(raw).hexdigest(),
            "event":result["event"]}


def qualify(native,source):
    source=source_sha(source);require(native.current_head()==source)
    page=native.api("actions/workflows/verify.yml/runs?branch=main&head_sha="+source+"&status=success&per_page=30")
    rows=complete_page(page,"workflow_runs");require(len(rows)<=30)
    # A rerun result, competing eligible run or stale/fork result cannot
    # silently substitute for the single exact first-attempt main check.
    eligible=[r for r in rows if r.get("event") in ("push","repository_dispatch")
              and r.get("head_sha")==source and r.get("head_branch")=="main"
              and type(r.get("run_attempt")) is int and r["run_attempt"]==1]
    require(len(eligible)==1);entry=eligible[0];run=entry["id"];require(type(run) is int)
    base=f"actions/runs/{identifier(str(run))}"
    custody=selected(native.api(base+"/attempts/1"),native.api(base+"/attempts/1/jobs?per_page=100"),
                     native.api(base+"/artifacts?per_page=100"),source=source,run=run,event=entry["event"])
    result=extract(native.api(f"actions/artifacts/{custody['artifact_id']}/zip",raw=True),custody,
                   source=source,run=run,event=entry["event"])
    require(native.current_head()==source)
    return result



def admit_publication(native,env):
    """Recheck current first-attempt native build custody before registry write.

    Job-level attempt admission is independent of build: GitHub can rerun a
    failed publish job without rerunning its previously successful dependency.
    Refuse before any registry request/credential use or later receipt attempt.
    """
    require(env["GITHUB_REPOSITORY"]==REPOSITORY and env["GITHUB_REF"]=="refs/heads/main"
            and env["GITHUB_REF_PROTECTED"]=="true" and env["GITHUB_EVENT_NAME"]=="workflow_dispatch"
            and env["GITHUB_RUN_ATTEMPT"]=="1")
    source=source_sha(env["GITHUB_SHA"]);run=identifier(env["GITHUB_RUN_ID"])
    require(env["REF"]==f"{IMAGE}:poc-{source}-{run}-1" and env["ADAPTER_PROFILE"] in ("ordinary","optional"))
    archive=identifier(env["ARCHIVE_ID"]);transfer=artifact_digest(env["ARCHIVE_ARTIFACT_DIGEST"])
    require(checked_digest(env["ARCHIVE_SHA256"]) and digest(env["CHECKED_ID"]))
    qualified=checked_ci_reference(json.loads(env["QUALIFYING_CI"],object_pairs_hook=unique),source)
    require(native.current_head()==source)
    base=f"actions/runs/{run}"
    record=native.api(base+"/attempts/1")
    repos=[record.get(k) for k in ("repository","head_repository")]
    require(all(isinstance(r,dict) and r.get("full_name")==REPOSITORY and type(r.get("id")) is int and r["id"]>0 for r in repos)
            and repos[0]["id"]==repos[1]["id"])
    require(type(record.get("id")) is int and record["id"]==run
            and type(record.get("run_attempt")) is int and record["run_attempt"]==1
            and record.get("head_sha")==source and record.get("head_branch")=="main"
            and record.get("event")=="workflow_dispatch" and record.get("path")==WORKFLOW
            and record.get("status")=="in_progress")
    jobs=complete_page(native.api(base+"/attempts/1/jobs?per_page=100"),"jobs")
    builds=[j for j in jobs if j.get("name")=="Build and check all three roles"]
    require(len(builds)==1);build=builds[0]
    require(build.get("head_sha")==source and type(build.get("run_id")) is int and build["run_id"]==run
            and type(build.get("run_attempt")) is int and build["run_attempt"]==1
            and build.get("status")=="completed" and build.get("conclusion")=="success")
    steps=build.get("steps");require(isinstance(steps,list) and all(isinstance(x,dict) for x in steps))
    for name in ("Verify exact successful first-attempt main CI before publication",
                 "Build the release archive and check the exact image",
                 "Hash the exact tested archive before transfer",
                 "Transfer the tested archive only for a public release"):
        matching=[s for s in steps if s.get("name")==name]
        require(len(matching)==1 and matching[0].get("conclusion")=="success")
    artifacts=complete_page(native.api(base+"/artifacts?per_page=100"),"artifacts")
    matches=[a for a in artifacts if a.get("name")=="server-1"]
    require(len(matches)==1);item=matches[0];custody=item.get("workflow_run")
    require(type(item.get("id")) is int and item["id"]==archive and item.get("expired") is False
            and type(item.get("size_in_bytes")) is int and item["size_in_bytes"]>0
            and artifact_digest(item["digest"])==transfer and isinstance(custody,dict)
            and type(custody.get("id")) is int and custody["id"]==run
            and custody.get("head_sha")==source and custody.get("head_branch")=="main"
            and type(custody.get("repository_id")) is int and custody["repository_id"]==repos[0]["id"]
            and type(custody.get("head_repository_id")) is int and custody["head_repository_id"]==repos[0]["id"])
    # Reopen the exact source qualification (small native receipt, not the
    # image archive) and bind to the unchanged build output. No registry I/O.
    require(qualify(native,source)==qualified and native.current_head()==source)
    branch=native.api("branches/main")
    require(branch.get("name")=="main" and branch.get("protected") is True
            and isinstance(branch.get("commit"),dict) and branch["commit"].get("sha")==source)

def main():
    env=os.environ
    require(env["GITHUB_REPOSITORY"]==REPOSITORY and env["GITHUB_REF"]=="refs/heads/main"
            and env["GITHUB_RUN_ATTEMPT"]=="1")
    if sys.argv[1:]==["emit"]:
        # This anonymous-source CI output is metadata only. Protected
        # main is required before any fresh publication or promotion.
        # Old repository-dispatch receipts remain parseable but no fresh
        # receipt is emitted through the retired direct-pin verification lane.
        require(env["GITHUB_EVENT_NAME"]=="push")
        result=create(repository=env["GITHUB_REPOSITORY"],ref=env["GITHUB_REF"],source=env["GITHUB_SHA"],
             event=env["GITHUB_EVENT_NAME"],run=env["GITHUB_RUN_ID"],attempt=env["GITHUB_RUN_ATTEMPT"],
             ordinary=env["ORDINARY_IMAGE"],ordinary_archive=env["ORDINARY_ARCHIVE"],
             optional=env["OPTIONAL_IMAGE"],optional_archive=env["OPTIONAL_ARCHIVE"])
    elif sys.argv[1:]==["qualify"]:
        require(env["GITHUB_EVENT_NAME"]=="workflow_dispatch"
                and env["GITHUB_REF_PROTECTED"]=="true")
        from checked_release_pin import Native,exec_checked
        require(exec_checked(["git","rev-parse","HEAD"]).decode().strip()==env["GITHUB_SHA"])
        result=qualify(Native(),env["GITHUB_SHA"])
    elif sys.argv[1:]==["admit-publication"]:
        from checked_release_pin import Native,exec_checked
        require(exec_checked(["git","rev-parse","HEAD"]).decode().strip()==env["GITHUB_SHA"])
        admit_publication(Native(),env)
        print("Exact first-attempt registry write admission verified.")
        return
    else:raise ValueError("Unknown CI receipt operation.")
    print(json.dumps(result,sort_keys=True,separators=(",",":")))


if __name__=="__main__":
    try:main()
    except (KeyError,ValueError,TypeError,AttributeError,OSError,RuntimeError,zipfile.BadZipFile):
        sys.exit("STOP - exact current main checked CI receipt unavailable. No publication or promotion authorized by this check.")
