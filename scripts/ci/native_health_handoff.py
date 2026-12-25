"""Exact checked public-source native TEST health package handoff.

Artifact preparation is not native installation. The only data-plane write
is one conditional immutable Blob in the existing owning TEST handoff
container. No runtime, account, graph, issuer or service action is available.
"""
import base64
from email.utils import formatdate
import http.client
import io
import json
import re
import zipfile

from package_native_health import MANIFEST, MAX_TOTAL, checked_files, digest, require, verify
from prepared_routing import unique

REPO = "niobium-nz/intelliman"
WORKFLOW = ".github/workflows/edge-staging.yml"
JOBS = {"Verify TEST staging with a blank reader volume", "Verify TEST staging with a prepared reader volume",
        "Package the checked source-only native TEST health controller"}
PACKAGE = "intelliman-native-health-test.tar.gz"


def sha(value):
    require(isinstance(value,str) and re.fullmatch(r"[a-f0-9]{40}",value))
    return value


def id_value(value):
    require(type(value) is int and 0<value<10**18)
    return value


def source_run(run,source):
    require(run.get("head_sha")==source and run.get("head_branch")=="main"
            and run.get("path")==WORKFLOW and run.get("status")=="completed" and run.get("conclusion")=="success"
            and run.get("event") in ("push","workflow_dispatch") and type(run.get("run_attempt")) is int and run["run_attempt"]==1)
    repos=[run.get("repository",{}),run.get("head_repository",{})]
    require(all(isinstance(x,dict) and x.get("full_name")==REPO and type(x.get("id")) is int and x["id"]>0 for x in repos)
            and repos[0]["id"]==repos[1]["id"])
    return id_value(run["id"])


def package_jobs(page,run,source):
    rows=page.get("jobs")
    require(isinstance(rows,list) and 0<len(rows)<=10 and page.get("total_count")==len(rows))
    names=set()
    for row in rows:
        require(isinstance(row,dict) and row.get("name") not in names and isinstance(row.get("name"),str)
                and row.get("head_sha")==source and row.get("run_id")==run and row.get("run_attempt")==1
                and row.get("status")=="completed")
        names.add(row["name"])
    relevant={row["name"]:row.get("conclusion") for row in rows if row["name"] in JOBS}
    # A build-only native engine dispatch has no successful source package.
    if relevant.get("Package the checked source-only native TEST health controller")!="success":
        return False
    require(set(relevant)==JOBS and all(value=="success" for value in relevant.values()))
    return True


def select(api,source):
    sha(source)
    page=api("actions/workflows/edge-staging.yml/runs?branch=main&status=success&head_sha="+source+"&per_page=10")
    runs=page.get("workflow_runs")
    require(isinstance(runs,list) and 0<len(runs)<=10)
    ids=set()
    ordered=[]
    for row in runs:
        i=id_value(row["id"]);n=id_value(row["run_number"])
        require(i not in ids);ids.add(i);ordered.append((n,i))
    for _,run in sorted(ordered,reverse=True):
        base=f"actions/runs/{run}"
        # Do not select a reused attempt/artifact ID. A previous or fresh
        # first-attempt source package can still be independently eligible.
        listed=next(v for v in runs if v["id"]==run)
        require(type(listed.get("run_attempt")) is int and listed["run_attempt"]>0)
        if listed["run_attempt"]!=1:continue
        require(source_run(listed,source)==run)
        original=api(base+"/attempts/1")
        require(source_run(original,source)==run)
        if not package_jobs(api(base+"/attempts/1/jobs?per_page=10"),run,source):
            continue
        artifacts=api(base+"/artifacts?per_page=10")
        rows=artifacts.get("artifacts")
        require(isinstance(rows,list) and artifacts.get("total_count")==len(rows)<=10)
        exact=[r for r in rows if r.get("name")=="native-health-test-source-"+source]
        require(len(exact)==1)
        artifact=exact[0];aid=id_value(artifact["id"])
        require(artifact.get("expired") is False and type(artifact.get("size_in_bytes")) is int
                and 0<artifact["size_in_bytes"]<=MAX_TOTAL+65536
                and isinstance(artifact.get("digest"),str) and re.fullmatch(r"sha256:[a-f0-9]{64}",artifact["digest"]))
        return {"source":source,"run":run,"artifactId":aid,"artifactDigest":artifact["digest"],"artifactSize":artifact["size_in_bytes"]}
    raise ValueError("Exact checked native TEST source package unavailable.")


def reopen(archive,selection):
    require(isinstance(archive,bytes) and len(archive)==selection["artifactSize"]<=MAX_TOTAL+65536
            and "sha256:"+digest(archive)==selection["artifactDigest"])
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        require(sorted(z.namelist())==sorted([PACKAGE,"receipt.json","SHA256SUMS"])
                and all(not x.is_dir() and 0<x.file_size<=MAX_TOTAL for x in z.infolist()))
        body=z.read(PACKAGE);receipt=json.loads(z.read("receipt.json"),object_pairs_hook=unique)
        checksum=z.read("SHA256SUMS")
    package_digest=digest(body)
    require(checksum==(package_digest+"  "+PACKAGE+"\n").encode("ascii")
            and receipt==verify(body,selection["source"],package_digest))
    return body,{**selection,"packageSha256":package_digest,"files":receipt["files"],"nativeInstallation":False,"activation":False}


def verify_source_files(api,body,receipt):
    source=sha(receipt["source"])
    files=checked_files(body,source,receipt["packageSha256"])
    for name,content in files.items():
        if name==MANIFEST:continue
        result=api(f"contents/{name}?ref={source}")
        require(result.get("type")=="file" and result.get("encoding")=="base64"
                and type(result.get("size")) is int and result["size"]==len(content)
                and base64.b64decode(result["content"])==content)
    return receipt


def key(source,package_digest):
    sha(source)
    require(isinstance(package_digest,str) and re.fullmatch(r"[a-f0-9]{64}",package_digest))
    return "/routing-edge-handoffs/native-health-packages/"+source+"/"+package_digest+".tar.gz"


class PackageStore:
    """Existing TEST storage identity only, narrow immutable binary path."""
    def __init__(self,token,connect=http.client.HTTPSConnection):
        require(isinstance(token,str) and bool(token))
        self.token=token;self.connect=connect

    def headers(self):
        return {"Authorization":"Bearer "+self.token,"x-ms-version":"2021-12-02","x-ms-date":formatdate(usegmt=True)}

    def get(self,source,package_digest):
        conn=self.connect("intellimanstdtest.blob.core.windows.net",timeout=25)
        try:
            conn.request("GET",key(source,package_digest),headers=self.headers())
            with conn.getresponse() as response:
                if response.status==404 and response.getheader("x-ms-error-code")=="BlobNotFound":return None
                require(response.status==200)
                body=response.read(MAX_TOTAL+1)
                verify(body,source,package_digest)
                return body
        finally:conn.close()

    def put(self,source,package_digest,body):
        verify(body,source,package_digest)
        conn=self.connect("intellimanstdtest.blob.core.windows.net",timeout=25)
        try:
            conn.request("PUT",key(source,package_digest),body=body,headers={**self.headers(),"If-None-Match":"*",
                "x-ms-blob-type":"BlockBlob","Content-Type":"application/gzip","Content-Length":str(len(body))})
            with conn.getresponse() as response:require(response.status in (201,409,412))
        finally:conn.close()

    def stage(self,body,receipt):
        source,package_digest=receipt["source"],receipt["packageSha256"]
        verify(body,source,package_digest)
        old=self.get(source,package_digest)
        if old is not None:
            require(old==body)
            return {**receipt,"privatePackageVerified":True,"alreadyPresent":True}
        try:self.put(source,package_digest,body)
        except InterruptedError:raise
        except (OSError,http.client.HTTPException):pass # one independent read, never repeat
        require(self.get(source,package_digest)==body)
        return {**receipt,"privatePackageVerified":True,"alreadyPresent":False}
