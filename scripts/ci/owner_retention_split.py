"""Split owner-local retention observation and protected-controller qualification.

This source-only contract obtains no identity, token, cloud/native observation,
or provider access. A future protected caller authenticates the exact owner
execution and distinct pre/post custody receipts. Shape checks alone are not
authorization or evidence of actual Azure/native state.
"""
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
import secrets
import time

from operations_health import ROLES, QUEUES
from owner_retention_metadata import OWNERS
from prepared_routing import unique
from retention_readiness import TABLES, MAX_OBJECTS, broker_empty, cloud_stopped
from retention_reference_metadata import ROW_LIMIT, same_metadata, snapshot, validated_reference

MAX_BYTES=16*1024
MAX_BLOB_BYTES=MAX_OBJECTS*(10**19-1)
MAX_SECONDS={"edge-storage":60,"dispatcher":120}
MAX_CALLS={"edge-storage":10,"dispatcher":34}
MAX_BRACKET=360           # Includes one native five-minute timer tick.
MAX_RESULT_AGE=120
DURATION_LIMIT=15*60
SHA=re.compile(r"[a-f0-9]{40}")
HEX=re.compile(r"[a-f0-9]{64}")
RUN=re.compile(r"[1-9][0-9]{0,17}")
NATIVE_PROTOCOL="native-owner-stopped-v1" # Not the current aggregate health receipt.
ORIGINS={"edge-storage":"native-storage-controller","dispatcher":"dispatcher-managed-job"}
STATES=("empty","nonempty","unavailable")
REF_COUNTS=("matchedRootRecords","missingAddressRecords","multiplePossibleVersionRecords",
            "conflictingLengthRecords","invalidProjectionRecords")


def require(ok):
    if not ok:raise ValueError("Owner retention evidence refused.")


def utc(value):
    require(isinstance(value,datetime) and value.utcoffset()==timedelta(0))
    return value.astimezone(timezone.utc).replace(microsecond=0)


def stamp(value):
    require(isinstance(value,str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z",value))
    parsed=datetime.fromisoformat(value[:-1]+"+00:00")
    require(text_time(parsed)==value)
    return parsed


def text_time(value):return utc(value).strftime("%Y-%m-%dT%H:%M:%SZ")


def bounded(value,maximum):
    require(type(value) is int and 0<=value<=maximum)
    return value


def digest(value):
    require(isinstance(value,str) and HEX.fullmatch(value) and value!="0"*64)
    return value


def encode(value):
    data=json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode("ascii")
    require(0<len(data)<=MAX_BYTES)
    return data


@dataclass(frozen=True)
class Binding:
    role:str
    source:str
    run:str
    stage:str="TEST"
    attempt:int=1

    def __post_init__(self):
        require(type(self.attempt) is int and self.attempt==1 and self.stage=="TEST" and isinstance(self.role,str) and self.role in OWNERS
                and isinstance(self.source,str) and SHA.fullmatch(self.source) and self.source!="0"*40
                and isinstance(self.run,str) and RUN.fullmatch(self.run))

    @property
    def nonce(self):
        return hashlib.sha256(("intelliman/owner-retention-split/v1\nTEST\n"+self.role+"\n"+self.source+
                               "\n"+self.run+"\n1").encode("ascii")).hexdigest()

    def public(self):
        return {"environment":"TEST","role":self.role,"source":self.source,"run":self.run,"attempt":1,"nonce":self.nonce}


def owned_families(role):
    owner=OWNERS[role]
    return {family:tuple(t for t in names if t in owner.presence+owner.projection)
            for family,names in TABLES.items() if any(t in owner.presence+owner.projection for t in names)}


def presence_summary(role,first):
    owner=OWNERS[role];output={}
    for family,names in owned_families(role).items():
        counts=Counter(first["states"][name] for name in names)
        entry={key:counts[key] for key in STATES}
        projection=[n for n in names if n in owner.projection]
        if projection:
            require(len(projection)==1)
            rows,complete=first["rows"][projection[0]]
            entry.update(projectedRows=len(rows),projectionComplete=complete)
        output[family]=entry
    return output


def linked_counts(first):
    # Only called after exact matching snapshots, complete projected row and
    # media version lists. Keep all matching versions. No digest or raw ID
    # leaves this function; matches are possible versions, not verified bodies.
    counts={key:0 for key in REF_COUNTS};refs=set()
    for table in ("PublicationIntents","RewriteResults"):
        rows,complete=first["rows"][table]
        require(complete)
        for row in rows:
            try:address,length=validated_reference(table,row)
            except (ValueError,TypeError,KeyError,OverflowError):
                counts["invalidProjectionRecords"]+=1;continue
            versions=first["addresses"].get(address,[])
            if not versions:
                counts["missingAddressRecords"]+=1;continue
            counts["matchedRootRecords"]+=1
            if len(versions)>1:counts["multiplePossibleVersionRecords"]+=1
            if any(size!=length for _,size in versions):counts["conflictingLengthRecords"]+=1
            refs.update(ref for ref,_ in versions)
    objects={o["ref"]:o["bytes"] for o in first["objects"]}
    require(refs<=objects.keys())
    return {**counts,"knownReferencedObjects":len(refs),
            "knownReferencedBytes":sum(objects[ref] for ref in refs)}


def collect_candidate(binding,storage,*,clock=lambda:datetime.now(timezone.utc),monotonic=time.monotonic):
    """Only local role-scoped metadata. The protected caller must admit custody
    before invoking this method and supply a transport enforcing remaining
    time; no cloud or native custody claim can be supplied by this owner.
    """
    require(type(binding) is Binding)
    role=binding.role;owner=OWNERS[role]
    start=utc(clock());begin=monotonic();calls=0
    def guard():
        nonlocal calls
        calls+=1
        require(calls<=MAX_CALLS[role] and 0<=monotonic()-begin<=MAX_SECONDS[role]
                and start<=utc(clock())<=start+timedelta(seconds=MAX_SECONDS[role]))
    def presence(name):
        if name not in owner.presence:return 0,None,False
        guard();return storage.table(name)
    def projection(name,marker):
        if name not in owner.projection:return 0,None,None
        guard();return storage.projection(name,marker)
    def blobs(marker):
        if not owner.blob_metadata:return 0,None
        guard();return storage.blobs(marker)
    # Same private salt within and only within this candidate; no raw object
    # names, version tokens, continuation values or row data are exported.
    salt=secrets.token_bytes(32)
    first=snapshot(presence,projection,blobs,salt)
    second=snapshot(presence,projection,blobs,salt)
    end=utc(clock())
    require(0<=monotonic()-begin<=MAX_SECONDS[role] and
            start<=end<=start+timedelta(seconds=MAX_SECONDS[role]))
    stable = same_metadata(first, second)
    listed=bool(owner.blob_metadata and stable and first["listed"])
    linked=bool(listed and all(first["rows"][name][1] for name in owner.projection))
    inventory=({"count":len(first["objects"]),"bytes":sum(o["bytes"] for o in first["objects"])} if listed else None)
    raw=encode({"schema":1,"binding":binding.public(),"status":"unqualified-local-candidate",
                "startedUtc":text_time(start),"completedUtc":text_time(end),
                "localSnapshotStable":stable,"tablePresence":presence_summary(role,first),
                "blobMetadataComplete":listed,"blobInventory":inventory,
                "knownReferenceMetadata":linked_counts(first) if linked else None,
                "unreferencedSuggestions":None,"payloadBodiesRead":0,"deletionsAuthorized":0})
    # Producer validates its own public contract, independently of controller.
    checked_candidate(raw,binding)
    return raw


def checked_candidate(raw,binding):
    require(type(binding) is Binding and isinstance(raw,bytes) and 0<len(raw)<=MAX_BYTES)
    try:value=json.loads(raw,object_pairs_hook=unique)
    except (ValueError,TypeError,RecursionError,UnicodeError):raise ValueError("Owner retention candidate refused.") from None
    require(isinstance(value,dict) and encode(value)==raw)
    expected={"schema","binding","status","startedUtc","completedUtc","localSnapshotStable","tablePresence",
              "blobMetadataComplete","blobInventory","knownReferenceMetadata","unreferencedSuggestions",
              "payloadBodiesRead","deletionsAuthorized"}
    require(set(value)==expected and type(value["schema"]) is int and value["schema"]==1
            and value["binding"]==binding.public() and value["status"]=="unqualified-local-candidate"
            and value["unreferencedSuggestions"] is None and type(value["payloadBodiesRead"]) is int
            and value["payloadBodiesRead"]==0 and type(value["deletionsAuthorized"]) is int and value["deletionsAuthorized"]==0)
    start,end=stamp(value["startedUtc"]),stamp(value["completedUtc"])
    require(start<=end<=start+timedelta(seconds=MAX_SECONDS[binding.role]))
    require(type(value["localSnapshotStable"]) is bool and type(value["blobMetadataComplete"]) is bool)
    family_map=owned_families(binding.role);presence=value["tablePresence"];owner=OWNERS[binding.role]
    require(isinstance(presence,dict) and set(presence)==set(family_map))
    all_projected=True;projected_rows=0
    for family,names in family_map.items():
        entry=presence[family];projection=[n for n in names if n in owner.projection]
        keys=set(STATES)|({"projectedRows","projectionComplete"} if projection else set())
        require(isinstance(entry,dict) and set(entry)==keys and
                sum(bounded(entry[key],len(names)) for key in STATES)==len(names))
        if projection:
            count=bounded(entry["projectedRows"],ROW_LIMIT);projected_rows+=count
            complete=entry["projectionComplete"]
            require(type(complete) is bool and (not count or entry["nonempty"]>0)
                    and (count or not complete or entry["empty"]>0)
                    and (complete or count or entry["unavailable"]>0))
            all_projected=all_projected and complete
    listed=value["blobMetadataComplete"];inventory=value["blobInventory"];known=value["knownReferenceMetadata"]
    require(not listed or (owner.blob_metadata and value["localSnapshotStable"]))
    if listed:
        require(isinstance(inventory,dict) and set(inventory)=={"count","bytes"})
        n=bounded(inventory["count"],MAX_OBJECTS);size=bounded(inventory["bytes"],MAX_BLOB_BYTES)
        require(n or size==0)
    else:require(inventory is None)
    if listed and all_projected:
        require(isinstance(known,dict) and set(known)==set(REF_COUNTS)|{"knownReferencedObjects","knownReferencedBytes"})
        for key in REF_COUNTS:bounded(known[key],2*ROW_LIMIT)
        matched=known["matchedRootRecords"]
        require(matched+known["missingAddressRecords"]+known["invalidProjectionRecords"]==projected_rows
                and known["multiplePossibleVersionRecords"]<=matched and known["conflictingLengthRecords"]<=matched)
        count=bounded(known["knownReferencedObjects"],inventory["count"])
        byte_count=bounded(known["knownReferencedBytes"],inventory["bytes"])
        require((count>0)==(matched>0) and (count or byte_count==0))
    else:require(known is None)
    return value


@dataclass(frozen=True)
class AuthenticatedCandidate:
    """Returned only by a trusted controller's exact owner-execution verifier.

    Its private evidence ID is not a payload reference or public output.
    """
    binding:Binding
    origin:str
    evidence_id:str
    body:bytes


@dataclass(frozen=True)
class AuthenticatedCustody:
    """Future verified custody contract. NOT a current native health receipt.

    The authenticator must verify exact stopped dual native graph/controller
    identity and a *stable* private custody digest over canonical owned stopped
    state, plus fresh separately sampled cloud/native receipt identities. Do
    not generate a digest from today's health counts, timestamp or free space.
    """
    binding:Binding
    phase:str
    cloud_at:str
    native_at:str
    cloud_receipt_id:str
    native_receipt_id:str
    cloud_report:dict
    queues:tuple[str,...]
    native_protocol:str
    native_custody_digest:str
    native_controller_source:str
    native_controller_manifest:str
    native_graph_count:int
    native_stopped:bool
    native_running:int
    native_unconfirmed:int
    native_additional:int


def checked_custody(witness,binding,phase,start,end,now):
    require(type(witness) is AuthenticatedCustody and witness.binding==binding and witness.phase==phase)
    report=witness.cloud_report
    require(isinstance(report,dict) and set(report)=={"environment","expectedStandby","queues","apps",
                "otherAppCount","status","findings","findingSignature"} and report["environment"]=="TEST"
            and report["expectedStandby"] is True and report["status"]=="observed" and report["findings"]==[]
            and report["findingSignature"]==hashlib.sha256(b"").hexdigest()
            and type(report["otherAppCount"]) is int and report["otherAppCount"]==0
            and set(report["apps"])==set(ROLES) and cloud_stopped(report)
            and type(witness.queues) is tuple and broker_empty(report,list(witness.queues)))
    # Existing control-plane summary schema only; no arbitrary hidden fields
    # or unbounded input accepted in a supposedly authenticated aggregate.
    require(all(set(q)=={"status","messageCount","countDetails"} for q in report["queues"].values()))
    for role,app in report["apps"].items():
        if app=={"state":"not-installed"}:
            require(role!="sender");continue
        require(set(app)=={"power","provisioning","activeRevisions","replicas","maximumReplicas","observedPublicImageDigests"})
        bounded(app["activeRevisions"],10000);bounded(app["maximumReplicas"],10000)
        images=app["observedPublicImageDigests"]
        require(isinstance(images,list) and len(images)<=16 and all(isinstance(v,str) and
                    re.fullmatch("sha256:[a-f0-9]{64}",v) for v in images) and images==sorted(set(images)))
    encode(report)
    require(witness.native_protocol==NATIVE_PROTOCOL and witness.native_stopped is True
            and type(witness.native_graph_count) is int and witness.native_graph_count==2
            and all(type(n) is int and n==0 for n in (witness.native_running,witness.native_unconfirmed,witness.native_additional))
            and isinstance(witness.native_controller_source,str) and SHA.fullmatch(witness.native_controller_source))
    for value in (witness.cloud_receipt_id,witness.native_receipt_id,witness.native_custody_digest,witness.native_controller_manifest):
        digest(value)
    require(witness.native_custody_digest!=witness.native_controller_manifest)
    times=(stamp(witness.cloud_at),stamp(witness.native_at))
    if phase=="before":
        require(all(start-timedelta(seconds=MAX_BRACKET)<=t<=start for t in times))
    else:
        require(all(end<=t<=min(now,end+timedelta(seconds=MAX_BRACKET)) and
                    now-t<=timedelta(seconds=MAX_RESULT_AGE) for t in times))
    return times


def held(binding,reason):
    return {"binding":binding.public(),"status":"held","reason":reason,
            "tablePresence":None,"blobMetadataComplete":False,"blobInventory":None,
            "knownReferenceMetadata":None,"unreferencedSuggestions":None,
            "payloadBodiesRead":0,"deletionsAuthorized":0}


def qualify(binding,candidate_evidence,before_evidence,after_evidence,authenticate,*,clock=lambda:datetime.now(timezone.utc)):
    """Authenticate exact role-origin and two independent custody observations.

    The trusted caller's authenticate(evidence, binding, phase) MUST verify the
    actual Azure/owner execution and private evidence provenance before
    returning these typed witnesses. This helper does not implement that port.
    Never wrap a caller-supplied report in these types as if it were verified.
    """
    require(type(binding) is Binding)
    try:
        candidate=deepcopy(authenticate(candidate_evidence,binding,"candidate"))
        require(type(candidate) is AuthenticatedCandidate and candidate.binding==binding
                and candidate.origin==ORIGINS[binding.role])
        digest(candidate.evidence_id)
        result=checked_candidate(candidate.body,binding)
    except (ValueError,TypeError,KeyError,RuntimeError,OSError,AttributeError,OverflowError,RecursionError,UnicodeError):
        return held(binding,"candidate-unavailable-or-invalid")
    start,end=stamp(result["startedUtc"]),stamp(result["completedUtc"])
    try:
        before=deepcopy(authenticate(before_evidence,binding,"before"))
        after=deepcopy(authenticate(after_evidence,binding,"after"))
        now=utc(clock())
        a=checked_custody(before,binding,"before",start,end,now)
        b=checked_custody(after,binding,"after",start,end,now)
        ids=(candidate.evidence_id,before.cloud_receipt_id,before.native_receipt_id,after.cloud_receipt_id,after.native_receipt_id)
        require(len(set(ids))==len(ids) and before.native_custody_digest not in ids and after.native_custody_digest not in ids
                and max(b)-min(a)<=timedelta(seconds=DURATION_LIMIT)
                and same_metadata(before.cloud_report, after.cloud_report) and set(before.queues)==set(after.queues)
                and before.native_custody_digest==after.native_custody_digest
                and before.native_controller_source==after.native_controller_source
                and before.native_controller_manifest==after.native_controller_manifest)
    except (ValueError,TypeError,KeyError,RuntimeError,OSError,AttributeError,OverflowError,RecursionError,UnicodeError):
        return held(binding,"fresh-independent-stopped-custody-unconfirmed")
    if not result["localSnapshotStable"]:return held(binding,"local-metadata-drift")
    partial=any(entry["unavailable"] or entry.get("projectionComplete",True) is False for entry in result["tablePresence"].values())
    if OWNERS[binding.role].blob_metadata and not result["blobMetadataComplete"]:partial=True
    known=result["knownReferenceMetadata"]
    if known is not None and any(known[k] for k in REF_COUNTS if k!="matchedRootRecords"):partial=True
    return {"binding":binding.public(),
            "status":"qualified-partial-observation" if partial else "qualified-sampled-observation",
            "reason":"bounded-metadata-only-never-complete-retention-custody",
            "tablePresence":result["tablePresence"],"blobMetadataComplete":result["blobMetadataComplete"],
            "blobInventory":result["blobInventory"],"knownReferenceMetadata":result["knownReferenceMetadata"],
            "unreferencedSuggestions":None,"payloadBodiesRead":0,"deletionsAuthorized":0}
