"""IM-111 (#17). Optional environment-isolated self-managed issuer. No network discovery, publication or trust changes."""
import base64
from contextlib import contextmanager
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
from uuid import uuid4

HERE = Path(__file__).resolve().parent
CHECKOUT = HERE.parents[2]
SPEC = importlib.util.spec_from_file_location("project_identity", HERE / "project_identity.py")
projection = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(projection)
bindings = projection.edge.bindings
require = bindings.require
ROLES = bindings.PURPOSES
POD = projection.POD
STAGE = "TEST"
LIFETIME = 600
# The pinned Dapr Go credential caches an assertion for ten minutes after its first read.
PUBLISHER_RENEWAL_LIFETIME = 900
INTERVAL = 180
CYCLE_BUDGET = 60


@contextmanager
def scope(stage):
    global POD, STAGE
    require(stage in ("TEST", "PROD"), "Expected explicit issuer environment.")
    previous = POD, STAGE
    with projection.scope(stage):
        POD, STAGE = projection.POD, stage
        try:
            yield
        finally:
            POD, STAGE = previous


def private_directory(path):
    require(path.is_absolute() and path.resolve(strict=True) == path and path.is_dir()
            and path.stat().st_uid == os.getuid() and stat.S_IMODE(path.stat().st_mode) == 0o700,
            "Private directory required.")


def separate(a, b):
    require(a != b and a not in b.parents and b not in a.parents, "Overlapping locations.")


def crypto(**request):
    # Pass the selected material only over private pipes. Do not load NODE_OPTIONS or user modules.
    return subprocess.run(["node", str(HERE / "issuer-key.cjs")], input=json.dumps(request).encode("ascii"),
                          capture_output=True, env={"PATH": os.environ["PATH"]}, check=True, timeout=15).stdout


def load():
    root = projection.edge.identity_dir(POD, "storage").parent
    private_directory(root)
    pair = bindings.expected_trust(projection.private_input(root / "bindings.json").decode("utf-8"))
    require(pair and len({value["issuer"].rsplit("/", 2)[0] for value in pair.values()}) == 1,
            "One dedicated environment metadata root required.")
    pins, keys = {}, {}
    for role in ROLES:
        # A single JWKS for both roles would let either signer assert both subjects.
        issuer = pair[role]["issuer"]
        require(re.fullmatch(r"https://(?:[a-z0-9][a-z0-9-]*[.])+[a-z0-9]+/(?:[a-z0-9_-]+/)*" + POD + "/" + role + "/", issuer),
                "Expected separate environment issuer paths.")
        pins[role] = projection.private_input(root / (role + ".pem"))
        key = json.loads(crypto(action="public", publicKey=pins[role].decode("ascii")))
        require(set(key) == {"alg", "use", "kid", "kty", "n", "e"} and key["kty"] == "RSA"
                and key["alg"] == "RS256" and key["use"] == "sig", "Unexpected key.")
        keys[role] = key
    require(len({key["n"] for key in keys.values()}) == len(ROLES), "Distinct signing keys required.")
    return root, pair, pins, keys


def documents(pair, keys):
    for role in ROLES:
        issuer = pair[role]["issuer"]
        yield Path(role, ".well-known/openid-configuration"), {
            "issuer": issuer, "jwks_uri": issuer + "openid/v1/jwks",
            "response_types_supported": ["id_token"], "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"]}
        yield Path(role, "openid/v1/jwks"), {"keys": [keys[role]]}


def public_files(inputs):
    _, pair, _, keys = inputs
    return {name: (json.dumps(body, sort_keys=True, indent=2) + "\n").encode("ascii")
            for name, body in documents(pair, keys)}


def bundle(inputs, directory, create):
    root = inputs[0]
    private_directory(directory)
    separate(directory, root)
    separate(directory, CHECKOUT)
    for private in (".intelliman-test-issuer", ".intelliman-test-federation", ".intelliman-prod-issuer", ".intelliman-prod-federation"):
        separate(directory, (Path.home() / private).resolve())
    output = directory / POD
    expected = public_files(inputs)
    if create:
        require(not list(directory.iterdir()), "Expected an empty export directory.")
        output.mkdir(mode=0o700)
        for name, data in expected.items():
            target = output / name
            target.parent.mkdir(parents=True, mode=0o700)
            with target.open("xb") as file:
                file.write(data)
    require(list(directory.iterdir()) == [output], "Unexpected files alongside the public tree.")
    private_directory(output)
    entries = set(expected) | {p for name in expected for p in name.parents if p != Path(".")}
    require({p.relative_to(output) for p in output.rglob("*")} == entries, "Unexpected document set.")
    for name in entries:
        item = output / name
        require(item.resolve(strict=True) == item, "Unexpected link.")
        if name in expected:
            require(projection.private_input(item) == expected[name], "Unexpected issuer metadata.")
        else:
            private_directory(item)
    require(inputs == load() and list(directory.iterdir()) == [output]
            and {p.relative_to(output) for p in output.rglob("*")} == entries, "Configuration changed.")


def encode(value):
    data = json.dumps(value, separators=(",", ":")).encode("ascii")
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def assertion(inputs, role, *, renewing=False):
    lifetime = PUBLISHER_RENEWAL_LIFETIME if renewing and role == "publisher" else LIFETIME
    root, pair, pins, keys = inputs
    home = Path.home() / (".intelliman-" + STAGE.lower() + "-issuer")
    private_directory(home)
    separate(home, root)
    now = int(time.time())
    claim = pair[role]
    header = encode({"typ": "JWT", "alg": "RS256", "kid": keys[role]["kid"]})
    payload = encode({"iss": claim["issuer"], "sub": claim["subject"], "aud": bindings.AUDIENCE,
                      "iat": now, "nbf": now, "exp": now + lifetime, "jti": str(uuid4())})
    data = header + b"." + payload
    key = projection.private_input(home / (role + ".key"))
    signature = crypto(action="sign", data=data.decode("ascii"), publicKey=pins[role].decode("ascii"),
                       privateKey=key.decode("ascii"))
    token = data + b"." + signature
    require(len(token) <= projection.LIMIT, "Unexpected assertion size.")
    with tempfile.TemporaryDirectory(dir=root) as scratch:
        require(projection.verify(token, claim, pins[role], Path(scratch)) == (now, now, now + lifetime),
                "Assertion mismatch.")
    require(load() == inputs, "Configuration changed.")
    return token


def consumer(args):
    # No arbitrary process, destination, URL or token output mode.
    ci = projection.edge.CI
    if len(args) == 3 and args[0] == "project" and args[1] in ROLES and args[2] in ("install", "refresh"):
        return args[1], ["-I", "-B", str(HERE / "project_identity.py"), STAGE, *args[1:]]
    if STAGE == "TEST" and args == ["health-mailbox"]:
        return "storage", ["-I", "-B", str(HERE / "edge_control_host.py"), STAGE]
    if STAGE == "TEST" and args == ["guardian-mailbox"]:
        return "storage", ["-I", "-B", str(HERE / "native_health_guardian_host.py"), STAGE]
    if STAGE == "TEST" and len(args) == 3 and args[0] == "signin" and args[1] in ROLES and bindings.matches("[a-f0-9]{64}", args[2]):
        return args[1], ["-B", "-E", "-s", str(ci / "check_edge_signin.py"), "TEST", *args[1:]]
    if STAGE == "TEST" and (len(args) == 2 and args[0] == "verify-storage" or len(args) == 3 and args[0] == "inspect-storage"
            and bindings.matches("[a-f0-9]{12}4[a-f0-9]{3}[89ab][a-f0-9]{15}", args[2])) and bindings.matches(
            "[a-f0-9]{64}", args[1]):
        return "storage", ["-B", "-E", "-s", str(ci / "check_mac_storage.py"), "TEST",
                           args[0].split("-")[0], *args[1:]]
    raise ValueError()


def deliver(command, token):
    return subprocess.run([sys.executable, *command], input=token).returncode


def maintain():
    projection.require_host()
    with projection.exclusive() as directories:
        inputs = load()
        due = time.monotonic()
        offset = time.time() - due

        def checked():
            paths = directories()
            now = time.monotonic()
            require(0 <= now - due < CYCLE_BUDGET and abs(time.time() - now - offset) < 5,
                    "Renewal deadline missed or clock changed.")
            return paths

        def snapshot():
            return {role: projection.current(path, "refresh") for role, path in checked().items()}

        previous = snapshot()
        while True:
            require(snapshot() == previous and load() == inputs, "Projection or issuer changed.")
            checked()
            # Sign and verify both before changing either mount. Each rename is individually atomic.
            tokens = {role: assertion(inputs, role, renewing=True) for role in ROLES}
            for role, token in tokens.items():
                claims = json.loads(projection.decode(token.split(b".")[1]))
                require(claims["iat"] * 10**9 > previous[role][2], "Stale renewal.")
            require(snapshot() == previous and load() == inputs, "Projection or issuer changed while signing.")
            updated = {}
            for role in ROLES:
                updated[role] = projection.project(checked, role, "refresh", tokens.pop(role), prior=previous[role])
            require(snapshot() == updated and load() == inputs, "Cannot confirm both renewals.")
            checked()
            print(f"PASS - both {STAGE} assertions refreshed locally. Azure exchange unverified.", flush=True)
            previous = updated
            due += INTERVAL
            time.sleep(max(0, due - time.monotonic()))


def main(args):
    os.umask(0o077)
    os.environ.pop("EDGE_FEDERATION", None)
    try:
        require(len(args) >= 2 and args[0] in ("TEST", "PROD") and os.getuid() != 0, "Expected explicit host environment.")
        with scope(args[0]):
            if args[1:] == ["maintain"]:
                try:
                    maintain()
                except (Exception, KeyboardInterrupt):
                    print(f"STOP - {STAGE} renewal stopped. Keep workloads stopped and inspect both projections privately.", file=sys.stderr)
                    return 2
            elif len(args) == 3 and args[1] in ("prepare", "compare"):
                bundle(load(), Path(args[2]), args[1] == "prepare")
                print(f"PASS - four {STAGE} issuer documents match the private configuration. Nothing published.")
            elif args[1:] == ["check"]:
                inputs = load()
                for role in ROLES:
                    assertion(inputs, role)
                print(f"PASS - both {STAGE} signing keys matched and both assertions verified offline.")
            else:
                role, command = consumer(args[1:])
                token = assertion(load(), role)
                return deliver(command, token)
        return 0
    except Exception:
        print("STOP - issuer operation unconfirmed. Inspect privately before further action.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
