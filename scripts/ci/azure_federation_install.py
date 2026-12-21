"""IM-111 (#17). First administrator installation of the approved TEST Edge trust pair."""
from contextlib import contextmanager, redirect_stdout
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import stat
import sys
import time
from urllib.parse import urlsplit

import azure_direct_access as access
from azure_direct_standby import write_once
import azure_federation_plan as plan
import azure_test as host
from azure_test import require

HOME = Path.home() / ".intelliman-test-federation"
PLAN = "preview.sha256"
INTENT = "submitted.sha256"
VERSION = "2025-04-01"


@contextmanager
def private_directory():
    require(HOME.resolve(strict=True) == HOME, "Unexpected administrator path.")
    descriptor = os.open(HOME, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(descriptor)
        require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700, "Unprotected directory.")
        yield descriptor
        require(os.path.samestat(info, HOME.lstat()) and stat.S_IMODE(os.fstat(descriptor).st_mode) == 0o700,
                "Administrator directory changed.")
    finally:
        os.close(descriptor)


def absent(name):
    # A missing or unreadable parent is never evidence of a missing receipt.
    with private_directory() as parent:
        try:
            os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return True
        return False


def private(name):
    with private_directory() as parent:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                    and stat.S_IMODE(info.st_mode) in (0o400, 0o600), "Unprotected input.")
            data = stream.read(32769)
            require(0 < len(data) <= 32768, "Invalid input.")
            return data


def reserve(name, digest):
    # A crash or lost response must leave a local interlock even before the
    # deployment appears in history. Never overwrite or remove an earlier file.
    with private_directory() as parent:
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=parent)
        with os.fdopen(fd, "wb") as file:
            file.write(digest)
            file.flush()
            os.fsync(file.fileno())
        os.fsync(parent)
    require(private(name) == digest, "Receipt mismatch.")


def administrator():
    account = host.az("account", "show")
    user = account["user"]
    require(account["tenantId"] == os.environ["EXPECTED_TENANT"]
            and account["id"] == os.environ["EXPECTED_SUBSCRIPTION"]
            and user["type"] == "user" and user["name"], "Unexpected TEST operator.")
    return user["name"]


def history():
    rows = host.az("deployment", "group", "list", "--subscription", os.environ["EXPECTED_SUBSCRIPTION"],
                   "--resource-group", host.GROUP, "--query", "[].{name:name,state:properties.provisioningState}")
    require(isinstance(rows, list), "Incomplete deployment history.")
    return [r["state"] for r in rows if r["name"].lower() == plan.NAME]


def target(scope):
    return scope + "Microsoft.Resources/deployments/" + plan.NAME


def fingerprint(scope, identities, bindings, operator):
    payload = [scope, os.environ["EXPECTED_TENANT"], operator, identities.owners, identities.clients,
               plan.NAME, plan.model.TEST, bindings]
    designation = access.queue_admin_designation(scope, identities.owners)
    if designation:
        payload.append(designation)
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest().encode()


def settings():
    pair = access.expected_trust(private("bindings.json").decode("utf-8"))
    require(pair, "Missing bindings.")
    return pair


def installed(scope, identities, pair):
    require(not identities.bindings["dispatcher"], "Unexpected Dispatcher federation.")
    for role in access.PURPOSES:
        parent = access.identity_paths(scope)[role]
        name = parent.split("/")[-1].removesuffix("-identity")
        path = parent + "/federatedIdentityCredentials/" + name
        rows = identities.bindings[role]
        require(access.matches_binding(rows, pair[role]) and rows[0]["id"].lower() == path.lower(),
                "Unexpected trust inventory.")
        row = host.read_resource(path, access.edge.VERSION)
        require(row["name"] == name and row["type"].lower() == plan.model.TYPE.lower()
                and access.matches_binding([row], pair[role]), "Unverified binding.")


def inspect(scope, operator):
    records = access.identity_records(scope)
    states = history()
    known = ("Accepted", "Running", "Creating", "Succeeded", "Failed", "Canceled")
    state = "Absent" if not states else states[0] if len(states) == 1 and states[0] in known else "Unknown"
    counts = [len(records.bindings[role]) for role in (*access.PURPOSES, "dispatcher")]
    # Report only a fixed state and counts, even for partial or unrecognized
    # installations that cannot be reconciled against the operator receipts.
    print(f"TEST deployment history {state}. External bindings storage {counts[0]}, publisher {counts[1]}, "
          f"Dispatcher {counts[2]}.", file=sys.stderr)
    if not states and not any(counts) and absent(INTENT):
        require(host.checked_scope() == scope and access.identity_records(scope) == records
                and not history() and administrator() == operator and absent(INTENT),
                "Inventory changed.")
        return "ABSENT - no TEST Edge deployment or external bindings observed. No change requested."
    pair = settings()
    digest = fingerprint(scope, records, pair, operator)
    require(private(PLAN) == private(INTENT) == digest and states == ["Succeeded"], "Unconfirmed deployment.")
    deployment = host.read_resource(target(scope), VERSION)["properties"]
    require(deployment["provisioningState"] == "Succeeded" and deployment["mode"] == "Incremental"
            and not deployment.get("error"), "Deployment incomplete.")
    installed(scope, records, pair)
    require(access.inspect_access(pair, allow_detached=True, expected_records=records)
            and host.checked_scope() == scope
            and access.identity_records(scope) == records and administrator() == operator
            and settings() == pair and history() == states, "Unstable TEST inventory.")
    return "VERIFIED - both TEST Edge bindings installed. Workload sign-in and delivery remain unverified."


def run(args):
    require(args == ["TEST", "inspect"] or (len(args) == 3 and args[0] == "TEST"
            and args[1] in ("prepare", "install")), "Unexpected command.")
    scope = host.checked_scope()
    operator = administrator()
    if args[1] == "inspect":
        return inspect(scope, operator)

    pair = settings()
    require(absent(INTENT) and not history(), "Prior attempt.")
    directory = Path(args[2])
    records, checks = plan.inventory(scope, operator)
    digest = fingerprint(scope, records, pair, operator)
    applying = args[1] == "install"
    if applying:
        require(private(PLAN) == digest and checks[access.QUEUE_POLICY], "Unmatched preview or additional access.")
        for value in pair.values():
            issuer = urlsplit(value["issuer"]).hostname.lower().rstrip(".")
            require(issuer != "invalid" and not issuer.endswith(".invalid"), "Rehearsal only.")
    else:
        require(absent(PLAN), "Prior preview.")

    idle = access.baseline(scope, allow_detached=True)
    template = Path(host.template(directory, plan.model.TEST)).read_bytes()
    require(sha256(template).hexdigest() == plan.model.TEST[1], "Changed template.")
    require(plan.preview(directory, pair, operator=operator) == (scope, (records, checks)),
            "Different inventory during preview.")
    require(access.baseline(scope, allow_detached=True) == idle and host.checked_scope() == scope
            and administrator() == operator and plan.inventory(scope, operator) == (records, checks)
            and settings() == pair and not history(), "TEST changed.")
    if not applying:
        reserve(PLAN, digest)
        return ("PREVIEW - two TEST Edge bindings. No deployment." +
                ("" if checks[access.QUEUE_POLICY] else " Unexpected queue data access requires review."))

    require(private(PLAN) == digest and fingerprint(scope, records, settings(), administrator()) == digest,
            "Changed receipt.")
    properties = {"mode": "Incremental", "template": json.loads(template),
                  "parameters": {"provision": {"value": True}, "bindings": {"value": pair}}}
    reserve(INTENT, digest)
    status = write_once("PUT", target(scope), VERSION, properties)
    require(status == 201, "First submission unconfirmed.")
    for _ in range(36):
        state = host.read_resource(target(scope), VERSION)["properties"]["provisioningState"]
        if state == "Succeeded":
            return inspect(scope, operator)
        require(state in ("Accepted", "Running", "Creating"), "Unexpected deployment state.")
        time.sleep(5)
    raise RuntimeError("Still pending.")


def main(args):
    os.environ.pop("EDGE_FEDERATION", None)
    try:
        with redirect_stdout(io.StringIO()):
            result = run(args)
        print(result)
        return 0
    except (Exception, KeyboardInterrupt):
        print("STOP - TEST federation unconfirmed. Use TEST inspect and review privately. Do not retry a write.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
