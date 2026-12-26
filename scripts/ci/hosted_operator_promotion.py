"""Orchestrate one already-pinned hosted operator release, not publication.

The parent performs only fixed same-repository dispatch/receipt checks.
Existing child TEST/PROD environment identities and native review gates
remain the sole Azure mutating boundaries. No account, recipient, route,
free-form command or public image release is accepted.
"""
import hashlib
import io
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import zipfile

from checked_release_pin import Native as CheckedRelease,choose
from prepared_routing import unique
from release_receipt import checked_ci_reference
from ci_checked_image_receipt import qualify

REPO="niobium-nz/intelliman"
API_VERSION="2026-03-10"
MAX=4*1024*1024
OPERATIONS=("preview-test","test-install-and-verify","promote-stopped-prod","preview-prod")
INSTALL="install-hosted-operator.yml"
WINDOW="onboarding-operator-window.yml"
STAGES={
 "test-preview":(INSTALL,"test","preview"),
 "test-install":(INSTALL,"test","install"),
 "test-groups":(WINDOW,"test","verify-linked-test-groups"),
 "test-groups-stopped":(WINDOW,"test","inspect-stopped"),
 "test-linked":(WINDOW,"test","verify-linked-test"),
 "test-stopped":(WINDOW,"test","inspect-stopped"),
 "prod-preview":(INSTALL,"prod","preview"),
 "prod-install":(INSTALL,"prod","install"),
 "prod-stopped":(WINDOW,"prod","inspect-stopped"),
}
LEGACY_TEST=("test-preview","test-install","test-groups","test-linked","test-stopped")
TEST=("test-preview","test-install","test-groups","test-groups-stopped","test-linked","test-stopped")
SEQUENCES={"preview-test":("test-preview",),"preview-prod":("prod-preview",),
           "test-install-and-verify":TEST,"promote-stopped-prod":TEST+("prod-preview","prod-install","prod-stopped")}
LEGACY_SEQUENCES={**SEQUENCES,"test-install-and-verify":LEGACY_TEST,
                  "promote-stopped-prod":LEGACY_TEST+("prod-preview","prod-install","prod-stopped")}
FAILURE_INSPECTION={"test-groups":"test-groups-stopped","test-linked":"test-stopped"}
TERMINAL_FAILURES=frozenset(("failure","cancelled","skipped","timed_out","action_required","neutral","stale","startup_failure"))
SHA=re.compile(r"[a-f0-9]{40}")
IMAGE=re.compile(r"docker\.io/niobiumnz/intelliman@sha256:[a-f0-9]{64}")


def require(ok):
    if not ok:raise ValueError("Exact stopped operator promotion evidence unconfirmed.")


def sha(value):
    require(isinstance(value,str) and SHA.fullmatch(value));return value


def run_id(value):
    require(type(value) is int and 0<value<10**18);return value


def checked_record(value):
    require(isinstance(value,dict) and set(value)=={"source","run","attempt","image","image_id"}
            and isinstance(value["image"],str) and IMAGE.fullmatch(value["image"])
            and isinstance(value["image_id"],str) and re.fullmatch(r"sha256:[a-f0-9]{64}",value["image_id"])
            and type(value["attempt"]) is int and value["attempt"]==1)
    sha(value["source"]);run_id(value["run"]);return value


def child_spec(key,source):
    require(key in STAGES);source=sha(source)
    workflow,stage,operation=STAGES[key]
    values={"target_environment":stage,"operation":operation,"expected_source":source}
    if workflow==WINDOW:values["window_minutes"]="30"
    return {"workflow":workflow,"path":".github/workflows/"+workflow,"inputs":values,
            "title":f"Hosted operator installation ({stage} / {operation})" if workflow==INSTALL else f"Onboarding operator ({stage} / {operation})",
            "job":"Install or verify exact stopped hosted operator" if workflow==INSTALL else "Manage only the same-environment authenticated operator window",
            "steps":("Verify existing checked public image and one-time identity configuration","Apply only exact stopped operator upgrade") if workflow==INSTALL
                      else ("Confirm exact source and installed hosted-operator inputs","Inspect or manage the exact operator window")}


def exact_dispatch(value):
    require(isinstance(value,dict) and set(value)=={"workflow_run_id","run_url","html_url"})
    i=run_id(value["workflow_run_id"])
    require(value["run_url"]==f"https://api.github.com/repos/{REPO}/actions/runs/{i}"
            and value["html_url"]==f"https://github.com/{REPO}/actions/runs/{i}")
    return i


CHILD_REASONS=frozenset((
    "run-response-shape","run-repository","run-id-source-branch","run-workflow-event","run-attempt",
    "run-title","run-status","run-conclusion","run-not-success","job-response-shape","job-inventory",
    "job-name","job-run-source-attempt","job-status","job-step-inventory","job-step-conclusion","read-body-size",
    "read-http-status"))


class ChildEvidenceError(ValueError):
    """Fixed redacted reason for a failed exact child evidence check."""
    @property
    def public_reason(self):
        reason=str(self)
        return reason if reason in CHILD_REASONS or re.fullmatch(r"read-http-[1-5][0-9]{2}",reason) else "unclassified"


def evidence(ok, reason):
    if not ok:
        raise ChildEvidenceError(reason)


def checked_run(data,i,source,spec,*,allow_title_pending=False):
    evidence(isinstance(data,dict),"run-response-shape")
    repos=[data.get("repository"),data.get("head_repository")]
    evidence(all(isinstance(r,dict) and r.get("full_name")==REPO and type(r.get("id")) is int and r["id"]>0 for r in repos)
             and repos[0]["id"]==repos[1]["id"],"run-repository")
    evidence(type(data.get("id")) is int and data["id"]==i and data.get("head_sha")==source and data.get("head_branch")=="main","run-id-source-branch")
    evidence(data.get("path")==spec["path"] and data.get("event")=="workflow_dispatch","run-workflow-event")
    evidence(type(data.get("run_attempt")) is int and data["run_attempt"]==1,"run-attempt")
    evidence(data.get("status") in ("queued","in_progress","waiting","pending","requested","completed"),"run-status")
    if data.get("display_title")!=spec["title"]:
        if allow_title_pending and data["status"]!="completed":
            # Native run 51898287101 initially had an unconfirmed title, then
            # exact verified terminal metadata. Only an already exact,
            # nonterminal child may have its metadata re-read. Never admit
            # that response or dispatch another action before exact title.
            raise ChildTitlePending("Exact child title not yet verified.")
        raise ChildEvidenceError("run-title")
    if data["status"]=="completed":
        evidence(isinstance(data.get("conclusion"),str),"run-conclusion")
    return data


def checked_job(data,i,source,spec):
    evidence(isinstance(data,dict),"job-response-shape")
    rows=data.get("jobs")
    evidence(isinstance(rows,list) and all(isinstance(row,dict) for row in rows)
             and type(data.get("total_count")) is int and 0<len(rows)==data["total_count"]<=10,"job-inventory")
    exact=[r for r in rows if r.get("name")==spec["job"]]
    evidence(len(exact)==1,"job-name")
    j=exact[0]
    evidence(j.get("head_sha")==source and j.get("run_id")==i and j.get("run_attempt")==1,"job-run-source-attempt")
    evidence(j.get("status")=="completed" and j.get("conclusion")=="success","job-status")
    steps=j.get("steps")
    evidence(isinstance(steps,list) and all(isinstance(step,dict) for step in steps),"job-step-inventory")
    for step in spec["steps"]:
        entries=[s for s in steps if s.get("name")==step]
        evidence(len(entries)==1 and entries[0].get("conclusion")=="success","job-step-conclusion")
    return run_id(j["id"])


class TemporaryRead(RuntimeError):
    """Only GET polling may repeat after this temporary response."""


class ChildTitlePending(TemporaryRead):
    """The exact already-returned in-flight run's title is not yet verified."""


class GitHub:
    def __init__(self,token,connect=http.client.HTTPSConnection):
        require(isinstance(token,str) and bool(token));self.token=token;self.connect=connect

    def call(self,method,path,body=None):
        require(method in ("GET","POST") and path.startswith("/repos/"+REPO+"/"))
        if method=="POST":
            require(isinstance(body,dict) and set(body)=={"ref","inputs"} and body["ref"]=="main"
                    and isinstance(body["inputs"],dict))
            candidate_source=sha(body["inputs"].get("expected_source"))
            require(any(path=="/repos/"+REPO+"/actions/workflows/"+spec["workflow"]+"/dispatches" and body["inputs"]==spec["inputs"]
                        for key in STAGES if (spec:=child_spec(key,candidate_source))))
        else:require(body is None)
        headers={"Authorization":"Bearer "+self.token,"Accept":"application/vnd.github+json",
                 "X-GitHub-Api-Version":API_VERSION,"User-Agent":"Intelliman-checked-operator-promotion"}
        payload=None
        if body is not None:
            headers["Content-Type"]="application/json";payload=json.dumps(body,separators=(",",":")).encode()
        conn=self.connect("api.github.com",timeout=30)
        try:
            conn.request(method,path,payload,headers)
            with conn.getresponse() as response:
                raw=response.read(MAX+1)
                if method=="GET" and response.status in (404,429,502,503,504):raise TemporaryRead("Temporary GitHub read status.")
                # Status is a numeric protocol observation, not provider body
                # content. No exception text, headers, credentials, or URLs
                # supplied by the response enter public diagnostics.
                if method=="GET" and response.status!=200:
                    raise ChildEvidenceError("read-http-" + str(response.status) if type(response.status) is int
                                             and 100<=response.status<=599 else "read-http-status")
                if method=="GET":
                    evidence(0<len(raw)<=MAX,"read-body-size")
                else:
                    require(0<len(raw)<=MAX and response.status==200)
                return json.loads(raw,object_pairs_hook=unique)
        except (OSError,http.client.HTTPException) as error:
            if method=="GET":raise TemporaryRead("Temporary read transport unavailable.") from error
            raise RuntimeError("Exact GitHub workflow response unconfirmed.") from error
        finally:conn.close()

    def main(self):return sha(self.call("GET","/repos/"+REPO+"/git/ref/heads/main")["object"]["sha"])

    def dispatch(self,key,source):
        s=child_spec(key,source)
        # GitHub REST 2026-03-10 returns the exact newly dispatched run ID.
        # Older/no-ID or lost responses fail closed; never dispatch again
        # to guess a latest run or bypass an uncertainty.
        return exact_dispatch(self.call("POST","/repos/"+REPO+"/actions/workflows/"+s["workflow"]+"/dispatches",
                                        {"ref":"main","inputs":s["inputs"]}))

    def run(self,i):return self.call("GET",f"/repos/{REPO}/actions/runs/{run_id(i)}/attempts/1")
    def jobs(self,i):return self.call("GET",f"/repos/{REPO}/actions/runs/{run_id(i)}/attempts/1/jobs?per_page=10")


class Checkpoint:
    def __init__(self,path,parent,source,operation,record,ci):
        self.path=Path(path);require(not self.path.exists() and not self.path.is_symlink())
        self.data={"schema":2,"parentRun":run_id(parent),"source":sha(source),"operation":operation,
                   "record":checked_record(record),"checkedCi":checked_ci_reference(ci,source),
                   "stages":[],"activation":False,"publicationRequested":False}
        require(operation in SEQUENCES)
        self.write()

    def write(self):
        raw=(json.dumps(self.data,sort_keys=True,indent=2)+"\n").encode()
        require(len(raw)<=64*1024)
        tmp=self.path.with_suffix(".next")
        require(not tmp.exists() and not tmp.is_symlink())
        with tmp.open("xb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(tmp,self.path)
        fd=os.open(self.path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)

    def intent(self,key):
        stages=self.data["stages"]
        # A completed failing TEST window licenses exactly one independent
        # read-only stopped inspection; never another QA window or PROD.
        all_verified=all(x["status"]=="verified" for x in stages)
        failure_tail=(bool(stages) and stages[-1]["status"]=="terminal-failed"
                      and FAILURE_INSPECTION.get(stages[-1]["stage"])==key
                      and all(x["status"]=="verified" for x in stages[:-1]))
        require(len(stages)<len(SEQUENCES[self.data["operation"]])
                and SEQUENCES[self.data["operation"]][len(stages)]==key
                and (all_verified or failure_tail))
        self.data["stages"].append({"stage":key,"status":"dispatch-intent","run":None})
        self.write()

    def dispatched(self,key,i):
        s=self.data["stages"][-1];require(s=={"stage":key,"status":"dispatch-intent","run":None})
        s.update(status="submitted",run=run_id(i));self.write()

    def verified(self,key,i,job):
        s=self.data["stages"][-1];require(s=={"stage":key,"status":"submitted","run":i})
        s.update(status="verified",job=run_id(job));self.write()

    def terminal_failure(self,key,i,conclusion):
        s=self.data["stages"][-1]
        require(s=={"stage":key,"status":"submitted","run":i} and key in FAILURE_INSPECTION
                and conclusion in TERMINAL_FAILURES)
        s.update(status="terminal-failed",conclusion=conclusion);self.write()


def orchestrate(api,check,*,now=time.monotonic,sleep=time.sleep,report=lambda _:None):
    source,operation=check.data["source"],check.data["operation"]
    # A parent cannot resume by dispatching again after a partial checkpoint.
    require(not check.data["stages"])
    total_deadline=now()+150*60
    failed_window=None
    for key in SEQUENCES[operation]:
        if failed_window is not None:
            require(key==FAILURE_INSPECTION[failed_window])
        require(api.main()==source and now()<total_deadline)
        spec=child_spec(key,source)
        check.intent(key);report({"stage":key,"status":"dispatch-intent","source":source})
        i=api.dispatch(key,source)
        check.dispatched(key,i)
        report({"stage":key,"status":"submitted","run":i,"url":f"https://github.com/{REPO}/actions/runs/{i}"})
        # The PROD jobs can wait on their own native independent review.
        # A bounded parent timeout leaves the exact known child run intact.
        deadline=min(total_deadline,now()+(60 if key.startswith("prod-") else 45)*60)
        # Title visibility has a separate small bound, not the full native
        # PROD approval/window budget. No retry of dispatch or mismatched
        # identity/source/attempt/workflow/status, even during this period.
        title_deadline=min(deadline,now()+120)
        while now()<deadline:
            phase="child-run-read"
            try:
                raw=api.run(i)
                phase="child-run-evidence"
                data=checked_run(raw,i,source,spec,allow_title_pending=now()<title_deadline)
                if data["status"]=="completed":
                    if key in FAILURE_INSPECTION and data["conclusion"] in TERMINAL_FAILURES:
                        check.terminal_failure(key,i,data["conclusion"])
                        failed_window=key
                        report({"stage":key,"status":"terminal-failed","run":i,
                                "conclusion":data["conclusion"],"independentStopRequired":True})
                        break
                    if data["conclusion"]!="success":
                        # Distinguish a known terminal failure without copying
                        # an arbitrary conclusion string into public diagnostics.
                        report({"stage":key,"status":"child-terminal-not-success","run":i,
                                "conclusion":data["conclusion"] if data["conclusion"] in TERMINAL_FAILURES else "unrecognized"})
                        raise ChildEvidenceError("run-not-success")
                    phase="child-job-read"
                    raw=api.jobs(i)
                    phase="child-job-evidence"
                    job=checked_job(raw,i,source,spec)
                    phase="child-checkpoint"
                    check.verified(key,i,job);report({"stage":key,"status":"verified","run":i,"job":job})
                    break
            except ChildTitlePending:
                report({"stage":key,"status":"child-title-unconfirmed-polling","run":i})
            except TemporaryRead:
                # Read-only eventual visibility of this exact returned run
                # may be retried. Never resubmit the POST.
                pass
            except ChildEvidenceError as error:
                report({"stage":key,"status":"child-evidence-unconfirmed","run":i,
                        "phase":phase,"reason":error.public_reason})
                raise
            except (ValueError,TypeError,KeyError,AttributeError,OSError,RuntimeError):
                report({"stage":key,"status":"child-evidence-unconfirmed","run":i,"phase":phase})
                raise
            sleep(30)
        else:
            report({"stage":key,"status":"child-observation-deadline","run":i})
            raise RuntimeError("Exact child workflow still unconfirmed. Inspect the recorded run; never redispatch it.")
        require(api.main()==source)
        if failed_window is not None and key==FAILURE_INSPECTION[failed_window]:
            report({"status":"test-window-failed-stopped-inspection-verified",
                    "failedStage":failed_window,"furtherActivation":False})
            raise ValueError("TEST acceptance failed; independent stopped verification succeeded. No further stage dispatched.")
    return check.data


def original_parent(data,i):
    repos=[data.get("repository"),data.get("head_repository")]
    require(all(isinstance(r,dict) and r.get("full_name")==REPO and type(r.get("id")) is int and r["id"]>0 for r in repos)
            and repos[0]["id"]==repos[1]["id"] and data.get("id")==i and data.get("head_branch")=="main"
            and data.get("path")==".github/workflows/promote-stopped-hosted-operator.yml"
            and type(data.get("run_attempt")) is int and data["run_attempt"]==1 and data.get("event")=="workflow_dispatch" and data.get("status")=="completed"
            and data.get("conclusion") in ("success","failure","cancelled","timed_out"))
    title=data["display_title"];choices=[x for x in OPERATIONS if title==f"Hosted operator promotion ({x})"]
    require(len(choices)==1)
    return sha(data["head_sha"]),choices[0]


def checkpoint_archive(raw,artifact,parent,source,operation):
    require(isinstance(raw,bytes) and len(raw)==artifact["size_in_bytes"]<=128*1024
            and "sha256:"+hashlib.sha256(raw).hexdigest()==artifact["digest"])
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        require(z.namelist()==["operator-promotion-checkpoint.json"]
                and 0<z.infolist()[0].file_size<=64*1024)
        value=json.loads(z.read("operator-promotion-checkpoint.json"),object_pairs_hook=unique)
    require(isinstance(value,dict) and set(value)=={"schema","parentRun","source","operation","record","checkedCi","stages","activation","publicationRequested"}
            and type(value["schema"]) is int and value["schema"] in (1,2) and value["parentRun"]==parent
            and value["source"]==source and value["operation"]==operation
            and value["activation"] is False and value["publicationRequested"] is False)
    checked_record(value["record"]);checked_ci_reference(value["checkedCi"],source);steps=value["stages"]
    modern=value["schema"]==2
    seq=(SEQUENCES if modern else LEGACY_SEQUENCES)[operation]
    require(isinstance(steps,list) and len(steps)<=len(seq))
    seen=set();failure_stage=None
    for index,row in enumerate(steps):
        statuses=("dispatch-intent","submitted","verified","terminal-failed") if modern else ("dispatch-intent","submitted","verified")
        require(isinstance(row,dict) and row.get("stage")==seq[index] and row.get("status") in statuses)
        status=row["status"]
        if failure_stage is not None:
            require(row["stage"]==FAILURE_INSPECTION[failure_stage] and index==len(steps)-1 and status!="terminal-failed")
        require(index==len(steps)-1 or status in ("verified","terminal-failed"))
        if status=="dispatch-intent":require(set(row)=={"stage","status","run"} and row["run"] is None)
        else:
            child=run_id(row["run"]);require(child not in seen);seen.add(child)
            if status=="verified":
                require(set(row)=={"stage","status","run","job"});run_id(row["job"])
            elif status=="terminal-failed":
                require(set(row)=={"stage","status","run","conclusion"} and row["stage"] in FAILURE_INSPECTION
                        and row["conclusion"] in TERMINAL_FAILURES and failure_stage is None)
                failure_stage=row["stage"]
            else:require(set(row)=={"stage","status","run"})
    return value


def read_archive(artifact):
    r=subprocess.run(["gh","api",f"/repos/{REPO}/actions/artifacts/{run_id(artifact)}/zip"],stdin=subprocess.DEVNULL,
                     capture_output=True,check=False,timeout=35)
    require(r.returncode==0 and 0<len(r.stdout)<=128*1024)
    return r.stdout


def prior_test_boundary(recorded, observations, original_conclusion):
    """Classify only the independently reopened original parent checkpoint.

    This describes historical child evidence, not current cloud state, a
    release-compatibility determination, or authorization to dispatch again.
    """
    expected=TEST+("prod-preview",)
    if (recorded["schema"]!=2 or recorded["operation"]!="promote-stopped-prod"
        or original_conclusion!="failure" or len(recorded["stages"])!=len(expected)
        or len(observations)!=len(expected)):
        return "not-established"
    for index,(stage,observed,key) in enumerate(zip(recorded["stages"],observations,expected,strict=True)):
        if stage["stage"]!=key or observed["stage"]!=key or stage["run"]!=observed.get("run"):
            return "not-established"
        if index<len(TEST):
            if (stage["status"]!="verified" or observed["status"]!="completed"
                or observed.get("conclusion")!="success" or observed.get("job")!=stage["job"]):
                return "not-established"
        elif (stage["status"]!="submitted" or observed["status"]!="completed"
              or observed.get("conclusion")!="failure"):
            return "not-established"
    # A read-only PROD preview terminated unsuccessfully, after all six TEST
    # checkpoints independently reopened. No PROD install intent is recorded
    # in this parent. This does not exclude an unrelated later run.
    return "test-verified-prod-preview-failed-no-parent-install-intent"


def inspect_original(api,parent,archive=read_archive):
    parent=run_id(parent)
    original=api.run(parent);source,operation=original_parent(original,parent)
    page=api.call("GET",f"/repos/{REPO}/actions/runs/{parent}/artifacts?per_page=10")
    rows=page.get("artifacts")
    require(isinstance(rows,list) and type(page.get("total_count")) is int and len(rows)==page["total_count"]<=10)
    candidate=[r for r in rows if r.get("name")==f"hosted-operator-promotion-{parent}-1"]
    require(len(candidate)==1)
    a=candidate[0];require(a.get("expired") is False and type(a.get("size_in_bytes")) is int
                and 0<a["size_in_bytes"]<=128*1024 and isinstance(a.get("digest"),str)
                and re.fullmatch(r"sha256:[a-f0-9]{64}",a["digest"]))
    recorded=checkpoint_archive(archive(run_id(a["id"])),a,parent,source,operation)
    observations=[]
    for stage in recorded["stages"]:
        if stage["status"]=="dispatch-intent":
            observations.append({"stage":stage["stage"],"status":"unconfirmed-no-returned-run-id"})
            continue
        i=stage["run"];spec=child_spec(stage["stage"],source)
        found=checked_run(api.run(i),i,source,spec)
        observed={"stage":stage["stage"],"run":i,"status":found["status"]}
        if found["status"]=="completed":
            conclusion=found["conclusion"]
            observed["conclusion"]=conclusion if conclusion in TERMINAL_FAILURES or conclusion=="success" else "unrecognized"
            if conclusion=="success":
                observed["job"]=checked_job(api.jobs(i),i,source,spec)
        if stage["status"]=="verified":require(observed.get("job")==stage["job"] and observed.get("conclusion")=="success")
        if stage["status"]=="terminal-failed":require(found["status"]=="completed" and observed.get("conclusion")==stage["conclusion"])
        observations.append(observed)
    return {"parentRun":parent,"source":source,"operation":operation,"originalConclusion":original["conclusion"],
            "observations":observations,"priorTestBoundary":prior_test_boundary(recorded,observations,original["conclusion"]),
            "newDispatch":False,"activation":False,"publicationRequested":False}


def main():
    env=os.environ
    require(env["GITHUB_REPOSITORY"]==REPO and env["GITHUB_REF"]=="refs/heads/main"
            and env["GITHUB_REF_PROTECTED"]=="true" and env["GITHUB_EVENT_NAME"]=="workflow_dispatch"
            and env["GITHUB_RUN_ATTEMPT"]=="1" and env["RUNNER_KIND"]=="github-hosted")
    source=sha(env["GITHUB_SHA"]);operation=env["OPERATION"];require(operation in OPERATIONS+("inspect-origin",))
    actual=subprocess.run(["git","rev-parse","HEAD"],capture_output=True,check=False,timeout=10)
    require(actual.returncode==0 and actual.stdout.decode().strip()==source)
    api=GitHub(env["GH_TOKEN"]);require(api.main()==source)
    if operation=="inspect-origin":
        origin=env["ORIGIN_RUN"]
        require(re.fullmatch(r"[1-9][0-9]{0,17}",origin))
        result=inspect_original(api,int(origin))
        line=json.dumps(result,sort_keys=True);print(line,flush=True)
        with open(env["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as stream:stream.write("\n"+line+"\n")
        return
    require(not env.get("ORIGIN_RUN"))
    # Reuse current verified receipt selection, exact relevant source-tree
    # compatibility and anonymous registry digest checks. This parent never
    # changes a pin or publishes an image; a different available candidate
    # must be authorized/pinned using the existing explicit release flow.
    native=CheckedRelease()
    ci=qualify(native,source)
    plan=choose("optional",source,native)
    require(plan["changed"] is False and plan["base"]==source and api.main()==source)
    record=checked_record(plan["record"])
    path=Path(env["RUNNER_TEMP"])/"operator-promotion-checkpoint.json"
    check=Checkpoint(path,int(env["GITHUB_RUN_ID"]),source,operation,record,ci)
    def report(data):
        line=json.dumps(data,sort_keys=True);print(line,flush=True)
        with open(env["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as stream:stream.write("\n"+line+"\n")
    report({"operation":operation,"source":source,"checkedPinnedImage":record["image"],"checkedCi":ci,"publicationRequested":False})
    report(orchestrate(api,check,report=report))


if __name__=="__main__":
    try:main()
    except (ValueError,TypeError,KeyError,AttributeError,OSError,RuntimeError,zipfile.BadZipFile,subprocess.SubprocessError):
        sys.exit("STOP - exact hosted operator promotion/child receipt unconfirmed. Inspect recorded checkpoint and child run; do not repeat an uncertain dispatch.")
