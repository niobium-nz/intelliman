"""Read-only, standard-library native Edge inventory, no Node or provider calls."""
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys


def require(condition):
    if not condition:
        raise ValueError("Native Edge host inventory unavailable.")


def podman(args):
    result = subprocess.run(["podman", "--remote=false", *args], timeout=10, check=True,
                            stdin=subprocess.DEVNULL, capture_output=True,
                            env={k: os.environ[k] for k in ("PATH", "HOME", "XDG_RUNTIME_DIR") if k in os.environ})
    require(len(result.stdout) <= 512 * 1024)
    return result.stdout.decode("utf-8").strip()


def available_memory():
    # Linux MemAvailable includes readily reclaimable pages, not only empty RAM.
    with Path("/proc/meminfo").open(encoding="ascii") as stream:
        text = stream.read(16385)
    require(len(text) <= 16384)
    rows = re.findall(r"^MemAvailable:\s+([0-9]+) kB$", text, flags=re.MULTILINE)
    require(len(rows) == 1)
    return int(rows[0]) * 1024


def inspect(stage, *, runner=podman, disk=os.statvfs, memory=available_memory,
            machine=lambda: (sys.platform, platform.machine(), os.getuid())):
    require(stage in ("TEST", "PROD"))
    system, arch, uid = machine()
    require(system == "linux" and arch in ("x86_64", "amd64") and type(uid) is int and uid > 0)
    require(runner(["info", "--format", "{{.Host.Security.Rootless}} {{.Host.OS}} {{.Host.Arch}}"])
            == "true linux amd64")
    root = runner(["info", "--format", "{{.Store.GraphRoot}}"])
    require(isinstance(root, str) and root.startswith("/") and len(root) < 4096 and "\n" not in root and "\x00" not in root)
    stat = disk(root)
    free = stat.f_bavail * stat.f_frsize
    ram = memory()
    require(type(free) is int and type(ram) is int and 0 <= free < 2**53 and 0 <= ram < 2**53)
    rows = json.loads(runner(["pod", "ps", "--format", "json"]))
    require(isinstance(rows, list) and len(rows) <= 200)
    prefix = "intelliman-edge-" + stage.lower()
    seen, own, running, unknown, additional = set(), 0, 0, 0, 0
    for row in rows:
        require(isinstance(row, dict))
        name, state = row.get("Name", row.get("name")), row.get("Status", row.get("status"))
        require(isinstance(name, str) and name not in seen and isinstance(state, str))
        seen.add(name)
        if name != prefix and not re.fullmatch(re.escape(prefix) + r"-p-[a-f0-9]{64}", name):
            additional += 1
            continue
        own += 1
        if state.casefold() == "running": running += 1
        elif state.casefold() not in ("stopped", "created", "exited"): unknown += 1
    return {"environment": stage, "engineVerified": True, "graphFreeBytes": free, "memoryFreeBytes": ram,
            "observedOwnPods": own, "observedRunningPods": running, "unconfirmedOwnPods": unknown,
            "additionalPodCount": additional, "readOnly": True, "allOwnedPodsStopped": running == 0 and unknown == 0,
            "providerContact": False, "mutations": 0}
