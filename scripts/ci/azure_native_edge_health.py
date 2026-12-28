"""Protected cloud request and bounded readback for native TEST health."""
import ast
from datetime import datetime, timezone
import http.client
import json
import os
import re
import subprocess
import sys
import time

import azure_test as azure
from azure_onboarding_window import require_scope
from edge_control import Mailbox, checked_controller, make_request, read_receipt, stamp
from package_native_health import FILES, MAX_FILE, MAX_TOTAL, canonical, digest
from prepared_routing import require


def checked_context(env):
    require(env["GITHUB_REPOSITORY"] == "niobium-nz/intelliman" and env["GITHUB_REF"] == "refs/heads/main"
            and env["GITHUB_REF_PROTECTED"] == "true"
            and env["GITHUB_EVENT_NAME"] in ("workflow_dispatch", "schedule") and env["GITHUB_RUN_ATTEMPT"] == "1")
    return "TEST"  # no caller-supplied environment or operation


PACKAGE_DEFINITION="scripts/ci/package_native_health.py"


def historical_files(raw):
    """Read only the exact ancestor's literal package declaration as data.

    A newer requester must not assume that an older installed controller had
    the newer file set. The historical list must remain a literal unique
    subset of the reviewed current source allowlist, including its own
    packaging declaration. No historical Python code is imported/executed,
    and no path outside this allowlist is read.
    """
    require(isinstance(raw,bytes) and 0<len(raw)<=MAX_FILE)
    try:
        module=ast.parse(raw.decode("utf-8"))
        declarations=[node for node in module.body if isinstance(node,ast.Assign)
                      and len(node.targets)==1 and isinstance(node.targets[0],ast.Name)
                      and node.targets[0].id=="FILES"]
        stores=[node for node in ast.walk(module) if isinstance(node,ast.Name)
                and node.id=="FILES" and isinstance(node.ctx,ast.Store)]
        require(len(declarations)==1 and len(stores)==1)
        files=ast.literal_eval(declarations[0].value)
    except (ValueError,TypeError,SyntaxError,UnicodeError,RecursionError):
        raise ValueError("Historical controller package declaration is not verified.") from None
    require(type(files) is tuple and 0<len(files)<=len(FILES)
            and all(type(name) is str and name in FILES for name in files)
            and len(set(files))==len(files) and PACKAGE_DEFINITION in files)
    return files


def verify_controller(reply, requester, ancestor, read):
    """Rebuild the canonical public manifest from exact immutable Git blobs.

    Schema 1 still proves an actual read-only health observation, but provides
    no installed controller identity. Schema 2 must independently match the
    exact main-ancestor source; a claimed/requested SHA is never enough.
    Historical code is read as data, never checked out or executed.
    """
    require(isinstance(requester,str) and re.fullmatch(r"[a-f0-9]{40}",requester)
            and reply["source"]==requester)
    controller=reply.get("controller")
    if controller is None:
        require(reply["schema"]==1)
        return {"sourceVerified":False,"reason":"legacy-receipt"}
    require(reply["schema"]==2)
    checked_controller(controller,"TEST")
    source=controller["source"];require(ancestor(source,requester))
    package_source=read(source,PACKAGE_DEFINITION)
    allowed=historical_files(package_source)
    files={};total=0
    for name in allowed:
        body=package_source if name==PACKAGE_DEFINITION else read(source,name)
        require(isinstance(body,bytes) and 0<len(body)<=MAX_FILE)
        total+=len(body);require(total<=MAX_TOTAL)
        files[name]={"length":len(body),"sha256":digest(body)}
    manifest=canonical({"schema":1,"source":source,"files":files})
    require(total+len(manifest)<=MAX_TOTAL and digest(manifest)==controller["manifestSha256"]
            and controller["filesVerified"]==len(allowed)+1)
    return {**controller,"sourceVerified":True}


def ancestor(source,requester):
    return subprocess.run(["git","merge-base","--is-ancestor",source,requester],
                          stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL,timeout=10,check=False).returncode==0


def git_blob(source,name):
    require(name in FILES and re.fullmatch(r"[a-f0-9]{40}",source))
    ref=source+":"+name
    size=subprocess.run(["git","cat-file","-s",ref],stdin=subprocess.DEVNULL,
                        capture_output=True,check=True,timeout=15).stdout.strip()
    require(re.fullmatch(rb"[1-9][0-9]{0,5}",size) and int(size)<=MAX_FILE)
    body=subprocess.run(["git","cat-file","blob",ref],stdin=subprocess.DEVNULL,
                        capture_output=True,check=True,timeout=15).stdout
    require(len(body)==int(size))
    return body


def wait_for_receipt(store, request, started_utc, started_monotonic):
    """Only count a completed read inside the original request window."""
    expires = stamp(request["expiresUtc"])
    deadline = started_monotonic + (expires - started_utc).total_seconds()

    def remaining():
        # A clock correction must not extend the original wait.
        return min((expires - datetime.now(timezone.utc)).total_seconds(), deadline - time.monotonic())

    while remaining() > 0:
        result = store.get_receipt(request)
        seconds = remaining()
        if seconds <= 0:
            break
        if result is not None:
            return result
        # Keep the normal cadence but leave time to check the final five seconds.
        delay = min(30, seconds - 5) if seconds > 5 else min(1, seconds)
        time.sleep(delay)
    return None


def main():
    stage = checked_context(os.environ)
    require_scope(stage)
    token = azure.az("account", "get-access-token", "--resource", "https://storage.azure.com/",
                     "--subscription", os.environ["EXPECTED_SUBSCRIPTION"], "--query", "accessToken")
    store = Mailbox(stage, token)
    started = time.monotonic()
    now = datetime.now(timezone.utc)
    request = store.publish(make_request(stage, os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_SHA"], now), now)
    def report(value):
        public = json.dumps(value, sort_keys=True)
        print(public, flush=True)
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
            stream.write("\n~~~json\n" + public + "\n~~~\n")
    report({"environment": stage, "requestId": request["requestId"], "expiresUtc": request["expiresUtc"],
            "requestVerified": True, "nativeReceipt": "pending", "activation": False})
    # Host polls five-minute cadence while stopped, avoiding a Mac or inbound
    # connection. If it is disconnected there is no inference of a healthy zero.
    result = wait_for_receipt(store, request, now, started)
    if result is not None:
        reply = read_receipt(result, request)
        custody = verify_controller(reply, os.environ["GITHUB_SHA"], ancestor, git_blob)
        report({"environment": stage, "requestId": request["requestId"], "nativeReceipt": "verified",
                "host": reply["health"], "observedUtc": reply["observedUtc"],
                "controller": custody, "activation": False})
        return
    report({"environment":stage, "requestId":request["requestId"], "nativeReceipt":"not-reported-before-expiry",
            "activation":False})
    sys.exit(2)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, KeyError, TypeError, OSError, http.client.HTTPException, subprocess.SubprocessError):
        sys.exit("STOP - private native TEST health request or receipt unconfirmed. No native process start or other action inferred.")
