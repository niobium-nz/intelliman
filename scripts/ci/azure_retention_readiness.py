"""Bounded Azure-native read-only retention readiness observation."""
from email.utils import formatdate
import http.client
import json
import os
import re
import sys
from urllib.parse import urlencode

import azure_test as azure
from azure_onboarding_window import require_scope
from operations_health import collect as health
from retention_readiness import TABLES, collect, require
from retention_reference_metadata import PROJECTIONS, PAGE_SIZE, continuation, collect_reference_metadata
from check_lifecycle_receipt import unique

ALLOWED_TABLES = {name for names in TABLES.values() for name in names}
# Distinguish lack of data-plane authority from absent or empty data.
# Only fixed operation names/status categories and known service error
# codes are emitted; never log the URL, marker, table key or response body.
READ_ERRORS={"AuthorizationPermissionMismatch","AuthorizationFailure","AuthenticationFailed",
             "ResourceNotFound","TableNotFound","ContainerNotFound","AccountIsDisabled",
             "InvalidAuthenticationInfo","KeyBasedAuthenticationNotPermitted","AuthorizationServiceMismatch",
             "IPAuthorizationFailure","PublicAccessNotPermitted","InsufficientAccountPermissions",
             "ServerBusy","OperationTimedOut","InvalidQueryParameterValue","FeatureVersionMismatch"}
READ_OPERATIONS=("table-presence","table-projection","blob-list")


def read_status(status):
    if status==200:return "ok"
    if status==401:return "unauthorized"
    if status==403:return "forbidden"
    if status==404:return "not-found"
    if status==429:return "throttled"
    if type(status) is int and 500<=status<=599:return "server-error"
    return "other-http"


def read_chunks(stream, limit):
    # HTTPResponse.read accepts EOF instead of the final empty line and
    # discards trailers. These single-use connections need a complete,
    # unambiguous page. Accept plain hex chunk sizes and no extensions.
    data = bytearray()
    while True:
        line = stream.readline(19)
        require(re.fullmatch(rb"[0-9a-fA-F]{1,16}\r\n", line))
        size = int(line, 16)
        if size == 0:
            require(data and stream.read(2) == b"\r\n")
            return bytes(data)
        # Each iteration consumes at least one byte of the page budget.
        require(size <= limit - len(data))
        chunk = stream.read(size + 2)
        require(len(chunk) == size + 2 and chunk.endswith(b"\r\n"))
        data.extend(chunk[:-2])


def read_page(response, limit):
    # HTTPResponse.read(n) can return a parseable prefix on premature EOF.
    # Azure may frame a metadata listing by length or by HTTP chunks.
    require(not response.headers.defects and all(response.getheader(name) is None for name in (
        "Content-Range", "Content-Encoding", "Trailer")))
    length = response.getheader("Content-Length")
    transfer = response.getheader("Transfer-Encoding")
    if transfer is not None:
        require(length is None and transfer.lower() == "chunked" and response.chunked)
        return read_chunks(response.fp, limit)
    require(length is not None and re.fullmatch(r"[0-9]{1,19}", length)
            and 0 < int(length) <= limit)
    data = response.read(limit + 1)
    require(len(data) == int(length))
    return data


def table_marker(response):
    # A continuation token is opaque. Never join repeated headers into one cursor.
    parts = []
    for key in ("NextPartitionKey", "NextRowKey"):
        values = response.headers.get_all("x-ms-continuation-" + key, [])
        require(len(values) <= 1)
        parts.append(values[0] if values else None)
    return continuation(tuple(parts)) if parts != [None, None] else None


class Storage:
    def __init__(self, stage, token, connect=http.client.HTTPSConnection):
        require(stage in ("TEST", "PROD") and isinstance(token, str) and token)
        self.base = "intellimanstd" + stage.lower()
        self.token, self.connect = token, connect
        self.read_observations={name:{"statusCounts":{},"serviceCodeCounts":{}} for name in READ_OPERATIONS}

    def record(self,operation,status,header=None):
        require(operation in READ_OPERATIONS)
        row=self.read_observations[operation]
        key="transport-error" if status is None else read_status(status)
        row["statusCounts"][key]=row["statusCounts"].get(key,0)+1
        if status is not None and status!=200:
            code=header if isinstance(header,str) and header in READ_ERRORS else "other" if header else "unreported"
            row["serviceCodeCounts"][code]=row["serviceCodeCounts"].get(code,0)+1

    def get(self, operation, path, limit):
        require(operation in READ_OPERATIONS and path.startswith("/"))
        service = "blob" if operation == "blob-list" else "table"
        accept = "application/xml" if service == "blob" else "application/json;odata=nometadata"
        host = self.base + "." + service + ".core.windows.net"
        channel = self.connect(host, timeout=25)
        try:
            channel.request("GET", path, headers={"Authorization": "Bearer " + self.token,
                "x-ms-version": "2019-02-02" if service == "table" else "2021-12-02", "x-ms-date": formatdate(usegmt=True), "Accept": accept})
            with channel.getresponse() as response:
                status = response.status
                data = read_page(response, limit) if status == 200 else None
                marker = table_marker(response) if service == "table" and status == 200 else None
                code = response.getheader("x-ms-error-code") if status != 200 else None
            self.record(operation, status, code)
            return status, data, marker
        except (http.client.HTTPException, OSError, ValueError) as error:
            self.record(operation,None)
            raise RuntimeError("Storage metadata response unavailable.") from error
        finally:
            channel.close()

    def table(self, name):
        require(name in ALLOWED_TABLES)
        # Never request any application data properties. Only presence of a
        # key row is needed; the raw key value is discarded by the collector.
        path = "/" + name + "()?" + urlencode({"$top": 1, "$select": "PartitionKey,RowKey"})
        status, raw, marker = self.get("table-presence", path, 32 * 1024)
        return status, json.loads(raw, object_pairs_hook=unique) if raw is not None else None, marker is not None

    def projection(self,name,marker):
        require(name in PROJECTIONS)
        marker=continuation(marker)
        params={"$top":PAGE_SIZE,"$select":",".join(PROJECTIONS[name])}
        if marker is not None:
            for key,value in zip(("NextPartitionKey","NextRowKey"),marker):
                if value is not None:params[key]=value
        path="/"+name+"()?"+urlencode(params)
        # Exactly the declared primitive metadata properties, never
        # IntentJson, PlanJson, StateJson, payload or provider fields.
        status, raw, next_marker = self.get("table-projection", path, 512 * 1024)
        return status, json.loads(raw, object_pairs_hook=unique) if raw is not None else None, next_marker

    def blobs(self, marker):
        require(isinstance(marker, str) and len(marker) <= 8192)
        params = {"restype": "container", "comp": "list", "maxresults": 256,
                  "include": "versions,snapshots,deleted,deletedwithversions"}
        if marker:
            params["marker"] = marker
        # Only metadata list requests to the exact owning media container.
        status, raw, _ = self.get("blob-list", "/intelliman-media?" + urlencode(params), 512 * 1024)
        return status, raw


def snapshot_cloud(scope,stage):
    observed=health(scope,stage,True,read=azure.read_resource,listing=azure.get_list)
    queues=[]
    path=scope+"Microsoft.ServiceBus/namespaces/intelliman-sb-"+stage.lower()+"/queues"
    try:
        inventory=azure.get_list(path,"2024-01-01")
        for row in inventory:
            name=row["name"].split("/")[-1]
            require(re.fullmatch(r"[A-Za-z0-9._-]{1,128}",name) and row["id"].lower()==(path+"/"+name).lower())
            queues.append(name)
    except (RuntimeError,ValueError,TypeError,KeyError,AttributeError):queues=None
    return observed,queues


def main():
    stage = os.environ["STAGE"]
    mode=os.environ.get("RETENTION_MODE","readiness")
    require(mode in ("readiness","reference-metadata"))
    require(os.environ["GITHUB_REPOSITORY"] == "niobium-nz/intelliman"
            and os.environ["GITHUB_REF"] == "refs/heads/main"
            and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and os.environ["GITHUB_RUN_ATTEMPT"] == "1" and os.environ.get("GITHUB_REF_PROTECTED")=="true"
            and os.environ.get("RUNNER_KIND")=="github-hosted" and stage in ("TEST", "PROD"))
    scope = require_scope(stage)
    observed,queues=snapshot_cloud(scope,stage)
    token = azure.az("account", "get-access-token", "--resource", "https://storage.azure.com/",
                     "--subscription", os.environ["EXPECTED_SUBSCRIPTION"], "--query", "accessToken")
    storage = Storage(stage, token)
    if mode=="readiness":result=collect(observed,queues,storage.table,storage.blobs)
    else:result=collect_reference_metadata(observed,queues,storage.table,storage.projection,storage.blobs,
                                           lambda:snapshot_cloud(scope,stage))
    result["storageReadObservations"]=storage.read_observations
    public = json.dumps(result, sort_keys=True)
    print(public, flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as output:
        output.write("\n~~~json\n" + public + "\n~~~\n")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, RuntimeError, OSError, TypeError, AttributeError, http.client.HTTPException):
        sys.exit("STOP - exact retention readiness metadata unavailable. No payload, session, provider or resource write.")
