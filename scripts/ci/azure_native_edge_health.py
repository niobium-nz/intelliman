"""Protected cloud request and bounded readback for native TEST health."""
from datetime import datetime, timezone
import http.client
import json
import os
import sys
import time

import azure_test as azure
from azure_onboarding_window import require_scope
from edge_control import Mailbox, make_request, read_receipt, stamp
from prepared_routing import require


def checked_context(env):
    require(env["GITHUB_REPOSITORY"] == "niobium-nz/intelliman" and env["GITHUB_REF"] == "refs/heads/main"
            and env["GITHUB_REF_PROTECTED"] == "true"
            and env["GITHUB_EVENT_NAME"] in ("workflow_dispatch", "schedule") and env["GITHUB_RUN_ATTEMPT"] == "1")
    return "TEST"  # no caller-supplied environment or operation


def main():
    stage = checked_context(os.environ)
    require_scope(stage)
    token = azure.az("account", "get-access-token", "--resource", "https://storage.azure.com/",
                     "--subscription", os.environ["EXPECTED_SUBSCRIPTION"], "--query", "accessToken")
    store = Mailbox(stage, token)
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
    expires = stamp(request["expiresUtc"])
    while datetime.now(timezone.utc) < expires:
        result = store.get_receipt(request)
        if result is not None:
            reply = read_receipt(result, request)
            report({"environment":stage, "requestId":request["requestId"], "nativeReceipt":"verified",
                    "host":reply["health"], "observedUtc":reply["observedUtc"],
                    "controller":reply.get("controller"), "activation":False})
            return
        time.sleep(30)
    report({"environment":stage, "requestId":request["requestId"], "nativeReceipt":"not-reported-before-expiry",
            "activation":False})
    sys.exit(2)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, KeyError, TypeError, OSError, http.client.HTTPException):
        sys.exit("STOP - private native TEST health request or receipt unconfirmed. No native process start or other action inferred.")
