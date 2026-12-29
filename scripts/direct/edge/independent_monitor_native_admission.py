"""Owner-local independent TEST monitor context, not a remote intake or CLI.

The caller must separately establish the actual protected source package,
registered host and owner scope, real private setting-body approval, exact
selected/other graph custody and one-use stage authority. A self-consistent
supplied registration is not any of those external facts.
"""
import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import platform
import pwd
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
DEDICATED_ROOT = "intelliman-monitor-test-engine-6.2.1-8757ea4fc631"
DEDICATED_OWNER = "x5he11"
DEDICATED_UID = 1000
DEDICATED_HOME = "/home/x5he11"
# Retained, independently checked public TEST candidate bytes, never a self-
# authenticating registration, runtime qualification, or installation intent.
DEDICATED_ENGINE_PINS = {
    "podman": (70537944, "8757ea4fc6318ec6c36b73ea57b42b1a184ffd14e23d996439ac2e7e7858c8df"),
    "pasta": (1462768, "01a45b68d27a607f024c96c52abb87af8eb5ae5fbe6b15e33e4a66de68cc675b"),
    "netavark": (15562944, "9ffa03d7af29e20593bc03e49a638f8a7dc97d79da6f65b65b35f9ea496c6dc5"),
    "aardvark-dns": (3395080, "86248f007300a4b7466c726eddbee8e82328ef33922ce560eb34cb880c21bb90"),
}
DEDICATED_PUBLIC_UID = 0
DEDICATED_CONMON = "/usr/bin/conmon"
DEDICATED_OCI_RUNTIME = "/usr/bin/crun"
DEDICATED_STAT = "/usr/bin/stat"
DEDICATED_SECCOMP = "/usr/share/containers/seccomp.json"
DEDICATED_SYSTEM_TOOLS = {DEDICATED_CONMON: 0o755, DEDICATED_OCI_RUNTIME: 0o755,
                          DEDICATED_STAT: 0o755, "/usr/bin/newuidmap": 0o4755, "/usr/bin/newgidmap": 0o4755}
DEDICATED_FUSE_TOOL = "/usr/bin/fuse-overlayfs"
DEDICATED_MAPPING_LINKS = {"newuidmap": "/usr/bin/newuidmap", "newgidmap": "/usr/bin/newgidmap"}
DEDICATED_HOST_POLICY_PATHS = ("/usr/share/containers/containers.conf", DEDICATED_SECCOMP, "/etc/containers/policy.json")
DEDICATED_HOST_MOUNT_PATHS = ("/etc/containers/mounts.conf", "/usr/share/containers/mounts.conf")
# The pinned ordinary configfile loader skips its normal main files and drop-
# ins when the role-specific file environment variable is selected. Preserve
# reviewed public distro defaults; refuse any active/unqualified administrator
# override or drop-in instead of silently overlooking managed host policy.
DEDICATED_HOST_OVERRIDE_FILES = ("/etc/containers/containers.conf", "/etc/containers/storage.conf")
DEDICATED_HOST_STORAGE_POLICY = "/usr/share/containers/storage.conf"
DEDICATED_HOST_OVERRIDE_DIRECTORIES = tuple(
    base+"/"+name+suffix for base in ("/etc/containers","/usr/share/containers")
    for name in ("containers","storage") for suffix in (".conf.d",".rootless.conf.d")
)
FIPS_ROOT = Path("/proc")
PROCFS_MAGIC = 0x9fa0
DEDICATED_CGROUP_MANAGERS = ("systemd", "cgroupfs")
# Declared public release versions for the two pinned Clap binaries and the
# exact retained native pasta build's version.txt projection (upstream
# version.Program removes precisely one final newline). The system conmon and
# crun version projections still require separate current native evidence.
DEDICATED_VENDOR_VERSION_PINS = {
    "netavark": "183d2925aa732d773f7b6c7f316f9dcc2fe79b003aa4641fa3223ab93f8c6c64",
    "aardvark-dns": "f486c891bba7af16799cd18b97090978ca057d1f2c42c5d0a26c8bf360447da9",
    "pasta": "7c8800d993b6e029d169a878d4f72801c67034cb0d69f644bf509d58367f9877",
}
DEDICATED_VERSION_FIELDS = (
    ("netavark", ".Host.NetworkBackendInfo.Version"),
    ("aardvark-dns", ".Host.NetworkBackendInfo.DNS.Version"),
    ("pasta", ".Host.Pasta.Version"),
    ("conmon", ".Host.Conmon.Version"),
    ("crun", ".Host.OCIRuntime.Version"),
)
# Actual signed public Ubuntu containers-common distro configuration and the
# pinned Podman 6.2.1 supported public config specify this exact singleton.
# A dedicated override must not silently lose it, broaden it, or write a
# host-level sysctl. Actual role policy/admission remains separately verified.
DEDICATED_DEFAULT_SYSCTLS = ("net.ipv4.ping_group_range=0 0",)
# Exact ordinary defaults from the pinned vendor common/config/default.go.
# A supplied list can be stricter, never broaden the infra-container default.
DEDICATED_DEFAULT_CAPS = frozenset((
    "CAP_CHOWN", "CAP_DAC_OVERRIDE", "CAP_FOWNER", "CAP_FSETID", "CAP_KILL",
    "CAP_NET_BIND_SERVICE", "CAP_SETFCAP", "CAP_SETGID", "CAP_SETPCAP",
    "CAP_SETUID", "CAP_SYS_CHROOT",
))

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


def _historical_registration(row, package):
    require(set(row) == {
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



def _dedicated_file_rows(rows, expected, *, owner, bounded, pinned=None):
    """Exact fixed file identities, supplied authenticated evidence separately.
    Public privileged mapping executables remain existing root-owned system
    files. No copy, mode change, arbitrary path or alternate executable.
    """
    require(type(rows) is list and len(rows)==len(expected))
    seen=set()
    for item in rows:
        require(type(item) is dict and set(item)=={"path","sha256","bytes","uid","mode"}
                and type(item["bytes"]) is int and 0<item["bytes"]<=bounded
                and type(item["uid"]) is int and item["uid"]==owner
                and type(item["mode"]) is int)
        path=str(absolute(item["path"]));require(path in expected and path not in seen
                and item["mode"]==expected[path]);sha(item["sha256"])
        if pinned is not None:require((item["bytes"],item["sha256"])==pinned[path])
        seen.add(path)
    require(seen==set(expected))


def dedicated_paths():
    h=Path(DEDICATED_HOME);root=h/DEDICATED_ROOT
    return {"home":h,"root":root,"bin":root/"bin","mapping":root/"path",
            "configuration":root/"config","xdgConfig":root/"config/xdg","xdgData":root/"data/xdg",
            "processHome":root/"process-home","processHomeConfig":root/"process-home/.config",
            "processHomeContainers":root/"process-home/.config/containers",
            "runtime":root/"runtime","graph":root/"graph","runroot":root/"runtime/storage-run",
            "temporary":root/"tmp","identity":root/"identity","intent":root/"intent/stage-intent.json"}


def _dedicated_optional_public_files(rows,expected,present_state):
    require(type(rows) is list and len(rows)==len(expected))
    seen=set()
    for row in rows:
        require(type(row) is dict)
        path=str(absolute(row.get("path")));require(path in expected and path not in seen);seen.add(path)
        if row.get("state")=="Absent":require(set(row)=={"path","state"})
        else:
            require(set(row)=={"path","state","sha256","bytes","uid","mode"} and row["state"]==present_state
                    and type(row["bytes"]) is int and 0<=row["bytes"]<=MAX_REGISTRATION
                    and type(row["uid"]) is int and row["uid"]==DEDICATED_PUBLIC_UID
                    and type(row["mode"]) is int and row["mode"]==0o644)
            sha(row["sha256"])
    require(seen==set(expected))


def _dedicated_mount_rows(rows):
    _dedicated_optional_public_files(rows,DEDICATED_HOST_MOUNT_PATHS,"PresentEmptySubscriptions")


def _dedicated_override_directories(rows):
    require(type(rows) is list and len(rows)==len(DEDICATED_HOST_OVERRIDE_DIRECTORIES))
    seen=set()
    for row in rows:
        require(type(row) is dict and set(row)=={"path","state"}
                and row["state"] in ("Absent","Empty"))
        path=str(absolute(row["path"]))
        require(path in DEDICATED_HOST_OVERRIDE_DIRECTORIES and path not in seen);seen.add(path)
    require(seen==set(DEDICATED_HOST_OVERRIDE_DIRECTORIES))


def _dedicated_registration(row, package):
    require(type(row) is dict and set(row)=={
        "schema","role","environment","queueContract","profile","packageSha256","ownerUid","home",
        "identityRoot","engine","runtimeDir","graphRoot","runRoot","engineFiles","systemFiles","helperVersionSha256",
        "configurationFiles","hostPolicyFiles","hostMountEntries","hostMountsEvidenceSha256","fipsObservation","fipsEvidenceSha256",
        "hostOverrideFiles","hostStoragePolicy","hostOverrideDirectories",
        "storageMode","cgroupManager","apparmorProfile","privateSettingsBodyAuthorized",
        "registrationEvidenceSha256","otherGraphAbsenceEvidenceSha256","configurationEvidenceSha256",
        "publicDependencyEvidenceSha256","storageEvidenceSha256","userBusEvidenceSha256","intentPath"}
        and type(row["schema"]) is int and row["schema"]==2 and row["role"]=="monitor" and row["environment"]=="TEST"
        and row["queueContract"]==CONTRACT and row["engine"]=="dedicated-monitor" and row["profile"] in PROFILES
        and type(row["ownerUid"]) is int and row["ownerUid"]==DEDICATED_UID
        and row["privateSettingsBodyAuthorized"] is True and row["packageSha256"]==package["packageSha256"]
        and row["storageMode"] in ("native-overlay","fuse-overlay") and row["cgroupManager"] in DEDICATED_CGROUP_MANAGERS
        and isinstance(row["apparmorProfile"],str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}",row["apparmorProfile"])
        and row["apparmorProfile"].lower()!="unconfined" and row["fipsObservation"] in ("Absent","Disabled"))
    for field in ("registrationEvidenceSha256","otherGraphAbsenceEvidenceSha256","configurationEvidenceSha256",
                  "publicDependencyEvidenceSha256","storageEvidenceSha256","hostMountsEvidenceSha256","fipsEvidenceSha256"):sha(row[field])
    if row["cgroupManager"]=="systemd":sha(row["userBusEvidenceSha256"])
    else:require(row["userBusEvidenceSha256"] is None)
    paths=dedicated_paths()
    for field,key in (("home","home"),("identityRoot","identity"),("runtimeDir","runtime"),("graphRoot","graph"),
                      ("runRoot","runroot"),("intentPath","intent")):
        require(absolute(row[field])==paths[key])
    fixed={str(paths["bin"]/name):value for name,value in DEDICATED_ENGINE_PINS.items()}
    _dedicated_file_rows(row["engineFiles"],{p:0o700 for p in fixed},owner=DEDICATED_UID,bounded=MAX_ENGINE_FILE,pinned=fixed)
    versions=row["helperVersionSha256"]
    require(type(versions) is dict and set(versions)=={name for name,_ in DEDICATED_VERSION_FIELDS})
    for name,value in versions.items():
        sha(value)
        if name in DEDICATED_VENDOR_VERSION_PINS:require(value==DEDICATED_VENDOR_VERSION_PINS[name])
    system=dict(DEDICATED_SYSTEM_TOOLS)
    if row["storageMode"]=="fuse-overlay":system[DEDICATED_FUSE_TOOL]=0o755
    _dedicated_file_rows(row["systemFiles"],system,owner=DEDICATED_PUBLIC_UID,bounded=MAX_ENGINE_FILE)
    configs={str(paths["configuration"]/n):0o600 for n in ("containers.conf","storage.conf")}
    _dedicated_file_rows(row["configurationFiles"],configs,owner=DEDICATED_UID,bounded=MAX_REGISTRATION)
    _dedicated_file_rows(row["hostPolicyFiles"],{p:0o644 for p in DEDICATED_HOST_POLICY_PATHS},owner=DEDICATED_PUBLIC_UID,bounded=MAX_REGISTRATION)
    _dedicated_mount_rows(row["hostMountEntries"])
    _dedicated_optional_public_files(row["hostOverrideFiles"],DEDICATED_HOST_OVERRIDE_FILES,"PresentEmptyOverrides")
    _dedicated_optional_public_files([row["hostStoragePolicy"]],(DEDICATED_HOST_STORAGE_POLICY,),"PresentReviewed")
    _dedicated_override_directories(row["hostOverrideDirectories"])
    return row


def registration(raw, expected_sha256, package):
    require(isinstance(raw, bytes) and 0<len(raw)<=MAX_REGISTRATION and digest(raw)==sha(expected_sha256))
    row=json.loads(raw,object_pairs_hook=unique)
    require(type(row) is dict and raw==canonical(row) and type(row.get("schema")) is int)
    if row["schema"]==2:return _dedicated_registration(row,package)
    require(row["schema"]==1)
    return _historical_registration(row,package)


def owner_directory(path, uid, *, private=True):
    require(path.resolve(strict=True) == path)
    value = path.lstat()
    require(stat.S_ISDIR(value.st_mode) and value.st_uid == uid
            and (not private or stat.S_IMODE(value.st_mode) == 0o700))
    return value


class BoundEngineFile:
    def __init__(self, item, *, retain_body=False, same_device=False, require_no_capability=False):
        self.item = item
        self.path = absolute(item["path"])
        self.fd = None
        self.identity = None
        self.retain_body=retain_body
        self.same_device=same_device
        self.require_no_capability=require_no_capability
        self.body=None

    def open(self):
        require(self.fd is None and self.path.resolve(strict=True) == self.path)
        self.fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            value = os.fstat(self.fd)
            require(stat.S_ISREG(value.st_mode) and value.st_nlink == 1 and value.st_uid == self.item["uid"]
                    and stat.S_IMODE(value.st_mode) == self.item["mode"] and value.st_size == self.item["bytes"])
            require(not self.same_device or value.st_dev==self.path.parent.lstat().st_dev)
            self.identity = epoch(value)
            if self.same_device or self.require_no_capability:self.check() # dedicated custody before body read
            h = hashlib.sha256()
            chunks=[] if self.retain_body else None
            require(not self.retain_body or value.st_size<=MAX_REGISTRATION)
            offset = 0
            while offset < value.st_size:
                raw = os.read(self.fd, min(1024 * 1024, value.st_size - offset))
                require(raw)
                h.update(raw);offset += len(raw)
                if chunks is not None:chunks.append(raw)
            require(not os.read(self.fd, 1) and h.hexdigest() == self.item["sha256"])
            self.check()
            if chunks is not None:self.body=b"".join(chunks)
        except BaseException:
            self.close()
            raise

    def check(self):
        require(self.fd is not None and self.identity is not None
                and self.path.resolve(strict=True) == self.path
                and epoch(os.fstat(self.fd)) == self.identity == epoch(self.path.lstat())
                and (not self.same_device or os.fstat(self.fd).st_dev==self.path.parent.lstat().st_dev))
        if self.require_no_capability:
            # Exact held inode only: an existing capability or inability to
            # establish genuine ENODATA is not permission to use a helper.
            try:os.getxattr(self.fd,"security.capability")
            except OSError as exc:require(exc.errno==errno.ENODATA)
            else:require(False)
            require(epoch(os.fstat(self.fd))==self.identity==epoch(self.path.lstat()))

    def close(self):
        self.body=None
        if self.fd is not None:
            fd,self.fd=self.fd,None
            os.close(fd)


def _stable_directory(value):
    return (value.st_dev,value.st_ino,value.st_uid,value.st_gid,value.st_mode)


class HeldDedicatedPath:
    """Only fixed dedicated role directories, mapping links and an optional
    known systemd user-bus socket. Sampled same-owner operational custody, not
    an adversarial boundary against another process as that UID.
    """
    def __init__(self,path,uid,*,kind="directory",private=False,members=None,target=None,same_device=None):
        self.path=path;self.uid=uid;self.kind=kind;self.private=private
        self.members=None if members is None else set(members);self.target=target;self.same_device=same_device
        self.fd=None;self.identity=None

    def membership(self):
        if self.members is None:return
        observed=set()
        # Only exact role membership or an explicitly selected fixed public
        # override directory's emptiness. Never list shared graph/home or
        # inspect even one arbitrary public override member's name/body.
        with os.scandir(self.fd) as entries:
            if not self.members:
                require(next(entries,None) is None)
                return
            for entry in entries:
                require(entry.name in self.members and len(observed)<len(self.members))
                require(entry.name not in observed);observed.add(entry.name)
        require(observed==self.members)

    def _attribute(self,value):
        require(value.st_uid==self.uid and (self.same_device is None or value.st_dev==self.same_device))
        if self.kind=="directory":
            require(stat.S_ISDIR(value.st_mode) and not value.st_mode&0o022
                    and (not self.private or stat.S_IMODE(value.st_mode)==0o700))
            return epoch(value) if self.members is not None else _stable_directory(value)
        if self.kind=="link":
            require(stat.S_ISLNK(value.st_mode) and value.st_nlink==1 and 0<value.st_size<=256)
            return epoch(value)
        require(self.kind=="socket" and stat.S_ISSOCK(value.st_mode) and stat.S_IMODE(value.st_mode)==0o666 and value.st_nlink==1) # known owner-private runtime parent protects socket
        return _stable_directory(value)

    def open(self):
        require(self.fd is None and self.path.parent.resolve(strict=True)==self.path.parent)
        if self.kind=="directory":flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC
        else:flags=os.O_PATH|os.O_NOFOLLOW|os.O_CLOEXEC
        named=self.path.lstat();self.identity=self._attribute(named)
        self.fd=os.open(self.path,flags)
        try:self.check()
        except BaseException:self.close();raise

    def check(self):
        require(self.fd is not None and self.path.parent.resolve(strict=True)==self.path.parent)
        named=self.path.lstat();held=os.fstat(self.fd)
        require(self._attribute(named)==self.identity==self._attribute(held))
        if self.kind=="link":
            require(os.readlink(self.path)==self.target)
            require(self._attribute(self.path.lstat())==self.identity==self._attribute(os.fstat(self.fd)))
        elif self.kind=="directory":
            require(self.path.resolve(strict=True)==self.path);self.membership()
            require(self._attribute(self.path.lstat())==self.identity==self._attribute(os.fstat(self.fd)))
        else:require(self.path.resolve(strict=True)==self.path)

    def close(self):
        if self.fd is not None:
            fd,self.fd=self.fd,None;os.close(fd)


def _dedicated_environment(paths,row):
    # The only PATH members are exact role-owned vendor executables plus two
    # exact, separately held ordinary references to system mapping helpers.
    # No /usr/bin:/bin alternative lookup. In particular a missing registered
    # pasta/conmon cannot silently select a different installed engine/helper.
    env={"HOME":str(paths["processHome"]),"XDG_RUNTIME_DIR":str(paths["runtime"]),
         "XDG_CONFIG_HOME":str(paths["xdgConfig"]),"XDG_DATA_HOME":str(paths["xdgData"]),
         "TMPDIR":str(paths["temporary"]),"PATH":str(paths["bin"])+":"+str(paths["mapping"]),
         "CONTAINERS_CONF":str(paths["configuration"]/"containers.conf"),
         "CONTAINERS_STORAGE_CONF":str(paths["configuration"]/"storage.conf")}
    if row["cgroupManager"]=="systemd":env["DBUS_SESSION_BUS_ADDRESS"]="unix:path="+str(Path("/run/user")/str(DEDICATED_UID)/"bus")
    return env


def _table(value,name):
    row=value.get(name)
    require(type(row) is dict)
    return row


def _fields(value,expected):
    require(type(value) is dict)
    for k,v in expected.items():require(k in value and type(value[k]) is type(v) and value[k]==v)


def _optional_fields(value,expected):
    for key,wanted in expected.items():
        if key in value:require(type(value[key]) is type(wanted) and value[key]==wanted)


def _canonical_toml_keys(value):
    # BurntSushi's pinned Go decoder also matches struct tags with EqualFold;
    # Python's TOML decoder alone does not catch case aliases. Both dedicated
    # files use canonical lower ASCII names, including their fixed map keys.
    if type(value) is dict:
        for key,item in value.items():
            require(isinstance(key,str) and re.fullmatch(r"[a-z0-9_.-]+",key))
            _canonical_toml_keys(item)
    elif type(value) is list:
        for item in value:_canonical_toml_keys(item)


def dedicated_configuration(containers_raw,storage_raw,paths,row):
    """Validate the role-critical selectors of separately authenticated
    COMPLETE passive configuration bytes. It does not construct an unchecked
    replacement for actual host security defaults or establish their effective
    policy. The external configuration evidence must qualify all other fields
    and the actual environment independently before any operation.
    """
    try:import tomllib # required only for the new dedicated TEST schema
    except ImportError:raise ValueError("Exact independent monitor native context is unconfirmed.") from None
    try:
        for raw in (containers_raw,storage_raw):require(isinstance(raw,bytes) and 0<len(raw)<=MAX_REGISTRATION)
        cc=tomllib.loads(containers_raw.decode("utf-8"));sc=tomllib.loads(storage_raw.decode("utf-8"))
        _canonical_toml_keys(cc);_canonical_toml_keys(sc)
        engine=_table(cc,"engine");network=_table(cc,"network");containers=_table(cc,"containers");secrets=_table(cc,"secrets")
        env=_dedicated_environment(paths,row)
        _fields(engine,{"helper_binaries_dir":[str(paths["bin"])],"conmon_path":[DEDICATED_CONMON],
            "runtime":"crun","runtimes":{"crun":[DEDICATED_OCI_RUNTIME]},"runtime_path":[],"env":[],
            "conmon_env_vars":["PATH="+env["PATH"]],"remote":False,"hooks_dir":[],"cdi_spec_dirs":[],
            "static_dir":str(paths["graph"]/"libpod"),"tmp_dir":str(paths["runtime"]/"libpod-tmp"),
            "volume_path":str(paths["graph"]/"volumes"),"image_copy_tmp_dir":str(paths["temporary"]),
            "cgroup_manager":row["cgroupManager"]})
        _optional_fields(engine,{"remote_uri":"","remote_identity":"","active_service":"",
                                 "infra_image":"","infra_command":"",
                                 # The pinned build has the ordinary file
                                 # eventer; an empty path defaults below its
                                 # checked role-local TmpDir. The first info
                                 # can create the event directory/file.
                                 "events_logger":"file","events_logfile_path":""})
        require(engine.get("service_destinations",{})=={} and engine.get("volume_plugins",{})=={} and engine.get("runtimes_flags",{})=={} and engine.get("init_path","")=="")
        _fields(network,{"network_backend":"netavark","network_config_dir":str(paths["graph"]/"networks"),
            "default_rootless_network_cmd":"pasta","rootless_port_forwarder":"rootlessport",
            "netavark_plugin_dirs":[],"pasta_options":[]})
        require(network.get("firewall_driver","") in ("","nftables"))
        _fields(containers,{"apparmor_profile":row["apparmorProfile"],"seccomp_profile":DEDICATED_SECCOMP,
                           "env_host":False,"env":[],"http_proxy":False,"devices":[],"volumes":[],"mounts":[],"annotations":[],"init":False,
                           "privileged":False,"default_sysctls":list(DEDICATED_DEFAULT_SYSCTLS),
                           "cgroupns":"private","cgroups":"enabled","ipcns":"shareable",
                           "pidns":"private","utsns":"private","netns":"private","userns":""})
        # Preserve ordinary pinned namespace/default semantics rather than
        # inheriting a contradictory host/privileged/default read selector.
        _optional_fields(containers,{"init_path":"","base_hosts_file":"","cgroup_conf":[],
                                      "prepare_volume_on_create":False,"label":True,
                                      "log_driver":"k8s-file","log_path":""})
        if "default_capabilities" in containers:
            caps=containers["default_capabilities"]
            require(type(caps) is list and all(type(c) is str and c in DEDICATED_DEFAULT_CAPS for c in caps)
                    and len(caps)==len(set(caps)))
        _fields(secrets,{"driver":"file","opts":{"root":str(paths["graph"]/"secrets")}})
        store=_table(sc,"storage");opts=_table(store,"options");overlay=_table(opts,"overlay")
        _fields(store,{"driver":"overlay","graphroot":str(paths["graph"]),"runroot":str(paths["runroot"]),
                      "rootless_storage_path":str(paths["graph"]),"transient_store":False})
        _optional_fields(store,{"imagestore":""})
        # Top-level options are consumed before nested overlay options by the
        # pinned storage library. Do not allow competing defaults or foreign
        # layer/image stores; the reviewed overlay table is the sole selector.
        _optional_fields(opts,{"additionalimagestores":[],"additionallayerstores":[],"mount_program":"",
                               "mountopt":"","ignore_chown_errors":"","skip_mount_home":"","force_mask":0})
        _optional_fields(overlay,{"force_mask":""})
        expected_mount=DEDICATED_FUSE_TOOL if row["storageMode"]=="fuse-overlay" else ""
        require(overlay.get("mount_program","")==expected_mount
                and overlay.get("ignore_chown_errors","false")=="false" and overlay.get("skip_mount_home","false")=="false"
                and overlay.get("use_composefs","false")=="false")
        # Keep host-reviewed storage options (including nodev), not replace
        # the driver options by --root/--runroot/--storage-driver overrides.
        require(isinstance(overlay.get("mountopt"),str) and "nodev" in overlay["mountopt"].split(","))
        require(not any(x.strip() in ("dev","suid") for x in overlay["mountopt"].split(",")))
    except (KeyError,TypeError,UnicodeDecodeError,tomllib.TOMLDecodeError,ValueError):
        raise ValueError("Exact independent monitor native context is unconfirmed.") from None


def _dedicated_public_parents(row,home):
    """Fixed parent chain of only the already accepted public file paths."""
    values=set()
    for item in (*row["systemFiles"],*row["hostPolicyFiles"],*row["hostMountEntries"],
                 *row["hostOverrideFiles"],row["hostStoragePolicy"],*row["hostOverrideDirectories"]):
        values.update(absolute(item["path"]).parents)
    values.add(home.parent)
    return sorted(values,key=lambda x:(len(x.parts),str(x)))


def empty_mount_subscriptions(raw):
    """Refuse any active or unknown managed public mount mapping. Do not
    follow listed paths, copy subscription data or bypass this host policy.
    Upstream normally uses HOME/.config then /etc then /usr/share; the hidden
    default-mounts-file flag is testing-only and is not used here.
    """
    try:
        require(isinstance(raw,bytes) and len(raw)<=MAX_REGISTRATION)
        text=raw.decode("utf-8")
        require(all(not line.strip() or line.lstrip().startswith("#") for line in text.splitlines()))
    except (UnicodeDecodeError,ValueError):
        raise ValueError("Exact independent monitor native context is unconfirmed.") from None


class LinuxStatFs(ctypes.Structure):
    _fields_=[("f_type",ctypes.c_long),("f_bsize",ctypes.c_long),("f_blocks",ctypes.c_ulong),
              ("f_bfree",ctypes.c_ulong),("f_bavail",ctypes.c_ulong),("f_files",ctypes.c_ulong),
              ("f_ffree",ctypes.c_ulong),("f_fsid",ctypes.c_int*2),("f_namelen",ctypes.c_long),
              ("f_frsize",ctypes.c_long),("f_flags",ctypes.c_long),("f_spare",ctypes.c_long*4)]


def _procfs_magic(fd):
    # Exact Linux x86-64 fstatfs shape; no dynamic helper/engine invocation.
    require(sys.platform=="linux" and platform.machine() in ("x86_64","amd64")
            and ctypes.sizeof(ctypes.c_long)==8 and ctypes.sizeof(LinuxStatFs)==120)
    try:
        libc=ctypes.CDLL(None,use_errno=True);fn=libc.fstatfs
        fn.argtypes=[ctypes.c_int,ctypes.POINTER(LinuxStatFs)];fn.restype=ctypes.c_int
        result=LinuxStatFs();require(fn(fd,ctypes.byref(result))==0)
        return result.f_type
    except (OSError,AttributeError,TypeError):raise ValueError("Exact independent monitor native context is unconfirmed.") from None


class FixedFipsState:
    """Exactly the supported ordinary public kernel flag used by upstream
    subscriptions.go; preserve FIPS, never disable it. If enabled, unknown or
    changed, registration for this limited stopped role is not qualified.
    Only an independently approved current public evidence shape is accepted.
    """
    def __init__(self,expected):
        self.expected=expected;self.dirs=[];self.leaf=None;self.absence=None
    def open(self):
        require(not self.dirs and self.expected in ("Absent","Disabled"))
        flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC
        rootfd=os.open(FIPS_ROOT,flags)
        self.dirs.append((None,None,rootfd,_stable_directory(os.fstat(rootfd))))
        require(_procfs_magic(rootfd)==PROCFS_MAGIC)
        parent=rootfd
        for part in ("sys","crypto"):
            try:named=os.stat(part,dir_fd=parent,follow_symlinks=False)
            except FileNotFoundError:
                require(self.expected=="Absent");self.absence=(parent,part);self.check();return
            require(stat.S_ISDIR(named.st_mode) and named.st_uid==DEDICATED_PUBLIC_UID and not named.st_mode&0o022)
            fd=os.open(part,flags,dir_fd=parent);self.dirs.append((parent,part,fd,_stable_directory(named)))
            parent=fd
        try:named=os.stat("fips_enabled",dir_fd=parent,follow_symlinks=False)
        except FileNotFoundError:
            require(self.expected=="Absent");self.absence=(parent,"fips_enabled");self.check();return
        require(self.expected=="Disabled" and stat.S_ISREG(named.st_mode) and named.st_uid==DEDICATED_PUBLIC_UID and not named.st_mode&0o022)
        fd=os.open("fips_enabled",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=parent)
        self.leaf=(parent,fd,epoch(named));self.check()
    def _check_dirs(self):
        require(self.dirs)
        for parent,name,fd,identity in self.dirs:
            named=FIPS_ROOT.lstat() if parent is None else os.stat(name,dir_fd=parent,follow_symlinks=False)
            require(stat.S_ISDIR(named.st_mode) and named.st_uid==DEDICATED_PUBLIC_UID and not named.st_mode&0o022
                    and _stable_directory(named)==identity==_stable_directory(os.fstat(fd)) and _procfs_magic(fd)==PROCFS_MAGIC)
    def check(self):
        self._check_dirs()
        if self.absence is not None:
            parent,name=self.absence
            try:os.stat(name,dir_fd=parent,follow_symlinks=False)
            except FileNotFoundError:self._check_dirs();return
            require(False)
        require(self.leaf is not None and self.expected=="Disabled")
        parent,fd,identity=self.leaf
        require(epoch(os.stat("fips_enabled",dir_fd=parent,follow_symlinks=False))==identity==epoch(os.fstat(fd)) and _procfs_magic(fd)==PROCFS_MAGIC)
        require(os.lseek(fd,0,os.SEEK_SET)==0)
        require(os.read(fd,3) in (b"0",b"0\n") and not os.read(fd,1))
        require(epoch(os.stat("fips_enabled",dir_fd=parent,follow_symlinks=False))==identity==epoch(os.fstat(fd)) and _procfs_magic(fd)==PROCFS_MAGIC)
        self._check_dirs()
    def close(self):
        fds=[item[2] for item in self.dirs]+([] if self.leaf is None else [self.leaf[1]]);self.dirs.clear();self.leaf=None;self.absence=None
        failed=False
        for fd in reversed(fds):
            try:os.close(fd)
            except Exception:failed=True
        if failed:raise ValueError("Exact independent monitor native context is unconfirmed.")


class DedicatedRolePaths:
    def __init__(self,row):
        self.row=row;self.paths=dedicated_paths();self.held=[]
        self.environment=_dedicated_environment(self.paths,row)
        self.fips=FixedFipsState(row["fipsObservation"])

    def hold(self,path,uid,**kwargs):
        item=HeldDedicatedPath(path,uid,**kwargs);item.open();self.held.append(item);return item

    def open(self):
        p=self.paths;uid=DEDICATED_UID
        # Exact parent paths of public files only; no broad listing. Hold
        # shared public parent identities, not shared storage or graph bodies.
        for path in _dedicated_public_parents(self.row,p["home"]):self.hold(path,DEDICATED_PUBLIC_UID)
        for row in self.row["hostOverrideDirectories"]:
            if row["state"]=="Empty":
                path=absolute(row["path"])
                self.hold(path,DEDICATED_PUBLIC_UID,same_device=path.parent.lstat().st_dev,members=())
        home=self.hold(p["home"],uid);device=os.fstat(home.fd).st_dev
        self.hold(p["root"],uid,private=True,same_device=device,members=("bin","path","config","data","runtime","graph","tmp","identity","intent","process-home"))
        self.hold(p["bin"],uid,private=True,same_device=device,members=DEDICATED_ENGINE_PINS)
        self.hold(p["mapping"],uid,private=True,same_device=device,members=DEDICATED_MAPPING_LINKS)
        self.hold(p["configuration"],uid,private=True,same_device=device,members=("containers.conf","storage.conf","xdg"))
        self.hold(p["root"]/"data",uid,private=True,same_device=device,members=("xdg",))
        # No unexpected user config/registry overrides or credentials in the
        # new role XDG config root. The actual complete source package and
        # separately reviewed host config policy still must be qualified.
        self.hold(p["xdgConfig"],uid,private=True,same_device=device,members=())
        # Upstream subscriptions.go uses HOME/.config/containers/mounts.conf,
        # not XDG_CONFIG_HOME. Dedicated engine process HOME is distinct from
        # the actual checked account HOME and contains no shared user mount.
        self.hold(p["processHome"],uid,private=True,same_device=device,members=(".config",))
        self.hold(p["processHomeConfig"],uid,private=True,same_device=device,members=("containers",))
        self.hold(p["processHomeContainers"],uid,private=True,same_device=device,members=())
        for key in ("xdgData","runtime","graph","runroot","temporary","identity"):
            self.hold(p[key],uid,private=True,same_device=device)
        self.hold(p["intent"].parent,uid,private=True,same_device=device)
        for name,target in sorted(DEDICATED_MAPPING_LINKS.items()):
            self.hold(p["mapping"]/name,uid,kind="link",target=target,same_device=device)
        if self.row["cgroupManager"]=="systemd":
            user_runtime=Path("/run/user")/str(uid)
            self.hold(Path("/run"),0);self.hold(Path("/run/user"),0);self.hold(user_runtime,uid,private=True)
            self.hold(user_runtime/"bus",uid,kind="socket") # metadata only here
        self.fips.open();self.check()

    def check(self):
        require(bool(self.held))
        for item in self.held:item.check()
        self.fips.check()
        for entry in (*self.row["hostMountEntries"],*self.row["hostOverrideFiles"],
                      self.row["hostStoragePolicy"],*self.row["hostOverrideDirectories"]):
            if entry["state"]=="Absent":
                path=absolute(entry["path"]);require(path.parent.resolve(strict=True)==path.parent)
                try:path.lstat()
                except FileNotFoundError:continue
                raise ValueError("Exact independent monitor native context is unconfirmed.")

    def close(self):
        failed=False
        for item in reversed(self.held):
            try:item.close()
            except Exception:failed=True
        self.held.clear()
        try:self.fips.close()
        except Exception:failed=True
        if failed:raise ValueError("Exact independent monitor native context is unconfirmed.")


def _dedicated_version_result(observed,expected_base,versions):
    # Go templates use built-in printf %q for the five separate version
    # fields, retaining spaces/newlines without delimiter ambiguity. Only
    # ordinary bounded ASCII output is accepted; never output raw diagnostics.
    try:
        lines=observed.split("\n")
        require(len(lines)==1+len(DEDICATED_VERSION_FIELDS) and lines[0]==expected_base)
        for (name,_),line in zip(DEDICATED_VERSION_FIELDS,lines[1:]):
            require(0<len(line)<=4096)
            value=json.loads(line)
            require(type(value) is str and 0<len(value)<=2048
                    and all(c=="\n" or 32<=ord(c)<=126 for c in value)
                    and json.dumps(value,ensure_ascii=True)==line
                    and digest(value.encode("ascii"))==versions[name])
            if name in ("conmon","crun"):
                require(re.match(name+r" version [0-9]+\.[0-9]+\.[0-9]+(?=[, \n]|$)",value))
    except (TypeError,KeyError,ValueError):
        raise ValueError("Exact independent monitor native context is unconfirmed.") from None


def _capture_fixed(argv, environment, *, limit=MAX_OUTPUT, timeout=90):
    """Bound both pipes during one owned process; no raw diagnostics. A late
    natural result or uncertain owned-child/pipe closure is not a success.
    """
    child=None;selector=None;stdout=bytearray();counts={"stdout":0,"stderr":0}
    deadline=time.monotonic()+timeout;failed=False;value=None;cleanup_failed=False
    try:
        require(type(limit) is int and 0<limit<=MAX_OUTPUT and 0<timeout<=90)
        child=subprocess.Popen(argv,env=environment,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        selector=selectors.DefaultSelector()
        for stream,name in ((child.stdout,"stdout"),(child.stderr,"stderr")):
            os.set_blocking(stream.fileno(),False);selector.register(stream,selectors.EVENT_READ,name)
        while selector.get_map():
            remaining=deadline-time.monotonic();require(remaining>0)
            events=selector.select(remaining);require(events)
            for key,_ in events:
                try:block=os.read(key.fd,min(65536,limit-counts[key.data]+1))
                except BlockingIOError:continue
                if not block:selector.unregister(key.fileobj);continue
                counts[key.data]+=len(block);require(counts[key.data]<=limit)
                if key.data=="stdout":stdout.extend(block)
        remaining=deadline-time.monotonic()
        require(remaining>0 and child.wait(timeout=remaining)==0 and time.monotonic()<deadline)
        value=bytes(stdout)
    except (OSError,ValueError,subprocess.SubprocessError):failed=True
    finally:
        # Every cleanup step must be attempted even if an earlier selector
        # or pipe close fails. A returned owned child handle is the only
        # process eligible for bounded cleanup, never unknown PID/effect.
        try:
            if selector is not None:
                try:selector.close()
                except Exception:cleanup_failed=True
        finally:
            if child is not None:
                try:
                    try:alive=child.poll() is None
                    except Exception:cleanup_failed=True;alive=True
                    if alive:
                        try:child.kill()
                        except Exception:cleanup_failed=True
                        try:child.wait(timeout=5)
                        except Exception:cleanup_failed=True
                finally:
                    for stream in (child.stdout,child.stderr):
                        if stream is not None:
                            try:stream.close()
                            except Exception:cleanup_failed=True
    if failed or cleanup_failed or value is None:
        raise ValueError("Exact independent monitor engine response is unconfirmed.") from None
    return value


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
        self._registration_bytes=raw
        self._dedicated_command=None
        self._dedicated_any_command_attempted=False
        self.profile = self.reg["profile"]
        self.home = absolute(self.reg["home"])
        self.identity_root = absolute(self.reg["identityRoot"])
        self.runtime = absolute(self.reg["runtimeDir"])
        self.graph = absolute(self.reg["graphRoot"])
        self.runroot = absolute(self.reg["runRoot"])
        self._dedicated=(DedicatedRolePaths(self.reg) if self.reg["schema"]==2 else None)
        if self._dedicated is not None:
            self.executable=self._dedicated.paths["bin"]/"podman"
            self.environment=dict(self._dedicated.environment)
            rows=[(item,False,True) for key in ("engineFiles","systemFiles") for item in self.reg[key]]
            rows.extend((item,False,False) for item in self.reg["hostPolicyFiles"])
            rows.extend((item,True,False) for item in self.reg["configurationFiles"])
            rows.extend(({k:v for k,v in item.items() if k!="state"},True,False) for item in self.reg["hostMountEntries"] if item["state"]=="PresentEmptySubscriptions")
            rows.extend(({k:v for k,v in item.items() if k!="state"},True,False) for item in self.reg["hostOverrideFiles"] if item["state"]=="PresentEmptyOverrides")
            if self.reg["hostStoragePolicy"]["state"]=="PresentReviewed":
                rows.append(({k:v for k,v in self.reg["hostStoragePolicy"].items() if k!="state"},False,False))
            self.files=[BoundEngineFile(item,retain_body=passive,same_device=True,require_no_capability=executable) for item,passive,executable in rows]
        else:
            self.executable=(Path(SYSTEM) if self.reg["engine"]=="system" else self.home/READER_ROOT/"bin/podman")
            # Historical registered ordinary engine preserves its existing
            # storage options and reviewed wrapper/configuration closure.
            self.environment={"HOME":str(self.home),"XDG_RUNTIME_DIR":str(self.runtime),"PATH":
                "/usr/bin:/bin" if self.reg["engine"]=="system" else str(self.home/READER_ROOT/"bin")+":/usr/bin:/bin"}
            self.files=[BoundEngineFile(item) for item in self.reg["engineFiles"]]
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
        require(not self.opened and sys.platform=="linux" and platform.machine() in ("amd64","x86_64")
                and os.getuid()==os.geteuid()==self.reg["ownerUid"])
        try:
            owner_directory(self.home,os.getuid(),private=False)
            owner_directory(self.runtime,os.getuid());owner_directory(self.identity_root,os.getuid(),private=False)
            self.local_roots={path:(owner_directory(path,self.reg["ownerUid"],private=False).st_dev,path.lstat().st_ino)
                              for path in (self.graph,self.runroot)}
            if self._dedicated is not None:
                user=pwd.getpwuid(DEDICATED_UID)
                require(user.pw_name==DEDICATED_OWNER and user.pw_dir==DEDICATED_HOME)
                self._dedicated.open()
            held_files=[]
            for file in self.files:
                if self._dedicated is not None:
                    self._dedicated.check()
                    for held in held_files:held.check()
                file.open();held_files.append(file)
            self.opened=True
            if self._dedicated is not None:
                p=self._dedicated.paths["configuration"]
                bodies={f.path:f.body for f in self.files if f.retain_body}
                empty_public_paths={absolute(item["path"]) for item in self.reg["hostMountEntries"] if item["state"]=="PresentEmptySubscriptions"}
                empty_public_paths.update(absolute(item["path"]) for item in self.reg["hostOverrideFiles"] if item["state"]=="PresentEmptyOverrides")
                require(set(bodies)=={p/"containers.conf",p/"storage.conf"}|empty_public_paths)
                for path in empty_public_paths:empty_mount_subscriptions(bodies[path])
                dedicated_configuration(bodies[p/"containers.conf"],bodies[p/"storage.conf"],self._dedicated.paths,self.reg)
                # New dedicated registration itself is not authorization to
                # invoke even an engine query that may initialise storage.
                # Require the existing separately admitted one-use intent at
                # bind_intent before the first engine fence.
                self.custody()
            else:self.fence()
            return self
        except BaseException as exc:
            self.__exit__(None,None,None)
            if self._dedicated is not None and isinstance(exc,(OSError,ValueError,KeyError,TypeError)):
                raise ValueError("Exact independent monitor native context is unconfirmed.") from None
            raise

    def __exit__(self,*_):
        self.opened=False;failed=False
        resources=[*self.files]
        if self.daprd is not None:resources.append(self.daprd)
        if self._dedicated is not None:resources.append(self._dedicated)
        for resource in resources:
            try:resource.close()
            except Exception:failed=True
        if failed:
            if self.effect_started or (self._dedicated is not None and self._dedicated_any_command_attempted):self.uncertain=True
            raise ValueError("Exact independent monitor native context is unconfirmed.") from None

    def hold_daprd(self, path, expected_sha):
        require(self.opened and self.intent is not None and not self._stage_attempted and self.daprd is None and not self.uncertain)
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

    def _run_fixed(self,args):
        if self._dedicated is not None:
            require(self.intent is not None and self._dedicated_command==tuple(args)
                    and self.executable==self._dedicated.paths["bin"]/"podman"
                    and self.environment==self._dedicated.environment==_dedicated_environment(dedicated_paths(),self.reg))
            env=_dedicated_environment(dedicated_paths(),self.reg)
            if tuple(args)[:2]==("unshare","stat"):
                # Existing stager supplies only the exact logical mapped-token
                # metadata query. Podman's unshare uses exec.Command, so the
                # dedicated branch selects the held ordinary system stat
                # absolute path instead of adding an ambient PATH fallback.
                require(tuple(args)==("unshare","stat","-c","%u:%a",
                    str(self.identity_root/POD/"storage"/"token"),str(self.identity_root/POD/"bus"/"token"))
                    and any(f.path==Path(DEDICATED_STAT) for f in self.files))
                args=("unshare",DEDICATED_STAT,*tuple(args)[2:])
            self._dedicated_any_command_attempted=True
        else:env=self.environment
        try:raw=_capture_fixed([str(self.executable),"--remote=false",*args],env)
        except BaseException:
            if self._dedicated is not None:self.uncertain=True
            raise
        try:
            return raw.decode("utf-8").strip()
        except UnicodeDecodeError:
            raise ValueError("Exact independent monitor engine response is unconfirmed.") from None

    def custody(self):
        require(self.opened and not self.uncertain)
        self.package.check()
        if self._dedicated is not None:
            require(canonical(self.reg)==self._registration_bytes and digest(self._registration_bytes)==self.registration_sha
                    and self._dedicated.paths==dedicated_paths()
                    and self.environment==self._dedicated.environment==_dedicated_environment(dedicated_paths(),self.reg))
            self._dedicated.check()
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
        try:self.custody()
        except BaseException:
            if self._dedicated is not None and self._dedicated_any_command_attempted:self.uncertain=True
            raise
        if self._dedicated is None:
            observed=self._run_fixed(("info","--format","{{.Host.Security.Rootless}} {{.Host.OS}} {{.Host.Arch}} {{.Store.GraphRoot}} {{.Store.RunRoot}}"))
            require(observed=="true linux amd64 "+str(self.graph)+" "+str(self.runroot))
        else:
            # Positive selected ordinary engine-reported paths and role store
            # only: not a proof against same-UID concurrent mutation or a
            # substitute for external actual native registration/policy evidence.
            require(self.intent is not None)
            p=self._dedicated.paths;fmt=("{{.Host.Security.Rootless}} {{.Host.OS}} {{.Host.Arch}} {{.Store.GraphRoot}} {{.Store.RunRoot}} "
                "{{.Store.GraphDriverName}} {{.Store.VolumePath}} {{.Store.TransientStore}} {{.Host.CgroupManager}} {{.Host.CgroupsVersion}} "
                "{{.Host.NetworkBackend}} {{.Host.RootlessNetworkCmd}} {{.Host.RootlessPortForwarder}} {{.Host.NetworkBackendInfo.Path}} "
                "{{.Host.NetworkBackendInfo.DNS.Path}} {{.Host.Pasta.Executable}} {{.Host.Conmon.Path}} {{.Host.OCIRuntime.Name}} "
                "{{.Host.OCIRuntime.Path}} {{.Host.Security.AppArmorEnabled}} {{.Host.Security.SECCOMPEnabled}} {{.Host.Security.SECCOMPProfilePath}} {{.Host.ServiceIsRemote}} {{.Version.Version}}")
            fmt+="".join('\n{{printf "%q" '+field+'}}' for _,field in DEDICATED_VERSION_FIELDS)
            expected=" ".join(("true","linux","amd64",str(self.graph),str(self.runroot),"overlay",str(self.graph/"volumes"),"false",
                self.reg["cgroupManager"],"v2","netavark","pasta","rootlessport",str(p["bin"]/"netavark"),str(p["bin"]/"aardvark-dns"),
                str(p["bin"]/"pasta"),DEDICATED_CONMON,"crun",DEDICATED_OCI_RUNTIME,"true","true",DEDICATED_SECCOMP,"false","6.2.1"))
            command=("info","--format",fmt);require(self._dedicated_command is None)
            self._dedicated_command=command
            try:
                _dedicated_version_result(self._run_fixed(command),expected,self.reg["helperVersionSha256"])
                self.custody()
            except BaseException:
                if self._dedicated_any_command_attempted:self.uncertain=True
                raise
            finally:self._dedicated_command=None
            return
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
            if self._dedicated is not None:
                require(self._dedicated_command is None);self._dedicated_command=tuple(args)
                try:value=self._run_fixed(args)
                finally:self._dedicated_command=None
            else:value=self._run_fixed(args)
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
        except BaseException as exc:
            if self.effect_started or (self._dedicated is not None and self._dedicated_any_command_attempted):self.uncertain=True
            if self._dedicated is not None and isinstance(exc,(OSError,ValueError,KeyError,TypeError)):
                raise ValueError("Exact independent monitor native context is unconfirmed.") from None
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
        require(self.intent is not None and not self._stage_active and not self._stage_attempted and not self.uncertain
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
        if not succeeded and (self.effect_started or (self._dedicated is not None and self._dedicated_any_command_attempted)):
            self.uncertain=True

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
