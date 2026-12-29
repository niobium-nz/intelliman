"""Fictional AppArmor public historical-package extension tests only.
No real HTTP, cryptographic signatures, package operation, target or member execution.
"""
from contextlib import ExitStack
import json
import lzma
from pathlib import Path
import tarfile
import tempfile
import time
import unittest
from unittest.mock import patch

import edge_apparmor_public_provenance as a
from test_edge_public_dependency_provenance import release,stanza,status,tar_rows

b=a.b
SOURCE="a"*40
RUN=123456

def invented():
    deb=b"invented apparmor archive bytes"
    profile_bodies={p:("invented public candidate "+p+"\n").encode() for p in a.STOCK}
    stock={p:(len(body),b.sha(body)) for p,body in profile_bodies.items()}
    raw=stanza(a.PACKAGE,a.VERSION,a.ARCH,a.PACKAGE_PATH,b.sha(deb),len(deb))
    packed=lzma.compress(raw)
    hashes={a.ARCHIVE_INDEX:b.pin(raw),a.ARCHIVE_INDEX+".xz":b.pin(packed)}
    signed=release(a.POCKET,hashes)
    settings={"PACKAGE_PIN":b.pin(deb),"INDEX_PIN":b.pin(raw),"INDEX_XZ_PIN":b.pin(packed),"RELEASE_PIN":b.pin(signed),
        "INDEX_PROJECTION":{"stanzas":1,"ignoredLongLines":0,"largestIgnoredLongLineBytes":0},"STOCK":stock}
    bodies={a.RELEASE_PATH:signed,a.INDEX_PATH:packed,a.PACKAGE_PATH:deb}
    control=tar_rows([("./control",f"Package: {a.PACKAGE}\nVersion: {a.VERSION}\nArchitecture: {a.ARCH}\n".encode(),tarfile.REGTYPE)])
    data=tar_rows([("./"+p,body,tarfile.REGTYPE) for p,body in profile_bodies.items()])
    return settings,bodies,raw,control,data,profile_bodies

class ScopeAndPinTests(unittest.TestCase):
    def test_exact_reused_helper_and_narrow_scope(self):
        self.assertEqual(a.BASE_HELPER_BLOB,"f891580b0aad146540e1bb79a2ac1c6dc189d045")
        self.assertEqual(a.PACKAGE_PIN,{"bytes":639878,"sha256":"59af23f557d666039708ec176aa056d2fd85125dabd452accf6d86f5c608fb74"})
        self.assertEqual(a.PRIOR_RUN,52508670923)
        self.assertEqual(set(a.STOCK),{"etc/apparmor.d/podman","etc/apparmor.d/crun"})
        self.assertEqual(a.ARTIFACT_NAMES,{"ubuntu-archive-keyring.gpg","noble-updates.InRelease","noble-updates.main.amd64.Packages.xz","apparmor.deb","receipt.json"})
        self.assertEqual(len(a.DOWNLOAD_NAMES),3)
        self.assertEqual(len(b.PACKAGES),6) # original selected proof unchanged
        self.assertNotIn("apparmor",b.PACKAGES)
    def test_exact_invented_index_identity(self):
        settings,_,raw,_,_,_=invented()
        with patch.multiple(a,**settings):
            selected,projection=a.exact_index_candidate(raw,time.monotonic()+30)
            self.assertEqual(selected,{"path":a.PACKAGE_PATH,**settings["PACKAGE_PIN"]})
            self.assertEqual(projection,settings["INDEX_PROJECTION"])
    def test_wrong_candidate_pkg_fields_and_missing(self):
        settings,_,raw,_,_,_=invented()
        candidates=(raw.replace(a.VERSION.encode(),b"0.1-1"),raw.replace(a.ARCH.encode(),b"i386",1),
            raw.replace(a.PACKAGE_PATH.encode(),b"pool/main/a/other/other.deb"),
            raw.replace(settings["PACKAGE_PIN"]["sha256"].encode(),b"1"*64),raw+raw,
            stanza("unselected","1","amd64","pool/main/u/u/u.deb","2"*64,1))
        with patch.multiple(a,**settings):
            for value in candidates:
                with self.subTest(value=value[:48]),self.assertRaises(b.Refused):a.exact_index_candidate(value,time.monotonic()+30)
    def test_two_stock_bodies_ordinary_metadata_only(self):
        settings,_,_,control,data,_=invented()
        with patch.multiple(a,**settings):
            results=a.stock_members(control,data)
            self.assertEqual(set(results),{"/"+p for p in settings["STOCK"]})
            for p,r in results.items():
                self.assertTrue(r["retainedStockCandidateBodyMatches"]);self.assertEqual(r["sha256"],settings["STOCK"][p[1:]][1]);self.assertNotIn("body",r)
    def test_stock_body_or_identity_or_missing_refused(self):
        settings,_,_,control,data,profiles=invented()
        first=next(iter(profiles))
        changed=tar_rows([("./"+p,body+(b"x" if p==first else b""),tarfile.REGTYPE) for p,body in profiles.items()])
        missing=tar_rows([("./"+p,body,tarfile.REGTYPE) for p,body in profiles.items() if p!=first])
        wrong_control=tar_rows([("./control",b"Package: unrelated\nVersion: 1\nArchitecture: amd64\n",tarfile.REGTYPE)])
        with patch.multiple(a,**settings):
            for ctl,body in ((control,changed),(control,missing),(wrong_control,data)):
                with self.assertRaises(b.Refused):a.stock_members(ctl,body)
    def test_stock_metadata_mismatch_refused(self):
        settings,_,_,control,_,profiles=invented();buf=__import__('io').BytesIO()
        with tarfile.open(fileobj=buf,mode="w",format=tarfile.USTAR_FORMAT) as tar:
            for name,raw in profiles.items():
                member=tarfile.TarInfo(name);member.mode=0o600;member.uid=0;member.gid=0;member.size=len(raw)
                tar.addfile(member,__import__('io').BytesIO(raw))
        with patch.multiple(a,**settings),self.assertRaises(b.Refused) as cm:a.stock_members(control,buf.getvalue())
        self.assertEqual(cm.exception.code,"AppArmorArchiveMemberMetadataMismatch")
    def test_source_run_and_deadline_fail_closed(self):
        for source,run in (("unknown",RUN),(SOURCE,0),(SOURCE,True)):
            with self.assertRaises(b.Refused):a.valid_source_run(source,run)
        with self.assertRaises(b.Refused):a.exact_index_candidate(b"invented",0)
    def test_bad_hosted_admission_never_acquires(self):
        with patch.object(a.sys,"argv",["script","--wrong"]),patch.object(a,"acquire") as actual,patch("builtins.print") as output:
            self.assertEqual(a.main(),2);actual.assert_not_called()
            self.assertIn("HostedAppArmorPublicProofAdmissionRefused",output.call_args.args[0])

class FullFictionalExtension(unittest.TestCase):
    def fixture(self,stack):
        settings,paths,_,control,data,_=invented();records=[]
        stack.enter_context(patch.multiple(a,**settings))
        class Download:
            def __init__(self,deadline):self.used=set();self.total=0
            def get(self,path,limit,label,expected=None):
                if path not in paths or path in self.used:raise AssertionError("wrong or duplicate fictional request")
                self.used.add(path);records.append(path);raw=paths[path];self.total+=len(raw)
                if len(raw)>limit or (expected is not None and expected!=len(raw)):raise AssertionError("wrong fictional bound")
                return raw
        stack.enter_context(patch.object(b,"FixedDownload",Download))
        stack.enter_context(patch.object(b,"verify_release",side_effect=lambda raw,work,pocket,deadline:b.release_rows(raw,pocket,b.signed_timestamp(status()))))
        def checked_package(raw,work,deadline):
            b.exact_digest(raw,a.PACKAGE_PIN,b.MAX_DEB,"DebDigestMismatch",a.PACKAGE)
            return a.stock_members(control,data)
        stack.enter_context(patch.object(a,"verify_package",side_effect=checked_package))
        return paths,records
    def test_once_exact_three_requests_and_supplied_replay(self):
        with tempfile.TemporaryDirectory() as t,ExitStack() as stack:
            root=Path(t);paths,records=self.fixture(stack);out=root/"out"
            receipt=a.acquire(root/"work",out,SOURCE,RUN)
            self.assertEqual(records,[a.RELEASE_PATH,a.INDEX_PATH,a.PACKAGE_PATH])
            self.assertTrue(receipt["allTwoRetainedStockCandidateBodiesMatch"])
            self.assertEqual(set(receipt["publicArtifactMembers"]),a.ARTIFACT_INPUTS)
            self.assertEqual(set(x.name for x in out.iterdir()),a.ARTIFACT_NAMES)
            self.assertFalse(receipt["actualLoadedOrEffectivePolicyQualified"]);self.assertFalse(receipt["actualHostConfinementQualified"])
            self.assertEqual((out/"receipt.json").read_bytes(),b.canonical(receipt))
            with patch.object(b,"FixedDownload",side_effect=AssertionError("no actual download during supplied replay")):
                replay=a.verify_supplied_public_artifact(out,SOURCE,RUN)
            self.assertTrue(replay["suppliedAppArmorStockCandidateEvidenceMatches"]);self.assertFalse(replay["actualNativeAcquisitionIndependentlyProvenByThisFunction"])
            self.assertEqual(len(records),3)
    def test_bad_historical_release_pin_stops_before_index(self):
        with tempfile.TemporaryDirectory() as t,ExitStack() as stack:
            root=Path(t);paths,records=self.fixture(stack);raw=paths[a.RELEASE_PATH];paths[a.RELEASE_PATH]=raw[:-1]+b"x"
            with self.assertRaises(b.Refused) as cm:a.acquire(root/"work",root/"out",SOURCE,RUN)
            self.assertEqual(cm.exception.code,"AppArmorHistoricalReleasePinMismatch");self.assertEqual(records,[a.RELEASE_PATH]);self.assertFalse((root/"out"/"receipt.json").exists())
    def test_wrong_signed_index_pin_stops_before_index(self):
        with tempfile.TemporaryDirectory() as t,ExitStack() as stack:
            root=Path(t);_,records=self.fixture(stack)
            with patch.object(b,"verify_release",return_value=({},{})),self.assertRaises(b.Refused) as cm:a.acquire(root/"work",root/"out",SOURCE,RUN)
            self.assertEqual(cm.exception.code,"AppArmorHistoricalSignedIndexPinsMismatch");self.assertEqual(records,[a.RELEASE_PATH])
    def test_wrong_archive_bytes_never_positive(self):
        with tempfile.TemporaryDirectory() as t,ExitStack() as stack:
            root=Path(t);paths,records=self.fixture(stack);raw=paths[a.PACKAGE_PATH];paths[a.PACKAGE_PATH]=raw[:-1]+b"x"
            with self.assertRaises(b.Refused) as cm:a.acquire(root/"work",root/"out",SOURCE,RUN)
            self.assertEqual(cm.exception.code,"DebDigestMismatch");self.assertEqual(len(records),3);self.assertFalse((root/"out"/"receipt.json").exists())
    def test_supplied_expected_native_or_exact_membership_refused(self):
        with tempfile.TemporaryDirectory() as t,ExitStack() as stack:
            root=Path(t);_,records=self.fixture(stack);out=root/"out";a.acquire(root/"work",out,SOURCE,RUN)
            with self.assertRaises(b.Refused):a.verify_supplied_public_artifact(out,"b"*40,RUN)
            (out/"unselected").write_bytes(b"invented")
            with self.assertRaises(b.Refused):a.verify_supplied_public_artifact(out,SOURCE,RUN)
            self.assertEqual(len(records),3)

if __name__=="__main__":unittest.main()
