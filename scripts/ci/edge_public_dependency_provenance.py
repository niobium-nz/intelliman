"""Public archive provenance for the exact reviewed independent TEST monitor cohort.

One protected first-attempt disposable hosted job, fixed official historical
snapshot, no target, apt state/configuration, install, runtime or package code
execution. Retained public signed index/archives are evidence for prior sampled
file bytes only; actual current registration, policy and runtime remain separate.
"""
import base64
from contextlib import ExitStack
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import http.client
import io
import json
import lzma
import os
from pathlib import Path, PurePosixPath
import re
import resource
import signal
import ssl
import stat
import subprocess
import sys
import tarfile
import tempfile
import time

SNAPSHOT="20261228T120000Z"
SNAPSHOT_TIME=datetime(2026,12,28,12,0,tzinfo=timezone.utc)
HOST="snapshot.ubuntu.com"
BASE="/ubuntu/"+SNAPSHOT+"/"
FINGERPRINT="F6ECB3762474EDA9D21B7022871920D1991BC93C"
KEYRING_SHA="80a36b0a6de2f69f49d2df75ef473ccde121e9e190b9ea01d20a4f63778d5c31"
KEYRING_B64=(
    # exact independently pinned official Ubuntu archive public keyring bytes;
    # the signature verifier additionally selects the exact 2018 fingerprint.
    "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"
    "BgADZ3BnAA=="
)
COHORT_SHA="93a6e953190578428be25e3a29f52229258efec037f8efba65eae3c774ff8190"
BODY_SAMPLE_SHA="171fbee44d763297efe189fe94f956e2b7555e7487b20663d00ab4e9d57222f4"
# Fixed prior actual six current installed database version/architecture
# candidates; archived and installed modes remain distinct evidence.
# name: (version, architecture, component, source, candidate pockets, members)
PACKAGES={
 "conmon":("2.1.10+ds1-1build2","amd64","universe","conmon",("noble",),{
  "usr/bin/conmon":(148048,"6ffbffc385e47fe9c76bf6771996136585c855136057947bffff534bfb79af53")}),
 "crun":("1.14.1-1","amd64","universe","crun",("noble",),{
  "usr/bin/crun":(424112,"bd8ad7e7798edd5a857476c33bbef463b8b60ca2db43d7feb77698a703060c84")}),
 "fuse-overlayfs":("1.13-1","amd64","universe","fuse-overlayfs",("noble",),{
  "usr/bin/fuse-overlayfs":(101096,"88c660564265dac16901194540041a5a33ca04926d96e56460d9c3162c1d8093")}),
 "coreutils":("9.4-3ubuntu6.3","amd64","main","coreutils",("noble-security","noble-updates"),{
  "usr/bin/stat":(88592,"166809d4415b69e598e9ad20539e85223394cb7db38903b0b0a9104a13434739")}),
 "uidmap":("1:4.13+dfsg1-4ubuntu3.4","amd64","main","shadow",("noble-security","noble-updates"),{
  "usr/bin/newuidmap":(41864,"087f8a7560039e859ebe172d814c4c89271537c011abdeb72ad8a2feda445048"),
  "usr/bin/newgidmap":(41864,"83f89fa9f3e06f7f0fd1602b7e24e22e71cc53177b5a1fa6116c6f741000d96d")}),
 "golang-github-containers-common":("0.57.4+ds1-2ubuntu0.2","all","universe","golang-github-containers-common",("noble-security","noble-updates"),{
  "usr/share/containers/containers.conf":(28948,"65e1592dd7fbb58d3546bf7b850d22b552765e8eada1a0e5f1923ba157f25ac0"),
  "usr/share/containers/seccomp.json":(16401,"cc374cf23846ce1f62f4dc807a8e2b8673c783c6f56cb475467621035d281e6c"),
  "etc/containers/policy.json":(92,"e7b7d97048a60f2e26943f2e307caa6f2000e5836cc1c7cf48ff74452521f084")}),
}
POCKETS=("noble","noble-security","noble-updates")
MAX_RELEASE=2*1024*1024
MAX_INDEX_XZ=64*1024*1024
MAX_INDEX=256*1024*1024
XZ_CHUNK=64*1024
MAX_XZ_STREAMS=4096
XZ_DECODER_MEMORY=128*1024*1024
XZ_MAGIC=b"\xfd7zXZ\x00"
XZ_PADDING=re.compile(rb"\x00*")
MAX_DEB=32*1024*1024
MAX_DATA_TAR=128*1024*1024
MAX_CONTROL_TAR=2*1024*1024
MAX_MEMBER=4*1024*1024
MAX_TOTAL_DOWNLOAD=256*1024*1024
MAX_STATUS=128*1024
MAX_PARAGRAPH=512*1024
MAX_LINE=64*1024
MAX_TAR_MEMBERS=50000
MAX_RELEASE_ROWS=10000
PROOF_SECONDS=300
SAFE_LABEL=re.compile(r"[a-zA-Z0-9_.+:-]{1,160}")
SAFE_REL=re.compile(r"[A-Za-z0-9_.+~%@/-]{1,512}")
HEX=re.compile(r"[0-9a-f]{64}")
FIELD=re.compile(rb"[A-Za-z0-9][A-Za-z0-9-]*")

class Refused(ValueError):
    def __init__(self,code,label=""):
        # Both identifiers originate from fixed local selections/categories.
        if not SAFE_LABEL.fullmatch(code) or (label and not SAFE_LABEL.fullmatch(label)):
            raise ValueError("Unconfirmed public dependency proof") from None
        self.code=code;self.label=label
        super().__init__(code+(":"+label if label else ""))

def require(ok,code,label=""):
    if not ok:raise Refused(code,label)

def deadline_check(deadline,label):
    # Positive acceptance fence, not a preemptive CPU/DNS wall guarantee.
    require(time.monotonic()<deadline,"HostedProofDeadline",label)

def sha(raw):return hashlib.sha256(raw).hexdigest()

def pin(raw):return {"bytes":len(raw),"sha256":sha(raw)}

def canonical(value):return (json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False)+"\n").encode("ascii")

def valid_rel(value):
    return isinstance(value,str) and SAFE_REL.fullmatch(value) is not None and not value.startswith("/") and str(PurePosixPath(value))==value and all(x not in ("",".","..") for x in value.split("/"))

def exact_pool(name):
    version,arch,component,source,_,_=PACKAGES[name]
    return f"pool/{component}/{source[0]}/{source}/{name}_{version.split(':')[-1]}_{arch}.deb"

def fixed_index_specs():
    return tuple(sorted({(pocket,component,index_arch) for _,arch,component,_,pockets,_ in PACKAGES.values()
        for pocket in pockets for index_arch in (("amd64","all") if arch=="all" else ("amd64",))}))

def keyring():
    raw=base64.b64decode(KEYRING_B64,validate=True)
    require(len(raw)==3607 and sha(raw)==KEYRING_SHA,"PinnedPublicKeyringMismatch")
    return raw

def field_value(row,key,label):
    raw=row.get(key.encode("ascii"))
    require(raw is not None and b"\n" not in raw,"MissingOrMultilineField",label)
    try:value=raw.decode("ascii")
    except UnicodeDecodeError:raise Refused("NonAsciiSelectedField",label) from None
    require(value==value.strip() and bool(value),"InvalidSelectedField",label)
    return value

def paragraphs(raw,limit,label):
    # Debian control paragraphs; preserve raw continuation boundaries and
    # reject ambiguity/duplicates, including case aliases, before use.
    require(isinstance(raw,bytes) and 0<len(raw)<=limit and b"\r" not in raw and b"\x00" not in raw,"InvalidControlBytes",label)
    row={};current=None;size=0
    for line in io.BytesIO(raw):
        require(len(line)<=MAX_LINE,"ControlLineLimit",label)
        line=line.removesuffix(b"\n")
        if not line:
            if row:yield row;row={};current=None;size=0
            continue
        size+=len(line)+1;require(size<=MAX_PARAGRAPH,"ControlParagraphLimit",label)
        if line.startswith((b" ",b"\t")):
            require(current is not None,"OrphanContinuation",label)
            row[current]+=b"\n"+line[1:]
        else:
            key,sep,value=line.partition(b":")
            require(bool(sep) and FIELD.fullmatch(key) and key.lower() not in row,"InvalidOrDuplicateField",label)
            current=key.lower();row[current]=value.lstrip(b" \t")
    if row:yield row

def one_paragraph(raw,limit,label):
    rows=iter(paragraphs(raw,limit,label));row=next(rows,None)
    require(row is not None and next(rows,None) is None,"ExpectedOneControlParagraph",label)
    return row

def signed_timestamp(status):
    # gpgv returns authoritative verified plaintext separately. Never parse
    # the ASCII-armored message itself as the trusted signed body.
    require(isinstance(status,bytes) and 0<len(status)<=MAX_STATUS,"InvalidSignatureStatus")
    try:lines=status.decode("ascii").splitlines()
    except UnicodeDecodeError:raise Refused("InvalidSignatureStatus") from None
    require(all(line.startswith("[GNUPG:] ") for line in lines),"InvalidSignatureStatus")
    rows=[line[9:].split() for line in lines]
    require(all(rows),"InvalidSignatureStatus")
    bad={"BADSIG","EXPSIG","EXPKEYSIG","REVKEYSIG","ERRSIG","NO_PUBKEY","NODATA","FAILURE","ERROR","BADARMOR","UNEXPECTED","KEYEXPIRED","SIGEXPIRED"}
    require(not any(r[0] in bad for r in rows),"SignatureRejected")
    valid=[r for r in rows if r[0]=="VALIDSIG"];good=[r for r in rows if r[0]=="GOODSIG"]
    require(len(valid)==len(good)==1 and sum(r[0]=="NEWSIG" for r in rows)<=1,"AmbiguousSignature")
    v=valid[0]
    require(len(v)==11 and v[1]==v[10]==FINGERPRINT and len(good[0])>=2 and good[0][1]==FINGERPRINT[-16:],"UnexpectedSigner")
    require(v[5]=="4" and v[6]=="0" and v[7]=="1" and v[8] in ("8","9","10") and v[9]=="01","UnexpectedSignatureAlgorithms")
    require(v[3].isdigit() and v[4].isdigit() and int(v[3])<=int(SNAPSHOT_TIME.timestamp())
            and (v[4]=="0" or int(v[4])>=int(SNAPSHOT_TIME.timestamp())),"SignatureTimeOutsideSnapshot")
    return int(v[3])

def date_field(row,key,label):
    try:value=parsedate_to_datetime(field_value(row,key,label))
    except (TypeError,ValueError,OverflowError):raise Refused("InvalidReleaseDate",label) from None
    require(value.tzinfo is not None,"InvalidReleaseDate",label)
    return value.astimezone(timezone.utc)

def release_rows(raw,pocket,signature_time):
    require(pocket in POCKETS,"UnexpectedPocket")
    row=one_paragraph(raw,MAX_RELEASE,pocket)
    require(field_value(row,"origin",pocket)=="Ubuntu" and field_value(row,"label",pocket)=="Ubuntu"
            and field_value(row,"suite",pocket)==pocket and field_value(row,"codename",pocket)=="noble","UnexpectedSignedRelease",pocket)
    date=date_field(row,"date",pocket)
    require(date<=SNAPSHOT_TIME and int(date.timestamp())<=signature_time,"ReleaseTimeOutsideSnapshot",pocket)
    valid_until=None
    if b"valid-until" in row:
        until=date_field(row,"valid-until",pocket)
        require(date<=SNAPSHOT_TIME<=until,"ReleaseValidityOutsideSnapshot",pocket)
        valid_until=until.isoformat()
    arches=field_value(row,"architectures",pocket).split()
    components=field_value(row,"components",pocket).split()
    require("amd64" in arches and "main" in components and "universe" in components,"UnexpectedReleaseCoverage",pocket)
    field=row.get(b"sha256")
    require(field is not None and field.startswith(b"\n"),"MissingReleaseSha256",pocket)
    hashes={}
    for line in field.split(b"\n")[1:]:
        parts=line.split()
        require(len(parts)==3 and len(hashes)<MAX_RELEASE_ROWS,"InvalidReleaseHashRow",pocket)
        try:h,n,path=(p.decode("ascii") for p in parts)
        except UnicodeDecodeError:raise Refused("InvalidReleaseHashRow",pocket) from None
        require(HEX.fullmatch(h) and n.isdigit() and len(n)<=12 and valid_rel(path) and path not in hashes,"InvalidReleaseHashRow",pocket)
        hashes[path]={"bytes":int(n),"sha256":h}
    return hashes,{"signatureTimestamp":signature_time,"date":date.isoformat(),"validUntil":valid_until,
        "historicalSnapshotOnly":True,"signedReleaseCurrentFreshnessQualified":False,"architectures":arches}

def exact_digest(raw,expected,limit,code,label):
    require(isinstance(raw,bytes) and isinstance(expected,dict) and set(expected)=={"bytes","sha256"} and
        type(expected["bytes"]) is int and 0<expected["bytes"]<=limit and HEX.fullmatch(expected["sha256"]) and
        len(raw)==expected["bytes"] and sha(raw)==expected["sha256"],code,label)

def decoded_index(raw,packed,unpacked,label,deadline):
    # Standalone XZ files permit concatenated complete streams and zero-byte
    # padding between or after them (XZ format v1.2.1 sections 2 and 2.2).
    # One LZMADecompressor handles exactly one stream. Never use a permissive
    # tail-ignoring decoder, another source/format, or a size/hash relaxation.
    deadline_check(deadline,label)
    exact_digest(raw,packed,MAX_INDEX_XZ,"CompressedIndexDigestMismatch",label)
    require(isinstance(unpacked,dict) and set(unpacked)=={"bytes","sha256"}
            and type(unpacked["bytes"]) is int and 0<unpacked["bytes"]<=MAX_INDEX
            and isinstance(unpacked["sha256"],str) and HEX.fullmatch(unpacked["sha256"]),"IndexUncompressedLimit",label)
    require(len(raw)%4==0,"IndexXzAlignmentRefused",label)
    deadline_check(deadline,label)
    out=bytearray();position=0;streams=0;padding_bytes=0
    try:
        while position<len(raw):
            deadline_check(deadline,label)
            require(streams<MAX_XZ_STREAMS,"IndexXzStreamLimit",label)
            start=position
            require(position%4==0 and raw.startswith(XZ_MAGIC,position),"IndexXzStreamHeaderRefused",label)
            d=lzma.LZMADecompressor(format=lzma.FORMAT_XZ,memlimit=XZ_DECODER_MEMORY)
            while not d.eof:
                deadline_check(deadline,label)
                if d.needs_input:
                    require(position<len(raw),"IndexXzIncompleteStream",label)
                    next_position=min(len(raw),position+XZ_CHUNK)
                    chunk=raw[position:next_position];position=next_position
                else:chunk=b""
                remaining=unpacked["bytes"]-len(out)
                piece=d.decompress(chunk,max_length=min(XZ_CHUNK,remaining+1))
                require(len(piece)<=remaining,"IndexXzExpandedBeyondSignedLength",label)
                out.extend(piece)
                deadline_check(deadline,label)
                if not chunk and not piece and not d.needs_input and not d.eof:
                    raise Refused("IndexXzDecoderNoProgress",label)
            unused=d.unused_data
            require(len(unused)<=position-start and raw[position-len(unused):position]==unused,"IndexXzUnusedInputMismatch",label)
            position-=len(unused)
            require(position>start and (position-start)%4==0
                    and d.check in (lzma.CHECK_NONE,lzma.CHECK_CRC32,lzma.CHECK_CRC64,lzma.CHECK_SHA256)
                    and lzma.is_check_supported(d.check),"IndexXzStreamEndRefused",label)
            streams+=1;del d
            # The next stream must begin on a four-byte boundary. Only actual
            # zero padding is legal, including terminal padding after EOF.
            pad_end=XZ_PADDING.match(raw,position).end()
            pad_size=pad_end-position
            require(pad_size%4==0,"IndexXzPaddingRefused",label)
            position=pad_end;padding_bytes+=pad_size
            deadline_check(deadline,label)
    except lzma.LZMAError:raise Refused("IndexCompressionRefused",label) from None
    require(streams>0 and position==len(raw),"IndexXzIncompleteStream",label)
    decoded=bytes(out)
    exact_digest(decoded,unpacked,MAX_INDEX,"UncompressedIndexDigestMismatch",label)
    deadline_check(deadline,label)
    return decoded,{"xzStreams":streams,"xzPaddingBytes":padding_bytes}

def projected_index_rows(raw,label,deadline,stats):
    """Read only required simple fields, preserving full stanza structure.

    The caller has authenticated the exact full decoded index. Debian control
    values in unneeded fields have no useful generic physical-line cap; scan
    their offsets without making value copies. Retain every normalized field
    name for duplicate detection; the prior per-line/paragraph resource bounds
    apply to selected lines and projected structural/retained bytes. The
    signed whole-index byte budget and shared deadline also bound this scan.
    This is not a general semantic validator of unused field values.
    """
    deadline_check(deadline,label)
    require(isinstance(raw,bytes) and 0<len(raw)<=MAX_INDEX
            and b"\r" not in raw and b"\x00" not in raw,"InvalidControlBytes",label)
    deadline_check(deadline,label)
    required={b"package",b"version",b"architecture",b"filename",b"size",b"sha256"}
    row={};seen=set();current=None;projected=0;position=0;length=len(raw)
    while position<length:
        deadline_check(deadline,label)
        start=position;end=raw.find(b"\n",start)
        if end<0:end=length;position=length
        else:position=end+1
        line_bytes=position-start
        deadline_check(deadline,label)
        if start==end:
            if seen:
                stats["stanzas"]+=1
                yield row
                row={};seen=set();current=None;projected=0
            continue
        if raw[start] in (32,9):
            require(current is not None,"OrphanContinuation",label)
            require(current not in required,"MultilineSelectedIndexField",label)
            # Only a continuation boundary, never its unused body, is held.
            projected+=1
        else:
            # Bound the name scan/copy even when the ignored value is huge.
            colon=raw.find(b":",start,min(end,start+MAX_LINE))
            require(colon>=start,"InvalidOrDuplicateField",label)
            key=raw[start:colon]
            require(FIELD.fullmatch(key) and key.lower() not in seen,"InvalidOrDuplicateField",label)
            current=key.lower();seen.add(current)
            if current in required:
                require(line_bytes<=MAX_LINE,"SelectedIndexLineLimit",label)
                row[current]=raw[colon+1:end].lstrip(b" \t")
                projected+=line_bytes
            else:
                projected+=len(key)+2
        require(projected<=MAX_PARAGRAPH,"ProjectedIndexParagraphLimit",label)
        if current not in required and line_bytes>MAX_LINE:
            stats["ignoredLongLines"]+=1
            stats["largestIgnoredLongLineBytes"]=max(stats["largestIgnoredLongLineBytes"],line_bytes)
        deadline_check(deadline,label)
    if seen:
        stats["stanzas"]+=1
        yield row
    deadline_check(deadline,label)

def index_candidates(raw,pocket,component,index_arch,deadline):
    label=f"{pocket}.{component}.{index_arch}"
    require((pocket,component,index_arch) in fixed_index_specs(),"UnexpectedIndexSelection",label)
    selected={};stats={"stanzas":0,"ignoredLongLines":0,"largestIgnoredLongLineBytes":0}
    for row in projected_index_rows(raw,label,deadline,stats):
        name=field_value(row,"package",label);entry=PACKAGES.get(name)
        if entry is None:continue
        version,arch,wanted_component,_,pockets,_=entry
        if pocket not in pockets or component!=wanted_component or (index_arch=="all" and arch!="all"):continue
        if field_value(row,"version",name)!=version or field_value(row,"architecture",name)!=arch:continue
        filename=field_value(row,"filename",name)
        size=field_value(row,"size",name);digest=field_value(row,"sha256",name)
        require(filename==exact_pool(name) and valid_rel(filename),"UnexpectedSignedPackagePath",name)
        require(size.isdigit() and len(size)<=10 and 0<int(size)<=MAX_DEB and HEX.fullmatch(digest),"InvalidSignedPackagePin",name)
        require(name not in selected,"DuplicateExactPackageIndexRow",name)
        selected[name]={"path":filename,"bytes":int(size),"sha256":digest}
        deadline_check(deadline,label)
    deadline_check(deadline,label)
    return selected,stats

def reconcile_candidates(indexes):
    result={}
    for name in PACKAGES:
        matches=[(label,rows[name]) for label,rows in indexes.items() if name in rows]
        require(bool(matches),"ExactPackageVersionNotInSelectedAuthenticatedIndexes",name)
        first=matches[0][1]
        require(all(row==first for _,row in matches),"ConflictingExactPackagePins",name)
        result[name]={"pin":first,"authenticatedIndexes":[label for label,_ in matches]}
    return result

def tar_name(value,label):
    require(isinstance(value,str) and len(value)<=1024 and "\\" not in value and not any(ord(c)<32 or ord(c)>126 for c in value),"InvalidDebTarName",label)
    # Ordinary Debian directory entries may start ./ and end /.
    name=value.removeprefix("./").removesuffix("/")
    if value in (".","./"):return ""
    require(name and not name.startswith("/") and str(PurePosixPath(name))==name
            and all(part not in (".","..","") for part in name.split("/")),"InvalidDebTarName",label)
    return name

def selected_tar_members(raw,selected,limit,label):
    """Authenticated archive data only. No filesystem extraction or code."""
    require(isinstance(raw,bytes) and 0<len(raw)<=limit and len(raw)%512==0,"InvalidDebTarBytes",label)
    rows={};count=0;last_end=0
    try:
        with tarfile.open(fileobj=io.BytesIO(raw),mode="r:") as archive:
            for member in archive:
                count+=1;require(count<=MAX_TAR_MEMBERS,"DebTarMemberLimit",label)
                name=tar_name(member.name,label)
                require(member.offset>=last_end and member.offset_data>=member.offset+512
                        and 0<=member.size<=limit,"InvalidDebTarMemberExtent",label)
                last_end=member.offset_data+((member.size+511)//512)*512
                require(last_end<=len(raw),"InvalidDebTarMemberExtent",label)
                if name not in selected:continue
                require(name not in rows and member.type in (tarfile.REGTYPE,tarfile.AREGTYPE)
                        and 0<member.size<=MAX_MEMBER and not member.sparse and not member.pax_headers,"InvalidSelectedDebMember",label)
                stream=archive.extractfile(member)
                require(stream is not None,"InvalidSelectedDebMember",label)
                with stream:body=stream.read(member.size+1)
                require(len(body)==member.size,"InvalidSelectedDebMember",label)
                rows[name]={"body":body,"mode":member.mode,"uid":member.uid,"gid":member.gid}
    except (tarfile.TarError,OSError,ValueError) as error:
        if isinstance(error,Refused):raise
        raise Refused("InvalidDebTar",label) from None
    require(set(rows)==set(selected),"SelectedDebMemberMissing",label)
    require(len(raw)-last_end>=1024 and not any(raw[last_end:]),"InvalidDebTarEnd",label)
    return rows

def verify_package_tars(name,control,data):
    version,arch,_,_,_,members=PACKAGES[name]
    ctl=selected_tar_members(control,{"control"},MAX_CONTROL_TAR,name)["control"]["body"]
    row=one_paragraph(ctl,MAX_CONTROL_TAR,name)
    require((field_value(row,"package",name),field_value(row,"version",name),field_value(row,"architecture",name))==(name,version,arch),"DebControlIdentityMismatch",name)
    selected=selected_tar_members(data,set(members),MAX_DATA_TAR,name)
    output={}
    for path,(size,digest) in members.items():
        meta=selected[path];body=meta.pop("body")
        require(len(body)==size and sha(body)==digest,"PriorPublicBodySampleMismatch",name+"."+path.rsplit("/",1)[-1])
        output["/"+path]={**meta,**pin(body),"retainedPriorSampleByteMatch":True}
    return output

class FixedDownload:
    """One fixed official HTTPS snapshot; no redirect, alternate host or retry."""
    def __init__(self,deadline):
        self.deadline=deadline;self.total=0;self.used=set()
    def get(self,path,limit,label,expected=None):
        require(valid_rel(path) and path not in self.used and 0<limit<=MAX_INDEX_XZ,"UnexpectedDownloadSelection",label)
        remaining=self.deadline-time.monotonic();require(remaining>0,"HostedProofDeadline",label)
        self.used.add(path)
        conn=http.client.HTTPSConnection(HOST,timeout=min(15,remaining),context=ssl.create_default_context())
        try:
            conn.request("GET",BASE+path,headers={"Accept-Encoding":"identity","User-Agent":"intelliman-public-dependency-evidence/1"})
            response=conn.getresponse()
            require(response.status==200,"OfficialSnapshotHttp"+str(response.status),label)
            require(response.getheader("Content-Encoding") in (None,"identity"),"UnexpectedContentEncoding",label)
            length=response.getheader("Content-Length")
            if length is not None:
                require(length.isdigit() and len(length)<=12 and 0<int(length)<=limit,"OfficialSnapshotLengthRefused",label)
                if expected is not None:require(int(length)==expected,"OfficialSnapshotLengthMismatch",label)
            out=bytearray()
            while True:
                require(time.monotonic()<self.deadline,"HostedProofDeadline",label)
                chunk=response.read(min(64*1024,limit-len(out)+1))
                if not chunk:break
                self.total+=len(chunk);out.extend(chunk)
                require(len(out)<=limit and self.total<=MAX_TOTAL_DOWNLOAD,"OfficialSnapshotByteBudget",label)
            require(0<len(out)<=limit and (length is None or len(out)==int(length)) and (expected is None or len(out)==expected),"OfficialSnapshotLengthMismatch",label)
            deadline_check(self.deadline,label)
            return bytes(out)
        except (OSError,http.client.HTTPException,ssl.SSLError) as exc:
            raise Refused("OfficialSnapshotTransportUnconfirmed",label) from None
        finally:conn.close()

def bounded_file(path,limit,label):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    try:
        before=os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and before.st_nlink==1 and before.st_uid==os.geteuid()
                and 0<before.st_size<=limit,"ProducedFileUnqualified",label)
        with os.fdopen(fd,"rb",closefd=False) as stream:raw=stream.read(limit+1)
        after=os.fstat(fd);named=os.stat(path,follow_symlinks=False)
        def ident(v):return (v.st_dev,v.st_ino,v.st_mode,v.st_uid,v.st_nlink,v.st_size,v.st_mtime_ns,v.st_ctime_ns)
        require(ident(before)==ident(after)==ident(named) and len(raw)==before.st_size,"ProducedFileChanged",label)
        return raw
    finally:os.close(fd)

def owned_command(argv,directory,max_output,deadline,label):
    """One fixed ordinary public-data parser with finite file capture, no shell."""
    remaining=deadline-time.monotonic();require(remaining>0,"HostedProofDeadline",label)
    def limit():
        resource.setrlimit(resource.RLIMIT_FSIZE,(max_output,max_output))
    env={"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C","HOME":str(directory),"GNUPGHOME":str(directory/"gpg-home")}
    with tempfile.TemporaryFile(dir=directory) as output:
        child=subprocess.Popen(argv,cwd=directory,env=env,stdin=subprocess.DEVNULL,stdout=output,
            stderr=subprocess.DEVNULL,start_new_session=True,preexec_fn=limit)
        try:code=child.wait(timeout=min(30,remaining))
        except (subprocess.TimeoutExpired,OSError) as error:
            # Only the returned owned child session, never an unknown PID or
            # another process group. No retry or acceptance after uncertainty.
            try:
                if child.poll() is None:
                    require(os.getpgid(child.pid)==child.pid,"PublicParserClosureUnconfirmed",label)
                    os.killpg(child.pid,signal.SIGKILL)
                child.wait(timeout=2)
            except (OSError,subprocess.SubprocessError):
                raise Refused("PublicParserClosureUnconfirmed",label) from None
            reason="PublicParserTimeout" if isinstance(error,subprocess.TimeoutExpired) else "PublicParserWaitUnconfirmed"
            raise Refused(reason,label) from None
        require(code==0 and time.monotonic()<deadline,"PublicParserRefused",label)
        require(0<os.fstat(output.fileno()).st_size<=max_output,"PublicParserOutputLimit",label)
        output.seek(0);raw=output.read(max_output+1)
        require(0<len(raw)<=max_output,"PublicParserOutputLimit",label)
        deadline_check(deadline,label)
        return raw

def write_new(path,raw):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    with os.fdopen(fd,"wb") as stream:stream.write(raw)

def verify_release(raw,work,pocket,deadline):
    deadline_check(deadline,pocket)
    signed=work/(pocket+".InRelease");clear=work/(pocket+".Release")
    key=work/"ubuntu-archive-keyring.gpg"
    require(pin(bounded_file(key,3607,pocket))=={"bytes":3607,"sha256":KEYRING_SHA},"PinnedPublicKeyringMismatch",pocket)
    write_new(signed,raw)
    require(not clear.exists() and not clear.is_symlink(),"UnexpectedPreparedReleaseOutput",pocket)
    status=owned_command(("/usr/bin/gpgv","--homedir",str(work/"gpg-home"),"--keyring",str(work/"ubuntu-archive-keyring.gpg"),
        "--status-fd","1","--output",str(clear),str(signed)),work,MAX_RELEASE,deadline,pocket)
    # gpgv output status and clear body are separately bounded.
    when=signed_timestamp(status)
    deadline_check(deadline,pocket)
    require(pin(bounded_file(signed,MAX_RELEASE,pocket))==pin(raw)
            and pin(bounded_file(key,3607,pocket))=={"bytes":3607,"sha256":KEYRING_SHA},"SignedReleaseChangedDuringVerification",pocket)
    clear_body=bounded_file(clear,MAX_RELEASE,pocket)
    deadline_check(deadline,pocket)
    result=release_rows(clear_body,pocket,when)
    deadline_check(deadline,pocket)
    return result

def verify_deb(raw,work,name,expected,deadline):
    deadline_check(deadline,name)
    exact_digest(raw,{"bytes":expected["bytes"],"sha256":expected["sha256"]},MAX_DEB,"DebDigestMismatch",name)
    path=work/(name+".deb");write_new(path,raw)
    # Ordinary dpkg-deb tar-stream readers only. Neither extracts onto the
    # filesystem nor runs the package maintainer scripts or any member.
    control=owned_command(("/usr/bin/dpkg-deb","--ctrl-tarfile",str(path)),work,MAX_CONTROL_TAR,deadline,name)
    data=owned_command(("/usr/bin/dpkg-deb","--fsys-tarfile",str(path)),work,MAX_DATA_TAR,deadline,name)
    deadline_check(deadline,name)
    require(pin(bounded_file(path,MAX_DEB,name))=={"bytes":expected["bytes"],"sha256":expected["sha256"]},"DebChangedDuringVerification",name)
    deadline_check(deadline,name)
    result=verify_package_tars(name,control,data)
    deadline_check(deadline,name)
    return result

def artifact_names():
    required={"ubuntu-archive-keyring.gpg",*(p+".InRelease" for p in POCKETS),*(n+".deb" for n in PACKAGES),
        *(f"{p}.{c}.{a}.Packages.xz" for p,c,a in fixed_index_specs() if a=="amd64")}
    optional={f"{p}.{c}.{a}.Packages.xz" for p,c,a in fixed_index_specs() if a=="all"}
    return required,optional

def artifact_epoch(value):
    return (value.st_dev,value.st_ino,value.st_mode,value.st_uid,value.st_gid,value.st_nlink,
            value.st_size,value.st_mtime_ns,value.st_ctime_ns)

class HeldSuppliedArtifact:
    """One selected nofollow directory and all selected leaf identities held.

    All actual public-body selections are the previously fixed artifact names.
    This is sampled attachment and byte custody, not an atomic same-UID boundary.
    """
    def __init__(self,directory,stack,deadline):
        self.directory=Path(directory);self.stack=stack;self.deadline=deadline
        deadline_check(deadline,"supplied-root")
        require(self.directory.is_absolute(),"SuppliedArtifactRootUnqualified")
        before=self.directory.lstat()
        require(stat.S_ISDIR(before.st_mode)
                and before.st_uid==os.geteuid() and not before.st_mode&0o022,"SuppliedArtifactRootUnqualified")
        self.fd=os.open(self.directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
        self.stack.callback(os.close,self.fd)
        self.identity=artifact_epoch(before);self.device=before.st_dev
        needed,optional=artifact_names();self.allowed=needed|optional|{"receipt.json"}
        self.leaves={}
        self.root_fence()
    def root_fence(self):
        deadline_check(self.deadline,"supplied-root")
        require(artifact_epoch(os.fstat(self.fd))==self.identity
                ==artifact_epoch(self.directory.lstat()),"SuppliedArtifactRootChanged")
    def membership(self,expected):
        self.root_fence();require(expected<=self.allowed,"InvalidSuppliedArtifactMembership")
        names=set()
        os.lseek(self.fd,0,os.SEEK_SET)
        with os.scandir(self.fd) as entries:
            for entry in entries:
                require(len(names)<len(expected) and entry.name in expected and entry.name not in names,"InvalidSuppliedArtifactMembership")
                names.add(entry.name)
        require(names==expected,"InvalidSuppliedArtifactMembership")
        self.root_fence()
    def leaf_fence(self,name):
        fd,ident=self.leaves[name]
        require(artifact_epoch(os.fstat(fd))==ident
                ==artifact_epoch(os.stat(name,dir_fd=self.fd,follow_symlinks=False)),"SuppliedArtifactMemberChanged",name)
    def read(self,name,limit,label):
        deadline_check(self.deadline,label);self.root_fence()
        require(name in self.allowed and type(limit) is int and 0<limit<=MAX_INDEX_XZ,"UnexpectedSuppliedArtifactSelection",label)
        if name not in self.leaves:
            named=os.stat(name,dir_fd=self.fd,follow_symlinks=False)
            require(stat.S_ISREG(named.st_mode) and named.st_dev==self.device and named.st_uid==os.geteuid()
                    and named.st_nlink==1 and not named.st_mode&0o7022 and 0<named.st_size<=limit,"SuppliedArtifactMemberUnqualified",name)
            fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=self.fd)
            self.stack.callback(os.close,fd)
            self.leaves[name]=(fd,artifact_epoch(named))
        fd,ident=self.leaves[name]
        self.leaf_fence(name)
        before=os.fstat(fd)
        require(0<before.st_size<=limit,"SuppliedArtifactMemberUnqualified",name)
        os.lseek(fd,0,os.SEEK_SET)
        with os.fdopen(fd,"rb",closefd=False) as stream:raw=stream.read(limit+1)
        require(len(raw)==before.st_size,"SuppliedArtifactMemberChanged",name)
        self.leaf_fence(name);self.root_fence();deadline_check(self.deadline,label)
        return raw
    def final(self,expected):
        self.membership(expected)
        require(set(self.leaves)==expected,"IncompleteSuppliedArtifactLeafCustody")
        for name in sorted(expected):self.leaf_fence(name)
        self.root_fence();deadline_check(self.deadline,"supplied-final")

class SuppliedPublicArchive:
    """Read only the fixed public artifact files already supplied by a reviewer.

    No network use or search for other files. The native association and original
    actual acquisition still need independent evidence; this repeats the same
    cryptographic/pinned parser and selected member comparison over supplied bytes.
    """
    def __init__(self,artifact,deadline):
        require(type(artifact) is HeldSuppliedArtifact and artifact.deadline==deadline,"SuppliedArtifactRootUnqualified")
        self.artifact=artifact;self.deadline=deadline;self.total=0;self.used=set()
        self.names={"dists/"+p+"/InRelease":p+".InRelease" for p in POCKETS}
        self.names.update({f"dists/{p}/{c}/binary-{a}/Packages.xz":f"{p}.{c}.{a}.Packages.xz" for p,c,a in fixed_index_specs()})
        self.names.update({exact_pool(n):n+".deb" for n in PACKAGES})
    def get(self,path,limit,label,expected=None):
        deadline_check(self.deadline,label)
        require(path in self.names and path not in self.used,"UnexpectedSuppliedArtifactSelection",label)
        self.used.add(path);raw=self.artifact.read(self.names[path],limit,label)
        self.total+=len(raw)
        require(self.total<=MAX_TOTAL_DOWNLOAD and (expected is None or len(raw)==expected),"SuppliedArtifactByteBudget",label)
        deadline_check(self.deadline,label)
        return raw

def acquire(work,output,source,run,*,supplied_artifact=None,deadline=None):
    deadline=time.monotonic()+PROOF_SECONDS if deadline is None else deadline
    deadline_check(deadline,"acquire-start")
    download=FixedDownload(deadline) if supplied_artifact is None else SuppliedPublicArchive(supplied_artifact,deadline)
    work.mkdir(mode=0o700);(work/"gpg-home").mkdir(mode=0o700)
    output.mkdir(mode=0o700)
    manifests={}
    def retain(name,raw):
        deadline_check(deadline,"retain")
        require(SAFE_LABEL.fullmatch(name) and name not in manifests,"UnexpectedArtifactMember")
        write_new(output/name,raw);manifests[name]=pin(raw)
        require(pin(bounded_file(output/name,len(raw),name))==manifests[name],"PublicArtifactMemberChanged",name)
        deadline_check(deadline,"retain")
    public=keyring();write_new(work/"ubuntu-archive-keyring.gpg",public);retain("ubuntu-archive-keyring.gpg",public)
    releases={};release_receipts={}
    for pocket in POCKETS:
        deadline_check(deadline,pocket)
        raw=download.get("dists/"+pocket+"/InRelease",MAX_RELEASE,pocket)
        deadline_check(deadline,pocket)
        releases[pocket],release_receipts[pocket]=verify_release(raw,work,pocket,deadline)
        deadline_check(deadline,pocket)
        retain(pocket+".InRelease",raw)
    indexes={};index_receipts={}
    for pocket,component,arch in fixed_index_specs():
        label=f"{pocket}.{component}.{arch}";base=f"{component}/binary-{arch}/Packages"
        deadline_check(deadline,label)
        table=releases[pocket]
        if arch=="all" and base not in table and base+".xz" not in table:
            index_receipts[label]={"observation":"SeparateAllIndexNotInSignedRelease"};continue
        require(base in table and base+".xz" in table,"SelectedIndexMissingFromSignedRelease",label)
        packed=table[base+".xz"];unpacked=table[base]
        require(0<packed["bytes"]<=MAX_INDEX_XZ and 0<unpacked["bytes"]<=MAX_INDEX,"SignedIndexByteBudget",label)
        raw=download.get("dists/"+pocket+"/"+base+".xz",packed["bytes"],label,packed["bytes"])
        deadline_check(deadline,label)
        decoded,xz_shape=decoded_index(raw,packed,unpacked,label,deadline)
        deadline_check(deadline,label)
        indexes[label],projection=index_candidates(decoded,pocket,component,arch,deadline)
        deadline_check(deadline,label)
        retain(label+".Packages.xz",raw)
        index_receipts[label]={"signedCompressedPin":packed,"signedUncompressedPin":unpacked,
            "xzFormat":xz_shape,"indexProjection":projection,"selectedExactPackages":sorted(indexes[label])}
        del decoded
    deadline_check(deadline,"index-reconciliation")
    selected=reconcile_candidates(indexes);members={}
    deadline_check(deadline,"index-reconciliation")
    for name,value in selected.items():
        deadline_check(deadline,name)
        expected=value["pin"]
        raw=download.get(expected["path"],expected["bytes"],name,expected["bytes"])
        deadline_check(deadline,name)
        members[name]=verify_deb(raw,work,name,expected,deadline)
        deadline_check(deadline,name)
        retain(name+".deb",raw)
    receipt={"schema":1,"scope":"PublicSignedUbuntuSnapshotPackageMemberEvidenceOnly","source":source,
        "nativeRun":run,"snapshot":SNAPSHOT,"signerFingerprint":FINGERPRINT,"keyringSha256":KEYRING_SHA,
        "priorCohortSha256":COHORT_SHA,"priorPublicFileBodySampleSha256":BODY_SAMPLE_SHA,
        "releaseEvidence":release_receipts,"indexEvidence":index_receipts,"packageEvidence":selected,
        "selectedArchiveMembers":members,"publicArtifactMembers":manifests,"publicArchiveInputBytes":download.total,
        "allNineRetainedPriorSampleBytesMatch":sum(len(v) for v in members.values())==9,
        "currentTargetBodyOrMetadataObserved":False,"currentAptFreshnessQualified":False,
        "actualRegisteredEngineOrPolicyQualified":False,"actualPackageInstallOrExecution":False,
        "actualRuntimeOrActivation":False}
    require(receipt["allNineRetainedPriorSampleBytesMatch"],"IncompletePriorSampleByteMatch")
    deadline_check(deadline,"artifact-receipt")
    receipt_bytes=canonical(receipt)
    write_new(output/"receipt.json",receipt_bytes)
    # Only our own newly-created public output directory. Bounded exact member
    # names and bytes before upload; not atomic against another same-UID process.
    expected_names={*manifests,"receipt.json"};actual_names=set()
    with os.scandir(output) as entries:
        for entry in entries:
            require(len(actual_names)<len(expected_names) and entry.name in expected_names
                    and entry.name not in actual_names,"UnexpectedPublicArtifactMember")
            actual_names.add(entry.name)
    require(actual_names==expected_names,"IncompletePublicArtifactMembership")
    deadline_check(deadline,"artifact-membership")
    for name,value in manifests.items():
        deadline_check(deadline,name)
        require(pin(bounded_file(output/name,value["bytes"],name))==value,"PublicArtifactMemberChanged",name)
        deadline_check(deadline,name)
    deadline_check(deadline,"artifact-receipt-final")
    require(bounded_file(output/"receipt.json",len(receipt_bytes),"receipt.json")==receipt_bytes,"PublicArtifactReceiptChanged")
    deadline_check(deadline,"artifact-final")
    return receipt

def unique(pairs):
    result={}
    for name,value in pairs:
        require(name not in result,"DuplicateSuppliedReceiptField")
        result[name]=value
    return result

def verify_supplied_public_artifact(directory,source,run):
    """Independent supplied-only verification; not another hosted request.

    The expected source/run must come from independent native metadata, not
    from the artifact alone. The ordinary parser tools operate on authenticated
    public files inside a new local temporary directory; no cache or host lookup.
    """
    require(isinstance(source,str) and re.fullmatch(r"[0-9a-f]{40}",source)
            and type(run) is int and 0<run<10**15,"InvalidSuppliedNativeAssociation")
    deadline=time.monotonic()+PROOF_SECONDS
    with ExitStack() as stack:
        artifact=HeldSuppliedArtifact(directory,stack,deadline)
        raw_receipt=artifact.read("receipt.json",MAX_RELEASE,"receipt.json")
        try:previous=json.loads(raw_receipt,object_pairs_hook=unique)
        except (UnicodeDecodeError,json.JSONDecodeError):raise Refused("InvalidSuppliedReceipt") from None
        require(isinstance(previous,dict) and raw_receipt==canonical(previous)
                and previous.get("source")==source and previous.get("nativeRun")==run,"InvalidSuppliedNativeAssociation")
        supplied=previous.get("publicArtifactMembers")
        required,optional=artifact_names()
        require(isinstance(supplied,dict) and required<=set(supplied)<=required|optional,"InvalidSuppliedArtifactMembership")
        expected_names={*supplied,"receipt.json"}
        artifact.membership(expected_names)
        require(pin(artifact.read("ubuntu-archive-keyring.gpg",3607,"keyring"))=={"bytes":3607,"sha256":KEYRING_SHA},"PinnedPublicKeyringMismatch")
        deadline_check(deadline,"supplied-reverify")
        with tempfile.TemporaryDirectory(prefix="intelliman-supplied-public-proof-") as temp:
            path=Path(temp);output=path/"output"
            result=acquire(path/"work",output,source,run,supplied_artifact=artifact,deadline=deadline)
            require(canonical(result)==raw_receipt,"SuppliedPublicArtifactReceiptMismatch")
        deadline_check(deadline,"supplied-reverify")
        # Same held named directory and each selected leaf across both passes.
        # Exact file bytes and final all-name/epoch samples are not atomic.
        for name,value in supplied.items():
            deadline_check(deadline,name)
            require(isinstance(value,dict) and set(value)=={"bytes","sha256"}
                    and type(value["bytes"]) is int and 0<value["bytes"]<=MAX_INDEX_XZ
                    and pin(artifact.read(name,value["bytes"],name))==value,"SuppliedPublicArtifactMemberMismatch",name)
        require(artifact.read("receipt.json",MAX_RELEASE,"receipt.json")==raw_receipt,"SuppliedPublicArtifactReceiptMismatch")
        artifact.final(expected_names)
    deadline_check(deadline,"supplied-final-close")
    return {"suppliedPublicArchiveEvidenceMatches":True,"source":source,"nativeRun":run,
            "actualNativeAcquisitionIndependentlyProvenByThisFunction":False,"actualCurrentHostBytesOrRuntimeQualified":False}

def main():
    try:
        require(sys.argv[1:]==["--hosted-public-proof"] and os.environ.get("EDGE_RUNNER")=="github-hosted"
            and os.environ.get("GITHUB_REPOSITORY")=="niobium-nz/intelliman"
            and os.environ.get("GITHUB_EVENT_NAME")=="workflow_dispatch"
            and os.environ.get("GITHUB_REF")=="refs/heads/main" and os.environ.get("GITHUB_REF_PROTECTED")=="true"
            and os.environ.get("GITHUB_RUN_ATTEMPT")=="1"
            and sys.platform=="linux" and os.uname().machine=="x86_64" and os.getuid()==os.geteuid()!=0,"HostedPublicProofAdmissionRefused")
        source=os.environ.get("GITHUB_SHA","");run=os.environ.get("GITHUB_RUN_ID","")
        require(re.fullmatch(r"[0-9a-f]{40}",source) and re.fullmatch(r"[1-9][0-9]{0,14}",run),"InvalidHostedSourceIdentity")
        root=Path(os.environ["RUNNER_TEMP"]);meta=root.lstat()
        require(root.is_absolute() and stat.S_ISDIR(meta.st_mode) and meta.st_uid==os.geteuid()
                and not meta.st_mode&0o022,"InvalidRunnerTemporaryRoot")
        os.umask(0o077)
        deadline=time.monotonic()+PROOF_SECONDS
        with tempfile.TemporaryDirectory(prefix="independent-monitor-public-proof-",dir=root) as temporary:
            receipt=acquire(Path(temporary)/"work",root/"intelliman-public-dependency-provenance",source,int(run),deadline=deadline)
        deadline_check(deadline,"hosted-final-close")
    except Refused as error:
        print(canonical({"status":"Refused","reason":error.code,"selection":error.label,"actualTargetOrInstall":False}).decode("ascii"),end="")
        return 2
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError):
        print(canonical({"status":"Refused","reason":"PublicProofUnconfirmed","actualTargetOrInstall":False}).decode("ascii"),end="")
        return 2
    print(canonical({"status":"PublicSignedArchivePriorSampleByteMatch","source":receipt["source"],"nativeRun":receipt["nativeRun"],
        "snapshot":SNAPSHOT,"packageCount":6,"memberCount":9,"actualTargetOrInstall":False}).decode("ascii"),end="")
    return 0

if __name__=="__main__":raise SystemExit(main())
