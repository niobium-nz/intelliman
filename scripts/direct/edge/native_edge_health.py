"""Read-only, standard-library native Edge inventory, no Node or provider calls."""
import json
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import sys


def require(condition):
    if not condition:
        raise ValueError("Native Edge host inventory unavailable.")


SYSTEM_PODMAN = "/usr/bin/podman"
# Previously installed, independently verified TEST-only rootless reader engine.
# A new engine release requires a reviewed host package/graph admission update;
# never discover and execute an arbitrary binary from a mailbox or directory.
READER_ENGINE = "isolated-reader-engine-6.2.1-8757ea4fc631"


def podman(args, executable=SYSTEM_PODMAN, *, runtime_dir=None):
    env = {k: os.environ[k] for k in ("PATH", "HOME", "XDG_RUNTIME_DIR") if k in os.environ}
    if runtime_dir is not None:
        # The separately installed, pinned Reader wrapper owns its
        # private admission runroot, not the systemd user's runroot.
        env["XDG_RUNTIME_DIR"] = str(runtime_dir)
    result = subprocess.run([executable, "--remote=false", *args], timeout=10, check=True,
                            stdin=subprocess.DEVNULL, capture_output=True, env=env)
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


def native_stores(stage, uid, home=Path.home):
    # The existing system graph owns storage identity metadata; the isolated reader
    # engine owns its separate saved-session graph. Never report just one as all.
    require(stage == "TEST")
    h = home()
    require(h.is_absolute() and h.resolve(strict=True) == h and h.stat().st_uid == uid)
    reader_root = h / READER_ENGINE
    reader = reader_root / "bin" / "podman"
    require(reader.resolve(strict=True) == reader and reader.is_file()
            and reader.stat().st_uid == uid and stat.S_IMODE(reader.stat().st_mode) == 0o500)
    # The exact installed Reader wrapper refuses a different runtime
    # directory even when a systemd user bus exists. Validate only its
    # owner-private existing directory; do not create or chmod it, and
    # leave the system Podman's ordinary runtime environment untouched.
    runtime = h / ".run"
    info = runtime.lstat()
    require(runtime.resolve(strict=True) == runtime and stat.S_ISDIR(info.st_mode)
            and info.st_uid == uid and stat.S_IMODE(info.st_mode) == 0o700)
    return ((podman, str(h / ".local/share/containers/storage")),
            (lambda args: podman(args, str(reader), runtime_dir=runtime), str(reader_root / "graph")))


def inspect_graph(stage, runner, expected_root, disk):
    require(runner(["info", "--format", "{{.Host.Security.Rootless}} {{.Host.OS}} {{.Host.Arch}}"])
            == "true linux amd64")
    root = runner(["info", "--format", "{{.Store.GraphRoot}}"])
    require(isinstance(root, str) and root.startswith("/") and len(root) < 4096 and "\n" not in root and "\x00" not in root
            and (expected_root is None or root == expected_root))
    info = disk(root)
    free = info.f_bavail * info.f_frsize
    require(type(free) is int and 0 <= free < 2**53)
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
    return root, free, own, running, unknown, additional


def inspect(stage, *, runner=None, stores=None, disk=os.statvfs, memory=available_memory,
            machine=lambda: (sys.platform, platform.machine(), os.getuid())):
    require(stage in ("TEST", "PROD") and not (runner is not None and stores is not None))
    system, arch, uid = machine()
    require(system == "linux" and arch in ("x86_64", "amd64") and type(uid) is int and uid > 0)
    if runner is not None:  # Synthetic test injection only.
        stores = ((runner, None),)
    elif stores is None:
        stores = native_stores(stage, uid)
    require(isinstance(stores, (list, tuple)) and 1 <= len(stores) <= 2)
    observed = [inspect_graph(stage, run, root, disk) for run, root in stores]
    require(len({item[0] for item in observed}) == len(observed))  # distinct actual graphs, no double count
    free = min(row[1] for row in observed)
    own, running, unknown, additional = (sum(row[index] for row in observed) for index in range(2, 6))
    ram = memory()
    require(type(ram) is int and 0 <= ram < 2**53)
    return {"environment": stage, "engineVerified": True, "graphFreeBytes": free, "memoryFreeBytes": ram,
            "observedOwnPods": own, "observedRunningPods": running, "unconfirmedOwnPods": unknown,
            "additionalPodCount": additional, "readOnly": True, "allOwnedPodsStopped": running == 0 and unknown == 0,
            "providerContact": False, "mutations": 0}
