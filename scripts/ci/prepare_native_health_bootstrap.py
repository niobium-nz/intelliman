"""Prepare exact public-source-only one-time native TEST bootstrap artifact.

No Azure/cloud data-plane access, private host file, key, account, service
or native process is involved. A prior source is a reviewed main-ancestor
Git commit with its original independently successful hosted package run.
The actual active prior is checked separately on the dedicated native host.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import zipfile

from azure_native_edge_health import ancestor,git_blob
from azure_native_health_handoff import api
from azure_native_health_transition import selected_candidate,fingerprint
from native_health_guardian_bootstrap import historical_files,DEFINITION,make_plan
from native_health_handoff import REPO,PACKAGE,select,sha
from package_native_health import MANIFEST,MAX_TOTAL,MAX_FILE,UNITS,canonical,checked_files,digest,require
from prepared_routing import unique

TOOLKIT=("scripts/ci/native_health_guardian_bootstrap.py","scripts/direct/edge/bootstrap_native_health_guardian.py")


def reopen_historical(blob,selection,definition):
    require(isinstance(blob,bytes) and len(blob)==selection["artifactSize"]<=MAX_TOTAL+65536
            and "sha256:"+digest(blob)==selection["artifactDigest"])
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        require(sorted(z.namelist())==sorted([PACKAGE,"receipt.json","SHA256SUMS"])
                and all(not x.is_dir() and 0<x.file_size<=MAX_TOTAL for x in z.infolist()))
        body=z.read(PACKAGE);receipt=json.loads(z.read("receipt.json"),object_pairs_hook=unique);check=z.read("SHA256SUMS")
    package_digest=digest(body)
    files=historical_files(body,selection["source"],package_digest,definition)
    require(check==(package_digest+"  "+PACKAGE+"\n").encode("ascii")
            and receipt=={"source":selection["source"],"packageSha256":package_digest,"files":len(files)-1,
                          "sourceOnly":True,"nativeInstallation":False,"activation":False})
    return body,files,{**selection,"packageSha256":package_digest,"manifestSha256":digest(files[MANIFEST])}


def extra_blob(source,name):
    require(name in TOOLKIT and re.fullmatch(r"[a-f0-9]{40}",source))
    ref=source+":"+name
    size=subprocess.run(["git","cat-file","-s",ref],stdin=subprocess.DEVNULL,capture_output=True,check=True,timeout=15).stdout.strip()
    require(re.fullmatch(rb"[1-9][0-9]{0,5}",size) and int(size)<=MAX_FILE)
    body=subprocess.run(["git","cat-file","blob",ref],stdin=subprocess.DEVNULL,capture_output=True,check=True,timeout=15).stdout
    require(len(body)==int(size));return body


def historical_candidate(prior,source,*,read_api=api,read=git_blob,is_ancestor=ancestor):
    require(prior!=source and is_ancestor(prior,source))
    selection=select(read_api,prior);definition=read(prior,DEFINITION)
    old,files,receipt=reopen_historical(read_api(f"actions/artifacts/{selection['artifactId']}/zip",raw=True),selection,definition)
    for name,body in files.items():
        if name!=MANIFEST:require(read(prior,name)==body)
    return old,files,receipt,definition


def prepare(directory,run,source,prior,*,history=historical_candidate,candidate_reader=selected_candidate,extras=extra_blob):
    require(isinstance(run,str) and re.fullmatch(r"[1-9][0-9]{0,17}",run))
    sha(source);sha(prior);require(source!=prior)
    directory=Path(directory);require(not directory.exists() and not directory.is_symlink()
                                  and directory.parent.resolve(strict=True)==directory.parent)
    old,old_files,old_receipt,definition=history(prior,source)
    new,new_receipt,new_version=candidate_reader(source)
    require(old_receipt["source"]==prior and new_receipt["source"]==source
            and fingerprint(new,source,new_receipt["packageSha256"])==new_version)
    new_files=checked_files(new,source,new_receipt["packageSha256"])
    prior_version={"source":prior,"packageSha256":old_receipt["packageSha256"],"manifestSha256":old_receipt["manifestSha256"]}
    plan=make_plan(run,prior_version,new_version,old_files,new_files,definition)
    toolkit={"toolkit/"+name:body for name,body in new_files.items()}
    for name in TOOLKIT:toolkit["toolkit/"+name]=extras(source,name)
    selection={"schema":1,"environment":"TEST","run":run,"prior":prior_version,"candidate":new_version,
               "priorDefinitionSha256":digest(definition)}
    data={**toolkit,"bootstrap-input/selection.json":canonical(selection),
          "bootstrap-input/"+prior+".tar.gz":old,"bootstrap-input/"+source+".tar.gz":new,
          "bootstrap-input/prior-definition.py":definition}
    receipt={"scenario":"native-health-guardian-bootstrap","source":source,"prior":prior,"run":run,
             "priorPackageRun":old_receipt["run"],"priorArtifactId":old_receipt["artifactId"],
             "priorArtifactDigest":old_receipt["artifactDigest"],"candidatePackageRun":new_receipt["run"],
             "candidateArtifactId":new_receipt["artifactId"],"candidateArtifactDigest":new_receipt["artifactDigest"],
             "plan":plan,"sourceOnly":True,"nativeInstallation":False,"activation":False}
    data["bootstrap-proof.json"]=canonical(receipt)
    data["SHA256SUMS"]="".join(digest(content)+"  "+name+"\n" for name,content in sorted(data.items())).encode("ascii")
    directory.mkdir(mode=0o700)
    for name,content in sorted(data.items()):
        target=directory/name;target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        require(target.resolve().is_relative_to(directory) and not target.is_symlink())
        with target.open("xb") as stream:stream.write(content)
        target.chmod(0o600)
    require({str(p.relative_to(directory)) for p in directory.rglob("*") if p.is_file()}==set(data)
            and all((directory/name).read_bytes()==content for name,content in data.items()))
    return receipt


def main():
    require(os.environ["GITHUB_REPOSITORY"]==REPO and os.environ["GITHUB_REF"]=="refs/heads/main"
            and os.environ["GITHUB_REF_PROTECTED"]=="true" and os.environ["GITHUB_RUN_ATTEMPT"]=="1"
            and os.environ["GITHUB_EVENT_NAME"]=="workflow_dispatch" and os.environ["RUNNER_KIND"]=="github-hosted")
    source=sha(os.environ["GITHUB_SHA"]);prior=sha(os.environ["PRIOR_SOURCE"])
    actual=subprocess.run(["git","rev-parse","HEAD"],capture_output=True,check=False,timeout=10)
    require(actual.returncode==0 and actual.stdout.decode().strip()==source and api("git/ref/heads/main")["object"]["sha"]==source)
    expected=Path(os.environ["RUNNER_TEMP"]).resolve()/"native-health-bootstrap"
    require(Path(sys.argv[1])==expected)
    receipt=prepare(expected,os.environ["GITHUB_RUN_ID"],source,prior)
    print(json.dumps(receipt,sort_keys=True),flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as out:
        out.write("\n~~~json\n"+json.dumps(receipt,sort_keys=True)+"\n~~~\n")


if __name__=="__main__":
    try:main()
    except (ValueError,TypeError,KeyError,OSError,RuntimeError,zipfile.BadZipFile,subprocess.SubprocessError):
        sys.exit("STOP - exact public source bootstrap package unconfirmed. No native installation or runtime action.")
