"""One optional explicit publication -> exact pin handoff, no activation.

Only the protected, first-attempt explicit publication run can dispatch
its fixed same-repo pin workflow. The child waits on the original run's
terminal result and independently checks the bounded origin checkpoint,
exact returned child identity and publication receipt before any pin.
"""
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import sys
import time
import zipfile

from release_receipt import REPOSITORY, WORKFLOW, MAX_ARCHIVE, MAX_RECEIPT, complete_page, digest, identifier, require
from prepared_routing import unique

PIN_PATH=".github/workflows/pin-checked-server-release.yml"
NAME="checked-publication-pin-handoff.json"
HANDOFF_JOB="Submit the explicitly requested exact pin"
API_VERSION="2026-03-10"


def source_sha(value):
    require(isinstance(value,str) and re.fullmatch(r"[a-f0-9]{40}",value));return value


def profile_name(value):
    require(value in ("ordinary","optional"));return value


def run_id(value):
    require(type(value) is int);return identifier(str(value))


def record(parent,source,profile,child=None):
    return {"schema":1,"originRun":run_id(parent),"source":source_sha(source),"profile":profile_name(profile),
            "status":"dispatch-intent" if child is None else "submitted",
            "childRun":None if child is None else run_id(child),"activation":False}


def write_checkpoint(path,value):
    path=Path(path);tmp=path.with_suffix(".next")
    require(not tmp.exists() and not tmp.is_symlink() and not path.is_symlink())
    raw=(json.dumps(value,sort_keys=True,separators=(",",":"))+"\n").encode()
    require(0<len(raw)<=MAX_RECEIPT)
    with tmp.open("xb") as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    os.replace(tmp,path)
    fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)


def exact_dispatch(value):
    require(isinstance(value,dict) and set(value)=={"workflow_run_id","run_url","html_url"})
    child=run_id(value["workflow_run_id"])
    require(value["run_url"]==f"https://api.github.com/repos/{REPOSITORY}/actions/runs/{child}"
            and value["html_url"]==f"https://github.com/{REPOSITORY}/actions/runs/{child}")
    return child


class Dispatch:
    def __init__(self,token,connect=http.client.HTTPSConnection):
        require(isinstance(token,str) and bool(token));self.token=token;self.connect=connect

    def pin(self,parent,source,profile):
        value=record(parent,source,profile)
        path=f"/repos/{REPOSITORY}/actions/workflows/pin-checked-server-release.yml/dispatches"
        body=json.dumps({"ref":"main","inputs":{"profile":value["profile"],"operation":"pin",
                   "origin_run":str(value["originRun"]),"origin_source":value["source"]}},separators=(",",":")).encode()
        conn=self.connect("api.github.com",timeout=30)
        try:
            conn.request("POST",path,body,{"Authorization":"Bearer "+self.token,"Accept":"application/vnd.github+json",
                "Content-Type":"application/json","X-GitHub-Api-Version":API_VERSION,"User-Agent":"Intelliman-exact-pin-handoff"})
            with conn.getresponse() as response:
                raw=response.read(64*1024+1)
                require(response.status==200 and 0<len(raw)<=64*1024)
                return exact_dispatch(json.loads(raw,object_pairs_hook=unique))
        finally:conn.close()


def dispatch_once(api,native,path,parent,source,profile):
    path=Path(path);require(not path.exists() and not path.is_symlink() and native.current_head()==source)
    write_checkpoint(path,record(parent,source,profile))
    # No retry even if the platform accepted the POST but lost the response.
    child=api.pin(parent,source,profile)
    result=record(parent,source,profile,child)
    write_checkpoint(path,result)
    require(native.current_head()==source)
    return result


def parent_status(data,parent,source):
    repo=[data.get(x) for x in ("repository","head_repository")]
    require(all(isinstance(x,dict) and x.get("full_name")==REPOSITORY and type(x.get("id")) is int and x["id"]>0 for x in repo)
            and repo[0]["id"]==repo[1]["id"] and type(data.get("id")) is int and data["id"]==parent
            and data.get("path")==WORKFLOW and data.get("head_sha")==source and data.get("head_branch")=="main"
            and data.get("event")=="workflow_dispatch" and type(data.get("run_attempt")) is int and data["run_attempt"]==1
            and data.get("status") in ("queued","in_progress","waiting","pending","requested","completed"))
    if data["status"]=="completed":require(data.get("conclusion")=="success")
    return repo[0]["id"]


def custody(native,parent,source,repo_id):
    base=f"actions/runs/{parent}"
    jobs=[j for j in complete_page(native.api(base+"/attempts/1/jobs?per_page=100"),"jobs") if j.get("name")==HANDOFF_JOB]
    require(len(jobs)==1);j=jobs[0]
    require(j.get("head_sha")==source and j.get("status")=="completed" and j.get("conclusion")=="success"
            and type(j.get("run_id")) is int and j["run_id"]==parent and type(j.get("run_attempt")) is int and j["run_attempt"]==1)
    for name in ("Submit the exact fixed pin workflow once","Retain the originating pin handoff checkpoint"):
        selected=[s for s in j.get("steps",[]) if s.get("name")==name]
        require(len(selected)==1 and selected[0].get("conclusion")=="success")
    artifacts=[a for a in complete_page(native.api(base+"/artifacts?per_page=100"),"artifacts")
               if a.get("name")==f"checked-publication-pin-handoff-{parent}-1"]
    require(len(artifacts)==1);a=artifacts[0];owner=a.get("workflow_run")
    require(a.get("expired") is False and type(a.get("id")) is int and a["id"]>0
            and type(a.get("size_in_bytes")) is int and 0<a["size_in_bytes"]<=MAX_ARCHIVE
            and isinstance(owner,dict) and type(owner.get("id")) is int and owner["id"]==parent
            and owner.get("head_sha")==source and owner.get("head_branch")=="main"
            and type(owner.get("repository_id")) is int and owner["repository_id"]==repo_id
            and type(owner.get("head_repository_id")) is int and owner["head_repository_id"]==repo_id)
    return a


def reopen(raw,artifact,parent,source,profile,child):
    require(isinstance(raw,bytes) and len(raw)==artifact["size_in_bytes"]<=MAX_ARCHIVE
            and digest(artifact["digest"])=="sha256:"+hashlib.sha256(raw).hexdigest())
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entries=z.infolist();require(len(entries)==1 and entries[0].filename==NAME
            and not entries[0].is_dir() and 0<entries[0].file_size<=MAX_RECEIPT)
        with z.open(entries[0]) as stream:body=stream.read(MAX_RECEIPT+1)
        require(len(body)==entries[0].file_size)
    found=json.loads(body,object_pairs_hook=unique)
    expected=record(parent,source,profile,child)
    require(found==expected and type(found.get("schema")) is int and type(found.get("originRun")) is int
            and type(found.get("childRun")) is int and found.get("activation") is False)
    return found


def verify_bound_origin(native,parent,source,profile,child,*,now=time.monotonic,sleep=time.sleep):
    parent=run_id(parent);child=run_id(child);require(parent!=child)
    require(native.current_head()==source_sha(source))
    deadline=now()+5*60
    while now()<deadline:
        data=native.api(f"actions/runs/{parent}/attempts/1")
        repo_id=parent_status(data,parent,source)
        if data["status"]=="completed":
            a=custody(native,parent,source,repo_id)
            result=reopen(native.api(f"actions/artifacts/{a['id']}/zip",raw=True),a,parent,source,profile,child)
            require(native.current_head()==source)
            return result
        sleep(10)
    raise ValueError("Origin publication terminal result unconfirmed; no pin.")


def main():
    env=os.environ
    require(env["GITHUB_REPOSITORY"]==REPOSITORY and env["GITHUB_REF"]=="refs/heads/main"
            and env["GITHUB_REF_PROTECTED"]=="true" and env["GITHUB_EVENT_NAME"]=="workflow_dispatch"
            and env["GITHUB_RUN_ATTEMPT"]=="1" and env["REQUEST_PIN"]=="true")
    from checked_release_pin import Native,exec_checked
    source=source_sha(env["GITHUB_SHA"])
    require(exec_checked(["git","rev-parse","HEAD"]).decode().strip()==source)
    result=dispatch_once(Dispatch(env["GH_TOKEN"]),Native(),Path(env["RUNNER_TEMP"])/NAME,
                         identifier(env["GITHUB_RUN_ID"]),source,env["PROFILE"])
    print(json.dumps(result,sort_keys=True))
    with open(env["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as output:
        output.write(f"Requested exact pin: https://github.com/{REPOSITORY}/actions/runs/{result['childRun']}. "
                     "The child waits for this publication to finish, then independently verifies and pins. No activation.\n")


if __name__=="__main__":
    try:main()
    except (KeyError,ValueError,TypeError,AttributeError,OSError,RuntimeError,http.client.HTTPException):
        sys.exit("STOP - exact pin submission unconfirmed. Do not repeat publication or dispatch.")
