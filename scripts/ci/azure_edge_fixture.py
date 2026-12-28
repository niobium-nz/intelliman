"""Protected synthetic TEST fixture with exact interrupted-run custody."""
import http.client
import json
import os
import re
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import azure_test as azure
from azure_onboarding_window import require_scope
from edge_fixture import NUM, SHA, FixtureStore, fixture_body, reconcile_fixture, run_fixture, validate
from edge_handoff import compact
from native_edge_fixture_loss import LOSS, LOSS_EXIT, LossBoundaryStore, loss_marker
from native_edge_fixture_cancel import CANCEL, cancel_marker, hold_writer, ready_path
from prepared_routing import require, unique

REPO = "niobium-nz/intelliman"
WORKFLOW = ".github/workflows/native-test-fixture.yml"
WRITERS = ("run", "interrupt-after-readback", LOSS, CANCEL)
DELETE_RESULTS = ("Accepted", "NotFound", "PreconditionFailed", "Unconfirmed")


@dataclass(frozen=True)
class Observation:
    """Trusted workflow context, supplied independently of the receipt."""
    operation: str
    run: str
    source: str
    observer_run: str
    observer_source: str

    def __post_init__(self):
        require(self.operation in (*WRITERS, "inspect", "reconcile"))
        require(NUM.fullmatch(self.run) and NUM.fullmatch(self.observer_run)
                and SHA.fullmatch(self.source) and SHA.fullmatch(self.observer_source))
        if self.operation in WRITERS:
            require(self.run == self.observer_run and self.source == self.observer_source)
        else:
            require(self.run != self.observer_run)

    def header(self):
        return dict(schema=1, scenario="edge-handoff-storage", environment="TEST",
                    operation=self.operation, originAttempt=1, observerAttempt=1,
                    observerRun=self.observer_run, observerSource=self.observer_source)

    def verify(self, raw):
        """Verify one redacted observation. Never use a receipt as cleanup authority."""
        require(isinstance(raw, bytes) and 0 < len(raw) <= 2048)
        record = json.loads(raw, object_pairs_hook=unique)
        require(type(record) is dict)
        if self.operation in (LOSS, CANCEL):
            # This artifact is a bounded pre-exit marker, not a terminal
            # receipt, absence observation, or evidence of cleanup.
            partial = loss_marker(self.run, self.source, fixture_body(self.run, self.source))
            if self.operation == CANCEL:
                partial = cancel_marker(partial, record.get("boundaryReadyUtc"))
            expected = {**self.header(), **partial}
            require(raw == compact(expected))
            return record
        deleted = record.get("conditionalDelete")
        expected = dict(self.header(), run=self.run, source=self.source, synthetic=True,
                        providerCall=False, runtimeStarted=False, conditionalDelete=deleted)
        if self.operation in WRITERS:
            created = record.get("conditionalCreate")
            require(created in ("Accepted", "Unconfirmed") and deleted in (*DELETE_RESULTS, "AlreadyAbsent"))
            # Reconstruct the public digest from the fictional manifest only.
            expected.update(validate(fixture_body(self.run, self.source), self.run, self.source))
            expected.update(conditionalCreate=created, exactFixtureReadback=True, finalAbsent=True)
            if self.operation == "interrupt-after-readback":
                expected["plannedInterruptionAfterReadback"] = True
        else:
            retained = record.get("retainedFixtureVerified")
            require(type(retained) is bool)
            if self.operation == "inspect":
                require(deleted == "NotRequested")
            else:
                require(deleted in DELETE_RESULTS if retained else deleted == "AlreadyAbsent")
            expected.update(retainedFixtureVerified=retained, reconciled=deleted == "Accepted",
                            finalAbsent=not retained or self.operation == "reconcile")
        require(raw == compact(expected))
        return record


def publish(path, observation, result):
    require(not set(observation.header()).intersection(result))
    raw = compact({**observation.header(), **result})
    observation.verify(raw)
    with path.open("xb") as output:
        output.write(raw)
        output.flush()
        os.fsync(output.fileno())
    with path.open("rb") as saved:
        require(saved.read(len(raw) + 1) == raw)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="ascii") as out:
        out.write("receiptWritten=true\n")
    public = raw.decode("ascii")
    print(public, flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
        out.write("\n~~~json\n" + public + "\n~~~\n")


def originating(run):
    require(re.fullmatch(r"[1-9][0-9]{0,17}",run))
    r=subprocess.run(["gh","api",f"/repos/{REPO}/actions/runs/{run}/attempts/1"],capture_output=True,timeout=30,check=False)
    require(r.returncode==0 and 0<len(r.stdout)<=512*1024)
    value=json.loads(r.stdout, object_pairs_hook=unique)
    repos=[value.get("repository",{}),value.get("head_repository",{})]
    require(all(item.get("full_name")==REPO and type(item.get("id")) is int for item in repos)
            and repos[0]["id"]==repos[1]["id"] and type(value.get("id")) is int and value["id"]==int(run)
            and type(value.get("run_attempt")) is int and value["run_attempt"]==1
            and value.get("status")=="completed" and value.get("conclusion") in ("success","failure","cancelled","timed_out")
            and value.get("head_branch")=="main" and value.get("event")=="workflow_dispatch" and value.get("path")==WORKFLOW
            and value.get("display_title") in ("TEST fixture (edge-handoff-storage / run)",
                                               "TEST fixture (edge-handoff-storage / interrupt-after-readback)",
                                               f"TEST fixture (edge-handoff-storage / {LOSS})",
                                               f"TEST fixture (edge-handoff-storage / {CANCEL})"))
    source=value["head_sha"]
    require(re.fullmatch(r"[a-f0-9]{40}",source))
    for args in (["git","merge-base","--is-ancestor",source,"HEAD"],
                 ["git","diff","--exit-code","--quiet",source,"HEAD","--",
                  "scripts/ci/edge_fixture.py","scripts/ci/edge_handoff.py","scripts/ci/edge_handoff_store.py","scripts/ci/edge_control.py",
                  "scripts/ci/prepared_routing.py","scripts/ci/prepared_route_plan.py","scripts/ci/catalog_worker_inputs.py",
                  "scripts/ci/check_worker_parameters.py","scripts/ci/test_prepared_routing.py"]):
        require(subprocess.run(args,capture_output=True,check=False,timeout=15).returncode==0)
    if value["display_title"] in (f"TEST fixture (edge-handoff-storage / {LOSS})",
                                   f"TEST fixture (edge-handoff-storage / {CANCEL})"):
        # Only the new loss mode depends on this additional source file.
        # The existing fixture-body sources remain compatible for the older
        # writer modes. The partial marker never supplies cleanup authority.
        require(subprocess.run(["git", "diff", "--exit-code", "--quiet", source, "HEAD", "--",
                                "scripts/ci/native_edge_fixture_loss.py"], capture_output=True,
                               check=False, timeout=15).returncode == 0)
    if value["display_title"] == f"TEST fixture (edge-handoff-storage / {CANCEL})":
        require(subprocess.run(["git", "diff", "--exit-code", "--quiet", source, "HEAD", "--",
                                "scripts/ci/native_edge_fixture_cancel.py", "scripts/ci/azure_edge_fixture.py", WORKFLOW],
                               capture_output=True, check=False, timeout=15).returncode == 0)
    return source


def checked_context():
    require(os.environ["GITHUB_REPOSITORY"]==REPO and os.environ["GITHUB_REF"]=="refs/heads/main"
            and os.environ["GITHUB_REF_PROTECTED"]=="true"
            and os.environ["GITHUB_WORKFLOW_REF"]==REPO+"/"+WORKFLOW+"@refs/heads/main"
            and os.environ["GITHUB_WORKFLOW_SHA"]==os.environ["GITHUB_SHA"]
            and os.environ["GITHUB_EVENT_NAME"]=="workflow_dispatch" and os.environ["GITHUB_RUN_ATTEMPT"]=="1"
            and os.environ["SCENARIO"]=="edge-handoff-storage")


def main():
    checked_context()
    operation=os.environ["OPERATION"]
    require(operation in (*WRITERS,"inspect","reconcile"))
    if operation in WRITERS:
        require(os.environ["FIXTURE_RUN"]=="")
        run,source=os.environ["GITHUB_RUN_ID"],os.environ["GITHUB_SHA"]
    else:
        run=os.environ["FIXTURE_RUN"]
        source=originating(run)
    observation = Observation(operation, run, source, os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_SHA"])
    path = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True) / "edge-fixture-result.json"
    require(path.parent.is_dir() and not path.exists() and not path.is_symlink())
    if operation == CANCEL:
        ready = ready_path(path.parent)
        pending = ready.with_name(ready.name + ".pending")
        require(all(not item.exists() and not item.is_symlink() for item in (ready, pending)))
    require_scope("TEST")
    token=azure.az("account","get-access-token","--resource","https://storage.azure.com/",
                   "--subscription",os.environ["EXPECTED_SUBSCRIPTION"],"--query","accessToken")
    store=FixtureStore(token)
    if operation in WRITERS:
        def cancel(_signal,_frame):
            raise InterruptedError("Fixture interrupted.")
        signal.signal(signal.SIGTERM,cancel)
        signal.signal(signal.SIGINT,cancel)
        if operation == LOSS:
            def stop_at_verified_boundary(partial):
                publish(path, observation, partial)
                # A fixed exit of this own synthetic fixture process bypasses
                # its finally block. Never signal a runner or another process.
                os._exit(LOSS_EXIT)
            store = LossBoundaryStore(store, run, source, stop_at_verified_boundary)
        elif operation == CANCEL:
            def wait_at_verified_boundary(partial):
                hold_writer(path.parent, partial, lambda marker: publish(path, observation, marker))
            store = LossBoundaryStore(store, run, source, wait_at_verified_boundary)
        result=run_fixture(store,run,source,interrupt_after_readback=operation=="interrupt-after-readback")
        # If the deliberate loss was not reached (e.g. lost create reply),
        # ordinary scoped cleanup may have succeeded; do not claim the test.
        require(operation not in (LOSS, CANCEL))
    else:
        result=reconcile_fixture(store,run,source,apply=operation=="reconcile")
    publish(path, observation, result)
    # Preserve the bounded observation even if absence alone cannot qualify
    # this exercise. Neither a lost response nor a conflict authorizes a retry.
    if operation in WRITERS:
        require(result["conditionalCreate"]=="Accepted" and result["conditionalDelete"]=="Accepted"
                and result["exactFixtureReadback"] and result["finalAbsent"])
    elif operation=="reconcile":
        require(result["finalAbsent"] and result["conditionalDelete"] in ("AlreadyAbsent","Accepted"))


if __name__=="__main__":
    try:main()
    except (KeyError,ValueError,RuntimeError,TypeError,OSError,http.client.HTTPException,subprocess.SubprocessError):
        sys.exit("STOP - synthetic TEST fixture or exact cleanup not verified. Inspect the originating run and isolated fixture before any repeat.")
