"""Prepare or privately stage only the exact checked native TEST source package."""
from datetime import datetime,timezone
import http.client
import json
import os
import subprocess
import sys
import time
import zipfile

import azure_test as azure
from azure_onboarding_window import require_scope
from native_health_handoff import REPO, PackageStore, reopen, select, sha, verify_source_files
from package_native_health import require
from native_health_stage_control import StageMailbox,make_request,read_receipt
from edge_control import stamp


def api(path,raw=False):
    result=subprocess.run(["gh","api",f"/repos/{REPO}/"+path],capture_output=True,timeout=50,check=False)
    require(result.returncode==0 and 0<len(result.stdout)<=2*1024*1024)
    return result.stdout if raw else json.loads(result.stdout)


def report(value):
    public=json.dumps(value,sort_keys=True)
    print(public,flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as stream:
        stream.write("\n~~~json\n"+public+"\n~~~\n")


def main():
    require(os.environ["GITHUB_REPOSITORY"]==REPO and os.environ["GITHUB_REF"]=="refs/heads/main"
            and os.environ["GITHUB_REF_PROTECTED"]=="true" and os.environ["GITHUB_RUN_ATTEMPT"]=="1"
            and os.environ["GITHUB_EVENT_NAME"]=="workflow_dispatch" and os.environ["OPERATION"] in ("preview","stage","stage-host"))
    source=sha(os.environ["GITHUB_SHA"])
    result=subprocess.run(["git","rev-parse","HEAD"],capture_output=True,timeout=10,check=False)
    require(result.returncode==0 and result.stdout.decode().strip()==source and api("git/ref/heads/main")["object"]["sha"]==source)
    selected=select(api,source)
    body,receipt=reopen(api(f"actions/artifacts/{selected['artifactId']}/zip",raw=True),selected)
    verify_source_files(api,body,receipt)
    mode=os.environ["PHASE"]
    if mode=="prepare":
        with open(os.environ["GITHUB_OUTPUT"],"a",encoding="ascii") as output:
            for key in ("artifactId","artifactDigest","packageSha256","run"):
                output.write(key+"="+str(receipt[key])+"\n")
        report({**receipt,"privatePackageVerified":False})
    else:
        require(mode=="stage" and os.environ["OPERATION"] in ("stage","stage-host")
                and all(str(receipt[k])==os.environ[env] for k,env in
                    (("artifactId","EXPECTED_ARTIFACT"),("artifactDigest","EXPECTED_ZIP"),
                     ("packageSha256","EXPECTED_PACKAGE"),("run","EXPECTED_RUN"))))
        require(api("git/ref/heads/main")["object"]["sha"]==source)
        require_scope("TEST")
        token=azure.az("account","get-access-token","--resource","https://storage.azure.com/",
                       "--subscription",os.environ["EXPECTED_SUBSCRIPTION"],"--query","accessToken")
        report(PackageStore(token).stage(body,receipt))
        if os.environ["OPERATION"]=="stage-host":
            # A separate, fixed native stage request: controller can write
            # only the checked version directory, not switch current or run it.
            require(api("git/ref/heads/main")["object"]["sha"]==source)
            now=lambda:datetime.now(timezone.utc)
            mailbox=StageMailbox(token);created=now()
            request=mailbox.publish(make_request(os.environ["GITHUB_RUN_ID"],source,receipt["packageSha256"],created),created)
            report({"environment":"TEST","requestId":request["requestId"],"expiresUtc":request["expiresUtc"],
                    "nativeStage":"pending","activation":False})
            while now()<stamp(request["expiresUtc"]):
                reply=mailbox.get_receipt(request)
                if reply is not None:
                    observed=read_receipt(reply,request)
                    report({"environment":"TEST","requestId":request["requestId"],"nativeStage":"verified",
                            "observedUtc":observed["observedUtc"],"result":observed["result"],"activation":False})
                    return
                time.sleep(30)
            report({"environment":"TEST","requestId":request["requestId"],"nativeStage":"not-reported-before-expiry","activation":False})
            sys.exit(2)


if __name__=="__main__":
    try:main()
    except (RuntimeError,ValueError,KeyError,TypeError,OSError,http.client.HTTPException,zipfile.BadZipFile,subprocess.SubprocessError):
        sys.exit("STOP - exact TEST native package handoff unconfirmed. No host process, account or provider operation.")
