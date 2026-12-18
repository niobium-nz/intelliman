"""IM-111 (#17). Stage the published TEST package on an empty GitHub-hosted runner."""
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import secrets
import subprocess
import sys


SOURCE = Path(__file__).resolve().parents[1] / "direct" / "edge" / "stage_edge.py"
SPEC = importlib.util.spec_from_file_location("stage_edge", SOURCE)
edge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(edge)

# Published by protected run 50388339594. Check the config ID as well as the manifest.
IMAGE = "docker.io/niobiumnz/intelliman@sha256:7c1b119d3ec1b87e63c27013262eb69a2b4cd944aaa6662f31cc24ae49638521"
SERVER_ID = "f5ab96eb297a32202dc1c903f4dadf9c2cf9320d16015abb5a6fd3dd02080905"
READER_ID = "1cc6e7c1937ff11eb3358d9eccfdabe25eacad4952117f16937bb21536a700a1"
POD = "intelliman-edge-test"
VOLUME = POD + "-reader-auth"


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def podman(*args, data=None):
    return subprocess.run(["podman", "--remote=false", *args], input=data, capture_output=True,
                          check=True, text=True, timeout=360).stdout.strip()


def inspect(kind, name):
    value = json.loads(podman(kind, "inspect", name))
    if isinstance(value, list):
        value, = value
    return value


def check_stopped(row, owner):
    state = row["State"]
    require(row["Pod"] == owner and state["Running"] is False and state["Pid"] == 0
            and state["StartedAt"].startswith("0001-01-01T00:00:00")
            and not row["HostConfig"]["PortBindings"], "A container was started, published or in another pod.")


def check_profile(profile):
    pod = inspect("pod", POD)
    owner = pod["Id"]
    require(re.fullmatch("[a-f0-9]{64}", owner), "Invalid pod ID.")
    reader = profile != "pages"
    pages = profile != "reader"
    roles = {"server", "dapr", "reader"} if reader else {"server", "dapr"}
    require(len(pod["Containers"]) == len(roles) + 1, "Unexpected pod inventory.")
    check_stopped(inspect("container", pod["InfraContainerID"]), owner)
    for role in sorted(roles):
        row = inspect("container", POD + "-" + role)
        check_stopped(row, owner)
        require(row["HostConfig"]["ReadonlyRootfs"] is True, "Writable root filesystem.")
        expected = READER_ID if role == "reader" else SERVER_ID
        require(row["Image"].removeprefix("sha256:") == expected, "Incorrect deployed image.")
        mounts = row.get("Mounts") or []
        attached = [(m.get("Name"), m["Destination"]) for m in mounts
                    if m.get("Name") == VOLUME or m["Destination"] == "/app/.sessions"]
        require(attached == ([(VOLUME, "/app/.sessions")] if role == "reader" else []),
                "Unexpected authentication volume attachment.")
        if role == "server":
            values = set(row["Config"]["Env"])
            require({"Intelliman__Environment=TEST", "Intelliman__Role=Edge",
                     "ASPNETCORE_URLS=http://127.0.0.1:8080",
                     "Intelliman__Watchers__FacebookPage__Enabled=" + str(pages).lower(),
                     "Intelliman__Watchers__FacebookPage__Polling__Enabled=" + str(pages).lower(),
                     "Intelliman__Watchers__WhatsApp__Enabled=" + str(reader).lower(),
                     "Intelliman__Watchers__WhatsApp__Capture__Enabled=" + str(reader).lower()} <= values,
                    "Incorrect watcher settings.")
        if role == "dapr":
            require(any(m["Destination"] == "/opt/daprd" and m["RW"] is False for m in mounts)
                    and any(m["Destination"] == "/opt/components/queues.yaml" and m["RW"] is False
                            for m in mounts), "Dapr mounts missing or writable.")
    return owner


def install_secrets(names):
    for name in names:
        podman("secret", "create", POD + "-" + name, "-", data=secrets.token_hex(32))


def run(binary):
    require(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("EDGE_RUNNER") == "github-hosted"
            and os.environ.get("GITHUB_REPOSITORY") == "niobium-nz/intelliman"
            and platform.machine() == "x86_64" and platform.system() == "Linux",
            "Expected a disposable Linux x64 GitHub runner.")
    require(podman("info", "--format", "{{.Host.Security.Rootless}} {{.Host.OS}} {{.Host.Arch}}")
            == "true linux amd64", "Expected native local rootless Podman.")
    for kind in ("container", "pod", "volume", "secret"):
        options = ["--all"] if kind == "container" else []
        require(not podman(kind, "ls", *options, "--quiet"), "Runner store must be empty.")
    edge.checked_binary(binary)
    print("Preparing the Server image and synthetic settings.", flush=True)
    podman("pull", IMAGE)
    install_secrets(["settings", "storage-tenant", "storage-client", "storage-key",
                     "bus-tenant", "bus-client", "bus-key", "pages-key"])
    edge.stage("TEST", "pages", IMAGE, binary)
    first = check_profile("pages")
    require(not podman("volume", "ls", "--quiet"), "Pages unexpectedly created a volume.")
    print("PASS - stopped Pages pod without a reader image, volume or reader secrets.", flush=True)
    podman("pod", "rm", first)
    print("Preparing the pinned reader image and an empty synthetic volume.", flush=True)
    podman("pull", edge.WAHA)
    install_secrets(["reader-key", "reader-key-hash", "reader-hook", "reader-operator"])
    podman("volume", "create", VOLUME)
    created = inspect("volume", VOLUME)["CreatedAt"]
    for profile in ("reader", "both"):
        edge.stage("TEST", profile, IMAGE, binary)
        current = check_profile(profile)
        require(current != first and inspect("volume", VOLUME)["CreatedAt"] == created,
                "Reader volume changed during staging.")
        print(f"PASS - stopped {profile} pod, isolated original synthetic reader volume.", flush=True)
        if profile == "reader":
            podman("pod", "rm", current)
    print("PASS - no service started. The runner owns all disposable fixtures.")


if __name__ == "__main__":
    try:
        run(Path(sys.argv[1]))
    except subprocess.CalledProcessError as error:
        action = error.cmd[2]
        if re.fullmatch("[a-z-]+", action):
            print(f"Podman {action} failed with exit code {error.returncode}.")
        for reason in ("not found", "does not exist", "not a valid", "invalid option", "no such file",
                       "unauthorized", "too many requests", "denied", "unrecognized", "unknown flag",
                       "permission", "network", "namespace", "storage", "no space", "unsupported"):
            if reason in (error.stderr or "").lower():
                print(f"Podman reported {reason}.")
        if error.cmd[2] == "create":
            print("Container creation failed at", next((name for name in ("server", "dapr", "reader")
                                                    if POD + "-" + name in error.cmd), "unknown role"))
        sys.exit("Stopped during native staging. No activation or retry requested.")
    except RuntimeError as error:
        sys.exit(str(error))
    except Exception as error:
        import traceback
        line = traceback.extract_tb(error.__traceback__)[-1].lineno
        sys.exit(f"Native staging stopped at line {line} ({type(error).__name__}).")
