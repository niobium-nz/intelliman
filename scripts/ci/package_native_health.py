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
