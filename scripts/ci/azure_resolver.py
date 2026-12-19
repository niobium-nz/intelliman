"""IM-111 (#17). Isolate the existing TEST resolver before replacing its containers."""
import json
import os
from pathlib import Path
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
    require(token and os.environ.get("GITHUB_REPOSITORY") == repo
            and os.environ.get("GITHUB_REF") == "refs/heads/main"
            and os.environ.get("GITHUB_REF_PROTECTED") == "true", "Expected protected main.")

    def read(path):
        result = subprocess.run(["gh", "api", f"repos/{repo}/{path}"], capture_output=True,
                                stdin=subprocess.DEVNULL, check=True, timeout=30,
                                env={"PATH": os.environ["PATH"], "HOME": os.environ["HOME"],
                                     "GH_TOKEN": token, "GH_PROMPT_DISABLED": "1"})
        return json.loads(result.stdout)

    for number in (12, 13):
        issue = read(f"issues/{number}")
        require("pull_request" not in issue and issue["number"] == number
                and issue["state"] == "closed" and issue["state_reason"] == "completed",
                "Pending TEST account or Direct foundation work.")
    main = read("branches/main")
    require(main["protected"] is True and main["commit"]["sha"] == os.environ["GITHUB_SHA"],
            "Protected main has changed.")


def observe(scope, domain, identity):
    item = host.read_resource(scope + sender.RESOURCE, host.APP_VERSION)
    mode = worker.IDLE if item["properties"]["configuration"].get("ingress") is None else worker.OBSERVER
    current, count = worker.snapshot(scope, domain, identity, mode, "")
    props = current["properties"]
    require(props["latestReadyRevisionName"] == item["properties"]["latestReadyRevisionName"],
            "Unexpected resolver revision change.")
    state = "absent" if mode == worker.IDLE else "attached"
    print(f"TEST resolver ingress {state}. Replicas {count}.")
    return current, mode, count


def run(directory):
    op = os.environ.get("OPERATION")
    require(op in ("inspect-resolver", "detach-resolver") and os.environ["ATTEMPT"] == "1"
            and not os.getenv("QUEUE_RUN"), "Expected a fresh resolver operation with no queue run.")
    token = os.environ.pop("GH_TOKEN", "")
    federation = os.environ.pop("EDGE_FEDERATION", "")
    scope = host.checked_scope()
    domain, identity = sender.context(scope)
    sender.check_storage(scope)
    before, mode, count = observe(scope, domain, identity)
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

    current, mode, count = observe(scope, domain, identity)
    original = before["properties"]
    require(mode == worker.OBSERVER and count == 0
            and current.get("etag") == before.get("etag")
            and all(current["properties"][key] == original[key] for key in
                    ("latestReadyRevisionName", "configuration", "template")),
            "Resolver drift during inspection.")
    expected_config = dict(original["configuration"], ingress=None)
    # No change of image, revision template, Dapr, secrets, scale, power or grants.
    sender.patch_app(scope, current, {"configuration": {"ingress": None}})
    for _ in range(60):
        time.sleep(5)
        props = host.read_resource(scope + sender.RESOURCE, host.APP_VERSION)["properties"]
        require(props["provisioningState"] not in ("Failed", "Canceled"), "Resolver update failed.")
        if props["provisioningState"] == "Succeeded" and props["configuration"].get("ingress") is None:
            worker.guard(scope, identity, activating=False)
            after, mode, count = observe(scope, domain, identity)
            verified = after["properties"]
            require(mode == worker.IDLE and count == 0 and verified["template"] == original["template"]
                    and {"ingress": None, **verified["configuration"]} == expected_config,
                    "Cannot confirm idle detached resolver.")
            print("PASS - TEST ingress removed. Resolver verified at zero. No Direct worker deployed.")
            return
    raise RuntimeError("Unconfirmed detachment.")


if __name__ == "__main__":
    try:
        run(Path(sys.argv[1]))
    except Exception:
        sys.exit("STOP - TEST resolver operation incomplete. Use inspect-resolver before any further write.")
