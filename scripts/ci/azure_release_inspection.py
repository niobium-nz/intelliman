"""IM-111 (#17). Distinguish a TEST model preview from a release installed at zero."""
import os
from pathlib import Path
import sys

import azure_direct_preview as preview
import azure_direct_standby as standby
from azure_test import require


def inspect(directory):
    require(os.environ.get("OPERATION") == "inspect-release" and os.environ["ATTEMPT"] == "1"
            and not os.getenv("QUEUE_RUN"), "Expected a fresh release inspection.")
    require(not any(os.getenv(k) for k in ("DIRECT_DESTINATION_GROUPS", "DIRECT_OPERATOR_KEY",
            "DIRECT_GUARD_KEY", "EDGE_FEDERATION", "GH_TOKEN")), "Unexpected private inputs.")
    image = preview.candidate()
    _, model = standby.checked_template(directory)
    scope = preview.host.checked_scope()
    history = standby.history()
    require(history in ([], ["Succeeded"]), "Inspect the previous standby attempt separately.")
    if history:
        inputs = (scope, image, model["variables"], *standby.settings(), "standby")
        before = standby.inspect_installed(*inputs)
        preview.run(directory, installed_client=before.client)
        require(preview.host.checked_scope() == scope and standby.inspect_installed(*inputs) == before,
                "Installed TEST standby changed.")
        print("PASS - installed TEST standby matched the release before and after all three previews.")
        return "installed"

    before = standby.access.baseline(scope, allow_detached=True)
    preview.run(directory)
    require(preview.host.checked_scope() == scope and standby.history() == []
            and standby.access.baseline(scope, allow_detached=True) == before, "TEST resolver changed.")
    print("Preview only. The original TEST resolver remains at zero. No installation evidence.")
    return "preview"


if __name__ == "__main__":
    try:
        evidence = inspect(Path(sys.argv[1]))
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print("evidence=" + evidence, file=output)
    except Exception:
        sys.exit("STOP - TEST release inspection incomplete. No deployment requested.")
