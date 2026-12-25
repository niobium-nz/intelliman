"""IM-111 (#17). Read the shared TEST prerequisites after successful trusted push CI."""
import os
import re
import sys

import azure_direct as direct
import azure_sender as sender
import azure_state as state
import azure_test as host
from azure_test import require


def run():
    main = os.environ["GITHUB_SHA"]
    verified = os.environ["VERIFIED_SHA"]
    lane = os.environ["VERIFIED_LANE"]
    event = os.environ["GITHUB_EVENT_NAME"]
    require(os.environ["GITHUB_REPOSITORY"] == "niobium-nz/intelliman"
            and (event == "workflow_run" or (event == "repository_dispatch" and lane == "main"
                 and os.environ.get("GITHUB_RUN_ATTEMPT") == "1"))
            and os.environ["GITHUB_REF"] == "refs/heads/main"
            and os.environ["GITHUB_REF_PROTECTED"] == "true"
            and lane in ("main", "feature")
            and (lane != "main" or verified == main)
            and all(re.fullmatch("[0-9a-f]{40}", sha) for sha in (main, verified)),
            "Unexpected TEST verification context.")
    print(f"Verified {lane} commit `{verified}`. TEST inventory code from protected main `{main}`.")

    scope = host.checked_scope()
    host.verify(scope + host.BUS, host.BUS)
    path = scope + host.BUS + "/queues/" + host.QUEUES[0]
    direct.check_broker(host.read_resource(path, "2024-01-01")["properties"])
    require(state.inventory()[1], "Missing Direct application tables.")
    _, client = sender.context(scope)
    sender.check_storage(scope)
    require(direct.component(scope, client), "Missing scoped Dispatcher component.")
    print("PASS - existing TEST queues, storage, sender mount and Dapr component verified.")
    print("Management reads only. No deployment, workload access check, session request or publication.")


if __name__ == "__main__":
    try:
        run()
    except Exception:
        sys.exit("STOP - CI-triggered TEST inventory unconfirmed. Check the protected run privately.")
