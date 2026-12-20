"""IM-108 (#14). Initialize a new reader volume offline, without starting a session."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage_edge as edge


# Create the lock file exclusively. A previous attempt, even an interrupted one,
# must be inspected by the operator. Never open an existing lock for writing.
CLAIM = """
const fs = require('node:fs');
const root = '/app/.sessions';
if (!fs.lstatSync(root).isDirectory() || fs.readdirSync(root).length) process.exit(2);
fs.closeSync(fs.openSync(root + '/.owner', 'wx', 0o600));
"""
LOCKED = 'node -e "$1"; exec flock --no-fork --nonblock /app/.sessions/.owner node -e "$2"'
CONFIRMED = "New reader configuration verified stopped."


def prepare(environment):
    if environment not in ("TEST", "PROD"):
        raise ValueError("Invalid reader environment.")
    volume = "intelliman-edge-" + environment.lower() + "-reader-auth"
    edge.check_local_image(edge.WAHA, edge.WAHA_ID)
    row, = json.loads(edge.podman("volume", "inspect", volume))
    if (row["Name"] != volume or row["Driver"] != "local" or row["Scope"] != "local"
            or row["Options"] not in ({}, None) or row["MountCount"] != 0
            or edge.podman("ps", "--all", "--filter", "volume=" + volume, "--quiet")):
        raise ValueError("Expected an unused local reader volume.")
    script = Path(__file__).with_name("prepare-reader.cjs").read_text(encoding="utf-8")
    result = edge.podman("run", "--rm", "--network=none", *edge.COMMON,
                         "--volume", f"{volume}:/app/.sessions:nocreate,nocopy",
                         "--entrypoint=/usr/bin/tini", edge.WAHA, "--", "sh", "-ec",
                         LOCKED, "prepare", CLAIM, script)
    if result != CONFIRMED:
        raise ValueError("Unconfirmed reader preparation.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("environment", choices=("TEST", "PROD"))
    args = parser.parse_args()
    try:
        prepare(args.environment)
    except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError):
        sys.exit("Reader preparation unconfirmed. Preserve the volume and inspect privately. Do not retry.")
    print(CONFIRMED)
