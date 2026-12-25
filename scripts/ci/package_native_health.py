"""Deterministic source-only native TEST health package.

The trusted hosted workflow bundles only the reviewed client/issuer helpers,
compiled by the ordinary source checks. No account, local config, secret,
session data, checkout metadata or vendor binary enters the package.
"""
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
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


def verify(body,source,expected_digest):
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
    return {"source":source,"packageSha256":expected_digest,"files":len(FILES),"sourceOnly":True,
            "nativeInstallation":False,"activation":False}


if __name__=="__main__":
    try:
        require(len(sys.argv)==3)
        source,destination=sys.argv[1],Path(sys.argv[2])
        require(not destination.exists() and not destination.is_symlink())
        body=create(ROOT,source)
        with destination.open("xb") as stream:stream.write(body)
        print(json.dumps(verify(body,source,digest(body)),sort_keys=True))
    except (ValueError,KeyError,TypeError,OSError,tarfile.TarError):
        sys.exit("STOP - exact source-only native health package unconfirmed.")
