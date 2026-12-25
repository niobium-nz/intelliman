"""Prepare/stage only the private Edge handoff for an opaque routing revision."""
import json
import http.client
import os
from pathlib import Path
import sys

import azure_test as azure
from azure_prepared_routing import load
from edge_handoff_store import Store, create, receipt
from prepared_routing import identity, require
from standby_candidate import publication


def main():
    stage, operation = os.environ["STAGE"], os.environ["OPERATION"]
    require(os.environ["GITHUB_REPOSITORY"] == "niobium-nz/intelliman"
            and os.environ["GITHUB_REF"] == "refs/heads/main"
            and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and os.environ["GITHUB_RUN_ATTEMPT"] == "1"
            and stage in ("TEST", "PROD") and operation in ("preview", "stage"))
    revision = identity(os.environ["PREPARED_REVISION"])
    # The existing trusted wrapper has compared the exact checked publication
    # with current Server inputs before the environment login.
    record = publication(Path(__file__).with_name("catalog-release.json").read_bytes())
    image = record["image"]
    verified = load(stage, revision)
    body = create(verified, image)
    stored = False
    if operation == "stage":
        token = azure.az("account", "get-access-token", "--resource", "https://storage.azure.com/",
                         "--subscription", os.environ["EXPECTED_SUBSCRIPTION"], "--query", "accessToken")
        store = Store(stage, token)
        # Reopen the same selected revision immediately before a private write.
        # A concurrent account/group change cannot silently alter the handoff.
        require(create(load(stage, revision), image) == body)
        store.stage_bundle(revision, image, body)
        require(store.get(revision, image) == body)
        stored = True
    result = receipt(body, stage=stage, revision=revision, image=image, stored=stored)
    public = json.dumps(result, sort_keys=True)
    print(public, flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
        out.write("\n~~~json\n" + public + "\n~~~\n")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, RuntimeError, OSError, TypeError, http.client.HTTPException):
        sys.exit("STOP - exact private handoff or immutable store custody unavailable. Inspect same-stage scope and readback before any repeat; no native staging or activation.")
