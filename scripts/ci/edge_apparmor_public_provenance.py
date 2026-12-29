"""Fixed AppArmor-only extension of the checked independent TEST public proof.

Only the exact historical official Ubuntu Release, index and package already
selected by the prior signed native proof and the later ordinary candidate DB
observation. Match two recorded stock-designated file samples, never infer
loaded/effective host policy or task confinement, install or execute a package.
The original six-package/nine-file proof remains unchanged and independently
replayable from its exact origin; do not reacquire those six packages here.
"""
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
import types

# Load only exact bytes of the already independently reviewed protected-source
# parser, even under isolated Python; no ambient import path or runtime patch.
BASE_HELPER_BYTES=50774
BASE_HELPER_SHA="b98cacf4be320053ff002e2d0fd1d9ff79d022cedccd578cb99dc941fa6a115f"
BASE_HELPER_BLOB="f891580b0aad146540e1bb79a2ac1c6dc189d045"

def base_helper():
    path=Path(__file__).absolute().with_name("edge_public_dependency_provenance.py")
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    def epoch(v):return (v.st_dev,v.st_ino,v.st_mode,v.st_uid,v.st_gid,v.st_nlink,v.st_size,v.st_ctime_ns,v.st_mtime_ns)
    try:
        before=os.fstat(fd)
        if not (stat.S_ISREG(before.st_mode) and before.st_nlink==1 and before.st_size==BASE_HELPER_BYTES and not before.st_mode&0o022):
            raise ValueError("Exact public archive verifier source unqualified")
        with os.fdopen(fd,"rb",closefd=False) as stream:raw=stream.read(BASE_HELPER_BYTES+1)
        if (epoch(before)!=epoch(os.fstat(fd)) or epoch(before)!=epoch(path.lstat()) or len(raw)!=BASE_HELPER_BYTES
                or hashlib.sha256(raw).hexdigest()!=BASE_HELPER_SHA
                or hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()!=BASE_HELPER_BLOB):
            raise ValueError("Exact public archive verifier source unqualified")
    finally:os.close(fd)
    module=types.ModuleType("checked_public_dependency_provenance")
    exec(compile(raw,str(path),"exec"),module.__dict__)
    return module

b=base_helper()
POCKET="noble-updates"
ARCHIVE_INDEX="main/binary-amd64/Packages"
INDEX_LABEL="noble-updates.main.amd64"
PACKAGE="apparmor"
VERSION="4.0.1really4.0.1-0ubuntu0.24.04.9"
ARCH="amd64"
PACKAGE_PATH="pool/main/a/apparmor/apparmor_4.0.1really4.0.1-0ubuntu0.24.04.9_amd64.deb"
RELEASE_PIN={"bytes":126125,"sha256":"37dd7b3d9bcedd2f0c953afdba158824ca607da9170b170f83ed28fd5bc3d747"}
INDEX_XZ_PIN={"bytes":1596748,"sha256":"8cbb15e61891bd59000e73befd1433fa6827b2b0db2589d348f5933745dc18b6"}
INDEX_PIN={"bytes":8624797,"sha256":"bd674d25c07034eb667ed89e291bdf614187147f7c252a4b39002c42adb5d631"}
INDEX_PROJECTION={"stanzas":8006,"ignoredLongLines":0,"largestIgnoredLongLineBytes":0}
PACKAGE_PIN={"bytes":639878,"sha256":"59af23f557d666039708ec176aa056d2fd85125dabd452accf6d86f5c608fb74"}
PRIOR_SOURCE="5a0b9e74873913d22a54b7ffcc06686a1b6829bb"
PRIOR_RUN=52508670923
PRIOR_SIGNED_RECEIPT_SHA="8dc83e227bf455a2a084bc280ed9e46a3015de3c1fbbbec5d29acfa3b9f139b0"
CANDIDATE_OBSERVATION_SHA="890c30bd6a2de6220c78c2239de74d91ada3e77b5e8a350de9578b6e942e443e"
# From exact independently retained ordinary stock-designated hash sample only.
STOCK={"etc/apparmor.d/podman":(339,"561be6615630ccda5b92d8e540e051774fab92b0de8598856ec84aca341bbf73"),
       "etc/apparmor.d/crun":(333,"bda038f71140a5196c48112b0e73ba91d761245bf3eb2445357b7250c56d3511")}
RELEASE_PATH="dists/"+POCKET+"/InRelease"
INDEX_PATH="dists/"+POCKET+"/"+ARCHIVE_INDEX+".xz"
RELEASE_NAME=POCKET+".InRelease"
INDEX_NAME=INDEX_LABEL+".Packages.xz"
PACKAGE_NAME=PACKAGE+".deb"
KEY_NAME="ubuntu-archive-keyring.gpg"
ARTIFACT_INPUTS={RELEASE_NAME,INDEX_NAME,PACKAGE_NAME,KEY_NAME}
ARTIFACT_NAMES=ARTIFACT_INPUTS|{"receipt.json"}
DOWNLOAD_NAMES={RELEASE_PATH:RELEASE_NAME,INDEX_PATH:INDEX_NAME,PACKAGE_PATH:PACKAGE_NAME}
WORKFLOW_NAME="Independent TEST monitor AppArmor stock candidate provenance"


def exact_index_candidate(raw,deadline):
    b.deadline_check(deadline,INDEX_LABEL)
    stats={"stanzas":0,"ignoredLongLines":0,"largestIgnoredLongLineBytes":0};selected=None
    for row in b.projected_index_rows(raw,INDEX_LABEL,deadline,stats):
        if b.field_value(row,"package",INDEX_LABEL)!=PACKAGE:continue
        b.require(selected is None,"DuplicateAppArmorIndexRecord",PACKAGE)
        b.require((b.field_value(row,"version",PACKAGE),b.field_value(row,"architecture",PACKAGE))==(VERSION,ARCH),
                  "AppArmorIndexIdentityMismatch",PACKAGE)
        path=b.field_value(row,"filename",PACKAGE);size=b.field_value(row,"size",PACKAGE);digest=b.field_value(row,"sha256",PACKAGE)
        b.require(path==PACKAGE_PATH and b.valid_rel(path) and size==str(PACKAGE_PIN["bytes"]) and digest==PACKAGE_PIN["sha256"],
                  "AppArmorHistoricalPackagePinMismatch",PACKAGE)
        selected={"path":path,**PACKAGE_PIN}
    b.require(selected is not None,"MissingExactAppArmorIndexRecord",PACKAGE)
    b.require(stats==INDEX_PROJECTION,"AppArmorHistoricalIndexProjectionMismatch",INDEX_LABEL)
    b.deadline_check(deadline,INDEX_LABEL)
    return selected,stats


def stock_members(control,data):
    ctrl=b.selected_tar_members(control,{"control"},b.MAX_CONTROL_TAR,PACKAGE)["control"]["body"]
    row=b.one_paragraph(ctrl,b.MAX_CONTROL_TAR,PACKAGE)
    b.require((b.field_value(row,"package",PACKAGE),b.field_value(row,"version",PACKAGE),b.field_value(row,"architecture",PACKAGE))==(PACKAGE,VERSION,ARCH),
              "DebControlIdentityMismatch",PACKAGE)
    selected=b.selected_tar_members(data,set(STOCK),b.MAX_DATA_TAR,PACKAGE);result={}
    for path,(size,digest) in STOCK.items():
        meta=selected[path];body=meta.pop("body");label=PACKAGE+"."+path.rsplit("/",1)[-1]
        b.require(len(body)==size and b.sha(body)==digest,"RetainedAppArmorStockProfileBodyMismatch",label)
        # Both selected ordinary candidate files had this metadata; archive
        # regular-kind, exact body and archived metadata do not prove loaded
        # AppArmor mode, profile applicability, includes or host confinement.
        b.require(meta=={"uid":0,"gid":0,"mode":0o644},"AppArmorArchiveMemberMetadataMismatch",label)
        result["/"+path]={**meta,**b.pin(body),"retainedStockCandidateBodyMatches":True}
    return result


def verify_package(raw,work,deadline):
    b.deadline_check(deadline,PACKAGE)
    b.exact_digest(raw,PACKAGE_PIN,b.MAX_DEB,"DebDigestMismatch",PACKAGE)
    path=work/PACKAGE_NAME;b.write_new(path,raw)
    # Only the two standard bounded tar-stream observations of verified
    # package data; no installer, maintainer script, extracted member or load.
    control=b.owned_command(("/usr/bin/dpkg-deb","--ctrl-tarfile",str(path)),work,b.MAX_CONTROL_TAR,deadline,PACKAGE)
    data=b.owned_command(("/usr/bin/dpkg-deb","--fsys-tarfile",str(path)),work,b.MAX_DATA_TAR,deadline,PACKAGE)
    b.deadline_check(deadline,PACKAGE)
    b.require(b.pin(b.bounded_file(path,PACKAGE_PIN["bytes"],PACKAGE))==PACKAGE_PIN,"DebChangedDuringVerification",PACKAGE)
    result=stock_members(control,data);b.deadline_check(deadline,PACKAGE);return result


class HeldExtensionArtifact(b.HeldSuppliedArtifact):
    def __init__(self,directory,stack,deadline):
        super().__init__(directory,stack,deadline)
        # Fixed extension filenames only; reuse the held-name/device/descriptor
        # implementation, not the other six-package artifact selection.
        self.allowed=set(ARTIFACT_NAMES)


class FixedSuppliedExtension:
    def __init__(self,artifact,deadline):
        b.require(type(artifact) is HeldExtensionArtifact and artifact.deadline==deadline,"SuppliedArtifactRootUnqualified")
        self.artifact=artifact;self.deadline=deadline;self.total=0;self.used=set()
    def get(self,path,limit,label,expected=None):
        b.deadline_check(self.deadline,label)
        b.require(path in DOWNLOAD_NAMES and path not in self.used,"UnexpectedSuppliedArtifactSelection",label)
        self.used.add(path);raw=self.artifact.read(DOWNLOAD_NAMES[path],limit,label);self.total+=len(raw)
        b.require(self.total<=b.MAX_TOTAL_DOWNLOAD and (expected is None or len(raw)==expected),"SuppliedArtifactByteBudget",label)
        b.deadline_check(self.deadline,label);return raw


def valid_source_run(source,run):
    b.require(isinstance(source,str) and re.fullmatch(r"[0-9a-f]{40}",source)
              and type(run) is int and 0<run<10**15,"InvalidSuppliedNativeAssociation")


def acquire(work,output,source,run,*,supplied_artifact=None,deadline=None):
    valid_source_run(source,run)
    deadline=time.monotonic()+b.PROOF_SECONDS if deadline is None else deadline
    b.deadline_check(deadline,"apparmor-acquire-start")
    download=b.FixedDownload(deadline) if supplied_artifact is None else FixedSuppliedExtension(supplied_artifact,deadline)
    work.mkdir(mode=0o700);(work/"gpg-home").mkdir(mode=0o700);output.mkdir(mode=0o700)
    manifest={}
    def retain(name,raw):
        b.deadline_check(deadline,"retain")
        b.require(name in ARTIFACT_INPUTS and name not in manifest,"UnexpectedArtifactMember")
        b.write_new(output/name,raw);manifest[name]=b.pin(raw)
        b.require(b.pin(b.bounded_file(output/name,len(raw),name))==manifest[name],"PublicArtifactMemberChanged",name)
        b.deadline_check(deadline,"retain")
    key=b.keyring();b.write_new(work/KEY_NAME,key);retain(KEY_NAME,key)
    release=download.get(RELEASE_PATH,RELEASE_PIN["bytes"],POCKET,RELEASE_PIN["bytes"])
    b.exact_digest(release,RELEASE_PIN,b.MAX_RELEASE,"AppArmorHistoricalReleasePinMismatch",POCKET)
    history,release_receipt=b.verify_release(release,work,POCKET,deadline)
    b.require(history.get(ARCHIVE_INDEX)==INDEX_PIN and history.get(ARCHIVE_INDEX+".xz")==INDEX_XZ_PIN,
              "AppArmorHistoricalSignedIndexPinsMismatch",INDEX_LABEL)
    retain(RELEASE_NAME,release)
    compressed=download.get(INDEX_PATH,INDEX_XZ_PIN["bytes"],INDEX_LABEL,INDEX_XZ_PIN["bytes"])
    decoded,xz_shape=b.decoded_index(compressed,INDEX_XZ_PIN,INDEX_PIN,INDEX_LABEL,deadline)
    candidate,projection=exact_index_candidate(decoded,deadline);del decoded
    retain(INDEX_NAME,compressed)
    package_raw=download.get(PACKAGE_PATH,PACKAGE_PIN["bytes"],PACKAGE,PACKAGE_PIN["bytes"])
    members=verify_package(package_raw,work,deadline);retain(PACKAGE_NAME,package_raw)
    b.require(set(members)=={"/"+path for path in STOCK} and set(manifest)==ARTIFACT_INPUTS and download.used==set(DOWNLOAD_NAMES)
              and download.total==RELEASE_PIN["bytes"]+INDEX_XZ_PIN["bytes"]+PACKAGE_PIN["bytes"],
              "IncompleteAppArmorPublicProof")
    receipt={"schema":1,"scope":"PublicSignedUbuntuAppArmorStockCandidateBodyEvidenceOnly","source":source,"nativeRun":run,
        "snapshot":b.SNAPSHOT,"signerFingerprint":b.FINGERPRINT,"keyringSha256":b.KEYRING_SHA,
        "priorPublicProofSource":PRIOR_SOURCE,"priorPublicProofRun":PRIOR_RUN,"priorSignedReceiptSha256":PRIOR_SIGNED_RECEIPT_SHA,
        "priorOrdinaryCandidateObservationSha256":CANDIDATE_OBSERVATION_SHA,
        "releaseEvidence":release_receipt,"indexEvidence":{"signedCompressedPin":INDEX_XZ_PIN,"signedUncompressedPin":INDEX_PIN,"xzFormat":xz_shape,"indexProjection":projection},
        "packageEvidence":candidate,"packageVersion":VERSION,"packageArchitecture":ARCH,"selectedStockArchiveMembers":members,
        "publicArtifactMembers":manifest,"publicArchiveInputBytes":download.total,"allTwoRetainedStockCandidateBodiesMatch":True,
        "currentTargetBodyOrMetadataObserved":False,"actualAptFreshnessQualified":False,"actualLoadedOrEffectivePolicyQualified":False,
        "actualHostConfinementQualified":False,"actualTaskConfinementQualified":False,"actualPackageInstallOrExecution":False,
        "actualRoleRegistrationOrRuntimeOrActivation":False}
    raw_receipt=b.canonical(receipt);b.write_new(output/"receipt.json",raw_receipt)
    b.deadline_check(deadline,"artifact-receipt")
    with ExitStack() as stack:
        placed=HeldExtensionArtifact(output,stack,deadline);placed.membership(ARTIFACT_NAMES)
        for name,pin in manifest.items():
            b.require(b.pin(placed.read(name,pin["bytes"],name))==pin,"PublicArtifactMemberChanged",name)
        b.require(placed.read("receipt.json",len(raw_receipt),"receipt.json")==raw_receipt,"PublicArtifactReceiptChanged")
        placed.final(ARTIFACT_NAMES)
    b.deadline_check(deadline,"artifact-final-close");return receipt


def verify_supplied_public_artifact(directory,source,run):
    valid_source_run(source,run);deadline=time.monotonic()+b.PROOF_SECONDS
    with ExitStack() as stack:
        supplied=HeldExtensionArtifact(directory,stack,deadline);supplied.membership(ARTIFACT_NAMES)
        raw_receipt=supplied.read("receipt.json",b.MAX_RELEASE,"receipt.json")
        try:previous=json.loads(raw_receipt,object_pairs_hook=b.unique)
        except (UnicodeDecodeError,json.JSONDecodeError):raise b.Refused("InvalidSuppliedReceipt") from None
        b.require(isinstance(previous,dict) and raw_receipt==b.canonical(previous) and previous.get("source")==source
                  and previous.get("nativeRun")==run,"InvalidSuppliedNativeAssociation")
        manifest=previous.get("publicArtifactMembers")
        b.require(isinstance(manifest,dict) and set(manifest)==ARTIFACT_INPUTS,"InvalidSuppliedArtifactMembership")
        b.require(b.pin(supplied.read(KEY_NAME,3607,KEY_NAME))=={"bytes":3607,"sha256":b.KEYRING_SHA},"PinnedPublicKeyringMismatch")
        with tempfile.TemporaryDirectory(prefix="intelliman-supplied-apparmor-proof-") as temp:
            path=Path(temp);result=acquire(path/"work",path/"output",source,run,supplied_artifact=supplied,deadline=deadline)
            b.require(b.canonical(result)==raw_receipt,"SuppliedPublicArtifactReceiptMismatch")
        b.deadline_check(deadline,"supplied-reverify")
        for name,pin in manifest.items():
            b.require(isinstance(pin,dict) and set(pin)=={"bytes","sha256"} and type(pin["bytes"]) is int
                      and 0<pin["bytes"]<=b.MAX_INDEX_XZ,"InvalidSuppliedArtifactMember",name)
            b.require(b.pin(supplied.read(name,pin["bytes"],name))==pin,"SuppliedPublicArtifactMemberMismatch",name)
        b.require(supplied.read("receipt.json",b.MAX_RELEASE,"receipt.json")==raw_receipt,"SuppliedPublicArtifactReceiptMismatch")
        supplied.final(ARTIFACT_NAMES)
    b.deadline_check(deadline,"supplied-final-close")
    return {"suppliedAppArmorStockCandidateEvidenceMatches":True,"source":source,"nativeRun":run,
            "actualNativeAcquisitionIndependentlyProvenByThisFunction":False,"actualCurrentHostBytesOrPolicyOrRuntimeQualified":False}


def main():
    try:
        b.require(sys.argv[1:]==["--hosted-apparmor-public-proof"] and os.environ.get("EDGE_RUNNER")=="github-hosted"
                  and os.environ.get("GITHUB_WORKFLOW")==WORKFLOW_NAME and os.environ.get("GITHUB_REPOSITORY")=="niobium-nz/intelliman"
                  and os.environ.get("GITHUB_EVENT_NAME")=="workflow_dispatch" and os.environ.get("GITHUB_REF")=="refs/heads/main"
                  and os.environ.get("GITHUB_REF_PROTECTED")=="true" and os.environ.get("GITHUB_RUN_ATTEMPT")=="1"
                  and sys.platform=="linux" and os.uname().machine=="x86_64" and os.getuid()==os.geteuid()!=0,"HostedAppArmorPublicProofAdmissionRefused")
        source=os.environ.get("GITHUB_SHA","");run=os.environ.get("GITHUB_RUN_ID","")
        b.require(re.fullmatch(r"[0-9a-f]{40}",source) and re.fullmatch(r"[1-9][0-9]{0,14}",run),"InvalidHostedSourceIdentity")
        root=Path(os.environ["RUNNER_TEMP"]);meta=root.lstat()
        b.require(root.is_absolute() and stat.S_ISDIR(meta.st_mode) and meta.st_uid==os.geteuid() and not meta.st_mode&0o022,"InvalidRunnerTemporaryRoot")
        os.umask(0o077);deadline=time.monotonic()+b.PROOF_SECONDS
        with tempfile.TemporaryDirectory(prefix="independent-monitor-apparmor-public-proof-",dir=root) as temp:
            receipt=acquire(Path(temp)/"work",root/"intelliman-apparmor-public-provenance",source,int(run),deadline=deadline)
        b.deadline_check(deadline,"hosted-final-close")
    except b.Refused as error:
        print(b.canonical({"status":"Refused","reason":error.code,"selection":error.label,"actualTargetOrInstall":False}).decode("ascii"),end="");return 2
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError):
        print(b.canonical({"status":"Refused","reason":"AppArmorPublicProofUnconfirmed","actualTargetOrInstall":False}).decode("ascii"),end="");return 2
    print(b.canonical({"status":"PublicSignedAppArmorStockCandidateBodyMatch","source":receipt["source"],"nativeRun":receipt["nativeRun"],
        "snapshot":b.SNAPSHOT,"packageCount":1,"memberCount":2,"actualTargetOrInstall":False,"actualHostConfinementQualified":False}).decode("ascii"),end="")
    return 0

if __name__=="__main__":raise SystemExit(main())
