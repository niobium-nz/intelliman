"""Future native TEST owner retention binding; deliberately no CLI entrypoint.

The checked health controller may later call tick_native with its already
exchanged storage-only token, exact active source and existing lifecycle lock.
No change to the current issuer, guardian, service, timer or package allowlist.
"""
from dataclasses import dataclass,field
from datetime import datetime,timezone
from email.utils import formatdate
import hashlib
import http.client
import json
import os
from pathlib import Path
import platform
import pwd
import re
import stat
import subprocess
import sys
import time
from urllib.parse import urlencode

from edge_control import checked_controller
from edge_handoff import compact
from native_edge_health import native_stores
from native_retention_mailbox import (RetentionMailbox,MIN_RESERVE,binding,read_request,checked_proof)
from owner_retention_metadata import OWNERS
from owner_retention_split import collect_candidate,checked_candidate,NATIVE_PROTOCOL
from package_native_health import current_controller
from prepared_routing import unique

ID=re.compile("[a-f0-9]{64}")
POD=re.compile("intelliman-edge-test(?:-p-[a-f0-9]{64})?")
STOPPED={"created","stopped","exited"}
GRAPH_KINDS=("system","reader")
PODS_FORMAT="{{.ID}}|{{.Name}}|{{.Status}}|{{.ContainerIds}}"
CONTAINERS_FORMAT="{{.ID}}|{{.Pod}}|{{.State}}|{{.Restarts}}|{{.StartedAt}}|{{.ExitedAt}}"
ENGINE_FORMAT="{{.Host.Security.Rootless}}|{{.Host.OS}}|{{.Host.Arch}}|{{.Store.GraphRoot}}"
TABLES=frozenset(OWNERS["edge-storage"].presence)


def require(ok):
    if not ok:raise ValueError("Native Edge retention admission refused.")


def full_id(value):
    require(isinstance(value,str) and ID.fullmatch(value) and value!="0"*64)
    return value


def integer(value,lower,upper):
    require(isinstance(value,str) and re.fullmatch(r"-?(?:0|[1-9][0-9]{0,18})",value))
    number=int(value)
    require(lower<=number<=upper and str(number)==value)
    return number


def lines(raw,fields,maximum):
    require(isinstance(raw,str) and len(raw.encode())<=512*1024)
    rows=[] if not raw else raw.split("\n")
    require(len(rows)<=maximum)
    for line in rows:
        parts=line.split("|")
        require(len(parts)==fields and all(len(x)<=32768 and "\r" not in x and "\x00" not in x for x in parts))
        yield parts


@dataclass(frozen=True)
class GraphSample:
    """Private selected metadata only. No raw inventory is public."""
    kind:str
    root:str=field(repr=False)
    device:int
    inode:int
    owner:int
    free_bytes:int
    pods:str=field(repr=False)
    containers:str=field(repr=False)


def project_graph(graph,uid):
    require(type(graph) is GraphSample and graph.kind in GRAPH_KINDS and isinstance(graph.root,str)
            and graph.root.startswith("/") and len(graph.root)<4096 and "|" not in graph.root
            and not any(c in graph.root for c in ("\n","\r","\x00")) and type(uid) is int and uid>0
            and type(graph.owner) is int and graph.owner==uid
            and type(graph.device) is int and graph.device>=0 and type(graph.inode) is int and graph.inode>0
            and type(graph.free_bytes) is int and MIN_RESERVE<=graph.free_bytes<2**53)
    pods={};names=set();expected=set()
    for raw_id,name,state,raw_members in lines(graph.pods,4,200):
        pid=full_id(raw_id);state=state.casefold()
        require(POD.fullmatch(name) and state in STOPPED and pid not in pods and name not in names)
        members=[] if raw_members=="" else [full_id(x) for x in raw_members.split(",")]
        require(len(members)==len(set(members)) and len(members)<=200 and not expected.intersection(members))
        expected.update(members);names.add(name)
        pods[pid]={"id":pid,"name":name,"state":state,"members":sorted(members)}
    containers={}
    for raw_id,raw_pod,state,restarts,started,exited in lines(graph.containers,6,2000):
        cid=full_id(raw_id);pid=full_id(raw_pod);state=state.casefold()
        require(cid not in containers and pid in pods and cid in pods[pid]["members"] and state in STOPPED)
        containers[cid]={"id":cid,"pod":pid,"state":state,"restarts":integer(restarts,0,2**31-1),
                         "startedAt":integer(started,-62135596800,253402300799),
                         "exitedAt":integer(exited,-62135596800,253402300799)}
    # An independent full-container listing must agree with every pod's
    # membership. No unowned standalone/container, unknown state or truncated
    # ID is interpreted as stopped. Restart/lifetime fields distinguish a
    # sampled pod which ran/stopped between observations.
    require(set(containers)==expected)
    return {"kind":graph.kind,"root":graph.root,"device":graph.device,"inode":graph.inode,"owner":graph.owner,
            "pods":[pods[k] for k in sorted(pods)],"containers":[containers[k] for k in sorted(containers)]}


def canonical_custody(controller,graphs,uid):
    """Private stable canonical proof over two actual full selected views.

    Capacity/time are checked independently on each sample and deliberately
    excluded from the stable digest. Exact controller and graph root/inode,
    pod IDs, states, memberships and container lifetimes are included.
    """
    controller=checked_controller(controller,"TEST")
    require(isinstance(graphs,(tuple,list)) and len(graphs)==2)
    projected=[project_graph(g,uid) for g in graphs]
    require(set(g["kind"] for g in projected)==set(GRAPH_KINDS)
            and len({g["root"] for g in projected})==2 and len({(g["device"],g["inode"]) for g in projected})==2)
    # Distinct graph stores must not double-count a pod/container ID.
    pods=[p["id"] for g in projected for p in g["pods"]]
    containers=[c["id"] for g in projected for c in g["containers"]]
    require(len(pods)==len(set(pods)) and len(containers)==len(set(containers)))
    body={"schema":1,"environment":"TEST","protocol":NATIVE_PROTOCOL,"controller":controller,
          "graphs":sorted(projected,key=lambda g:g["kind"])}
    stable=hashlib.sha256(b"intelliman/native-owner-stopped-custody/v1\n"+compact(body)).hexdigest()
    return {"protocol":NATIVE_PROTOCOL,"controller":controller,"custodyDigest":stable,"graphCount":2,"stopped":True,
            "running":0,"unconfirmed":0,"additional":0,"ownedPods":len(pods),"ownedContainers":len(containers),
            "minimumGraphFreeBytes":min(g.free_bytes for g in graphs)}


class Budget:
    def __init__(self,seconds,clock=time.monotonic):
        require(type(seconds) in (int,float) and 0<seconds<=90)
        self.clock=clock;self.deadline=clock()+seconds
    def remaining(self):
        seconds=self.deadline-self.clock()
        require(seconds>0)
        return seconds
    def connect(self,host,timeout):
        require(host in ("intellimanstdtest.table.core.windows.net","intellimanstdtest.blob.core.windows.net"))
        return http.client.HTTPSConnection(host,timeout=min(timeout,self.remaining()))


def read_graph(kind,runner,expected_root,uid,budget):
    # Only narrowly projected read-only commands; never request raw inspect,
    # secrets, mounts, env, commands, logs or payload. Existing native_stores
    # supplies the two fixed vetted engines, not an arbitrary executable.
    def run(args):
        budget.remaining()
        output=runner(args)
        budget.remaining()
        return output
    value=run(["info","--format",ENGINE_FORMAT])
    require(value=="true|linux|amd64|"+expected_root)
    root=Path(expected_root);info=root.lstat()
    require(root.resolve(strict=True)==root and stat.S_ISDIR(info.st_mode) and info.st_uid==uid)
    space=os.statvfs(root)
    pods=run(["pod","ps","--no-trunc","--format",PODS_FORMAT])
    containers=run(["ps","--all","--external","--no-trunc","--pod","--format",CONTAINERS_FORMAT])
    after=root.lstat();space_after=os.statvfs(root)
    require((after.st_dev,after.st_ino,after.st_uid)==(info.st_dev,info.st_ino,info.st_uid)
            and stat.S_ISDIR(after.st_mode) and root.resolve(strict=True)==root)
    free=min(space.f_bavail*space.f_frsize,space_after.f_bavail*space_after.f_frsize)
    return GraphSample(kind,expected_root,info.st_dev,info.st_ino,uid,free,pods,containers)


def observe_native(root,running,budget):
    require(sys.platform=="linux" and platform.machine() in ("amd64","x86_64") and os.getuid()>0)
    before=current_controller(root,running)
    stores=native_stores("TEST",os.getuid())
    require(len(stores)==2)
    graphs=[read_graph(kind,runner,expected_root,os.getuid(),budget)
            for kind,(runner,expected_root) in zip(GRAPH_KINDS,stores)]
    after=current_controller(root,running);require(after==before)
    return canonical_custody(before,graphs,os.getuid())


class EdgePresenceStorage:
    """Fixed storage-token consumer. No general transport or write method."""
    def __init__(self,token,connect):
        require(isinstance(token,str) and 0<len(token)<=32768)
        self.token,self.connect=token,connect

    def table(self,name):
        require(name in TABLES)
        path="/"+name+"()?"+urlencode({"$top":1,"$select":"PartitionKey,RowKey"})
        channel=self.connect("intellimanstdtest.table.core.windows.net",10)
        try:
            channel.request("GET",path,headers={"Authorization":"Bearer "+self.token,
                "x-ms-version":"2019-02-02","x-ms-date":formatdate(usegmt=True),"Accept":"application/json;odata=nometadata",
                "DataServiceVersion":"3.0","MaxDataServiceVersion":"3.0"})
            with channel.getresponse() as response:
                if response.status!=200:return response.status,None,False
                body=response.read(32768+1);require(0<len(body)<=32768)
                payload=json.loads(body,object_pairs_hook=unique)
                require(isinstance(payload,dict) and set(payload)=={"value"} and isinstance(payload["value"],list)
                        and len(payload["value"])<=1)
                rows=[]
                for row in payload["value"]:
                    require(isinstance(row,dict) and {"PartitionKey","RowKey"}<=set(row)<=
                            {"PartitionKey","RowKey","Timestamp","odata.etag"}
                            and all(isinstance(row[k],str) and len(row[k])<=1024 for k in ("PartitionKey","RowKey"))
                            and all(isinstance(row[k],str) and len(row[k])<=128 for k in set(row)-{"PartitionKey","RowKey"}))
                    # Azure may return system timestamp/ETag despite projection;
                    # do not propagate either (or any application property).
                    rows.append({k:row[k] for k in ("PartitionKey","RowKey")})
                continued=any(response.getheader(key) is not None for key in
                              ("x-ms-continuation-NextPartitionKey","x-ms-continuation-NextRowKey"))
                return 200,{"value":rows},continued
        except (http.client.HTTPException,OSError) as error:
            raise RuntimeError("Native retention presence unavailable.") from error
        finally:channel.close()

    def projection(self,*_):raise ValueError("Native Edge projection not admitted.")
    def blobs(self,*_):raise ValueError("Native Edge blob listing not admitted.")


def tick(store,storage,now,observe,lock,budget):
    """Single fixed mailbox step. Injectable ports are used by source tests.

    A reviewed caller must hold the existing lifecycle lock and coordinate
    exclusive native TEST activity. A recorded before receipt prevents
    repeating metadata reads after an incomplete or uncertain cycle.
    """
    require(lock() is True)
    current=store.get_request()
    if current is None:return "retention-absent"
    request=read_request(current[0])
    before=store.phase(request,"before");after=store.phase(request,"after")
    final=store.final(request,before,after)
    if final is not None:return "retention-receipt-existing"
    if before is not None or after is not None:return "retention-incomplete-held"
    def fresh(*,admit=False):
        require(lock() is True)
        budget.remaining()
        row=store.get_request()
        require(row is not None and row[0]==current[0] and row[1]==current[1])
        read_request(row[0],now(),admit=admit)
    fresh(admit=True)
    try:proof=checked_proof(observe(),request)
    except (ValueError,TypeError,KeyError,RuntimeError,OSError,AttributeError,subprocess.SubprocessError,RecursionError,OverflowError):
        fresh()
        store.record_final(request,None,None,None,now(),reason="native-unavailable")
        return "retention-held"
    fresh(admit=True)
    before=store.record_phase(request,"before",proof,now())
    fresh(admit=True)
    class BoundPresence:
        def table(self,name):
            require(lock() is True)
            budget.remaining()
            read_request(current[0],now())
            return storage.table(name)
        def projection(self,*_):raise ValueError("Native Edge projection not admitted.")
        def blobs(self,*_):raise ValueError("Native Edge blob listing not admitted.")
    try:
        raw=collect_candidate(binding(request["binding"]),BoundPresence(),clock=now)
        checked_candidate(raw,binding(request["binding"]))
    except (ValueError,TypeError,KeyError,RuntimeError,OSError,AttributeError,subprocess.SubprocessError,RecursionError,OverflowError):
        fresh()
        store.record_final(request,before,None,None,now(),reason="metadata-unavailable")
        return "retention-held"
    # Independently re-read actual graph/controller state after both role-local
    # observations. Never fabricate the second custody from the first sample.
    fresh()
    try:proof=checked_proof(observe(),request)
    except (ValueError,TypeError,KeyError,RuntimeError,OSError,AttributeError,subprocess.SubprocessError,RecursionError,OverflowError):
        fresh()
        store.record_final(request,before,None,None,now(),reason="native-unavailable")
        return "retention-held"
    fresh()
    after=store.record_phase(request,"after",proof,now())
    fresh()
    if before["proof"]["custodyDigest"]!=after["proof"]["custodyDigest"]:
        store.record_final(request,before,after,None,now(),reason="native-custody-drift")
        return "retention-held"
    store.record_final(request,before,after,raw,now())
    return "retention-candidate-receipt"


def tick_native(token,lock,remaining_seconds,*,now=lambda:datetime.now(timezone.utc)):
    """Source-only future fixed hook, NOT registered with existing health path.

    Receives the existing storage-only token in memory (no acquisition or
    output here), already held native lifecycle lock and remaining service
    deadline. Caller must independently qualify aggregate receipt later.
    """
    try:
        require(sys.platform=="linux" and os.getuid()>0 and pwd.getpwuid(os.getuid()).pw_name=="intelliman-test"
                and Path.home()==Path("/home/intelliman-test"))
        root=Path.home()/".local/share/intelliman-native-health"
        running=Path(__file__).resolve().parents[2]
        budget=Budget(remaining_seconds)
        require(lock() is True)
        store=RetentionMailbox(token,connect=budget.connect)
        storage=EdgePresenceStorage(token,budget.connect)
        return tick(store,storage,now,lambda:observe_native(root,running,budget),lock,budget)
    except (ValueError,TypeError,KeyError,RuntimeError,OSError,AttributeError,http.client.HTTPException,subprocess.SubprocessError,RecursionError,OverflowError):
        return "retention-unconfirmed"
