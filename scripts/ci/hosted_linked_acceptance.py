"""Run only the fixed linked-account acceptance command in one owned TEST window.

Azure CLI's console may contain sensitive diagnostics. Raw output never enters
Actions logs, artifacts or external files. Only the closed aggregate schema is
published; uncertain/malformed results fail without a second lifecycle attempt.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import pty
import re
import select
import subprocess
import time
import tty

from onboarding_window import Window
from onboarding_release_schema import COMMON, LEGACY
from hosted_operator_policy import canonical_host

COMMAND = "dotnet /app/Intelliman.Server.dll --onboarding-linked-test-acceptance"
GROUPS_COMMAND = "dotnet /app/Intelliman.Server.dll --onboarding-linked-test-groups"
PREFIX = b"INTELLIMAN_LINKED_TEST_RECEIPT "
FAILURE = b"INTELLIMAN_LINKED_TEST_UNCONFIRMED "
LIMIT = 64 * 1024
SUCCESS = {"sameSavedLinkVerified", "noSend", "catalogBindingsUnchanged"}
MODE_FLAGS = {"confirmedIndividualStopped", "sameSavedLinkRestored"}
COUNTS = {"managedLinkedAccounts", "historicalAccounts", "savedAliases", "firstEligibleGroups",
          "restoredEligibleGroups", "pauseElapsedMilliseconds", "pauseSubmissions"}
FIELDS = SUCCESS | MODE_FLAGS | COUNTS | {"schema", "mode", "environment", "newQr"}
STAGES = {"profile", "transport-or-contract", "response-size", "hosted-catalog-capability",
          "managed-account-selection", "saved-aliases", "group-access", "status",
          "saved-link-connection", "saved-link-identity", "pause-request", "pause-state",
          "pause-not-confirmed"}


def require(condition, reason="linked-acceptance-boundary"):
    if not condition:
        raise ValueError(reason)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "linked-acceptance-receipt")
        result[key] = value
    return result


def receipt(data):
    require(isinstance(data, bytes) and len(data) <= LIMIT, "linked-acceptance-output-bound")
    # Only complete, standalone result lines count. A command echo, partial
    # receipt, other JSON, or extra result is never acceptance evidence.
    lines = data.replace(b"\r\n", b"\n").split(b"\n")[:-1]
    matches = [line for line in lines if line.startswith((PREFIX, FAILURE))]
    require(len(matches) <= 1, "linked-acceptance-receipt")
    if not matches:
        return None
    line = matches[0]
    require(len(line) <= 4096, "linked-acceptance-receipt")
    if line.startswith(FAILURE):
        try:
            value = json.loads(line[len(FAILURE):],object_pairs_hook=unique)
        except (ValueError, UnicodeError, RecursionError) as error:
            raise ValueError("linked-acceptance-receipt") from error
        require(isinstance(value,dict) and (set(value)=={"stage","httpStatus","savedAliases","eligibleGroups","selectableSavedAliases","providerCode"}
                 or set(value)=={"stage","httpStatus","savedAliases","eligibleGroups","selectableSavedAliases","providerCode",
                                 "initialEligibleGroups","confirmedIndividualStopped","pauseSubmissions"})
            and ((value.get("initialEligibleGroups") is None and value.get("confirmedIndividualStopped") is None
                  and value.get("pauseSubmissions") is None)
                 or (type(value.get("initialEligibleGroups")) is int and 1<=value["initialEligibleGroups"]<=2000
                     and value.get("confirmedIndividualStopped") is True
                     and type(value.get("pauseSubmissions")) is int and value["pauseSubmissions"]==1
                     and isinstance(value.get("stage"),str) and value["stage"].startswith("restored-")))
            and isinstance(value["stage"],str)
            and (value["stage"] in STAGES or re.fullmatch(r"(initial|restored)-group-(transport|load-timeout|connection|http|contract|aliases|empty|saved-unavailable|identity)",value["stage"]))
            and (value["httpStatus"] is None or type(value["httpStatus"]) is int and 100<=value["httpStatus"]<=599)
            and value["providerCode"] in (None,"group-provider-identity","group-provider-inventory-read","group-provider-count-read","group-provider-contract",
                "group-resume-state-read","group-resume-preflight","group-resume-submission","group-resume-connection",
                "group-resume-identity","group-window-timeout","group-catalog-read")
            and all(value[k] is None or type(value[k]) is int and 0<=value[k]<=2000 for k in ("savedAliases","eligibleGroups","selectableSavedAliases")),
            "linked-acceptance-receipt")
        return {"unconfirmed":value}
    try:
        value = json.loads(line[len(PREFIX):], object_pairs_hook=unique)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise ValueError("linked-acceptance-receipt") from error
    require(isinstance(value, dict) and set(value) == FIELDS and type(value["schema"]) is int
            and value["schema"] == 2 and value["environment"] == "TEST" and value["mode"] in ("full","groups-only")
            and value["newQr"] is False and all(value[key] is True for key in SUCCESS)
            and all(type(value[key]) is int for key in COUNTS)
            and value["managedLinkedAccounts"] == 1
            and 0 <= value["historicalAccounts"] <= 2000
            and all(0 < value[key] <= 2000 for key in ("savedAliases", "firstEligibleGroups")), "linked-acceptance-receipt")
    if value["mode"]=="full":
        require(all(value[key] is True for key in MODE_FLAGS) and value["pauseSubmissions"]==1
                and 0<value["restoredEligibleGroups"]<=2000 and 0<=value["pauseElapsedMilliseconds"]<=240000,
                "linked-acceptance-receipt")
    else:
        require(all(value[key] is False for key in MODE_FLAGS) and value["pauseSubmissions"]==0
                and value["restoredEligibleGroups"]==0 and value["pauseElapsedMilliseconds"]==0,
                "linked-acceptance-receipt")
    return value


def acceptance_command(groups_only, expected_host=None):
    command = GROUPS_COMMAND if groups_only else COMMAND
    if expected_host is not None:
        require(canonical_host(expected_host), "linked-acceptance-host")
        command += " " + expected_host
    return command


def capture(subscription, seconds, groups_only=False, *, expected_host=None):
    require(isinstance(subscription, str) and re.fullmatch(r"[a-fA-F0-9-]{36}", subscription)
            and type(seconds) is int and 1 <= seconds <= 900)
    argv = ["az", "containerapp", "exec", "--subscription", subscription, "-g", "rg-intelliman-test",
            "-n", "intelliman-onboarding-test", "--container", "operator", "--only-show-errors",
            "--command", acceptance_command(groups_only, expected_host)]
    fd, slave = pty.openpty()
    child = None
    buffer = bytearray()
    try:
        tty.setraw(slave)
        child = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave)
    finally:
        os.close(slave)
        if child is None:
            os.close(fd)
    try:
        end = time.monotonic() + seconds
        answer = None
        while time.monotonic() < end:
            before = max(0, end - time.monotonic())
            ready, _, _ = select.select([fd], [], [], before)
            if not ready:
                break
            try:
                chunk = os.read(fd, 8192)
            except OSError:
                break
            if not chunk:
                break
            buffer.extend(chunk)
            # Detect a duplicate or malformed result before returning. Once
            # the fixed command emitted its terminal receipt, allow a bounded
            # drain for the console's normal exit (some CLI versions linger).
            observed = receipt(bytes(buffer))
            if answer is None and observed is not None:
                answer = observed
                end = min(end, time.monotonic() + 3)
        return receipt(bytes(buffer))
    finally:
        os.close(fd)
        if child is not None and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def verify_window(model, lease, snapshot, now):
    require(model.stage == "TEST" and model.name == "intelliman-onboarding-test"
            and snapshot.native_verified and Window.own(snapshot, lease)
            and snapshot.power == "Running" and snapshot.replicas == 1
            and now < lease.deadline)
    return int((lease.deadline - now).total_seconds())


def verify_release(model, record_path=None):
    path = record_path or Path(__file__).with_name("catalog-release.json")
    with path.open(encoding="utf-8") as handle:
        record = json.load(handle, object_pairs_hook=unique)
    require(model.stage == "TEST" and isinstance(record, dict) and set(record) == {"source", "run", "attempt", "image", "image_id"}
            and isinstance(record["source"], str) and re.fullmatch(r"[a-f0-9]{40}", record["source"])
            and record["image"] == model.server_image
            and isinstance(record["image_id"], str) and re.fullmatch(r"sha256:[a-f0-9]{64}", record["image_id"])
            and type(record["run"]) is int and record["run"] > 0
            and type(record["attempt"]) is int and record["attempt"] == 1,
            "linked-acceptance-image")
    return record


def run(model, lease, inspect, report, *, record_path=None, now=lambda: datetime.now(timezone.utc), execute=capture, groups_only=False):
    record = verify_release(model, record_path)
    remaining = verify_window(model, lease, inspect(), now())
    # Require a full 14-minute in-container bound, console connection overhead,
    # and separate close/readback time. Never launch on an almost-expired lease.
    require(remaining >= 1080, "linked-acceptance-deadline")
    require(model.schema in (LEGACY, COMMON), "linked-acceptance-image")
    if model.schema == COMMON:
        require(canonical_host(model.stable_host), "linked-acceptance-host")
        result = execute(model.scope.split("/")[2], 300 if groups_only else 900, groups_only,
                         expected_host=model.stable_host)
    else:
        result = execute(model.scope.split("/")[2], 300 if groups_only else 900, groups_only)
    verify_window(model, lease, inspect(), now())
    if result is None or "unconfirmed" in result:
        evidence = result["unconfirmed"] if result is not None else {"stage":"no-terminal-receipt"}
        report({"status": "linked-acceptance-unconfirmed", **evidence, "mode":"groups-only" if groups_only else "full", "noAutomaticRetry": True})
        raise ValueError("linked-acceptance-unconfirmed")
    require(result.get("mode")==("groups-only" if groups_only else "full"),"linked-acceptance-receipt")
    report({"status": "linked-groups-diagnosis-passed" if groups_only else "linked-acceptance-passed", "image": record["image"], "imageSource": record["source"],
            "receipt": result})
