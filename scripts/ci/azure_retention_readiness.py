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


class Storage:
    def __init__(self, stage, token, connect=http.client.HTTPSConnection):
        require(stage in ("TEST", "PROD") and isinstance(token, str) and token)
        self.base = "intellimanstd" + stage.lower()
        self.token, self.connect = token, connect

    def get(self, service, path, limit, accept):
        require(service in ("table", "blob") and path.startswith("/"))
        host = self.base + "." + service + ".core.windows.net"
        channel = self.connect(host, timeout=25)
        try:
            channel.request("GET", path, headers={"Authorization": "Bearer " + self.token,
                "x-ms-version": "2019-02-02" if service == "table" else "2021-12-02", "x-ms-date": formatdate(usegmt=True), "Accept": accept})
            with channel.getresponse() as response:
                if response.status != 200:
                    return response.status, None, False
                data = response.read(limit + 1)
                require(0 < len(data) <= limit)
                continued = bool(response.getheader("x-ms-continuation-NextPartitionKey") or
                                 response.getheader("x-ms-continuation-NextRowKey"))
                return response.status, data, continued
        except (http.client.HTTPException, OSError) as error:
            raise RuntimeError("Storage metadata response unavailable.") from error
        finally:
            channel.close()

    def table(self, name):
        require(name in ALLOWED_TABLES)
        # Never request any application data properties. Only presence of a
        # key row is needed; the raw key value is discarded by the collector.
        path = "/" + name + "()?" + urlencode({"$top": 1, "$select": "PartitionKey,RowKey"})
        status, raw, continuation = self.get("table", path, 32 * 1024, "application/json;odata=nometadata")
        return status, json.loads(raw) if raw is not None else None, continuation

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
        connection=self.connect(self.base+".table.core.windows.net",timeout=25)
        try:
            connection.request("GET",path,headers={"Authorization":"Bearer "+self.token,"x-ms-version":"2019-02-02",
                "x-ms-date":formatdate(usegmt=True),"Accept":"application/json;odata=nometadata"})
            with connection.getresponse() as response:
                if response.status!=200:return response.status,None,None
                data=response.read(512*1024+1);require(0<len(data)<=512*1024)
                next_partition=response.getheader("x-ms-continuation-NextPartitionKey")
                next_row=response.getheader("x-ms-continuation-NextRowKey")
                next_marker=(next_partition,next_row) if next_partition is not None or next_row is not None else None
                return 200,json.loads(data,object_pairs_hook=unique),continuation(next_marker)
        except (http.client.HTTPException,OSError) as error:
            raise RuntimeError("Storage reference metadata unavailable.") from error
        finally:connection.close()

    def blobs(self, marker):
        require(isinstance(marker, str) and len(marker) <= 8192)
        params = {"restype": "container", "comp": "list", "maxresults": 256,
                  "include": "versions,snapshots,deleted,deletedwithversions"}
        if marker:
            params["marker"] = marker
        # Only metadata list requests to the exact owning media container.
        status, raw, _ = self.get("blob", "/intelliman-media?" + urlencode(params), 512 * 1024, "application/xml")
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
    public = json.dumps(result, sort_keys=True)
    print(public, flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as output:
        output.write("\n~~~json\n" + public + "\n~~~\n")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, RuntimeError, OSError, TypeError, AttributeError, http.client.HTTPException):
        sys.exit("STOP - exact retention readiness metadata unavailable. No payload, session, provider or resource write.")
