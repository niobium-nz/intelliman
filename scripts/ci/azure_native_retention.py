"""Protected controller for one fixed native TEST Edge retention observation.

Source-only until the checked native package includes and calls the fixed
retention hook. No provider, session, application/job start or RBAC write.
"""
import ast
from datetime import datetime, timedelta, timezone
import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import time

import azure_test as azure
from azure_native_edge_health import (PACKAGE_DEFINITION,ancestor,git_blob,historical_files,verify_controller)
from azure_onboarding_window import require_scope
from azure_retention_readiness import snapshot_cloud
from edge_control import Mailbox,make_request as health_request,read_receipt as read_health,checked_health
from edge_handoff import compact
from native_retention_mailbox import RetentionMailbox,make_request,read_request,read_phase,read_final,MIN_RESERVE
from operations_health import ROLES
from owner_retention_split import (Binding,AuthenticatedCandidate,AuthenticatedCustody,qualify,
                                  checked_candidate,encode,stamp,text_time,MAX_BRACKET)
from package_native_health import FILES, MAX_FILE
from retention_readiness import cloud_stopped,broker_empty

REPO="niobium-nz/intelliman"
HOST="scripts/direct/edge/edge_control_host.py"
REQUIRED=frozenset((
    HOST,"scripts/direct/edge/native_retention_host.py","scripts/ci/native_retention_mailbox.py",
    "scripts/ci/owner_retention_split.py","scripts/ci/owner_retention_metadata.py",
    "scripts/ci/retention_reference_metadata.py","scripts/ci/retention_readiness.py",
    "scripts/ci/check_retention_inventory.py","scripts/ci/check_lifecycle_receipt.py",
    "scripts/ci/operations_health.py"))
GUID=re.compile("[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}")
READER="2a2b9908-6ea1-4ae2-8e65-a410df84e7d1"
WRITER="ba92f5b4-2d11-453d-a403-e96b0029c9fe"
OWNER="b7e6dc6d-f1e8-4753-8033-0f276bb0955b"


def require(ok):
    if not ok:raise ValueError("Native retention controller admission refused.")


def guid(value):
    require(isinstance(value,str) and GUID.fullmatch(value.lower()) and value.lower()!="00000000-0000-0000-0000-000000000000")
    return value.lower()


def binding_from_env(env):
    require(env["GITHUB_REPOSITORY"]==REPO and env["GITHUB_REF"]=="refs/heads/main"
            and env["GITHUB_REF_PROTECTED"]=="true" and env["GITHUB_EVENT_NAME"]=="workflow_dispatch"
            and env["GITHUB_RUN_ATTEMPT"]=="1" and env["RUNNER_KIND"]=="github-hosted")
    return Binding("edge-storage",env["GITHUB_SHA"],env["GITHUB_RUN_ID"])


def capability(source,requester,read=git_blob,ancestry=ancestor):
    """Read immutable ancestor source as data; reject today's unintegrated
    controller before login or private request. No historical code executed.
    """
    require(ancestry(source,requester))
    files=historical_files(read(source,PACKAGE_DEFINITION))
    require(REQUIRED<=set(files))
    raw=read(source,HOST)
    require(isinstance(raw,bytes) and 0<len(raw)<=MAX_FILE)
    try:module=ast.parse(raw.decode("utf-8"))
    except (SyntaxError,UnicodeError,ValueError,RecursionError):raise ValueError("Native retention hook not verified.") from None
    imports=[node for node in module.body if isinstance(node,ast.ImportFrom)
             and node.module=="native_retention_host" and node.level==0
             and any(n.name=="tick_native" and n.asname=="tick_native_retention" for n in node.names)]
    mains=[node for node in module.body if isinstance(node,ast.FunctionDef) and node.name=="main"]
    require(len(imports)==1 and len(mains)==1)
    calls=[node for node in ast.walk(mains[0]) if isinstance(node,ast.Call)
           and isinstance(node.func,ast.Name) and node.func.id=="tick_native_retention"]
    require(len(calls)==1 and not calls[0].keywords and len(calls[0].args)==3 and
            all(isinstance(arg,ast.Name) for arg in calls[0].args) and
            [arg.id for arg in calls[0].args]==["token","lock","remaining_seconds"])
    # Presence is a source gate, not proof the hook ran. Only the role-owned
    # actual immutable phase/final receipts establish execution.
    return True


def check_source(review):
    require(REQUIRED<=set(FILES))
    require(capability(review.source,review.source))


def checked_selected(controller,review,read=git_blob,ancestry=ancestor):
    # Rebuild the controller manifest from exact immutable Git files; this
    # shape adapter supplies only the actual controller identity furnished by
    # the authenticated private receipt, never any synthetic health counts.
    # The existing verifier handles exact historical package file allowlists.
    evidence=verify_controller({"schema":2,"source":review.source,"controller":controller},
                               review.source,ancestry,read)
    require(evidence.get("sourceVerified") is True)
    require(capability(controller["source"],review.source,read,ancestry))
    require({k:evidence[k] for k in controller}==controller)
    return controller


def role_records(rows,container,edge,expected):
    require(isinstance(rows,list) and len(rows)<=10000)
    direct=[];inherited=[]
    p=container.lower()
    for row in rows:
        require(isinstance(row,dict))
        scope=row["scope"].rstrip("/").lower();who=guid(row["principalId"])
        definition=row["roleDefinitionId"].rstrip("/").lower()
        role=guid(definition.split("/")[-1])
        require(definition.endswith("/providers/microsoft.authorization/roledefinitions/"+role))
        rid=row["id"].lower()
        require(rid.startswith(scope+"/providers/microsoft.authorization/roleassignments/") and GUID.fullmatch(rid.rsplit("/",1)[-1]))
        if scope==p or scope.startswith(p+"/"):
            require(scope==p and row.get("principalType")=="ServicePrincipal"
                    and not row.get("condition") and not row.get("conditionVersion") and not row.get("delegatedManagedIdentityResourceId"))
            direct.append((who,role,rid))
        elif p.startswith(scope+"/") or re.fullmatch(r"/providers/microsoft.management/managementgroups/[a-z0-9_.-]{1,90}",scope):
            inherited.append((who,role,rid,scope))
    require(len({x[2] for x in direct})==len(direct) and len(direct)==2
            and len({x[2] for x in inherited})==len(inherited))
    own=[x for x in direct if x[0]==edge];other=[x for x in direct if x[0]!=edge]
    require(len(own)==len(other)==1 and own[0][1]==expected[0] and other[0][1]==expected[1])
    return other[0][0],tuple(sorted(direct)),tuple(sorted(inherited))


def authority(scope):
    """Reopen the exact existing container ACLs with management metadata only.

    The paired deployment counterpart is the same exact non-Edge principal
    on the two installed direct grants. Protected OIDC scope and actual private
    storage operations independently establish this controller's access.
    This is the existing RBAC trust boundary, not proof against tenant/admin
    authorities. Never modify or request broader roles.
    """
    edge=azure.read_resource(scope+"Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-edge-storage-test-identity","2024-11-30")
    props=edge["properties"];principal=guid(props["principalId"]);client=guid(props["clientId"])
    require(guid(props["tenantId"])==guid(os.environ["EXPECTED_TENANT"]))
    azure.verify(scope+azure.STORAGE,azure.STORAGE)
    root=scope+azure.STORAGE+"/blobServices/default/containers/"
    entries={}
    for name,roles in (("routing-edge-handoffs",(READER,WRITER)),("edge-control-receipts",(WRITER,READER))):
        path=root+name
        item=azure.read_resource(path,"2024-01-01")
        require(item["properties"].get("publicAccess") in (None,"None"))
        rows=azure.az("role","assignment","list","--scope",path,"--all","--include-inherited",
                      "--fill-principal-name","false","--fill-role-definition-name","false")
        entries[name]=role_records(rows,path,principal,roles)
    writer,_,_=entries["routing-edge-handoffs"]
    reader,_,inherited=entries["edge-control-receipts"]
    require(writer==reader and reader!=principal)
    # The intended deployment counterpart must not also be an inherited
    # known Blob data writer/owner of the private receipt container.
    require(not any(who==reader and role in (WRITER,OWNER) for who,role,_,_ in inherited))
    return {"edgePrincipal":principal,"edgeClient":client,"deploymentCounterpart":reader,"roles":entries}


def cloud_sample(review,scope,phase,*,observe=snapshot_cloud,clock=lambda:datetime.now(timezone.utc)):
    report,queues=observe(scope,"TEST")
    require(report.get("environment")=="TEST" and report.get("expectedStandby") is True
            and report.get("status")=="observed" and report.get("findings")==[]
            and set(report.get("apps",{}))==set(ROLES) and cloud_stopped(report) and broker_empty(report,queues))
    observed=text_time(clock())
    value={"binding":review.public(),"phase":phase,"report":report,"queues":sorted(queues),"observedUtc":observed}
    # Private receipt identity, distinct from canonical native custody.
    return {**value,"evidenceId":hashlib.sha256(b"intelliman/native-retention/cloud/v1\n"+compact(value)).hexdigest()}


def health_before(review,store,clock,sleep,verify=checked_selected):
    now=clock()
    request=store.publish(health_request("TEST",review.run,review.source,now),now)
    pointer=store.get_request()
    require(pointer is not None and pointer[0]==compact(request))
    expires=stamp(request["expiresUtc"])
    while clock()<expires:
        raw=store.get_receipt(request)
        if raw is not None:
            reply=read_health(raw,request)
            checked_health(reply["health"],"TEST")
            require(reply["schema"]==2 and reply["health"]["allOwnedPodsStopped"] is True
                    and reply["health"]["additionalPodCount"]==0
                    and reply["health"]["graphFreeBytes"]>=MIN_RESERVE
                    and 0<=(clock()-stamp(reply["observedUtc"])).total_seconds()<=120)
            controller=verify(reply["controller"],review)
            require(store.get_request()==pointer and store.get_receipt(request)==raw)
            return controller
        sleep(15)
    raise ValueError("Selected native controller receipt unavailable.")


def reopen(store,request):
    before=store.phase(request,"before");after=store.phase(request,"after");final=store.final(request,before,after)
    # Each receipt method independently verifies canonical immutable bytes
    # and origin/phase/request association; no raw metadata is emitted.
    return before,after,final


def checked_bundle(store,request,pointer,before,after,final):
    require(before is not None and after is not None and final is not None)
    require(store.get_request()==pointer and pointer[0]==compact(request))
    a=read_phase(compact(before),request,"before");b=read_phase(compact(after),request,"after")
    result=read_final(compact(final),request,a,b)
    require(result["status"]=="candidate-ready")
    require(reopen(store,request)==(a,b,result))
    return a,b,result


def checked_cloud_record(value,review,phase):
    require(isinstance(value,dict) and set(value)=={"binding","phase","report","queues","observedUtc","evidenceId"}
            and value["binding"]==review.public() and value["phase"]==phase)
    stamp(value["observedUtc"])
    require(value["evidenceId"]==hashlib.sha256(b"intelliman/native-retention/cloud/v1\n"+
                compact({k:v for k,v in value.items() if k!="evidenceId"})).hexdigest())
    return value


def authenticate_bundle(review,request,before,after,final,pre,post,verify=checked_selected):
    """Only after actual private ACL, pointer+receipt readback and native
    source verification. No current aggregate health counts substitute for
    the new exact native custody phase protocol.
    """
    require(request["binding"]==review.public() and request["cloudPreEvidenceId"]==pre["evidenceId"]
            and request["cloudPreObservedUtc"]==pre["observedUtc"])
    a=read_phase(compact(before),request,"before")
    b=read_phase(compact(after),request,"after")
    value=read_final(compact(final),request,a,b)
    require(value["status"]=="candidate-ready")
    def witness(phase,sample,cloud):
        checked_cloud_record(cloud,review,phase)
        proof=sample["proof"];controller=verify(proof["controller"],review)
        return AuthenticatedCustody(review,phase,cloud["observedUtc"],sample["observedUtc"],
            cloud["evidenceId"],sample["evidenceId"],cloud["report"],tuple(cloud["queues"]),
            proof["protocol"],proof["custodyDigest"],controller["source"],controller["manifestSha256"],
            proof["graphCount"],proof["stopped"],proof["running"],proof["unconfirmed"],proof["additional"])
    body=encode(value["candidate"]);checked_candidate(body,review)
    result={"candidate":AuthenticatedCandidate(review,"native-storage-controller",value["evidenceId"],body),
            "before":witness("before",a,pre),"after":witness("after",b,post)}
    def authenticate(evidence,expected,phase):
        require(expected==review and phase in result and evidence==phase)
        # Values came from independently re-opened role-written private
        # records plus actual pre/post ARM observations, not arbitrary inputs.
        return result[phase]
    return authenticate


def held(review,reason):
    return {"binding":review.public(),"status":"held","reason":reason,"tablePresence":None,
            "blobMetadataComplete":False,"blobInventory":None,"knownReferenceMetadata":None,
            "unreferencedSuggestions":None,"payloadBodiesRead":0,"deletionsAuthorized":0}


def inspect(review,scope,health_store,retention_store,*,clock=lambda:datetime.now(timezone.utc),sleep=time.sleep,
            authority_read=authority,cloud_observe=snapshot_cloud,verify=checked_selected):
    # Actual initial control-plane admission before publishing any native
    # request. Pre cloud evidence is renewed immediately before collection.
    cloud_sample(review,scope,"initial",observe=cloud_observe,clock=clock)
    baseline=authority_read(scope)
    selected=health_before(review,health_store,clock,sleep,verify)
    pre=cloud_sample(review,scope,"before",observe=cloud_observe,clock=clock)
    require(authority_read(scope)==baseline)
    now=clock()
    request=retention_store.publish(make_request(review,selected,pre["evidenceId"],pre["observedUtc"],now),now)
    pointer=retention_store.get_request()
    require(pointer is not None and pointer[0]==compact(request))
    # The owner refuses admission when pre is stale. No retry/replacement or
    # post-expiry mutation is attempted by this controller.
    limit=min(stamp(request["expiresUtc"]),stamp(pre["observedUtc"])+timedelta(seconds=MAX_BRACKET+120))
    while clock()<limit:
        a,b,value=reopen(retention_store,request)
        if value is None:
            sleep(10);continue
        if value["status"]=="held":
            require(retention_store.get_request()==pointer and reopen(retention_store,request)==(a,b,value))
            cloud_sample(review,scope,"after",observe=cloud_observe,clock=clock)
            require(authority_read(scope)==baseline)
            return held(review,"native-owner-held")
        a,b,value=checked_bundle(retention_store,request,pointer,a,b,value)
        post=cloud_sample(review,scope,"after",observe=cloud_observe,clock=clock)
        require(authority_read(scope)==baseline)
        a,b,value=checked_bundle(retention_store,request,pointer,a,b,value)
        authenticate=authenticate_bundle(review,request,a,b,value,pre,post,verify)
        return qualify(review,"candidate","before","after",authenticate,clock=clock)
    cloud_sample(review,scope,"after",observe=cloud_observe,clock=clock)
    require(authority_read(scope)==baseline)
    return held(review,"native-owner-not-reported")


def main():
    review=binding_from_env(os.environ)
    check_source(review)
    if sys.argv[1:]==["--check-source"]:return
    require(sys.argv[1:]==[])
    scope=require_scope("TEST")
    # Runtime only, after exact protected source/OIDC checks; never emitted.
    token=azure.az("account","get-access-token","--resource","https://storage.azure.com/",
                   "--subscription",os.environ["EXPECTED_SUBSCRIPTION"],"--query","accessToken")
    result=inspect(review,scope,Mailbox("TEST",token),RetentionMailbox(token))
    public=json.dumps(result,sort_keys=True)
    print(public,flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as out:out.write("\n~~~json\n"+public+"\n~~~\n")
    require(result["status"]!="held")


if __name__=="__main__":
    try:main()
    except (ValueError,TypeError,KeyError,RuntimeError,OSError,AttributeError,subprocess.SubprocessError,http.client.HTTPException):
        sys.exit("STOP - native TEST retention controller unconfirmed; no runtime or permission change authorized.")
