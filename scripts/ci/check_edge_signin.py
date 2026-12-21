"""IM-111 (#17). Check TEST workload sign-in on Apple Silicon without a data client."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import sys
import tempfile
import time
from uuid import UUID, uuid4

import azure_direct_access as access
from azure_test import checked_scope, require

EDGE = Path(__file__).resolve().parents[1] / "direct" / "edge"


def load(name):
    spec = importlib.util.spec_from_file_location(name, EDGE / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


storage = load("check_storage")
projection = load("project_identity")


def apple(*args, data=None):
    # Forward no Azure settings to the engine. Private input goes only to the
    # one guest's standard input, never the process arguments or environment.
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "USER", "LOGNAME") if k in os.environ}
    return subprocess.run(["container", *args], input=data, stdin=subprocess.DEVNULL if data is None else None,
                          env=env, capture_output=True, check=True, timeout=90).stdout


PLATFORM = {"os": "linux", "architecture": "amd64"}


def local_image():
    image, _ = storage.edge.release()
    digest = image.split("@")[1]
    inventory = json.loads(apple("image", "list", "--format", "json"))
    cached, = [item for item in inventory if item["configuration"]["name"] == image]
    # Apple Container wraps a single manifest in a local index. Bind the
    # stopped guest to this index and require exactly the pinned variant.
    variant, = cached["variants"]
    require(variant["digest"] == digest and variant["platform"] == PLATFORM
            and re.fullmatch("[0-9a-f]{64}", cached["id"]), "Missing pinned Linux image.")
    return image, "sha256:" + cached["id"]


def host_files():
    parent = storage.edge.identity_dir(storage.POD, "storage").parent
    info = parent.stat()
    require(parent.resolve(strict=True) == parent and info.st_uid == os.getuid()
            and info.st_mode & 0o7777 == 0o700 and parent.is_dir(), "Unexpected identity directory.")
    pair = access.expected_trust(projection.private_input(parent / "bindings.json").decode("utf-8"))
    keys = {role: projection.private_input(parent / (role + ".pem")) for role in access.PURPOSES}
    return parent, pair, keys


def authorize_host():
    with redirect_stdout(io.StringIO()):
        scope = checked_scope()
    records = access.identity_records(scope)
    require(not records.bindings["dispatcher"] and all(len(records.bindings[p]) == 1 for p in access.PURPOSES),
            "Missing or unexpected federation.")
    parent, pair, keys = host_files()
    require(all(access.matches_binding(records.bindings[p], pair[p]) for p in access.PURPOSES),
            "Unexpected binding.")
    checks = access.assignments(scope, records.owners)
    required = {item.label for item in access.grants(scope).values()} | {access.RESTRICTED, access.QUEUE_POLICY}
    require(set(checks) == required and all(checks.values()), "Unverified role inventory.")
    with redirect_stdout(io.StringIO()):
        require(checked_scope() == scope and access.identity_records(scope) == records, "Identity change.")
    return scope, records, parent, pair, keys


def check_guest(name, image, snapshot, command):
    item, = json.loads(apple("inspect", name))
    config = item["configuration"]
    process = config["initProcess"]
    require(item["id"] == config["id"] == name and item["status"]["state"] == "stopped"
            and config["image"]["reference"] == image[0]
            and config["image"]["descriptor"]["digest"] == image[1]
            and config["platform"] == PLATFORM and config["readOnly"] is True
            and config["capDrop"] == ["ALL"] and not config["capAdd"]
            and not config["publishedPorts"] and not config["publishedSockets"]
            and process["user"] == {"raw": {"userString": "1654:1654"}}
            and process["executable"] == "dotnet" and process["terminal"] is False
            and process["arguments"] == list(command), "Unexpected guest.")
    mounts = config["mounts"]
    dll = "/app/" + storage.NAME
    require(len(mounts) == 2 and any(m["destination"] == "/tmp" and m["type"] == {"tmpfs": {}} for m in mounts)
            and any(m["destination"] == dll and m["source"] == str(snapshot) and m["options"] == ["ro"]
                    and m["type"] == {"virtiofs": {}} for m in mounts), "Unexpected guest mounts.")


def exchange(snapshot, image, purpose, client, token, valid_from, expiry, probe=None):
    tenant = UUID(os.environ["EXPECTED_TENANT"])
    require(tenant.int and UUID(client).int and tenant != UUID(client), "Unexpected identity.")
    name = "im111-signin-" + uuid4().hex
    if probe is None:
        mode = ("sign-in", purpose)
    else:
        require(purpose == "storage", "A storage check needs the storage identity.")
        action, run, allowed = probe
        mode = ("mac-storage", action, run)
    command = ("exec", "--runtimeconfig", "/app/Intelliman.Server.runtimeconfig.json",
               "--depsfile", "/app/Intelliman.Server.deps.json", "/app/" + storage.NAME,
               "TEST", *mode)
    created = apple("create", "--name", name, "--platform", "linux/amd64", "--rosetta", "-i",
                    "--cap-drop", "ALL", "--user", "1654:1654", "--read-only", "--tmpfs", "/tmp",
                    "--entrypoint", "dotnet", "--volume", f"{snapshot}:/app/{storage.NAME}:ro", image[0], *command)
    try:
        require(created.strip() == name.encode("ascii"), "Unexpected guest ID.")
        check_guest(name, image, snapshot, command)
        require(valid_from <= time.time() < expiry, "Expired input.")
        if probe is not None:
            require(expiry > time.time() + 60, "Insufficient lifetime for storage check.")
        data = f"{tenant}\n{client}\n{valid_from}\n{expiry}\n".encode("ascii") + token
        if probe is not None:
            # Save the reconciliation key before any possible storage request.
            print("Run " + run, flush=True)
        output = apple("start", "--attach", "--interactive", name, data=data)
        if probe is not None:
            return storage.report(output.decode("ascii"), allowed)
        require(output == f"TEST {purpose} sign-in verified\n".encode("ascii"), "Unconfirmed exchange.")
        return f"TEST {purpose} sign-in verified. No data access or delivery checked."
    finally:
        deleted = apple("delete", "--force", name)
        require(deleted.strip() == name.encode("ascii"), "Unconfirmed guest removal.")


def main(args, stream, *, probe=None):
    os.environ.pop("EDGE_FEDERATION", None)
    stage = "Mac prerequisites"
    try:
        require(platform.system() == "Darwin" and platform.machine() == "arm64" and os.getuid() != 0,
                "Use the Apple Silicon operator account.")
        require(len(args) == 3 and args[0] == "TEST" and args[1] in access.PURPOSES
                and stat.S_ISFIFO(os.fstat(stream.fileno()).st_mode),
                "Expected one workload and private input.")
        purpose = args[1]
        assembly = storage.verified_assembly(args[2])
        image = local_image()
        stage = "TEST trust and role inventory"
        scope, records, parent, pair, keys = authorize_host()
        stage = "signed assertion verification"
        with tempfile.TemporaryDirectory(dir=parent) as work, tempfile.TemporaryDirectory(dir="/tmp") as app:
            snapshot = Path(app).resolve() / storage.NAME
            with snapshot.open("xb") as file:
                file.write(assembly)
            snapshot.chmod(0o444)
            token = stream.read(projection.LIMIT + 2).removesuffix(b"\n")
            require(0 < len(token) <= projection.LIMIT, "Invalid input size.")
            _, start, end = projection.verify(token, pair[purpose], keys[purpose], Path(work))
            # The issuer pipe can block. Recheck the complete target before the
            # exchange and reject a concurrent permission or key change.
            stage = "TEST pre-exchange inventory"
            require(authorize_host() == (scope, records, parent, pair, keys)
                    and local_image() == image and start <= time.time() < end, "Changed target or expired input.")
            stage = "TEST identity exchange" if probe is None else "TEST storage check"
            report = exchange(snapshot, image, purpose, records.clients[purpose], token, start, end, probe)

        stage = "TEST sign-in confirmation" if probe is None else "TEST storage confirmation"
        require(authorize_host() == (scope, records, parent, pair, keys) and start <= time.time() < end,
                "Changed settings or expired input.")
        print(report)
        return 0
    except Exception as error:
        if probe is not None and stage in ("TEST storage check", "TEST storage confirmation"):
            print(storage.failed_stage(error) + ". If a run ID was printed, inspect only. Do not repeat a write.",
                  file=sys.stderr)
        else:
            print(f"STOP - {stage} not confirmed. No automatic retry.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], sys.stdin.buffer))
