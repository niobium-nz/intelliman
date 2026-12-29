"""Owner-local independent TEST monitor context, not a remote intake or CLI.

The caller must separately establish the actual protected source package,
registered host and owner scope, real private setting-body approval, exact
selected/other graph custody and one-use stage authority. A self-consistent
supplied registration is not any of those external facts.
"""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import selectors
import stat
import subprocess
import sys
import time

POD = "intelliman-edge-test"
VOLUME = POD + "-reader-auth"
CONTRACT = "SourcePublicationV3"
SYSTEM = "/usr/bin/podman"
READER_ROOT = "isolated-reader-engine-6.2.1-8757ea4fc631"
MAX_REGISTRATION = 64 * 1024
MAX_ENGINE_FILE = 256 * 1024 * 1024
MAX_OUTPUT = 1024 * 1024
PROFILES = ("pages", "reader", "both")


def require(ok):
    if not ok:
        raise ValueError("Exact independent monitor native context is unconfirmed.")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sha(value, length=64):
    require(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{" + str(length) + "}", value))
    return value


def unique(pairs):
    result = {}
    for k, v in pairs:
        require(k not in result)
        result[k] = v
    return result


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")


def absolute(value):
    # Supplied private registration paths are exact canonical paths. They are
    # never supplied as command names or returned in public evidence.
    require(isinstance(value, str) and re.fullmatch(r"/[A-Za-z0-9_./-]{1,4095}", value)
            and str(Path(value)) == value and all(part not in (".", "..") for part in Path(value).parts))
    return Path(value)


def beneath(path, root):
    return path == root or path.is_relative_to(root)


def epoch(v):
    return (v.st_dev, v.st_ino, v.st_uid, v.st_mode, v.st_nlink, v.st_size, v.st_mtime_ns, v.st_ctime_ns)


def registration(raw, expected_sha256, package):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_REGISTRATION and digest(raw) == sha(expected_sha256))
    row = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(row, dict) and raw == canonical(row) and set(row) == {
        "schema", "role", "environment", "queueContract", "profile", "packageSha256", "ownerUid", "home",
        "identityRoot", "engine", "runtimeDir", "graphRoot", "runRoot", "engineFiles",
        "privateSettingsBodyAuthorized", "registrationEvidenceSha256", "otherGraphAbsenceEvidenceSha256", "intentPath"}
        and type(row["schema"]) is int and row["schema"] == 1 and row["role"] == "monitor"
        and row["environment"] == "TEST" and row["queueContract"] == CONTRACT
        and row["profile"] in PROFILES and type(row["ownerUid"]) is int and row["ownerUid"] > 0
        and row["privateSettingsBodyAuthorized"] is True and row["packageSha256"] == package["packageSha256"])
    sha(row["registrationEvidenceSha256"]);sha(row["otherGraphAbsenceEvidenceSha256"])
    h, runtime, identity, graph, runroot = (absolute(row[k]) for k in
        ("home", "runtimeDir", "identityRoot", "graphRoot", "runRoot"))
    private_runtime = Path("/run/user") / str(row["ownerUid"])
    intent_path = absolute(row["intentPath"])
    require(intent_path.name == "stage-intent.json" and intent_path.parent != h and intent_path.is_relative_to(h))
    require(beneath(identity, h) or beneath(identity, private_runtime))
    if row["engine"] == "system":
        require(graph == h / ".local/share/containers/storage"
                and (runtime == private_runtime or beneath(runtime, h)) and beneath(runroot, runtime))
        executable = Path(SYSTEM)
        require(isinstance(row["engineFiles"], list) and len(row["engineFiles"]) == 1)
        required_paths = [executable]
    else:
        require(row["engine"] == "isolated-reader")
        root = h / READER_ROOT
        executable = root / "bin/podman"
        require(graph == root / "graph" and runtime == h / ".run"
                and (beneath(runroot, runtime) or beneath(runroot, root))
                and isinstance(row["engineFiles"], list) and 2 <= len(row["engineFiles"]) <= 16)
        required_paths = None
    seen = []
    for item in row["engineFiles"]:
        require(isinstance(item, dict) and set(item) == {"path", "sha256", "bytes", "uid", "mode"}
                and type(item["bytes"]) is int and 0 < item["bytes"] <= MAX_ENGINE_FILE
                and type(item["uid"]) is int and type(item["mode"]) is int
                and item["mode"] & 0o022 == 0 and item["mode"] & 0o100 != 0
                and item["mode"] <= 0o777)
        sha(item["sha256"])
        path = absolute(item["path"])
        require(path not in seen)
        if required_paths is not None:
            require(path == executable and item["uid"] == 0)
        else:
            require(path.is_relative_to(h / READER_ROOT) and item["uid"] == row["ownerUid"])
        seen.append(path)
    require(executable in seen)
    # An independently reviewed existing reader wrapper/backing executable
    # closure is required. Merely supplying this shape proves no closure or
    # host identity; there is intentionally no generic runner/CLI constructor.
    return row


def owner_directory(path, uid, *, private=True):
    require(path.resolve(strict=True) == path)
    value = path.lstat()
    require(stat.S_ISDIR(value.st_mode) and value.st_uid == uid
            and (not private or stat.S_IMODE(value.st_mode) == 0o700))
    return value


class BoundEngineFile:
    def __init__(self, item):
        self.item = item
        self.path = absolute(item["path"])
        self.fd = None
        self.identity = None

    def open(self):
        require(self.fd is None and self.path.resolve(strict=True) == self.path)
        self.fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            value = os.fstat(self.fd)
            require(stat.S_ISREG(value.st_mode) and value.st_nlink == 1 and value.st_uid == self.item["uid"]
                    and stat.S_IMODE(value.st_mode) == self.item["mode"] and value.st_size == self.item["bytes"])
            self.identity = epoch(value)
            h = hashlib.sha256()
            offset = 0
            while offset < value.st_size:
                raw = os.read(self.fd, min(1024 * 1024, value.st_size - offset))
                require(raw)
                h.update(raw);offset += len(raw)
            require(not os.read(self.fd, 1) and h.hexdigest() == self.item["sha256"])
            self.check()
        except BaseException:
            self.close()
            raise

    def check(self):
        require(self.fd is not None and self.identity is not None
                and self.path.resolve(strict=True) == self.path
                and epoch(os.fstat(self.fd)) == self.identity == epoch(self.path.lstat()))

    def close(self):
        if self.fd is not None:
            os.close(self.fd);self.fd = None


def _capture_fixed(argv, environment, *, limit=MAX_OUTPUT, timeout=90):
    """Bound both pipes during one owned process; never include output in an error."""
    child = None
    selector = None
    stdout = bytearray()
    counts = {"stdout": 0, "stderr": 0}
    deadline = time.monotonic() + timeout
    try:
        require(type(limit) is int and 0 < limit <= MAX_OUTPUT and 0 < timeout <= 90)
        child = subprocess.Popen(argv, env=environment, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        selector = selectors.DefaultSelector()
        for stream, name in ((child.stdout, "stdout"), (child.stderr, "stderr")):
            os.set_blocking(stream.fileno(), False)
            selector.register(stream, selectors.EVENT_READ, name)
        while selector.get_map():
            remaining = deadline - time.monotonic()
            require(remaining > 0)
            events = selector.select(remaining)
            require(events)
            for key, _ in events:
                try:
                    # Read at most the outstanding allowed bytes plus one
                    # overflow witness. Never accumulate more than the limit.
                    value = os.read(key.fd, min(65536, limit - counts[key.data] + 1))
                except BlockingIOError:
                    continue
                if not value:
                    selector.unregister(key.fileobj)
                    continue
                counts[key.data] += len(value)
                require(counts[key.data] <= limit)
                if key.data == "stdout":
                    stdout.extend(value)
                # Discard stderr rather than preserving private diagnostics.
        remaining = deadline - time.monotonic()
        require(remaining > 0 and child.wait(timeout=remaining) == 0)
        return bytes(stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ValueError("Exact independent monitor engine response is unconfirmed.") from None
    finally:
        if selector is not None:
            selector.close()
        if child is not None:
            # Only this invocation's own child is stopped on timeout/overflow.
            # This is not a cleanup/retry of any uncertain Podman effect.
            try:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=5)
            except (OSError, subprocess.SubprocessError):
                raise ValueError("Exact independent monitor engine response is unconfirmed.") from None
            finally:
                child.stdout.close()
                child.stderr.close()


class NativeContext:
    """One active internal stage context for the admitted registered graph.

    No command path or generic environment is supplied to the stager;
    executable, PATH, HOME, XDG runtime and private identity root are fixed
    by the reviewed registration. Readback fences surround EVERY command.
    A mismatch after an effect is uncertainty, not authorization to repeat.
    """
    def __init__(self, raw, expected_sha256, package_guard):
        self.package = package_guard
        self.reg = registration(raw, expected_sha256, package_guard.summary)
        self.registration_sha = expected_sha256
        self.profile = self.reg["profile"]
        self.home = absolute(self.reg["home"])
        self.identity_root = absolute(self.reg["identityRoot"])
        self.runtime = absolute(self.reg["runtimeDir"])
        self.graph = absolute(self.reg["graphRoot"])
        self.runroot = absolute(self.reg["runRoot"])
        self.executable = (Path(SYSTEM) if self.reg["engine"] == "system" else
                           self.home / READER_ROOT / "bin/podman")
        # Preserve the registered ordinary engine's storage options. Applying
        # new global --root/--runroot overrides can discard configured driver
        # options. Exact actual wrapper/configuration closure must be reviewed
        # separately; this fixed context samples the same graph before/after
        # every query and effect, never claiming atomic storage qualification.
        self.environment = {"HOME": str(self.home), "XDG_RUNTIME_DIR": str(self.runtime), "PATH":
            "/usr/bin:/bin" if self.reg["engine"] == "system" else str(self.home / READER_ROOT / "bin") + ":/usr/bin:/bin"}
        self.files = [BoundEngineFile(item) for item in self.reg["engineFiles"]]
        self.opened = False
        self.effect_started = False
        self.uncertain = False
        self.pod_id = None
        self.created = {}
        self.intent = None
        self.intent_epoch = None
        self.intent_sha = None
        self.settings_id = None
        self._stage_active = False
        self._stage_attempted = False
        self.stage_finished = False
        self._effect_plan = None
        self._effect_index = 0
        self.identity_paths = {}
        self.daprd = None

    def __enter__(self):
        require(not self.opened and sys.platform == "linux" and platform.machine() in ("amd64", "x86_64")
                and os.getuid() == os.geteuid() == self.reg["ownerUid"])
        try:
            owner_directory(self.home, os.getuid(), private=False)
            owner_directory(self.runtime, os.getuid())
            owner_directory(self.identity_root, os.getuid(), private=False)
            self.local_roots = {
                path: (owner_directory(path, self.reg["ownerUid"], private=False).st_dev,
                       path.lstat().st_ino)
                for path in (self.graph, self.runroot)
            }
            for file in self.files:
                file.open()
            self.opened = True
            self.fence()
            return self
        except BaseException:
            self.__exit__(None,None,None)
            raise

    def __exit__(self, *_):
        self.opened = False
        for file in self.files:
            file.close()
        if self.daprd is not None:
            self.daprd.close()

    def hold_daprd(self, path, expected_sha):
        require(self.opened and self.intent is not None and not self._stage_attempted and self.daprd is None)
        path = absolute(str(path))
        value = path.lstat()
        require(stat.S_ISREG(value.st_mode) and value.st_uid in (0,self.reg["ownerUid"])
                and not value.st_mode & 0o022 and value.st_mode & 0o005 == 0o005
                and value.st_nlink == 1 and 0 < value.st_size <= MAX_ENGINE_FILE)
        item = {"path": str(path), "sha256": sha(expected_sha), "bytes": value.st_size,
                "uid": value.st_uid, "mode": stat.S_IMODE(value.st_mode)}
        self.daprd = BoundEngineFile(item)
        self.daprd.open()
        self.fence()

    def checked_daprd_path(self, path, expected_sha):
        # The registered stage must consume the already-held exact binary,
        # not reopen or rehash its name through the historical path checker.
        require(self._stage_active and self.daprd is not None and not self.uncertain
                and absolute(str(path)) == self.daprd.path
                and sha(expected_sha) == self.daprd.item["sha256"])
        self.custody()
        return self.daprd.path

    def _run_fixed(self, args):
        raw = _capture_fixed([str(self.executable), "--remote=false", *args], self.environment)
        try:
            return raw.decode("utf-8").strip()
        except UnicodeDecodeError:
            raise ValueError("Exact independent monitor engine response is unconfirmed.") from None

    def custody(self):
        require(self.opened and not self.uncertain)
        self.package.check()
        owner_directory(self.runtime, self.reg["ownerUid"])
        owner_directory(self.identity_root, self.reg["ownerUid"], private=False)
        for path, expected in self.local_roots.items():
            value = owner_directory(path, self.reg["ownerUid"], private=False)
            require((value.st_dev, value.st_ino) == expected)
        if self.intent is not None:
            self._check_intent()
        for path, expected in self.identity_paths.items():
            value = owner_directory(path, self.reg["ownerUid"], private=False)
            require((value.st_dev, value.st_ino, value.st_uid, value.st_mode) == expected)
        for file in self.files:
            file.check()
        if self.daprd is not None:
            self.daprd.check()

    def fence(self):
        self.custody()
        observed = self._run_fixed(("info", "--format", "{{.Host.Security.Rootless}} {{.Host.OS}} {{.Host.Arch}} {{.Store.GraphRoot}} {{.Store.RunRoot}}"))
        require(observed == "true linux amd64 " + str(self.graph) + " " + str(self.runroot))
        self.custody()

    def checked_args(self, args):
        """Permit only internal independent stager queries and fixed stopped creates."""
        args = tuple(args)
        require(self._stage_active and self.intent is not None and args and all(isinstance(v, str) for v in args))
        selected = self.package.summary["monitorRecord"]["image"]
        known_images = {selected, "docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf"}
        owner_secrets = {POD+"-"+name for name in ("settings","storage-tenant","storage-client","bus-tenant","bus-client",
                           "pages-key","lurk-pages-key","reader-key","reader-key-hash","reader-hook","reader-operator")}
        if args[0] == "info":
            require(args == ("info","--format","{{.Host.Security.Rootless}} {{.Host.OS}} {{.Host.Arch}}"))
            return False, None
        if args[:2] == ("image","exists"):
            require(len(args)==3 and args[2] in known_images)
            return False,None
        if args[:3] == ("image","inspect","--format"):
            require(len(args)==5 and args[4] in known_images and args[3] in (
                "{{.Id}} {{.Os}} {{.Architecture}}",
                '{{index .Config.Labels "nz.co.niobium.intelliman.independent-source-publication"}}',
                '{{index .Config.Labels "nz.co.niobium.intelliman.page-provider-selection"}}'))
            return False,None
        if args[:2] == ("secret","exists"):
            require(len(args)==3 and args[2] in owner_secrets)
            return False,None
        if args[:2] == ("secret","inspect"):
            require(args in (("secret","inspect","--showsecret",POD+"-settings"),
                             ("secret","inspect","--format","{{.ID}} {{.Spec.Name}}",POD+"-settings")))
            if args[2] == "--showsecret":
                require(self.settings_id is None)
            return False,None
        if args[:2] == ("volume","exists"):
            require(args==("volume","exists",VOLUME))
            return False,None
        if args[:2] == ("unshare","stat"):
            require(args==("unshare","stat","-c","%u:%a",
                           str(self.identity_root/POD/"storage"/"token"),str(self.identity_root/POD/"bus"/"token")))
            return False,None
        if args[:2] == ("pod","create"):
            require(self._effect_plan is not None and self._effect_index == 0 and args == self._effect_plan[0])
            require(args==("pod","create","--name",POD,"--share=net","--network=pasta:-t,none,-u,none,-T,none,-U,none")
                    and self.intent is not None and self.pod_id is None and not self.effect_started)
            return True,"pod"
        if args[0] == "create":
            require(self._effect_plan is not None and self._effect_index < len(self._effect_plan)
                    and args == self._effect_plan[self._effect_index])
            require(self.intent is not None and self.pod_id is not None and args[:3]==("create","--pod",POD)
                    and all(flag in args for flag in ("--pull=never","--log-driver=none","--http-proxy=false","--read-only",
                                                "--cap-drop=ALL","--security-opt=no-new-privileges"))
                    and args.count("--name")==1 and not any(v.startswith(("--replace","--privileged","--publish","--pid=host")) for v in args))
            roles=("dapr","server") if self.profile=="pages" else ("dapr","reader","server")
            next_role=roles[len(self.created)] if len(self.created)<len(roles) else None
            position=args.index("--name")
            require(next_role is not None and position+1<len(args) and args[position+1]==POD+"-"+next_role)
            return True,next_role
        require(False)

    def invoke(self, args):
        try:
            require(not self.uncertain)
            effect, role = self.checked_args(args)
            self.fence()
            if effect:
                self.effect_started = True
            value = self._run_fixed(args)
            self.fence()
            if tuple(args) == ("secret","inspect","--showsecret",POD+"-settings"):
                # Already-selected local body is in memory for the existing
                # stager. Retain only its exact selected secret reference ID.
                try:
                    report, = json.loads(value, object_pairs_hook=unique)
                    selected = report["ID"]
                    require(isinstance(selected, str) and re.fullmatch(r"[a-z0-9]{25}", selected)
                            and report["Spec"]["Name"] == POD+"-settings")
                    self.settings_id = selected
                except (ValueError, KeyError, TypeError, AttributeError):
                    raise ValueError("Exact selected monitor settings identity is unconfirmed.") from None
            if effect:
                sha(value)
                if role == "pod":
                    self.pod_id = value
                else:
                    require(value != self.pod_id and value not in self.created.values())
                    self.created[role] = value
                self._effect_index += 1
            return value
        except BaseException:
            if self.effect_started:
                self.uncertain = True
            raise

    def _read_intent(self):
        path = absolute(self.reg["intentPath"])
        owner_directory(path.parent, self.reg["ownerUid"])
        require(path.resolve(strict=True) == path)
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            before = os.fstat(stream.fileno())
            require(stat.S_ISREG(before.st_mode) and before.st_uid == self.reg["ownerUid"]
                    and stat.S_IMODE(before.st_mode) == 0o600 and before.st_nlink == 1
                    and 0 < before.st_size <= MAX_REGISTRATION)
            raw = stream.read(MAX_REGISTRATION + 1)
            require(len(raw) == before.st_size and epoch(before) == epoch(os.fstat(stream.fileno()))
                    == epoch(path.lstat()))
        return raw, epoch(before)

    def bind_intent(self, expected_intent_sha256):
        # Check a separately admitted, already placed owner-local journal
        # record. This source never creates, consumes, advances or reconciles
        # the durable journal and cannot establish that external admission.
        require(self.opened and self.intent is None and not self.effect_started)
        raw, identity = self._read_intent()
        require(digest(raw) == sha(expected_intent_sha256))
        intent = json.loads(raw, object_pairs_hook=unique)
        require(type(intent) is dict and canonical(intent) == raw and set(intent) == {
            "schema", "role", "environment", "profile", "packageSha256", "registrationSha256",
            "selectedGraphAbsenceEvidenceSha256", "oneUseAdmissionEvidenceSha256", "state"}
            and type(intent["schema"]) is int and intent["schema"] == 1
            and intent["role"] == "monitor" and intent["environment"] == "TEST"
            and intent["profile"] == self.profile and intent["packageSha256"] == self.package.summary["packageSha256"]
            and intent["registrationSha256"] == self.registration_sha and intent["state"] == "AdmittedStoppedStage")
        sha(intent["selectedGraphAbsenceEvidenceSha256"])
        sha(intent["oneUseAdmissionEvidenceSha256"])
        self.intent = intent
        self.intent_epoch = identity
        self.intent_sha = expected_intent_sha256
        self.fence()

    def _check_intent(self):
        raw, identity = self._read_intent()
        require(identity == self.intent_epoch and digest(raw) == self.intent_sha and raw == canonical(self.intent))

    def begin_stage(self, stage_module):
        # Internal seam for the exact packaged stager, not a command endpoint.
        require(self.intent is not None and not self._stage_active and not self._stage_attempted
                and Path(stage_module).resolve(strict=True) == self.package.root / "scripts/direct/edge/stage_edge.py")
        require(self.daprd is not None)
        self._stage_attempted = True
        # Hold the exact mount-directory identities from before the existing
        # mapped-UID token-directory observations, not just before create.
        # Tokens themselves are allowed to rotate in their fixed directories.
        for path, modes in ((self.identity_root/POD,(0o700,)),
                            (self.identity_root/POD/"bus",(0o711,0o755)),
                            (self.identity_root/POD/"storage",(0o711,0o755))):
            value = owner_directory(path, self.reg["ownerUid"], private=False)
            require(stat.S_IMODE(value.st_mode) in modes)
            self.identity_paths[path] = (value.st_dev,value.st_ino,value.st_uid,value.st_mode)
        self.fence()
        self._stage_active = True

    def prepare_stopped_effects(self, binary, component, settings_id, page_credential):
        """Construct the closed role recipe from typed checked inputs, no supplied argv.

        The separately reviewed current existing engine/graph and owning
        settings authorization remain prerequisites. This internal seam
        admits neither an arbitrary command nor a generic mount/ref override.
        """
        require(self._stage_active and not self.effect_started and self._effect_plan is None
                and self.daprd is not None and self.settings_id is not None and settings_id == self.settings_id)
        require(isinstance(binary, Path) and binary == self.daprd.path
                and isinstance(component, Path)
                and component == self.package.root / "scripts/direct/edge/test/queues.yaml")
        pages = self.profile in ("pages","both")
        reader = self.profile in ("reader","both")
        require((pages and page_credential in (("pages-key","SCRAPECREATORS_API_KEY"),
                                               ("lurk-pages-key","LURKAPI_API_KEY")))
                or (not pages and page_credential is None))
        require(set(self.identity_paths) == {self.identity_root/POD, self.identity_root/POD/"bus",
                                             self.identity_root/POD/"storage"})
        self.fence()
        image = self.package.summary["monitorRecord"]["image"]
        waha = "docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf"
        create = ("create","--pod",POD,"--pull=never","--log-driver=none","--http-proxy=false",
                  "--read-only","--cap-drop=ALL","--security-opt=no-new-privileges")
        def secret(name,target):
            return "--secret="+POD+"-"+name+",type=env,target="+target
        def identity(purpose):
            return (secret(purpose+"-tenant","AZURE_TENANT_ID"),secret(purpose+"-client","AZURE_CLIENT_ID"),
                    "--volume",f"{self.identity_root/POD/purpose}:/run/intelliman-identity:ro",
                    "-e","AZURE_AUTHORITY_HOST=https://login.microsoftonline.com/",
                    "-e","AZURE_FEDERATED_TOKEN_FILE=/run/intelliman-identity/token")
        commands = [
            ("pod","create","--name",POD,"--share=net","--network=pasta:-t,none,-u,none,-T,none,-U,none"),
            (*create,"--name",POD+"-dapr","--user=1654:1654",
             "--volume",f"{binary}:/opt/daprd:ro","--volume",f"{component}:/opt/components/queues.yaml:ro",
             *identity("bus"),"--entrypoint=/opt/daprd",image,"--app-id",POD,
             "--dapr-listen-addresses","127.0.0.1","--resources-path","/opt/components","--enable-metrics=false"),
        ]
        watcher = []
        if pages:
            watcher.append(secret(*page_credential))
        if reader:
            watcher.extend((secret("reader-key","WHATSAPP_READER_WAHA_API_KEY"),
                            secret("reader-hook","WHATSAPP_READER_WEBHOOK_KEY"),
                            secret("reader-operator","WHATSAPP_READER_OPERATOR_KEY")))
            commands.append((*create,"--name",POD+"-reader",
                "--volume",f"{VOLUME}:/app/.sessions:nocreate,nocopy",
                secret("reader-key-hash","WAHA_API_KEY"),secret("reader-hook","WHATSAPP_HOOK_HMAC_KEY"),
                "-e","WHATSAPP_DEFAULT_ENGINE=NOWEB","-e","WAHA_LOCAL_STORE_BASE_DIR=/app/.sessions",
                "-e","WAHA_NAMESPACE=metadata","-e","WAHA_PRINT_QR=False",
                "-e","WAHA_WORKER_RESTART_SESSIONS=False","-e","WHATSAPP_RESTART_ALL_SESSIONS=False",
                "-e","WAHA_DASHBOARD_ENABLED=False","-e","WHATSAPP_SWAGGER_ENABLED=False",
                "-e","WHATSAPP_HOOK_URL=http://127.0.0.1:8080/events/whatsapp/reader",
                "-e","WHATSAPP_HOOK_EVENTS=message","-e","WHATSAPP_HOOK_RETRIES_ATTEMPTS=0",
                "--entrypoint=/usr/bin/tini",waha,"--","flock","--no-fork","--nonblock",
                "--conflict-exit-code","73","/app/.sessions/.owner","/entrypoint.sh"))
        commands.append((*create,"--name",POD+"-server","--user=1654:1654",
            f"--secret={settings_id},type=mount,target=/app/appsettings.Production.json,uid=1654,gid=1654,mode=0400",
            *identity("storage"),"-e","AZURE_TOKEN_CREDENTIALS=WorkloadIdentityCredential",*watcher,
            "-e","ASPNETCORE_ENVIRONMENT=Production","-e","ASPNETCORE_URLS=http://127.0.0.1:8080",
            "-e","Intelliman__Role=Edge","-e","Intelliman__Environment=TEST",
            "-e","Intelliman__PipelineMode=Direct","-e","Intelliman__Direct__Enabled=true",
            "-e","Intelliman__Dapr__PubSubName=intelliman-edge-queues","-e","DAPR_HTTP_PORT=3500",
            "-e","Intelliman__Storage__ApplicationState=https://intellimanstdtest.table.core.windows.net",
            "-e","Intelliman__Storage__Media=https://intellimanstdtest.blob.core.windows.net",
            "-e",f"Intelliman__Watchers__FacebookPage__Enabled={str(pages).lower()}",
            "-e",f"Intelliman__Watchers__FacebookPage__Polling__Enabled={str(pages).lower()}",
            "-e",f"Intelliman__Watchers__WhatsApp__Enabled={str(reader).lower()}",
            "-e",f"Intelliman__Watchers__WhatsApp__Capture__Enabled={str(reader).lower()}",
            "-e","Intelliman__Watchers__WhatsApp__Waha__Port=3000",image))
        self._effect_plan = tuple(commands)
        self.fence()

    def execute_stopped_effects(self):
        require(self._stage_active and self._effect_plan is not None and self._effect_index == 0
                and not self.effect_started and not self.uncertain)
        for command in self._effect_plan:
            self.invoke(command)

    def end_stage(self, succeeded):
        self._stage_active = False
        self.stage_finished = succeeded
        if self.effect_started and not succeeded:
            self.uncertain = True

    def stage_summary(self):
        # Exact returned owned IDs are an in-process creation witness, not a
        # stopped/readback receipt or durable completion. No private data.
        try:
            require(self.stage_finished and self.effect_started and not self.uncertain and self.pod_id is not None
                    and self._effect_plan is not None and self._effect_index == len(self._effect_plan)
                    and len(self.created) == (2 if self.profile == "pages" else 3))
            self.fence()
        except BaseException:
            if self.effect_started:
                self.uncertain = True
            raise
        return {"role":"monitor","environment":"TEST","profile":self.profile,
                "packageSha256":self.package.summary["packageSha256"],"createdCount":len(self.created),
                "sampledSelectedContextChecked":True,"effectiveStorageConfigurationVerified":False,
                "actualNativeAdmissionVerified":False,"actualStoppedGraphVerified":False,
                "actualDurableCompletionVerified":False,"activation":False}
