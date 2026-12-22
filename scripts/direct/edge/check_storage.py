"""IM-111 (#17). Explicit TEST-only check of the Edge storage projection, without a watcher."""
import hashlib
import importlib.util
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import uuid


ROOT = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("stage_edge", ROOT / "stage_edge.py")
edge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(edge)

POD = "intelliman-edge-test"
NAME = "Intelliman.EdgeStorageCheck.dll"
ASSEMBLY = ROOT / "storage" / "bin" / "Release" / "net10.0" / NAME
TARGETS = ("SourceObservations", "FacebookPollProgress", "media")
READER_MODE = "reader-readback"
READER_SUCCESS = "Reader readback verified: two TEST observations and one exact image."
PAGE_MODE = "page-readback"
PAGE_SUCCESS = "Page readback verified: one TEST observation and the expected images."
READBACK = {READER_MODE: READER_SUCCESS, PAGE_MODE: PAGE_SUCCESS}
READER_REQUEST_MAX = 8192


def verified_assembly(digest):
    if (not re.fullmatch("[0-9a-f]{64}", digest) or ":" in str(ASSEMBLY)
            or ASSEMBLY.resolve(strict=True) != ASSEMBLY or not ASSEMBLY.is_file()
            or stat.S_IMODE(ASSEMBLY.stat().st_mode) not in (0o444, 0o644)):
        raise ValueError()
    verified = ASSEMBLY.read_bytes()
    if hashlib.sha256(verified).hexdigest() != digest:
        raise ValueError()
    return verified


def request(args):
    if len(args) == 2 and args[0] == "verify":
        run = uuid.uuid4().hex
        allowed = ("verified",)
    elif len(args) == 3 and args[0] == "inspect" and re.fullmatch("[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}", args[2]):
        run = args[2]
        allowed = ("present", "absent")
    else:
        raise ValueError()

    return run, allowed


def check(args):
    mode = args[0] if len(args) == 2 and args[0] in READBACK else None
    if mode:
        criteria = sys.stdin.buffer.read(READER_REQUEST_MAX + 1)
        if not 0 < len(criteria) <= READER_REQUEST_MAX:
            raise ValueError()
    else:
        run, allowed = request(args)
    verified = verified_assembly(args[1])
    image, image_id = edge.release()
    edge.check_local_image(image, image_id)
    edge.check_identities(POD)
    for key in ("storage-tenant", "storage-client"):
        edge.podman("secret", "exists", POD + "-" + key)

    # A concurrent rebuild can change the original path during preflight. Mount only
    # the bytes checked above, in a new private directory outside the build tree.
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="intelliman-check-") as folder:
        snapshot = Path(folder) / NAME
        with snapshot.open("xb") as handle:
            handle.write(verified)
        snapshot.chmod(0o444)
        if mode:
            result = run_readback(snapshot, image, mode, criteria)
        else:
            result = run_check(snapshot, image, args[0], run)
    if mode:
        success = READBACK[mode]
        if result not in (success, success + "\n"):
            raise ValueError()
        print(success)
    else:
        print(report(result, allowed))


def report(result, allowed):
    lines = result.splitlines()
    if len(lines) != len(TARGETS) or any(line not in [name + " " + state for state in allowed]
                                        for name, line in zip(TARGETS, lines)):
        raise ValueError()
    return "\n".join(lines)


def container_args(snapshot, image):
    return (
        "--network=pasta:-t,none,-u,none,-T,none,-U,none", "--user=1654:1654",
        *edge.azure(POD, "storage"), "--volume", f"{snapshot}:/app/{NAME}:ro",
        "--entrypoint=dotnet", image, "exec", "--runtimeconfig", "/app/Intelliman.Server.runtimeconfig.json",
        "--depsfile", "/app/Intelliman.Server.deps.json", "/app/" + NAME, "TEST")


def run_check(snapshot, image, mode, run):
    # Print before starting so an interrupted write can always be inspected by ID.
    print("Run " + run, flush=True)
    return edge.podman(
        "run", "--rm", "--name=" + POD + "-storage-check", *edge.COMMON,
        *container_args(snapshot, image), mode, run)


def run_readback(snapshot, image, mode, criteria):
    # Put the private criteria on stdin only. This container mounts no reader
    # volume, provider API key, broker identity, or runtime settings.
    result = subprocess.run(
        ["podman", "--remote=false", "run", "--rm", "--interactive",
         "--name=" + POD + "-" + mode, *edge.COMMON,
         *container_args(snapshot, image), mode],
        input=criteria, capture_output=True, check=True, timeout=90)
    return result.stdout.decode("ascii")


def failed_stage(error):
    if (isinstance(error, subprocess.CalledProcessError) and error.returncode == 2
            and isinstance(error.stdout, (str, bytes))):
        text = error.stdout.decode("ascii", errors="replace") if isinstance(error.stdout, bytes) else error.stdout
        lines = text.splitlines()
        if lines and re.fullmatch(
                r"STOP (setup|(SourceObservations|FacebookPollProgress) (lookup|insert|readback|cleanup)"
                r"|media (lookup|upload|readback|cleanup))", lines[-1]):
            return lines[-1]
    return "STOP Edge storage check"


def main(args):
    try:
        check(args)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        if args[:1] == [READER_MODE]:
            print("STOP TEST reader readback. No write was requested.", file=sys.stderr)
        elif args[:1] == [PAGE_MODE]:
            print("STOP TEST Page readback. No write was requested.", file=sys.stderr)
        else:
            print(failed_stage(error) + ". If a run ID was printed, inspect only. Do not repeat a write.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
