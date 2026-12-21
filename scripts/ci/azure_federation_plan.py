"""IM-111 (#17). Preview the TEST Edge trust pair locally. No apply operation."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import azure_direct_access as access
import azure_test as host
import check_federation_model as model
from azure_test import require

NAME = "intelliman-test-edge-federation"


def inventory(scope, operator=None):
    account = host.az("account", "show")
    require(account["user"]["type"] == "user", "Use the administrator CLI.")
    if operator is not None:
        require(account["user"]["name"] == operator and account["id"] == os.environ["EXPECTED_SUBSCRIPTION"]
                and account["tenantId"] == os.environ["EXPECTED_TENANT"], "Unexpected administrator.")
    records = access.identity_records(scope)
    require(not any(records.bindings.values()), "Reconcile existing federation before planning.")
    checks = access.assignments(scope, records.owners)
    require(checks[access.RESTRICTED] and all(checks[g.label] for g in access.grants(scope).values()),
            "Check scoped TEST roles first.")
    return records, checks


def check_changes(result, scope, bindings):
    require(result.get("status") == "Succeeded" and not result.get("error")
            and not result.get("potentialChanges") and not result.get("diagnostics")
            and isinstance(result.get("changes"), list), "Incomplete federation preview.")
    parents = access.identity_paths(scope)
    credentials = tuple(p.lower() + "/federatedidentitycredentials/" for p in parents.values())
    remaining = {}
    for purpose in bindings:
        parent = parents[purpose]
        name = parent.split("/")[-1].removesuffix("-identity")
        path = f"{parent}/federatedIdentityCredentials/{name}"
        remaining[path.lower()] = (purpose, name)
    for item in result["changes"]:
        require(not item.get("unsupportedReason"), "Unsupported preview entry.")
        path = item["resourceId"].lower()
        if item["changeType"] == "Ignore":
            # Ignore denotes an existing resource. Our three inventories were empty.
            require(path and not path.startswith(credentials), "Credential inventory disagrees with preview.")
            continue
        require(item["changeType"] == "Create" and item.get("before") is None, "Unexpected change.")
        require(path in remaining, "Unexpected or repeated credential.")
        purpose, name = remaining.pop(path)
        after = item["after"]
        require(after["id"].lower() == path and after["name"] == name
                and after["resourceGroup"] == host.GROUP and after["apiVersion"] == access.edge.VERSION
                and after["type"] == model.TYPE, "Unexpected target.")
        props = after["properties"]
        require(set(props) == {"issuer", "subject", "audiences"} and props["audiences"] == [access.AUDIENCE],
                "Unexpected trust policy.")
        # ARM can preserve secure parameter references in place of the private literals.
        for key, value in bindings[purpose].items():
            require(props[key] in (value, f"[parameters('bindings').{purpose}.{key}]"), "Wrong binding.")
    require(not remaining, "Expected credentials missing.")


def preview(directory, bindings, *, operator=None):
    source = Path(host.template(directory, model.TEST))
    with TemporaryDirectory() as folder:
        # Never hand the CLI a caller-controlled path after checking its contents.
        private = Path(folder)
        (private / source.name).write_bytes(source.read_bytes())
        host.template(private, model.TEST)
        scope = host.checked_scope()
        before = inventory(scope, operator)
        for selected in ({}, bindings):
            args = ["--subscription", os.environ["EXPECTED_SUBSCRIPTION"], "--resource-group", host.GROUP,
                    "--name", NAME, "--mode", "Incremental",
                    "--validation-level", "Provider", "--template-file", host.template(private, model.TEST)]
            if selected:
                path = private / "parameters.json"
                with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
                    json.dump({"provision": {"value": True}, "bindings": {"value": selected}}, file)
                args += ["--parameters", "@" + str(path)]
            result = host.az("deployment", "group", "what-if", *args, "--no-pretty-print",
                             "--no-prompt", "--result-format", "FullResourcePayloads")
            check_changes(result, scope, selected)
    require(host.checked_scope() == scope and inventory(scope, operator) == before, "Access changed during preview.")
    print("PASS - default TEST federation template proposed no changes.")
    print("PROPOSED - one binding per TEST Edge identity. No credentials applied.")
    if not before[1][access.QUEUE_POLICY]:
        print("Review unexpected queue data access before cutover.")
    return scope, before


def main(args, stream):
    os.environ.pop("EDGE_FEDERATION", None)
    try:
        require(len(args) == 1 and not stream.isatty(), "Supply the model directory and private input.")
        bindings = access.expected_trust(stream.read().decode("utf-8"))
        require(bindings, "Missing binding pair.")
        preview(Path(args[0]), bindings)
        return 0
    except Exception:
        print("STOP - TEST federation preview inconclusive. Check private inputs and existing access.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], sys.stdin.buffer))
