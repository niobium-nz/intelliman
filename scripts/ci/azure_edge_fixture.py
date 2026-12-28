"""Protected synthetic TEST fixture with exact interrupted-run custody."""
import http.client
import json
import os
import re
import signal
import subprocess
import sys

import azure_test as azure
from azure_onboarding_window import require_scope
from edge_fixture import FixtureStore, run_fixture, reconcile_fixture
from prepared_routing import require

REPO="niobium-nz/intelliman"
WORKFLOW=".github/workflows/native-test-fixture.yml"


def originating(run):
    require(re.fullmatch(r"[1-9][0-9]{0,17}",run))
    r=subprocess.run(["gh","api",f"/repos/{REPO}/actions/runs/{run}/attempts/1"],capture_output=True,timeout=30,check=False)
    require(r.returncode==0 and 0<len(r.stdout)<=512*1024)
    value=json.loads(r.stdout)
    repos=[value.get("repository",{}),value.get("head_repository",{})]
    require(all(item.get("full_name")==REPO and type(item.get("id")) is int for item in repos)
            and repos[0]["id"]==repos[1]["id"] and value.get("id")==int(run) and value.get("run_attempt")==1
            and value.get("status")=="completed" and value.get("conclusion") in ("success","failure","cancelled","timed_out")
            and value.get("head_branch")=="main" and value.get("event")=="workflow_dispatch" and value.get("path")==WORKFLOW
            and value.get("display_title") in ("TEST fixture (edge-handoff-storage / run)",
                                               "TEST fixture (edge-handoff-storage / interrupt-after-readback)"))
    source=value["head_sha"]
    require(re.fullmatch(r"[a-f0-9]{40}",source))
    for args in (["git","merge-base","--is-ancestor",source,"HEAD"],
                 ["git","diff","--exit-code","--quiet",source,"HEAD","--",
                  "scripts/ci/edge_fixture.py","scripts/ci/edge_handoff.py","scripts/ci/edge_handoff_store.py","scripts/ci/edge_control.py",
                  "scripts/ci/prepared_routing.py","scripts/ci/prepared_route_plan.py","scripts/ci/catalog_worker_inputs.py",
                  "scripts/ci/check_worker_parameters.py","scripts/ci/test_prepared_routing.py"]):
        require(subprocess.run(args,capture_output=True,check=False,timeout=15).returncode==0)
    return source


def main():
    require(os.environ["GITHUB_REPOSITORY"]==REPO and os.environ["GITHUB_REF"]=="refs/heads/main"
            and os.environ["GITHUB_EVENT_NAME"]=="workflow_dispatch" and os.environ["GITHUB_RUN_ATTEMPT"]=="1"
            and os.environ["SCENARIO"]=="edge-handoff-storage")
    operation=os.environ["OPERATION"]
    require(operation in ("run","interrupt-after-readback","inspect","reconcile"))
    if operation in ("run","interrupt-after-readback"):
        require(os.environ["FIXTURE_RUN"]=="")
        run,source=os.environ["GITHUB_RUN_ID"],os.environ["GITHUB_SHA"]
    else:
        run=os.environ["FIXTURE_RUN"]
        source=originating(run)
    require_scope("TEST")
    token=azure.az("account","get-access-token","--resource","https://storage.azure.com/",
                   "--subscription",os.environ["EXPECTED_SUBSCRIPTION"],"--query","accessToken")
    store=FixtureStore(token)
    if operation in ("run","interrupt-after-readback"):
        def cancel(_signal,_frame):
            raise InterruptedError("Fixture interrupted.")
        signal.signal(signal.SIGTERM,cancel)
        signal.signal(signal.SIGINT,cancel)
        result=run_fixture(store,run,source,interrupt_after_readback=operation=="interrupt-after-readback")
    else:
        result=reconcile_fixture(store,run,source,apply=operation=="reconcile")
    public=json.dumps(result,sort_keys=True)
    print(public,flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as out:
        out.write("\n~~~json\n"+public+"\n~~~\n")
    # Preserve the bounded observation even if absence alone cannot qualify
    # this exercise. Neither a lost response nor a conflict authorizes a retry.
    if operation in ("run","interrupt-after-readback"):
        require(result["conditionalCreate"]=="Accepted" and result["conditionalDelete"]=="Accepted"
                and result["exactFixtureReadback"] and result["finalAbsent"])
    elif operation=="reconcile":
        require(result["finalAbsent"] and result["conditionalDelete"] in ("AlreadyAbsent","Accepted"))


if __name__=="__main__":
    try:main()
    except (KeyError,ValueError,RuntimeError,TypeError,OSError,http.client.HTTPException,subprocess.SubprocessError):
        sys.exit("STOP - synthetic TEST fixture or exact cleanup not verified. Inspect the originating run and isolated fixture before any repeat.")
