"""Owner-local outbound-only TEST heartbeat request reader. No live operation.

Invoked only by the existing local issuer's fixed health-mailbox consumer.
The Storage-only assertion travels over stdin; exchange and access token stay
in memory. The process never reads WhatsApp data, session keys, source values,
provider credentials, or any other workload's Podman store.
"""
from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlencode

HERE = Path(__file__).resolve().parent
CI = HERE.parents[1] / "ci"
sys.path.insert(0, str(CI))
sys.path.insert(0, str(HERE))
from native_edge_health import SYSTEM_PODMAN, inspect as inspect_native
from edge_control import Mailbox, checked_health, read_request, read_receipt, stamp
from native_health_package_store import PackageReader
from package_native_health import current_controller
from native_health_stage_control import StageMailbox, tick as tick_stage
from hosted_operator_policy import guid
from prepared_routing import require, unique


def private_id(stage, kind):
    # Only the two already designated storage-identity identifiers, never a
    # runtime or authentication credential, are inspected in this process.
    require(stage == "TEST" and kind in ("tenant", "client"))
    name = "intelliman-edge-test-storage-" + kind
    result = subprocess.run([SYSTEM_PODMAN, "--remote=false", "secret", "inspect", "--showsecret", name],
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True, timeout=10)
    require(0 < len(result.stdout) <= 8192)
    rows = json.loads(result.stdout, object_pairs_hook=unique)
    require(isinstance(rows, list) and len(rows) == 1 and rows[0]["Spec"]["Name"] == name)
    return guid(rows[0]["SecretData"])


def exchange(stage, assertion):
    require(isinstance(assertion, bytes) and 0 < len(assertion) <= 32768 and
            re.fullmatch(rb"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", assertion))
    tenant, client = private_id(stage, "tenant"), private_id(stage, "client")
    body = urlencode({"client_id": client, "grant_type": "client_credentials",
                      "scope": "https://storage.azure.com/.default",
                      "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
                      "client_assertion": assertion.decode("ascii")}).encode("ascii")
    connection = http.client.HTTPSConnection("login.microsoftonline.com", timeout=25)
    try:
        connection.request("POST", "/" + tenant + "/oauth2/v2.0/token", body,
                           {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
        with connection.getresponse() as response:
            require(response.status == 200)
            raw = response.read(65537)
            require(0 < len(raw) <= 65536)
            value = json.loads(raw, object_pairs_hook=unique)
            require(value.get("token_type") == "Bearer" and isinstance(value.get("access_token"), str)
                    and 0 < len(value["access_token"]) <= 32768 and type(value.get("expires_in")) is int
                    and value["expires_in"] > 120)
            return value["access_token"]
    finally:
        connection.close()


def inspect(stage):
    return checked_health(inspect_native(stage), stage)


def tick(store, stage, now, observer, controller=None):
    current = store.get_request()
    if current is None:
        return "no-request"
    request = read_request(current[0], stage)
    if stamp(request["expiresUtc"]) <= now():
        return "expired"
    read_request(current[0], stage, now())
    receipt = store.get_receipt(request)
    if receipt is not None:
        read_receipt(receipt, request)
        return "already-verified"
    health = observer(stage)
    custody = controller() if controller is not None else None
    # Reconcile exact still-current unexpired request after local inspection;
    # write only its immutable aggregate receipt, never a command.
    fresh = store.get_request()
    require(fresh is not None and fresh[0] == current[0])
    observed=now()
    read_request(fresh[0],stage,observed)
    if custody is None:store.observe_once(request, health, observed)
    else:store.observe_once(request, health, observed, custody)
    return "receipt-verified"


def main():
    require(len(sys.argv) == 2 and sys.argv[1] == "TEST" and os.getuid() != 0 and sys.platform == "linux")
    raw = sys.stdin.buffer.read(32769)
    require(0 < len(raw) <= 32768)
    stage = "TEST"
    # Same single storage assertion exchange. The extra path reads one fixed
    # private package-stage pointer; it cannot run a package or switch current.
    token=exchange(stage,raw)
    now=lambda:datetime.now(timezone.utc)
    home=Path.home()
    require(home==Path("/home/intelliman-test"))
    root=home/".local/share/intelliman-native-health"
    print("Native TEST health mailbox: " + tick(Mailbox(stage,token),stage,now,inspect,
          lambda:current_controller(root,HERE.parents[2])),flush=True)
    print("Native TEST inactive package mailbox: " + tick_stage(StageMailbox(token),PackageReader(token),
          root,now,inspect),flush=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, RuntimeError, TypeError, OSError, http.client.HTTPException, subprocess.SubprocessError):
        sys.exit("Native TEST mailbox identity/custody or health unavailable; no host or provider change requested.")
