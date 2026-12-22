"""IM-111 (#17). Isolate the existing TEST resolver before replacing its containers."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import azure_direct_access as access
import azure_direct_preview as preview
import azure_sender as sender
import azure_test as host
import azure_worker as worker
from azure_test import require


def release_gate(token):
    """Bind the account evidence to this repository and the workflow to current main."""
    repo = "niobium-nz/intelliman"
    sha = os.environ.get("GITHUB_SHA", "")
    temporary = os.environ.get("TEST_CANDIDATE_SHA", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    protected = os.environ.get("GITHUB_REF_PROTECTED") == "true"
    require(token and os.environ.get("GITHUB_REPOSITORY") == repo
            and os.environ.get("GITHUB_REF") == "refs/heads/main"
            and re.fullmatch("[a-f0-9]{40}", sha), "Expected the exact Intelliman main commit.")
    if temporary:
        require(temporary == sha and os.environ.get("GITHUB_ACTOR") == "niobium-nz"
                and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
                and os.environ.get("GITHUB_RUN_ATTEMPT") == "1"
                and re.fullmatch("[1-9][0-9]{0,19}", run_id)
                and os.environ.get("OPERATION") in ("detach-resolver", "install-standby", "refresh-standby"),
                "Expected the exact owner-dispatched TEST standby change.")
    else:
        require(protected, "Expected protected main.")

    def read(path):
        result = subprocess.run(["gh", "api", f"repos/{repo}/{path}"], capture_output=True,
                                stdin=subprocess.DEVNULL, check=True, timeout=30,
                                env={"PATH": os.environ["PATH"], "HOME": os.environ["HOME"],
                                     "GH_TOKEN": token, "GH_PROMPT_DISABLED": "1"})
        return json.loads(result.stdout)

    if temporary:
        run = read("actions/runs/" + run_id)
        require(run["id"] == int(run_id) and run["head_sha"] == sha and run["head_branch"] == "main"
                and run["event"] == "workflow_dispatch" and run["run_attempt"] == 1
                and run["path"] == ".github/workflows/azure-test-services.yml"
                and run["actor"]["login"] == "niobium-nz" and run["status"] == "in_progress",
                "Unverified TEST standby workflow run.")
    for number in (12, 13):
        issue = read(f"issues/{number}")
        require("pull_request" not in issue and issue["number"] == number
                and issue["state"] == "closed" and issue["state_reason"] == "completed",
                "Pending TEST account or Direct foundation work.")
    main = read("branches/main")
    require(main["commit"]["sha"] == sha and (bool(temporary) or main["protected"] is True),
            "The expected main commit or protection has changed.")


def run(directory):
    op = os.environ.get("OPERATION")
    require(op in ("inspect-resolver", "detach-resolver") and os.environ["ATTEMPT"] == "1"
            and not os.getenv("QUEUE_RUN"), "Expected a fresh resolver operation with no queue run.")
    token = os.environ.pop("GH_TOKEN", "")
    federation = os.environ.pop("EDGE_FEDERATION", "")
    scope = host.checked_scope()
    domain, identity = sender.context(scope)
    sender.check_storage(scope)
    before, mode, count = access.observe_resolver(scope, domain, identity)
    if op == "inspect-resolver":
        return

    require(mode == worker.OBSERVER and count == 0, "Expected the attached resolver at zero.")
    expected = access.expected_trust(federation)
    require(expected and os.getenv("CHECKED_IMAGE"), "Missing TEST bindings or release.")
    release_gate(token)
    preview.run(directory)
    require(access.inspect_access(expected), "Direct access is incomplete.")
    worker.guard(scope, identity, activating=False)
    require(worker.direct.component(scope, identity), "Expected the scoped TEST component.")
    release_gate(token)

    current, mode, count = access.observe_resolver(scope, domain, identity)
    original = before["properties"]
    require(mode == worker.OBSERVER and count == 0
            and current.get("etag") == before.get("etag")
            and all(current["properties"][key] == original[key] for key in
                    ("latestReadyRevisionName", "configuration", "template")),
            "Resolver drift during inspection.")
    expected_config = dict(original["configuration"], ingress=None)
    # No change of image, revision template, Dapr, secrets, scale, power or grants.
    sender.patch_app(scope, current, {"configuration": {"ingress": None}})
    # Removing an HTTP scaler can briefly start a replica even though the template remains at min=0.
    # Provider readiness is not scale-down completion. Only re-read, never submit another update.
    deadline = time.monotonic() + 720
    for _ in range(144):
        if time.monotonic() >= deadline:
            break
        time.sleep(5)
        props = host.read_resource(scope + sender.RESOURCE, host.APP_VERSION)["properties"]
        require(props["provisioningState"] not in ("Failed", "Canceled"), "Resolver update failed.")
        if props["provisioningState"] == "Succeeded" and props["configuration"].get("ingress") is None:
            try:
                after, mode, count = access.observe_resolver(scope, domain, identity)
            except sender.SenderScalePending:
                continue
            verified = after["properties"]
            require(mode == worker.IDLE and verified["template"] == original["template"]
                    and {"ingress": None, **verified["configuration"]} == expected_config,
                    "Cannot confirm idle detached resolver.")
            if count != 0:
                continue
            worker.guard(scope, identity, activating=False)
            print("PASS - TEST ingress removed. Resolver verified at zero. No Direct worker deployed.")
            return
    raise RuntimeError("Unconfirmed detachment. Inspect before any further write.")


if __name__ == "__main__":
    try:
        run(Path(sys.argv[1]))
    except Exception:
        sys.exit("STOP - TEST resolver operation incomplete. Use inspect-resolver before any further write.")
