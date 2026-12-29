"""Stage either historical or independently selected monitor TEST fixtures on a disposable runner."""
import hashlib
from dataclasses import dataclass
from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import secrets
import select
import stat
import subprocess
import sys
import tempfile
import time
import uuid


SOURCE = Path(__file__).resolve().parents[1] / "direct" / "edge" / "stage_edge.py"
SPEC = importlib.util.spec_from_file_location("stage_edge", SOURCE)
edge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(edge)

FIXTURE = importlib.util.spec_from_file_location("edge_assertion_fixture", Path(__file__).with_name("edge_assertion_fixture.py"))
issuer = importlib.util.module_from_spec(FIXTURE)
FIXTURE.loader.exec_module(issuer)

FRESHNESS = importlib.util.spec_from_file_location("release_freshness", Path(__file__).with_name("release_freshness.py"))
freshness = importlib.util.module_from_spec(FRESHNESS)
FRESHNESS.loader.exec_module(freshness)

READER_ID = edge.WAHA_ID
POD = "intelliman-edge-test"
VOLUME = POD + "-reader-auth"


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


@dataclass(frozen=True)
class FixtureRelease:
    image: str
    server_id: str
    queue_contract: str | None = None
    source: str | None = None
    run: int | None = None
    attempt: int | None = None
    head: str | None = None
    record_sha256: str | None = None

    @property
    def independent(self):
        return self.queue_contract == edge.INDEPENDENT_CONTRACT


def require_runner(independent=False):
    require(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("EDGE_RUNNER") == "github-hosted"
            and os.environ.get("GITHUB_REPOSITORY") == "niobium-nz/intelliman"
            and platform.machine() == "x86_64" and platform.system() == "Linux",
            "Expected a disposable Linux x64 GitHub runner.")
    if independent:
        require(os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
                and os.environ.get("GITHUB_REF") == "refs/heads/main"
                and os.environ.get("GITHUB_REF_PROTECTED") == "true"
                and os.environ.get("GITHUB_RUN_ATTEMPT") == "1",
                "Independent monitor fixture requires a first-attempt protected-main hosted dispatch.")


def git_read(*args):
    result = subprocess.run(["git", "--no-replace-objects", *args], stdin=subprocess.DEVNULL,
                            capture_output=True, check=False, timeout=15)
    require(result.returncode == 0 and len(result.stdout) <= 65536, "Exact protected fixture source is unconfirmed.")
    return result.stdout


@contextmanager
def _directory(path, *, dir_fd=None):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dir_fd)
    try:
        yield fd
    finally:
        os.close(fd)


def checked_monitor_release(head):
    # The independently qualified TEST record must be the exact tracked
    # protected file, not an untracked, staged-only or symbolic substitute.
    path = "scripts/ci/monitor-release-test.json"
    require(git_read("rev-parse", "HEAD") == (head + "\n").encode(),
            "Exact protected fixture source is unconfirmed.")
    parent = git_read("ls-tree", "-z", "--full-tree", head, "--", "scripts/ci")
    require(re.fullmatch(rb"040000 tree [0-9a-f]{40}\tscripts/ci\x00", parent),
            "Independent monitor release directory is unconfirmed.")
    leaf = git_read("ls-tree", "-z", "--full-tree", head, "--", path)
    found = re.fullmatch(rb"100644 blob ([0-9a-f]{40})\t" + re.escape(path.encode()) + rb"\x00", leaf)
    require(found is not None, "Independently reviewed TEST monitor release is unavailable in the protected checkout.")
    expected_index = b"100644 " + found.group(1) + b" 0\t" + path.encode() + b"\x00"
    require(git_read("ls-files", "--stage", "-z", "--", path) == expected_index,
            "Independent monitor release checkout does not match protected source.")
    require(Path.cwd().resolve() / path == edge.MONITOR_RELEASES["TEST"], "Unexpected monitor release location.")
    filename = Path(path).name
    with _directory("scripts") as scripts:
        with _directory("ci", dir_fd=scripts) as ci:
            with os.fdopen(os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=ci), "rb") as stream:
                before = os.fstat(stream.fileno())
                require(stat.S_ISREG(before.st_mode) and not before.st_mode & 0o111
                        and 0 < before.st_size <= edge.MAX_MONITOR_RELEASE_BYTES, "Malformed independent monitor release record.")
                raw = stream.read(edge.MAX_MONITOR_RELEASE_BYTES + 1)
                after = os.fstat(stream.fileno())
                current = os.stat(filename, dir_fd=ci, follow_symlinks=False)
                def epoch(value):
                    return (value.st_dev, value.st_ino, value.st_mode, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
                require(epoch(before) == epoch(after) == epoch(current)
                        and len(raw) == before.st_size and hashlib.sha1(
                            b"blob " + str(len(raw)).encode() + b"\x00" + raw).hexdigest().encode() == found.group(1),
                        "Independent monitor release bytes do not match protected source.")
    # The same already bounded and authenticated raw bytes, never reopen to
    # compare only semantic values. The shared pure parser is also used by
    # actual stage admission.
    selected = edge.parse_monitor_release_record(raw, "TEST")
    require(selected["attempt"] == 1, "Independent monitor release record is not a first attempt.")
    return selected, hashlib.sha256(raw).hexdigest()


def verify_frozen_selection(release):
    require(release.independent and isinstance(release.head, str)
            and re.fullmatch(r"[0-9a-f]{40}", release.head)
            and isinstance(release.record_sha256,str) and re.fullmatch(r"[0-9a-f]{64}", release.record_sha256),
            "Independent fixture has no exact selected release identity.")
    record, digest = checked_monitor_release(release.head)
    expected = {"source": release.source, "run": release.run, "attempt": release.attempt,
                "image": release.image, "image_id": "sha256:" + release.server_id,
                "role": "monitor", "environment": "TEST", "queueContract": edge.INDEPENDENT_CONTRACT}
    require(record == expected and digest == release.record_sha256,
            "Independent monitor fixture's selected release identity changed.")

def fixture_release(queue_contract=None):
    require(queue_contract in (None, edge.INDEPENDENT_CONTRACT), "Unknown fixture queue contract.")
    independent = queue_contract == edge.INDEPENDENT_CONTRACT
    require_runner(independent)
    if not independent:
        image, server_id = edge.release()
        return FixtureRelease(image, server_id)
    require(all(name not in os.environ for name in (
        "DIRECT_CONFIGURATION_VERSION", "DIRECT_DESTINATION_ALIASES", "ROUTING_REFERENCES")),
        "Independent fixture must not inherit historical sender references.")
    # No legacy pin lookup, even at module import. For the new fixture,
    # require a genuine role-local reviewed record and exact current Server
    # input compatibility before contacting a fixture runtime.
    head = os.environ.get("GITHUB_SHA", "")
    require(isinstance(head, str) and re.fullmatch(r"[0-9a-f]{40}", head)
            and git_read("rev-parse", "HEAD") == (head + "\n").encode(),
            "Exact protected fixture source is unconfirmed.")
    record, digest = checked_monitor_release(head)
    require(freshness.compare(record["source"], head) is freshness.Result.MATCH,
            "Independent monitor release Server inputs are unconfirmed or changed.")
    return FixtureRelease(record["image"], record["image_id"].removeprefix("sha256:"), queue_contract,
                          record["source"], record["run"], record["attempt"], head, digest)


def stage_profile(release, binary, profile, *, offline=False):
    require(release.queue_contract in (None, edge.INDEPENDENT_CONTRACT), "Unknown fixture queue contract.")
    if release.independent:
        require(profile != "reader-trial", "Historical reader trial is not an independent monitor fixture.")
        verify_frozen_selection(release)
        edge.stage("TEST", profile, release.image, binary, offline=offline, queue_contract=release.queue_contract,
                   expected_monitor_release_sha256=release.record_sha256)
        verify_frozen_selection(release)
    elif offline:
        edge.stage("TEST", profile, release.image, binary, offline=True)
    else:
        edge.stage("TEST", profile, release.image, binary)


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
    require(row["Pod"] == owner and state["Status"] == "created" and state["Running"] is False
            and type(state["Pid"]) is int and state["Pid"] == 0
            and state["StartedAt"] == "0001-01-01T00:00:00Z"
            and row["HostConfig"]["PortBindings"] in (None, {}),
            "A container was started, published or in another pod.")


def inventory(roles):
    pod = inspect("pod", POD)
    owner, infra = pod["Id"], pod["InfraContainerID"]
    members = pod["Containers"]
    require(pod["Name"] == POD and re.fullmatch("[a-f0-9]{64}", owner)
            and len(members) == len(roles) + 1, "Unexpected pod inventory.")
    names = {POD + "-" + role: role for role in roles}
    by_role = {}
    ids = {owner}
    for item in members:
        member, name = item["Id"], item["Name"]
        require(isinstance(name, str) and name and re.fullmatch("[a-f0-9]{64}", member)
                and member not in ids and item["State"] == "created", "Unexpected stopped pod member.")
        role = names.get(name)
        if member == infra:
            require(role is None, "Infrastructure container reused an application name.")
            role = "infra"
        require(role and role not in by_role, "Unknown or repeated pod role.")
        ids.add(member)
        by_role[role] = (member, name)
    return owner, by_role


def check_identity_mount(row, role):
    expected = {"server": "storage", "dapr": "bus"}
    sources = {name: str(edge.identity_dir(POD, name)) for name in expected.values()}
    bound = [m for m in row.get("Mounts") or []
             if m.get("Source") in sources.values() or m["Destination"] == edge.TOKEN_DIR]
    settings = row["Config"]["Env"]
    require(not any(v.startswith(("AZURE_CLIENT_SECRET=", "EDGE_CREDENTIAL=")) for v in settings),
            "Unexpected Azure credential in environment.")
    if role == "reader":
        require(not bound and not any(v.startswith("AZURE_") for v in settings), "Reader received Azure inputs.")
        return
    require(len(bound) == 1 and bound[0].get("Source") == sources[expected[role]]
            and bound[0]["Destination"] == edge.TOKEN_DIR and bound[0]["RW"] is False
            and "AZURE_FEDERATED_TOKEN_FILE=" + edge.TOKEN_PATH in settings,
            "Incorrect workload identity mount.")
    if role == "server":
        require("AZURE_TOKEN_CREDENTIALS=WorkloadIdentityCredential" in settings,
                "Server must use workload identity.")


def check_mounts(row, role, trial):
    check_identity_mount(row, "reader" if role == "reader-gate" else role)
    mounts = row.get("Mounts") or []
    if role == "reader-gate":
        require(len(mounts) == 2 and all(m["RW"] is False for m in mounts)
                and {m["Destination"] for m in mounts} == {
                    "/opt/intelliman/scripts/direct/edge/reader-trial-gate.cjs",
                    "/opt/intelliman/scripts/poc/whatsapp-reader.cjs",
                }, "Unexpected TEST filter mounts.")
    if trial and role == "reader":
        require("WHATSAPP_HOOK_URL=http://127.0.0.1:8088/events/whatsapp/reader" in row["Config"]["Env"],
                "TEST reader webhook missed the filter.")
    attached = [m for m in mounts if m.get("Name") == VOLUME or m["Destination"] == "/app/.sessions"]
    if role == "reader":
        require(len(attached) == 1 and attached[0].get("Name") == VOLUME
                and attached[0]["Destination"] == "/app/.sessions"
                and attached[0]["Type"] == "volume" and attached[0]["RW"] is True,
                "Expected writable reader authentication volume.")
    else:
        require(not attached, "Unexpected authentication volume attachment.")
    if role == "dapr":
        require(any(m["Destination"] == "/opt/daprd" and m["RW"] is False for m in mounts)
                and any(m["Destination"] == "/opt/components/queues.yaml" and m["RW"] is False
                        for m in mounts), "Dapr mounts missing or writable.")


def check_profile(profile, release, *, offline=False):
    require(profile in ("pages", "reader", "both", "reader-trial"), "Unknown Edge profile.")
    require(release.queue_contract in (None, edge.INDEPENDENT_CONTRACT)
            and (not release.independent or profile != "reader-trial"), "Unknown fixture queue contract/profile.")
    reader = profile != "pages"
    pages = profile in ("pages", "both")
    trial = profile == "reader-trial"
    # Preserve startup order independently of Podman's inventory order.
    roles = {
        "pages": ("dapr", "server"),
        "reader": ("dapr", "reader", "server"),
        "both": ("dapr", "reader", "server"),
        "reader-trial": ("dapr", "reader", "reader-gate", "server"),
    }[profile]
    owner, members = inventory(roles)
    infra = members["infra"][0]
    for role in ["infra", *roles]:
        member, name = members[role]
        row = inspect("container", member)
        require((row["Id"], row["Name"]) == (member, name), "Container and pod inventory disagree.")
        check_stopped(row, owner)
        if offline:
            mode = "none" if role == "infra" else "container:" + infra
            require(row["HostConfig"]["NetworkMode"] == mode, "Expected shared offline networking.")
        if role == "infra":
            # Podman creates this member without any user volume or bind mounts.
            require(row["Mounts"] in (None, []), "Unexpected infrastructure mount.")
            continue
        require(row["HostConfig"]["ReadonlyRootfs"] is True, "Writable root filesystem.")
        expected = READER_ID if role in ("reader", "reader-gate") else release.server_id
        require(row["Image"].removeprefix("sha256:") == expected, "Incorrect deployed image.")
        check_mounts(row, role, trial)
        if role == "server":
            values = set(row["Config"]["Env"])
            require({"Intelliman__Environment=TEST", "Intelliman__Role=Edge",
                     "ASPNETCORE_URLS=http://127.0.0.1:8080",
                     "Intelliman__Watchers__FacebookPage__Enabled=" + str(pages).lower(),
                     "Intelliman__Watchers__FacebookPage__Polling__Enabled=" + str(pages).lower(),
                     "Intelliman__Watchers__WhatsApp__Enabled=" + str(reader).lower(),
                     "Intelliman__Watchers__WhatsApp__Capture__Enabled=" + str(reader).lower()} <= values,
                    "Incorrect watcher settings.")
            if release.independent:
                # Private source settings are mounted, not supplied as a
                # legacy/sender runtime environment dependency.
                forbidden = ("Intelliman__ConfigurationVersion=", "Intelliman__RoutingRevision=",
                             "Intelliman__SenderRoutingRevision=", "Intelliman__Routes__", "Intelliman__SenderRoutes__",
                             "Intelliman__Destinations__", "Intelliman__LegacyDispatch__", "Intelliman__WhatsApp__",
                             "Intelliman__Dispatch__", "Intelliman__Dapr__PublisherAppId=",
                             "Intelliman__Dapr__PublisherComponent=")
                require(not any(value.casefold().startswith(tuple(prefix.casefold() for prefix in forbidden))
                                for value in values), "Unexpected sender or historical settings in independent monitor.")
    require(inventory(roles) == (owner, members), "Pod changed during inspection.")
    return owner, {role: members[role][0] for role in roles}


def private_settings(release):
    require(release.queue_contract in (None, edge.INDEPENDENT_CONTRACT), "Unknown fixture queue contract.")
    if release.independent:
        return json.dumps({"Intelliman": {
            "Relay": {"QueueContract": edge.INDEPENDENT_CONTRACT},
            "Watchers": {
                "WhatsApp": {"Sources": {"inbox": {"AccountAlias": "reader", "GroupId": "111@g.us"}}},
                "FacebookPage": {"Backend": "ScrapeCreatorsPublic",
                                 "Polling": {"IntervalSeconds": 600, "BatchLimit": 1, "TimeoutSeconds": 2},
                                 "Sources": {"example": {"PageId": "125", "WatchStartUtc": "2026-01-01T00:00:00Z"}}}
            }
        }})
    return json.dumps({"Intelliman": {
        "ConfigurationVersion": "isolated-v1",
        "Watchers": {
            "WhatsApp": {"AccountAlias": "reader", "Sources": {"inbox": {"GroupId": "111@g.us"}}},
            "FacebookPage": {"Backend": "ScrapeCreatorsPublic",
                             "Polling": {"IntervalSeconds": 600, "BatchLimit": 1, "TimeoutSeconds": 2},
                             "Sources": {"example": {"PageId": "125", "StartUtc": "2026-01-01T00:00:00Z"}}}
        },
        "Routes": {"WhatsApp": {"group": {"SourceId": "inbox", "Destinations": ["north"]}},
                   "FacebookPage": {"pages": {"SourceId": "example", "Destinations": ["north"]}}}
    }})


def check_independent_settings_mount(server, release):
    if release.independent:
        # Only in the network-disabled invented fixture. Read a hash, never
        # the synthetic settings or any actual monitor credential/body.
        expected = hashlib.sha256(private_settings(release).encode()).hexdigest()
        got = podman("exec", server, "sha256sum", "/app/appsettings.Production.json")
        require(got == expected + "  /app/appsettings.Production.json",
                "Mounted independent monitor settings differ from the invented fixture.")


def get(container, port, path):
    # Run requests on loopback inside the pod. Never print replies or process environments.
    response = podman("exec", container, "timeout", "6", "bash", "-ec", r"""
        exec 3<>/dev/tcp/127.0.0.1/"$1"
        printf 'GET /%s HTTP/1.0\r\nHost: localhost\r\nConnection: close\r\n\r\n' "$2" >&3
        cat <&3
    """, "probe", str(port), path)
    headers, _, body = response.partition("\n\n")
    return int(headers.split()[1]), body


def wait_ready(container, label, probe):
    for _ in range(30):
        require(inspect("container", container)["State"]["Running"], f"{label} exited before readiness.")
        try:
            if probe():
                return
        except subprocess.CalledProcessError:
            pass  # Only retry an observation, never a start or configuration change.
        time.sleep(1)
    raise RuntimeError(f"{label} did not report the expected state.")


def check_dapr(container):
    status, body = get(container, 3500, "v1.0/metadata")
    if status != 200:
        return False
    metadata = json.loads(body)
    return (metadata["id"] == POD
            and any(c["name"] == "intelliman-edge-queues" and c["type"] == "pubsub.azure.servicebus.queues"
                    for c in metadata["components"])
            and get(container, 3500, "v1.0/healthz/outbound")[0] == 204)


def check_reader(container, key, prepared=False):
    # No session creation, sign-in, QR or send API. Supply the disposable key on stdin.
    result = podman("exec", "-i", container, "node", "-e", """
        const key = require('node:fs').readFileSync(0, 'utf8');
        async function get(path) {
            const response = await fetch('http://127.0.0.1:3000/api/' + path,
                {headers: {'X-Api-Key':key}, signal:AbortSignal.timeout(3000), redirect:'error'});
            if (!response.ok) throw Error();
            return response.json();
        }
        (async () => {
            const info = await get('server/version');
            const sessions = await get('sessions?all=true');
            if (info.engine !== 'NOWEB' || info.version !== '2026.11.1' || !Array.isArray(sessions)) throw Error();
            const stopped = sessions.length === 1 && sessions[0].name === 'default'
                && sessions[0].status === 'STOPPED' && sessions[0].config.noweb.store.enabled === false;
            console.log(stopped ? 'stopped' : sessions.length === 0 ? 'empty' : 'unexpected');
        })().catch(() => process.exit(1));
    """, data=key)
    require(result == ("stopped" if prepared else "empty"), "Unexpected reader runtime or session.")
    return True


def check_private_status(server, prepared=False):
    # Exercise the release entry point and injected credential without pairing or starting a session.
    status = podman("exec", server, "timeout", "15", "dotnet", "/app/Intelliman.Server.dll",
                    "--reader-session", "TEST", "status")
    expected = "Stopped" if prepared else "Missing"
    require(status == f"Reader status {expected}.", "Unexpected private reader status.")


def check_volume(container, marker, first):
    # A second lock attempt must lose to the reader process. The marker is not a credential.
    podman("exec", container, "sh", "-ec", """
        cd /app/.sessions
        rc=0
        flock --nonblock --conflict-exit-code 73 .owner true || rc=$?
        test "$rc" = 73
        if [ "$2" = first ]; then
            set -C
            printf %s "$1" > .im111
        fi
        test "$(cat .im111)" = "$1"
    """, "volume", marker, "first" if first else "again")


def project_assertion(purpose, operation, data, expected=0):
    result = subprocess.run([sys.executable, "-I", "-B", str(SOURCE.with_name("project_identity.py")),
                             "TEST", purpose, operation], input=data, capture_output=True, timeout=90)
    require(result.returncode == expected and data not in result.stdout + result.stderr,
            "Unexpected TEST assertion projection.")


def check_rotation(ids, signer):
    for role, purpose in (("dapr", "publisher"), ("server", "storage")):
        other = "publisher" if purpose == "storage" else "storage"
        for _ in range(2):
            marker = signer.issue(purpose)
            project_assertion(purpose, "refresh", marker)
            project_assertion(purpose, "refresh", signer.issue(other), expected=2)
            podman("exec", "-i", ids[role], "bash", "-ec", """
                IFS= read -r expected
                test ! -w "$AZURE_FEDERATED_TOKEN_FILE"
                test "$(<"$AZURE_FEDERATED_TOKEN_FILE")" = "$expected"
            """, data=marker.decode("ascii") + "\n")
    edge.check_identities(POD)
    print("PASS - signed TEST assertions rotated for Dapr and Server, swapped inputs rejected.", flush=True)


def local_rotation(ids, signer):
    # Run last on this disposable VM. Keep the temporary issuer home out of every mount.
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder).resolve()
        keys = home / ".intelliman-test-issuer"
        keys.mkdir(mode=0o700)
        public = home / "metadata"
        public.mkdir(mode=0o700)
        for purpose in edge.bindings.PURPOSES:
            Path(signer.keys[purpose]).rename(keys / (purpose + ".key"))

        command = [sys.executable, "-I", "-B", str(SOURCE.with_name("local_issuer.py")), "TEST"]
        env = dict(os.environ, HOME=str(home))

        def local(*args):
            result = subprocess.run([*command, *args], env=env, capture_output=True, timeout=90)
            require(result.returncode == 0 and b"eyJ" not in result.stdout + result.stderr,
                    "Unconfirmed disposable issuer operation.")

        local("prepare", str(public))
        local("compare", str(public))
        local("check")
        for purpose in edge.bindings.PURPOSES:
            local("project", purpose, "refresh")
        previous = check_mounted(ids, signer, public, "project")
        print("PASS - both mounted assertions verified against distinct disposable TEST discovery and key sets.",
              flush=True)
        time.sleep(1.1)  # The next issuance must be strictly newer than the one-shot refresh.
        with subprocess.Popen([*command, "maintain"], env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            try:
                for limit in (70, 250):
                    ready, _, _ = select.select([process.stdout], [], [], limit)
                    require(ready and process.stdout.readline() ==
                            b"PASS - both TEST assertions refreshed locally. Azure exchange unverified.\n",
                            "Unconfirmed foreground renewal.")
                    current = check_mounted(ids, signer, public, "maintain")
                    require(all(current[role] != previous[role] for role in edge.bindings.PURPOSES),
                            "Expected two new mounted assertions.")
                    previous = current
            finally:
                process.terminate()
                try:
                    out, err = process.communicate(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise
            require(process.returncode == -15 and not out and not err, "Unexpected issuer exit.")
        print("PASS - foreground TEST issuer renewed both mounted assertions twice.", flush=True)


def check_mounted(ids, signer, public, operation):
    versions = {}
    for role, purpose in (("dapr", "publisher"), ("server", "storage")):
        token = podman("exec", ids[role], "bash", "-ec",
                       'test ! -w "$AZURE_FEDERATED_TOKEN_FILE" && cat "$AZURE_FEDERATED_TOKEN_FILE"')
        path = public / POD / purpose
        data = dict(token=token, binding=signer.bindings[purpose], role=purpose, operation=operation,
                    discovery=json.loads((path / ".well-known/openid-configuration").read_bytes()),
                    jwks=json.loads((path / "openid/v1/jwks").read_bytes()))
        result = subprocess.run(["node", str(Path(__file__).with_name("check_issuer_assertion.cjs"))],
                                input=json.dumps(data).encode(), capture_output=True, timeout=15)
        require(result.returncode == 0 and not result.stdout and not result.stderr,
                "Mounted assertion did not match the public TEST issuer.")
        versions[purpose] = hashlib.sha256(token.encode()).digest()
    edge.check_identities(POD)
    return versions


def exercise(binary, profile, created, key, marker, signer, release, prepared=False):
    print(f"Checking offline TEST {profile} startup.", flush=True)
    stage_profile(release, binary, profile, offline=True)
    owner, ids = check_profile(profile, release, offline=True)
    require(inspect("volume", VOLUME)["CreatedAt"] == created, "Unexpected volume replacement.")
    for role, container in ids.items():
        print(f"Starting isolated {role}.", flush=True)
        podman("start", container)
        if role == "dapr":
            wait_ready(container, role, lambda: check_dapr(container))
        elif role == "reader":
            wait_ready(container, role, lambda: check_reader(container, key, prepared))
            check_volume(container, marker, profile == "reader")
        else:
            wait_ready(container, role, lambda: get(container, 8080, "alive")[0] == 200)
    check_rotation(ids, signer)
    if profile == "both":
        local_rotation(ids, signer)
    server = ids["server"]
    check_independent_settings_mount(server, release)
    reader = "reader" in ids
    require(get(server, 8080, "health")[0] == (503 if reader else 200)
            and get(server, 8080, "events/whatsapp/reader")[0] == (405 if reader else 404)
            and check_dapr(server), "Unexpected Edge or Dapr state.")
    if reader:
        check_private_status(server, prepared)
        check_reader(ids["reader"], key, prepared)
        if prepared:
            podman("exec", ids["reader"], "sh", "-ec",
                   "cd /app/.sessions/noweb/default && test -s .waha.session.config.json && test ! -e creds.json")
            print("PASS - private reader and NOWEB confirmed one stopped configuration without credentials.", flush=True)
        else:
            print("PASS - private reader status confirmed an empty session store.", flush=True)
    for role in ("reader", "server", "dapr"):
        if role in ids:
            podman("stop", "--time", "15", ids[role])
            require(not inspect("container", ids[role])["State"]["Running"], "Failed to stop fixture.")
    podman("pod", "stop", owner)
    podman("pod", "rm", owner)
    print(f"PASS - offline {profile} pod, queue component, reader policy and shutdown.", flush=True)


def exercise_reader_trial(binary, created, release):
    """Boot only the historical TEST filter, on loopback without any account."""
    require(release.queue_contract is None, "Historical reader trial is not an independent monitor fixture.")
    since = int(time.time()) + 50
    install_secrets([], **{"reader-trial": json.dumps({
        "group": "111@g.us", "challenge": secrets.token_hex(6), "since": since, "expires": since + 15})})
    stage_profile(release, binary, "reader-trial", offline=True)
    owner, ids = check_profile("reader-trial", release, offline=True)
    gate = ids["reader-gate"]
    require(inspect("volume", VOLUME)["CreatedAt"] == created, "Unexpected trial volume replacement.")
    podman("start", gate)

    def ready():
        return podman("exec", gate, "/usr/local/bin/node", "-e", """
            (async () => {
                const base = 'http://127.0.0.1:8088';
                const options = {signal: AbortSignal.timeout(3000), redirect:'error'};
                const status = await fetch(base + '/status', options);
                if (!status.ok) throw Error();
                const state = await status.json();
                if (state.attempted !== 0 || state.listenerAcknowledged !== 0 || state.uncertain !== false) throw Error();
                const receipt = await fetch(base + '/receipt', options);
                if (receipt.status !== 404) throw Error();
                process.stdout.write('ready');
            })().catch(() => process.exit(1));
        """) == "ready"

    wait_ready(gate, "TEST filter", ready)
    for role in ("reader", "server", "dapr"):
        check_stopped(inspect("container", ids[role]), owner)
    podman("stop", "--time", "15", gate)
    require(not inspect("container", gate)["State"]["Running"], "Unconfirmed TEST filter stop.")
    podman("pod", "stop", owner)
    podman("pod", "rm", owner)
    podman("secret", "rm", POD + "-reader-trial")
    require(inspect("volume", VOLUME)["CreatedAt"] == created, "Trial cleanup changed the synthetic volume.")
    print("PASS - exact TEST filter ran on loopback; reader, Edge and Dapr were never started in this pod.", flush=True)


def install_secrets(names, **fixed):
    for name in names:
        value = str(uuid.uuid4()) if name.endswith(("-tenant", "-client")) else secrets.token_hex(32)
        podman("secret", "create", POD + "-" + name, "-", data=value)
    for name, value in fixed.items():
        podman("secret", "create", POD + "-" + name, "-", data=value)


def run(binary, setup="blank", queue_contract=None):
    require(setup in ("blank", "prepared"), "Unknown reader setup.")
    release = fixture_release(queue_contract)
    require(podman("info", "--format", "{{.Host.Security.Rootless}} {{.Host.OS}} {{.Host.Arch}}")
            == "true linux amd64", "Expected native local rootless Podman.")
    for kind in ("container", "pod", "volume", "secret"):
        options = ["--all"] if kind == "container" else []
        require(not podman(kind, "ls", *options, "--quiet"), "Runner store must be empty.")
    edge.checked_binary(binary)
    with tempfile.TemporaryDirectory() as root:
        os.environ["INTELLIMAN_EDGE_IDENTITY_ROOT"] = str(Path(root).resolve())
        fixtures(binary, setup == "prepared", release)


def initialize():
    # Only on this job's newly created synthetic volume, before there are any reader containers.
    command = [sys.executable, "-I", "-B", str(SOURCE.with_name("prepare_reader.py")), "TEST"]
    result = subprocess.run(command, capture_output=True, timeout=120)
    require(result.returncode == 0 and result.stdout.strip() == b"New reader configuration verified stopped.",
            "Unconfirmed offline reader initialization.")
    require(not podman("ps", "--all", "--filter", "volume=" + VOLUME, "--quiet"),
            "Reader preparation container was not removed.")
    print("PASS - new reader configuration prepared offline without a session start.", flush=True)


def fixtures(binary, prepared, release):
    parent = edge.identity_dir(POD, "bus").parent
    parent.mkdir(mode=0o700)
    for purpose in ("storage", "bus"):
        folder = edge.identity_dir(POD, purpose)
        folder.mkdir()
        folder.chmod(0o711)
    signer = issuer.DisposableIssuer(parent, dedicated=True)
    for purpose in ("storage", "publisher"):
        project_assertion(purpose, "install", signer.issue(purpose))
    edge.check_identities(POD)
    print("PASS - installed both signed TEST assertions with mapped ownership.", flush=True)
    print("Preparing the Server image and synthetic settings.", flush=True)
    podman("pull", release.image)
    install_secrets(["storage-tenant", "storage-client", "bus-tenant", "bus-client", "pages-key"],
                    settings=private_settings(release))
    if release.independent:
        # The independent fixture carries no sender selection or legacy
        # reference from the environment. The role-local stage must succeed
        # without either. This does not read any actual private setting.
        for name in ("DIRECT_CONFIGURATION_VERSION", "DIRECT_DESTINATION_ALIASES", "ROUTING_REFERENCES"):
            require(name not in os.environ, "Independent fixture must not inherit historical sender references.")
    else:
        # Retain the historical fixture's exact mismatched-route refusals.
        for version, aliases in (("old", ["north"]), ("isolated-v1", ["North"])):
            os.environ["DIRECT_CONFIGURATION_VERSION"] = version
            os.environ["DIRECT_DESTINATION_ALIASES"] = json.dumps(aliases)
            try:
                stage_profile(release, binary, "pages")
            except edge.RouteCheckError:
                require(not podman("pod", "ls", "--quiet"), "Incompatible routes left a pod.")
            else:
                raise RuntimeError("Incompatible routes passed Edge staging.")
        print("PASS - rejected a stale version and an unknown destination before pod creation.", flush=True)
        os.environ["DIRECT_CONFIGURATION_VERSION"] = "isolated-v1"
        os.environ["DIRECT_DESTINATION_ALIASES"] = '["north","south"]'
    stage_profile(release, binary, "pages")
    first, _ = check_profile("pages", release)
    require(not podman("volume", "ls", "--quiet"), "Pages unexpectedly created a volume.")
    print("PASS - stopped Pages pod without a reader image, volume or reader secrets.", flush=True)
    podman("pod", "rm", first)
    print("Preparing the pinned reader image and an empty synthetic volume.", flush=True)
    podman("pull", edge.WAHA)
    key = secrets.token_hex(32)
    install_secrets(["reader-hook", "reader-operator"],
                    **{"reader-key": key, "reader-key-hash": "sha512:" + hashlib.sha512(key.encode()).hexdigest()})
    podman("volume", "create", VOLUME)
    created = inspect("volume", VOLUME)["CreatedAt"]
    if prepared:
        initialize()
    if not release.independent:
        exercise_reader_trial(binary, created, release)
    for profile in ("reader", "both"):
        stage_profile(release, binary, profile)
        current, _ = check_profile(profile, release)
        require(current != first and inspect("volume", VOLUME)["CreatedAt"] == created,
                "Reader volume changed during staging.")
        print(f"PASS - stopped {profile} pod, isolated original synthetic reader volume.", flush=True)
        podman("pod", "rm", current)
    print("PASS - no service started in any staged networked pod.", flush=True)
    marker = secrets.token_hex(16)
    for profile in ("pages", "reader", "both"):
        exercise(binary, profile, created, key, marker, signer, release, prepared)
    print("PASS - isolated volume reuse and exclusive ownership. No account or external connection.")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--check-independent-release"]:
            fixture_release(edge.INDEPENDENT_CONTRACT)
            print("PASS - exact role-local monitor release/source available; native fixture not yet run.")
        else:
            require(len(sys.argv) in (3, 4) and (len(sys.argv) == 3 or sys.argv[3] == "monitor-v3"),
                    "Unknown native monitor fixture invocation.")
            run(Path(sys.argv[1]), sys.argv[2], edge.INDEPENDENT_CONTRACT if len(sys.argv) == 4 else None)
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
        sys.exit("Stopped during native checks. No further fixture requested.")
    except RuntimeError as error:
        sys.exit(str(error))
    except Exception as error:
        import traceback
        line = traceback.extract_tb(error.__traceback__)[-1].lineno
        sys.exit(f"Native staging stopped at line {line} ({type(error).__name__}).")
