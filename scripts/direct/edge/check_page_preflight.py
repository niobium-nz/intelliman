"""IM-112 (#18). Run the pinned TEST Page reader only; no Azure setup or sender."""
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile


SPEC = importlib.util.spec_from_file_location("check_storage", Path(__file__).with_name("check_storage.py"))
storage = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(storage)
edge = storage.edge
NAME = "intelliman-edge-test-public-preflight"
FAILURE = re.compile(r"STOP TEST Page preflight: provider (Access|Response|Pagination|Media)\.")


def command(snapshot, image, backend="ScrapeCreatorsPublic"):
    return (
        "podman", "--remote=false", "run", "--rm", "--interactive", "--name=" + NAME,
        *edge.COMMON, "--http-proxy=false", "--network=pasta:-t,none,-u,none,-T,none,-U,none",
        "--user=1654:1654", edge.secret(storage.POD, *edge.PAGE_CREDENTIALS[backend]),
        "--env=INTELLIMAN_PAGE_PREFLIGHT_BACKEND=" + backend,
        "--volume", f"{snapshot}:/app/{storage.NAME}:ro",
        "--entrypoint=dotnet", image, "exec", "--runtimeconfig", "/app/Intelliman.Server.runtimeconfig.json",
        "--depsfile", "/app/Intelliman.Server.deps.json", "/app/" + storage.NAME, "TEST", "page-preflight")


def checked_output(raw):
    if len(raw) > 512:
        raise ValueError()
    got = json.loads(raw, object_pairs_hook=edge.bindings.unique)
    if (not isinstance(got, dict) or got.keys() != {"captionSha256", "photoSha256", "contentType"}
            or got["contentType"] not in ("image/jpeg", "image/png")
            or any(not edge.bindings.matches("[a-f0-9]{64}", got[key]) for key in
                   ("captionSha256", "photoSha256"))):
        raise ValueError()
    return got


def run(args, stream):
    if len(args) not in (1, 2) or (len(args) == 2 and args[1] != "--lurkapi") or stream.isatty():
        raise ValueError()
    backend = "LurkApiPublic" if len(args) == 2 else "ScrapeCreatorsPublic"
    criteria = stream.read(storage.READER_REQUEST_MAX + 1)
    if not 0 < len(criteria) <= storage.READER_REQUEST_MAX:
        raise ValueError()
    checked = storage.verified_assembly(args[0])
    image, image_id = edge.release()
    if backend == "LurkApiPublic":
        edge.check_local_image(image, image_id, trial=True, lurk=True)
    else:
        edge.check_local_image(image, image_id, trial=True)
    edge.podman("secret", "exists", storage.POD + "-" + edge.PAGE_CREDENTIALS[backend][0])
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="intelliman-page-preflight-") as folder:
        snapshot = Path(folder) / storage.NAME
        with snapshot.open("xb") as fd:
            fd.write(checked)
        snapshot.chmod(0o444)
        result = subprocess.run(command(snapshot, image, backend), input=criteria, capture_output=True, timeout=100)
    if result.returncode:
        label = result.stdout.decode("ascii", errors="replace").strip()
        if result.returncode == 2 and FAILURE.fullmatch(label):
            print(label, file=sys.stderr)
            return 2
        raise ValueError()
    print(json.dumps(checked_output(result.stdout), separators=(",", ":")))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(run(sys.argv[1:], sys.stdin.buffer))
    except (ValueError, TypeError, OSError, subprocess.SubprocessError, RecursionError):
        sys.exit("STOP TEST Page preflight unconfirmed. No broker or destination was connected.")
