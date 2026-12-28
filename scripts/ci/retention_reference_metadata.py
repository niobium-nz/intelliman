"""Bounded private retention reference metadata, never payload/message bodies.

This optional projection can establish *known* content-addressed payload
references from the exact durable publication and rewrite metadata. It
retains every possible matching Blob version when identity is not singular,
and deliberately cannot qualify unreferenced review without authoritative
outgoing message/evidence, downstream, native and historical custody proof.
"""
from collections import Counter
from datetime import datetime
import re
import hashlib
import json
import secrets
import xml.etree.ElementTree as ET

from check_retention_inventory import FAMILIES,summarize
from retention_readiness import TABLES,MAX_PAGES,MAX_OBJECTS,blob_page,broker_empty,cloud_stopped,require,table_presence

DIGEST=re.compile(r"[a-f0-9]{64}")
SOURCE=re.compile(r"[12]-[A-Za-z0-9._-]{1,128}")
PATH=re.compile(r"/?publication/v1/([a-f0-9]{64})")
COMMON=("PartitionKey","RowKey","Timestamp","SchemaVersion","PayloadSha256","PayloadLength")
PROJECTIONS={
 "PublicationIntents":COMMON+("JobId","State","Version","Attempts","CapturedAt","NextAttemptAt","ClaimId",
                              "ClaimExpiresAt","AcknowledgedAt","ActionRequiredAt","Problem"),
 "RewriteResults":COMMON,
}
OPTIONAL={"ClaimId","ClaimExpiresAt","AcknowledgedAt","ActionRequiredAt","Problem","odata.etag"}
PAGE_SIZE=128
ROW_LIMIT=PAGE_SIZE*MAX_PAGES
PAYLOAD_LIMIT=1024*1024


def bounded_utc(value):
    require(isinstance(value, str) and 0 < len(value) <= 40)
    match = re.fullmatch(
        r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})(?:\.([0-9]{1,9}))?(?:Z|\+00:00)", value)
    require(match is not None)
    # datetime truncates sub-microsecond ticks. Compare UTC seconds and
    # the full fraction separately so a later claim expiry stays later.
    second = datetime.fromisoformat(match[1] + "+00:00")
    return second, int((match[2] or "").ljust(9, "0"))


def integer(value,maximum=2**31-1):
    # Azure Table Edm.Int64 may arrive as a JSON numeric string.
    if type(value) is str:
        require(re.fullmatch(r"0|[1-9][0-9]{0,18}",value));value=int(value)
    require(type(value) is int and 0<=value<=maximum)
    return value


def digest_field(value):
    require(isinstance(value,str) and DIGEST.fullmatch(value));return value


def validated_reference(table,row):
    fields=set(PROJECTIONS[table])
    require(isinstance(row,dict) and set(row)<=fields|{"odata.etag"} and (fields-OPTIONAL)<=set(row))
    require(integer(row["SchemaVersion"])==1);bounded_utc(row["Timestamp"])
    payload=digest_field(row["PayloadSha256"]);length=integer(row["PayloadLength"])
    require(1<=length<=PAYLOAD_LIMIT)
    if table=="RewriteResults":
        require(row["PartitionKey"]=="rewrite-v1");digest_field(row["RowKey"])
        return payload,length
    require(isinstance(row["PartitionKey"],str) and SOURCE.fullmatch(row["PartitionKey"]))
    digest_field(row["RowKey"]);digest_field(row["JobId"])
    state=integer(row["State"]);attempts=integer(row["Attempts"]);version=integer(row["Version"],2**63-1)
    captured,next_attempt=bounded_utc(row["CapturedAt"]),bounded_utc(row["NextAttemptAt"])
    require(version>=1 and next_attempt>=captured and state in (1,2,3,4))
    claim=row.get("ClaimId");expiry=row.get("ClaimExpiresAt")
    ack=row.get("AcknowledgedAt");blocked=row.get("ActionRequiredAt");problem=row.get("Problem")
    no_claim=claim is None and expiry is None
    no_problem=blocked is None and problem is None
    if state==1:require(no_claim and no_problem and ack is None)
    elif state==2:
        require(isinstance(claim,str) and re.fullmatch(r"[0-9a-fA-F]{32}",claim)
                and expiry is not None and bounded_utc(expiry)>captured and no_problem and attempts>0 and ack is None)
    elif state==3:require(no_claim and attempts>0 and no_problem and ack is not None and bounded_utc(ack)>=captured)
    else:require(no_claim and attempts>0 and ack is None and integer(problem) in (1,2,3)
                 and blocked is not None and bounded_utc(blocked)>=captured)
    return payload,length


def continuation(value):
    if value is None:return None
    require(isinstance(value,tuple) and len(value)==2 and any(x is not None for x in value)
            and all(x is None or isinstance(x,str) and 0<len(x)<=4096 for x in value))
    return value


def projected_rows(table,read):
    require(table in PROJECTIONS)
    rows=[];seen=set();markers=set();marker=None;complete=False
    try:
        for _ in range(MAX_PAGES):
            status,body,next_marker=read(table,marker)
            require(status==200 and isinstance(body,dict) and set(body)=={"value"} and isinstance(body["value"],list)
                    and len(body["value"])<=PAGE_SIZE)
            for row in body["value"]:
                require(isinstance(row,dict) and set(row)<=set(PROJECTIONS[table])|{"odata.etag"}
                        and isinstance(row.get("PartitionKey"),str) and 0<len(row["PartitionKey"])<=1024
                        and isinstance(row.get("RowKey"),str) and 0<len(row["RowKey"])<=1024)
                key=(row["PartitionKey"],row["RowKey"])
                require(key not in seen and len(rows)<ROW_LIMIT)
                seen.add(key);rows.append(row)
            marker=continuation(next_marker)
            if marker is None:complete=True;break
            require(marker not in markers);markers.add(marker)
    except (ValueError,TypeError,KeyError,RuntimeError,OSError):
        complete=False
    return sorted(rows,key=lambda r:(r["PartitionKey"],r["RowKey"])),complete


def list_objects(list_blobs,salt):
    objects=[];addresses={};seen=set();markers=set();metadata=[];marker="";complete=False
    try:
        for _ in range(MAX_PAGES):
            status,raw=list_blobs(marker);require(status==200)
            items,next_marker=blob_page(raw,salt,marker)
            parsed=ET.fromstring(raw);nodes=parsed.findall("Blobs/Blob")
            require(len(items)==len(nodes))
            for obj,node in zip(items,nodes):
                require(obj["ref"] not in seen and len(objects)<MAX_OBJECTS)
                seen.add(obj["ref"]);objects.append(obj)
                metadata.append((obj["ref"],hashlib.sha256(ET.tostring(node,encoding="utf-8")).hexdigest()))
                name=node.findtext("Name");match=PATH.fullmatch(name)
                if match:
                    require(obj["kind"]=="payload")
                    # Only privately retain the exact content address and
                    # tokens of every possible version; never emit names.
                    addresses.setdefault(match[1],[]).append((obj["ref"],obj["bytes"]))
            marker=next_marker
            if not marker:complete=True;break
            require(marker not in markers);markers.add(marker)
    except (ValueError,TypeError,KeyError,RuntimeError,OSError,ET.ParseError):
        complete=False
    return sorted(objects,key=lambda x:x["ref"]),{k:sorted(v) for k,v in addresses.items()},complete,sorted(metadata)


def table_status(read_table,name):
    try:
        status,body,continued=read_table(name)
        return table_presence(status,body,continued)
    except (ValueError,TypeError,KeyError,RuntimeError,OSError):return "unavailable"


def snapshot(read_table,read_projection,list_blobs,salt):
    rows={};states={}
    for family,group in TABLES.items():
        for table in group:
            if table in PROJECTIONS:
                selected,complete=projected_rows(table,read_projection);rows[table]=(selected,complete)
                states[table]="nonempty" if selected else "empty" if complete else "unavailable"
            else:states[table]=table_status(read_table,table)
    objects,addresses,listed,metadata=list_objects(list_blobs,salt)
    return {"rows":rows,"states":states,"objects":objects,"addresses":addresses,"listed":listed,"privateMetadata":metadata}


def same_metadata(first, second):
    # Python equates 1, 1.0 and True. A changed field type invalidates the
    # observation even when the values compare equal. Never emit either scan.
    def canonical(value):
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)

    try:
        return first == second and canonical(first) == canonical(second)
    except (ValueError, TypeError, RecursionError, OverflowError):
        return False


def collect_reference_metadata(report,names,read_table,read_projection,list_blobs,recheck):
    coverage={family:"unavailable" for family in FAMILIES};roots=[];stopped=cloud_stopped(report)
    first=None;stable=False;cloud_stable=False;summary_counts={};matched=missing=length_conflict=ambiguous=invalid=0
    join_ready = False
    if stopped:
        salt=secrets.token_bytes(32)
        first=snapshot(read_table,read_projection,list_blobs,salt)
        second=snapshot(read_table,read_projection,list_blobs,salt)
        stable = same_metadata(first, second)
        try:
            latest,latest_names=recheck()
            cloud_stable = (cloud_stopped(latest) and same_metadata(latest, report)
                            and broker_empty(report, names) and broker_empty(latest, latest_names))
        except (ValueError,TypeError,KeyError,RuntimeError,OSError):cloud_stable=False
        for family,group in TABLES.items():
            table_states=[first["states"][name] for name in group]
            summary_counts[family]=dict(Counter(table_states))
            if stable and cloud_stable and all(state=="empty" for state in table_states):
                coverage[family]="complete"
            elif any(state!="empty" for state in table_states):
                roots.append({"family":family,"state":"unresolved","refs":None})
        # A repeatable prefix cannot prove that any address is missing or
        # that all versions were counted. Match the owner-local split contract.
        join_ready = (stable and cloud_stable and first["listed"]
                      and all(first["rows"][name][1] for name in PROJECTIONS))
        for table,family in (("PublicationIntents","publication"),("RewriteResults","preprocess")):
            rows,complete=first["rows"][table]
            summary_counts[family]["projectedRows"]=len(rows)
            summary_counts[family]["projectionComplete"]=complete
            # If the two separate scans disagree, the aggregate records
            # observation only; no mixed-window object links are inferred.
            if not join_ready:continue
            for row in rows:
                try:address,length=validated_reference(table,row)
                except (ValueError,TypeError,KeyError,OverflowError):
                    invalid+=1;roots.append({"family":family,"state":"unresolved","refs":None});continue
                versions=first["addresses"].get(address,[])
                if not versions:
                    missing+=1;roots.append({"family":family,"state":"unresolved","refs":None});continue
                matched+=1
                if len(versions)>1:ambiguous+=1
                if any(bytes_count!=length for _,bytes_count in versions):length_conflict+=1
                # Keep all matching address versions even with a conflicting
                # observed length. The payload bytes/main downstream state
                # have not been read, so no claim of exact semantic validity.
                roots.append({"family":family,"state":"unresolved","refs":[ref for ref,_ in versions]})
        if stable and cloud_stable and first["listed"] and all(o["refs"] is not None for o in first["objects"]):
            coverage["objects"]="complete"
    inspection=summarize({"stopped":None,"coverage":coverage,"roots":roots,"objects":first["objects"] if first else []})
    return {"environment":report["environment"],"mode":"reference-metadata","cloudStopped":stopped,
            "stableCloudStandbyAndEmptyBroker":cloud_stable,"stableMetadataReadback":stable,
            "nativeEdgeCustody":"unverified","tablePresence":summary_counts,
            "completeBlobMetadata":bool(first and first["listed"] and stable),
            "knownReferenceMetadata":{"certainty":"possible-content-address-versions-only" if join_ready else "unavailable",
                "matchedRootRecords":matched,"missingAddressRecords":missing,
                "multiplePossibleVersionRecords":ambiguous,"conflictingLengthRecords":length_conflict,
                "invalidProjectionRecords":invalid},"retentionReview":inspection,
            "payloadBodiesRead":0,"deletionsAuthorized":0}
