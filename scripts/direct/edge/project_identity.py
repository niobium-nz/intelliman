"""IM-111 (#17). Install or renew one selected-environment assertion from a trusted local issuer."""
import base64
from contextlib import contextmanager
import ctypes
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time


SPEC = importlib.util.spec_from_file_location("stage_edge", Path(__file__).with_name("stage_edge.py"))
edge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(edge)

POD = "intelliman-edge-test"
LIMIT = 32768
require = edge.bindings.require


@contextmanager
def scope(stage):
    global POD
    require(stage in ("TEST", "PROD"), "Expected explicit environment.")
    previous = POD
    POD = "intelliman-edge-" + stage.lower()
    try:
        yield
    finally:
        POD = previous


def private_input(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid()
                and stat.S_IMODE(info.st_mode) in (0o400, 0o600), "Unprotected configuration.")
        data = stream.read(LIMIT + 1)
        require(0 < len(data) <= LIMIT, "Invalid configuration size.")
        return data


def decode(segment):
    require(re.fullmatch(rb"[A-Za-z0-9_-]+", segment), "Invalid assertion encoding.")
    data = base64.urlsafe_b64decode(segment + b"=" * (-len(segment) % 4))
    require(base64.urlsafe_b64encode(data).rstrip(b"=") == segment, "Noncanonical encoding.")
    return data


def verify(token, binding, public_key, scratch):
    header, payload, signature = token.split(b".")
    # The issuer, verification key and algorithm are chosen by the host.
    # Never follow a URL or select another key from token metadata.
    options = json.loads(decode(header).decode("utf-8"), object_pairs_hook=edge.bindings.unique)
    require(isinstance(options, dict) and options.get("alg") == "RS256"
            and not {"crit", "b64", "jku", "jwk", "x5u"}.intersection(options), "Unsupported signature.")
    require(public_key.startswith(b"-----BEGIN PUBLIC KEY-----")
            and public_key.strip().endswith(b"-----END PUBLIC KEY-----")
            and public_key.count(b"-----BEGIN ") == 1, "Expected one public key.")
    key = scratch / "issuer.pem"
    key.write_bytes(public_key)
    # Keep the signature off disk. A malformed input must never block on
    # filling the pipe before OpenSSL has opened its read end.
    raw = decode(signature)
    reader, writer = os.pipe()
    with os.fdopen(reader, "rb") as source:
        with os.fdopen(writer, "wb", buffering=0) as target:
            os.set_blocking(writer, False)
            require(target.write(raw) == len(raw), "Signature too large.")
        subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(key), "-sigopt", "rsa_padding_mode:pkcs1",
                        "-signature", f"/dev/fd/{source.fileno()}"], input=header + b"." + payload,
                       pass_fds=(source.fileno(),), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=True, timeout=10)
    claims = json.loads(decode(payload).decode("utf-8"), object_pairs_hook=edge.bindings.unique)
    audience = edge.bindings.AUDIENCE
    require(isinstance(claims, dict) and claims.get("iss") == binding["issuer"]
            and claims.get("sub") == binding["subject"] and claims.get("aud") in (audience, [audience]),
            "Wrong workload.")
    issued, start, expires = claims.get("iat"), claims.get("nbf", 0), claims.get("exp")
    require(all(type(v) is int for v in (issued, start, expires))
            and issued > 0 and start >= 0 and max(issued, start) <= time.time() < expires, "Invalid lifetime.")
    return issued, max(issued, start), expires


def mapped(path):
    require(edge.podman("unshare", "stat", "-c", "%u:%g:%a", str(path)) == "1654:1654:400",
            "Incorrect identity file ownership.")


def current(folder, operation):
    target = folder / "token"
    entries = list(folder.iterdir())
    if operation == "install":
        require(not entries, "Install requires an empty directory.")
        return None
    require(operation == "refresh" and entries == [target], "Refresh requires an existing assertion.")
    item = target.lstat()
    require(stat.S_ISREG(item.st_mode) and item.st_nlink == 1 and 0 < item.st_size <= LIMIT,
            "Unexpected current file.")
    mapped(target)
    return item.st_dev, item.st_ino, item.st_mtime_ns, item.st_ctime_ns


def install(candidate, target):
    # Linux renameat2(RENAME_NOREPLACE) fails atomically if another installer
    # won the race. A hard link to a mapped UID file can be rejected by Linux.
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    cwd, no_replace = -100, 1
    if rename(cwd, os.fsencode(candidate), cwd, os.fsencode(target), no_replace) != 0:
        raise OSError(ctypes.get_errno(), "Cannot install assertion.")


def require_host():
    require(os.getuid() != 0 and edge.podman("info", "--format",
            "{{.Host.Security.Rootless}} {{.Host.OS}} {{.Host.Arch}}") == "true linux amd64",
            "Use local rootless Podman.")


@contextmanager
def exclusive():
    # A foreground issuer holds the same lease as a single projection, including between cycles.
    storage, bus = edge.identity_directories(POD)
    parent = storage.parent
    lock = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        originals = (os.fstat(lock), storage.stat(), bus.stat())

        def directories():
            paths = edge.identity_directories(POD)
            require(paths == [storage, bus] and all(os.path.samestat(old, path.stat())
                    for old, path in zip(originals, [parent, *paths], strict=True)), "Identity mount changed.")
            return {"storage": storage, "publisher": bus}

        directories()
        yield directories
    finally:
        os.close(lock)


def project(directories, purpose, operation, token, *, prior=None):
    folder = directories()[purpose]
    parent = folder.parent
    target = folder / "token"
    previous = current(folder, operation)
    require(prior is None or previous == prior, "Assertion changed.")
    bindings = private_input(parent / "bindings.json")
    expected = edge.bindings.expected_trust(bindings.decode("utf-8"))
    public_key = private_input(parent / (purpose + ".pem"))
    # Never stage a partial assertion inside a mounted directory.
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        scratch = Path(tmp)
        issued, valid_from, expires = verify(token, expected[purpose], public_key, scratch)
        # Preserve issuance time as mtime. A delayed refresh must not undo a newer assertion.
        require(previous is None or issued * 10**9 > previous[2], "Stale refresh.")
        candidate = scratch / "assertion"
        with candidate.open("xb") as stream:
            stream.write(token)
            stream.flush()
            os.fchmod(stream.fileno(), 0o400)
            os.utime(stream.fileno(), ns=(issued * 10**9, issued * 10**9))
            os.fsync(stream.fileno())
        edge.podman("unshare", "chown", "1654:1654", str(candidate))
        mapped(candidate)
        prepared = candidate.lstat()
        require(prepared.st_mtime_ns == issued * 10**9
                and private_input(parent / "bindings.json") == bindings
                and private_input(parent / (purpose + ".pem")) == public_key
                and current(folder, operation) == previous and directories()[purpose] == folder
                and valid_from <= time.time() < expires,
                "Projection changed or expired during preparation.")
        if previous is None:
            install(candidate, target)
        else:
            os.replace(candidate, target)
        mapped(target)
        installed = target.lstat()
        require(os.path.samestat(prepared, installed) and installed.st_mtime_ns == issued * 10**9
                and valid_from <= time.time() < expires, "Cannot confirm installed assertion.")
    directories()
    return installed.st_dev, installed.st_ino, installed.st_mtime_ns, installed.st_ctime_ns


def main(args, stream):
    os.environ.pop("EDGE_FEDERATION", None)
    try:
        require(len(args) == 3 and args[0] in ("TEST", "PROD") and args[1] in edge.bindings.PURPOSES
                and args[2] in ("install", "refresh") and not stream.isatty(), "Invalid request.")
        require_host()
        token = stream.read(LIMIT + 2).removesuffix(b"\n")
        require(0 < len(token) <= LIMIT, "Invalid input size.")
        with scope(args[0]), exclusive() as directories:
            project(directories, args[1], args[2], token)
        print(args[0], args[1], "assertion projected. Azure exchange unverified.")
        return 0
    except Exception:
        print("STOP - Edge projection not confirmed. Inspect file metadata privately before any further action.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], sys.stdin.buffer))
