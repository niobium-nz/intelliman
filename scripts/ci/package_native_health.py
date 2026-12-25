"""Deterministic source-only native TEST health package.

The trusted hosted workflow bundles only the reviewed client/issuer helpers,
compiled by the ordinary source checks. No account, local config, secret,
session data, checkout metadata or vendor binary enters the package.
"""
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
FILES = (
    "scripts/direct/edge/local_issuer.py", "scripts/direct/edge/project_identity.py",
    "scripts/direct/edge/stage_edge.py", "scripts/direct/edge/health_issuer.py",
    "scripts/direct/edge/edge_control_host.py", "scripts/direct/edge/native_edge_health.py",
    "scripts/direct/edge/systemd/intelliman-native-health-test.service",
    "scripts/direct/edge/systemd/intelliman-native-health-test.timer",
    "scripts/ci/edge_control.py", "scripts/ci/edge_handoff.py", "scripts/ci/prepared_route_plan.py",
    "scripts/ci/prepared_routing.py", "scripts/ci/catalog_worker_inputs.py",
    "scripts/ci/check_worker_parameters.py", "scripts/ci/hosted_operator_policy.py",
    "scripts/ci/direct-release.json", "scripts/ci/catalog-release.json",
    "scripts/ci/package_native_health.py",  # bounded verifier/stager; never executes a package
    "scripts/ci/native_health_package_store.py", "scripts/ci/native_health_stage_control.py",
    "scripts/ci/native_health_transition_guard.py", "scripts/ci/native_health_guardian_local.py",
    "scripts/ci/native_health_guardian_mailbox.py", "scripts/ci/native_health_guardian_enrollment.py",
    "scripts/direct/edge/native_health_guardian_host.py",
)
MANIFEST = "native-health-package.json"
MAX_FILE = 128 * 1024
MAX_TOTAL = 1024 * 1024


def require(condition):
    if not condition:
        raise ValueError("Native TEST health package does not match checked source.")


def digest(body):
    return hashlib.sha256(body).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def create(root, source):
    require(isinstance(source, str) and re.fullmatch(r"[a-f0-9]{40}",source))
    root = Path(root).resolve()
    data = {}
    for name in FILES:
        path = root / name
        require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root))
        with path.open("rb") as stream:
            content = stream.read(MAX_FILE+1)
        require(0 < len(content)<=MAX_FILE)
        data[name]=content
    manifest={"schema":1,"source":source,"files":{name:{"sha256":digest(content),"length":len(content)}
                                                  for name,content in data.items()}}
    data[MANIFEST]=canonical(manifest)
    blob=io.BytesIO()
    with gzip.GzipFile(fileobj=blob,mode="wb",filename="",mtime=0,compresslevel=9) as compressed:
        with tarfile.open(fileobj=compressed,mode="w",format=tarfile.USTAR_FORMAT) as tar:
            for name,content in sorted(data.items()):
                meta=tarfile.TarInfo(name)
                meta.mode=0o644;meta.uid=meta.gid=0;meta.mtime=0;meta.size=len(content)
                tar.addfile(meta,io.BytesIO(content))
    body=blob.getvalue()
    verify(body,source,digest(body))
    return body


def checked_files(body,source,expected_digest):
    require(isinstance(body,bytes) and 0<len(body)<=MAX_TOTAL and re.fullmatch(r"[a-f0-9]{64}",expected_digest)
            and digest(body)==expected_digest and re.fullmatch(r"[a-f0-9]{40}",source))
    files={}
    total=0
    with tarfile.open(fileobj=io.BytesIO(body),mode="r:gz") as tar:
        for member in tar:
            require(member.name in set(FILES)|{MANIFEST} and member.name not in files
                    and member.isfile() and member.mode==0o644 and 0<member.size<=MAX_FILE)
            total+=member.size;require(total<=MAX_TOTAL)
            data=tar.extractfile(member).read(MAX_FILE+1)
            require(len(data)==member.size)
            files[member.name]=data
    require(set(files)==set(FILES)|{MANIFEST})
    expected={"schema":1,"source":source,"files":{name:{"sha256":digest(files[name]),"length":len(files[name])}
                                                  for name in FILES}}
    require(files[MANIFEST]==canonical(expected))
    return files


def verify(body,source,expected_digest):
    checked_files(body,source,expected_digest)
    return {"source":source,"packageSha256":expected_digest,"files":len(FILES),"sourceOnly":True,
            "nativeInstallation":False,"activation":False}


def private_dir(path,uid):
    require(path.is_absolute() and path.resolve(strict=True)==path and not path.is_symlink())
    info=path.stat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid==uid and stat.S_IMODE(info.st_mode)==0o700)


def read_staged(target,files,uid):
    private_dir(target,uid)
    expected_dirs={str(parent) for name in files for parent in Path(name).parents if str(parent)!="."}
    seen_dirs,seen_files=set(),set()
    for base,dirs,names in os.walk(target,followlinks=False):
        current=Path(base)
        for name in dirs:
            path=current/name
            relative=str(path.relative_to(target))
            require(relative in expected_dirs and relative not in seen_dirs)
            private_dir(path,uid);seen_dirs.add(relative)
        for name in names:
            path=current/name;relative=str(path.relative_to(target))
            require(relative in files and relative not in seen_files and not path.is_symlink())
            fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
            with os.fdopen(fd,"rb") as stream:
                info=os.fstat(stream.fileno())
                require(stat.S_ISREG(info.st_mode) and info.st_uid==uid and stat.S_IMODE(info.st_mode)==0o600
                        and info.st_size==len(files[relative]) and stream.read(MAX_FILE+1)==files[relative])
            seen_files.add(relative)
    require(seen_files==set(files) and seen_dirs==expected_dirs)


def stage(root,body,source,expected_digest,*,uid=None,minimum_free=12_500_000_000):
    """Install only regular checked source files to a *new inactive* version.

    Existing completed exact versions are idempotent; partial/foreign state
    is preserved and refused. No link, unit, issuer, key or process is changed.
    Root is the already established private owner directory. No deletion.
    """
    uid=os.getuid() if uid is None else uid
    require(type(uid) is int and uid>0 and uid==os.getuid() and type(minimum_free) is int and minimum_free>=0)
    files=checked_files(body,source,expected_digest)
    root=Path(root)
    private_dir(root,uid)
    disk=os.statvfs(root)
    require(disk.f_bavail*disk.f_frsize>=minimum_free+MAX_TOTAL)
    target=root/source
    already=target.exists() or target.is_symlink()
    if not already:
        target.mkdir(mode=0o700);private_dir(target,uid)
        for name,content in sorted(files.items()):
            child=target
            for part in Path(name).parts[:-1]:
                child=child/part
                if not child.exists() and not child.is_symlink():child.mkdir(mode=0o700)
                private_dir(child,uid)
            path=target/name
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,"wb") as stream:
                os.fchmod(stream.fileno(),0o600)
                stream.write(content);stream.flush();os.fsync(stream.fileno())
    read_staged(target,files,uid)
    disk=os.statvfs(root);free=disk.f_bavail*disk.f_frsize
    require(free>=minimum_free)
    return {"source":source,"packageSha256":expected_digest,"filesVerified":len(files),"alreadyStaged":already,
            "freeBytes":free,"staged":True,"activation":False,"serviceChanged":False}


UNITS=tuple(name for name in FILES if "/systemd/" in name)
TRANSITION_ID=re.compile(r"t-[a-f0-9]{64}")


def _fsync_dir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)


def _owner_bytes(path,uid,limit):
    require(path.resolve(strict=True)==path and not path.is_symlink())
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as stream:
        info=os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid==uid and stat.S_IMODE(info.st_mode)==0o600
                and 0<info.st_size<=limit)
        raw=stream.read(limit+1)
    require(len(raw)==info.st_size)
    return raw


def _version(root,version,uid):
    source,package_digest,body=version
    files=checked_files(body,source,package_digest)
    read_staged(root/source,files,uid)
    return {"source":source,"packageSha256":package_digest,"manifestSha256":digest(files[MANIFEST])},files


def _active(root,uid):
    link=root/"current";info=link.lstat()
    require(stat.S_ISLNK(info.st_mode) and info.st_uid==uid)
    target=Path(os.readlink(link))
    require(target.parent==root and re.fullmatch(r"[a-f0-9]{40}",target.name))
    private_dir(target,uid)
    require(link.resolve(strict=True)==target)
    return target.name


def current_controller(root,running_version):
    """Verify the exact executing source and all owner-only installed files.

    The request's workflow SHA identifies the requester, not the installed
    controller. This readback never trusts that remote SHA as local custody.
    """
    root,running_version=Path(root),Path(running_version)
    uid=os.getuid();require(uid>0);private_dir(root,uid)
    source=_active(root,uid)
    target=root/source
    require(running_version==target)
    raw=_owner_bytes(target/MANIFEST,uid,MAX_FILE);manifest=json.loads(raw)
    require(isinstance(manifest,dict) and set(manifest)=={"schema","source","files"}
            and type(manifest["schema"]) is int and manifest["schema"]==1 and manifest["source"]==source
            and isinstance(manifest["files"],dict) and set(manifest["files"])==set(FILES)
            and canonical(manifest)==raw)
    files={MANIFEST:raw}
    for name,check in manifest["files"].items():
        require(isinstance(check,dict) and set(check)=={"length","sha256"} and type(check["length"]) is int
                and 0<check["length"]<=MAX_FILE and isinstance(check["sha256"],str)
                and re.fullmatch(r"[a-f0-9]{64}",check["sha256"]))
        data=_owner_bytes(target/name,uid,MAX_FILE)
        require(len(data)==check["length"] and digest(data)==check["sha256"])
        files[name]=data
    require(sum(map(len,files.values()))<=MAX_TOTAL)
    read_staged(target,files,uid)
    require(_active(root,uid)==source)
    return {"source":source,"manifestSha256":digest(raw),"filesVerified":len(files)}


def transition_id(plan):
    return "t-"+digest(b"intelliman/native-health-current/v1\n"+canonical(plan))


def _record(directory,record_id,uid):
    require(isinstance(record_id,str) and TRANSITION_ID.fullmatch(record_id))
    raw=_owner_bytes(directory/(record_id+".json"),uid,MAX_FILE)
    plan=json.loads(raw)
    require(isinstance(plan,dict) and set(plan)=={"schema","operation","environment","run","prior","candidate","rollbackOf"}
            and type(plan["schema"]) is int and plan["schema"]==1 and plan["environment"]=="TEST"
            and canonical(plan)==raw and transition_id(plan)==record_id)
    return plan


def change_current(root,units,run,prior,candidate,*,rollback_of=None,minimum_free=12_500_000_000):
    """Local-only primitive for an already staged, trusted source transition.

    Caller must have separately authenticated both archives, exclusive
    health-service lifecycle admission and verified both owned graphs stopped.
    No hosted command or CLI exposes this primitive. Only the single existing
    health current symlink can change, and only after a durable one-use intent.
    Units must be byte-identical. A failed prior intent is never retried.
    No new Python process is invoked; the next independent health challenge is
    still required. Both versions and intent are retained for exact rollback.
    """
    uid=os.getuid()
    require(uid>0 and isinstance(run,str) and re.fullmatch(r"[1-9][0-9]{0,17}",run)
            and type(minimum_free) is int and minimum_free>=0)
    root,units=Path(root),Path(units)
    private_dir(root,uid)
    require(units.is_absolute() and units.resolve(strict=True)==units and units.is_dir())
    before,before_files=_version(root,prior,uid);after,after_files=_version(root,candidate,uid)
    require(before["source"]!=after["source"])
    for name in UNITS:
        require(before_files[name]==after_files[name]==_owner_bytes(units/Path(name).name,uid,MAX_FILE))
    directory=root/"transitions"
    if not directory.exists() and not directory.is_symlink():
        directory.mkdir(mode=0o700);_fsync_dir(root)
    private_dir(directory,uid)
    if rollback_of is not None:
        old=_record(directory,rollback_of,uid)
        require(old["operation"]=="switch" and old["rollbackOf"] is None
                and old["prior"]==after and old["candidate"]==before)
    plan={"schema":1,"operation":"switch" if rollback_of is None else "rollback","environment":"TEST",
          "run":run,"prior":before,"candidate":after,"rollbackOf":rollback_of}
    record_id=transition_id(plan)
    journal=directory/(record_id+".json")
    # A duplicate request reconciles only the exact already-installed link.
    # An interrupted intent whose link remains old is explicitly unconfirmed.
    if journal.exists() or journal.is_symlink():
        require(_record(directory,record_id,uid)==plan and _active(root,uid)==after["source"])
        return {"transitionId":record_id,"operation":plan["operation"],"current":after,
                "previous":before,"alreadyChanged":True,"unitChanged":False,"runtimeActivated":False}
    require(_active(root,uid)==before["source"])
    disk=os.statvfs(root)
    require(disk.f_bavail*disk.f_frsize>=minimum_free+MAX_TOTAL)
    fd=os.open(journal,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as stream:
        os.fchmod(stream.fileno(),0o600);stream.write(canonical(plan));stream.flush();os.fsync(stream.fileno())
    _fsync_dir(directory)
    # Serialize supported callers at the health lifecycle boundary. Recheck
    # immediately before the only atomic replacement, never follow a caller path.
    temp=root/(".current-"+record_id)
    require(not temp.exists() and not temp.is_symlink() and _active(root,uid)==before["source"])
    temp.symlink_to(root/after["source"],target_is_directory=True)
    require(_active(root,uid)==before["source"])
    os.replace(temp,root/"current");_fsync_dir(root)
    require(_active(root,uid)==after["source"] and _record(directory,record_id,uid)==plan)
    return {"transitionId":record_id,"operation":plan["operation"],"current":after,
            "previous":before,"alreadyChanged":False,"unitChanged":False,"runtimeActivated":False}


if __name__=="__main__":
    try:
        if len(sys.argv)==4 and sys.argv[1]=="--stage":
            import pwd
            require(sys.platform=="linux" and os.getuid()>0 and pwd.getpwuid(os.getuid()).pw_name=="intelliman-test")
            home=Path.home();require(home==Path("/home/intelliman-test"))
            body=sys.stdin.buffer.read(MAX_TOTAL+1)
            print(json.dumps(stage(home/".local/share/intelliman-native-health",body,sys.argv[2],sys.argv[3]),sort_keys=True))
            sys.exit(0)
        require(len(sys.argv)==3)
        source,destination=sys.argv[1],Path(sys.argv[2])
        require(not destination.exists() and not destination.is_symlink())
        body=create(ROOT,source)
        with destination.open("xb") as stream:stream.write(body)
        print(json.dumps(verify(body,source,digest(body)),sort_keys=True))
    except (ValueError,KeyError,TypeError,OSError,tarfile.TarError):
        sys.exit("STOP - exact source-only native health package unconfirmed.")
