"""Invented signed-metadata shapes and package tar-stream fixtures only.

No real archive/network, runner dispatch, host, package installation or
package member execution. Cryptographic status fixtures are not real signatures.
"""
from contextlib import ExitStack
import io
import os
import lzma
from pathlib import Path
from types import SimpleNamespace
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import edge_public_dependency_provenance as m

STAMP=int(m.SNAPSHOT_TIME.timestamp())-60
DATE="Mon, 28 Dec 2026 11:58:00 GMT"

def status(fingerprint=m.FINGERPRINT,algo="8",created=STAMP):
    return (f"[GNUPG:] NEWSIG\n[GNUPG:] GOODSIG {fingerprint[-16:]} Invented\n"
        f"[GNUPG:] VALIDSIG {fingerprint} 2026-12-28 {created} 0 4 0 1 {algo} 01 {fingerprint}\n").encode("ascii")

def release(pocket,hashes,*,date=DATE,until=None):
    header=(f"Origin: Ubuntu\nLabel: Ubuntu\nSuite: {pocket}\nCodename: noble\nDate: {date}\n"
        "Architectures: amd64 arm64\nComponents: main universe\n")
    if until is not None:header+="Valid-Until: "+until+"\n"
    header+="SHA256:\n"
    for path,pin in hashes.items():header+=f" {pin['sha256']} {pin['bytes']} {path}\n"
    return header.encode()

def stanza(name,version,architecture,filename,digest,size):
    return (f"Package: {name}\nVersion: {version}\nArchitecture: {architecture}\n"
            f"Filename: {filename}\nSize: {size}\nSHA256: {digest}\nDescription: imaginary\n continuation\n\n").encode()

def tar_rows(rows):
    result=io.BytesIO()
    with tarfile.open(fileobj=result,mode="w",format=tarfile.USTAR_FORMAT) as archive:
        for name,body,kind in rows:
            member=tarfile.TarInfo(name);member.mode=0o644;member.uid=0;member.gid=0;member.type=kind
            if member.isreg():
                member.size=len(body);archive.addfile(member,io.BytesIO(body))
            else:member.linkname="unselected";archive.addfile(member)
    return result.getvalue()

def fictional_packages():
    # Preserve exact real selected names/versions/pockets, replace only the
    # selected body pins with distinctly invented public byte strings.
    packages={};bodies={}
    for name,(version,arch,component,source,pockets,members) in m.PACKAGES.items():
        data={p:("invented:"+p+"\n").encode() for p in members}
        bodies[name]=data
        packages[name]=(version,arch,component,source,pockets,{p:(len(b),m.sha(b)) for p,b in data.items()})
    return packages,bodies

def package_tars(name,bodies):
    version,arch,*_=m.PACKAGES[name]
    ctrl=f"Package: {name}\nVersion: {version}\nArchitecture: {arch}\nDescription: invented\n".encode()
    return (tar_rows([("./control",ctrl,tarfile.REGTYPE)]),
        tar_rows([("./"+path,body,tarfile.REGTYPE) for path,body in bodies.items()]))

class SignatureAndRelease(unittest.TestCase):
    def test_exact_public_keyring_custody(self):
        self.assertEqual(m.pin(m.keyring()),{"bytes":3607,"sha256":m.KEYRING_SHA})
        self.assertEqual(len(m.PACKAGES),6)
        self.assertEqual(sum(len(x[-1]) for x in m.PACKAGES.values()),9)
        self.assertEqual(len(m.fixed_index_specs()),7)
        self.assertEqual(m.exact_pool("uidmap"),"pool/main/s/shadow/uidmap_4.13+dfsg1-4ubuntu3.4_amd64.deb")
    def test_signature_positive_status_shape(self):
        self.assertEqual(m.signed_timestamp(status()),STAMP)
    def test_signature_wrong_signer_weak_digest_future_refused(self):
        for value in (status("1"*40),status(algo="2"),status(created=int(m.SNAPSHOT_TIME.timestamp())+1),status()+b"[GNUPG:] BADSIG other\n"):
            with self.subTest(value=value),self.assertRaises(m.Refused):m.signed_timestamp(value)
    def test_extra_signature_refused(self):
        with self.assertRaises(m.Refused):m.signed_timestamp(status()+status())
    def test_release_metadata_and_hashes(self):
        hashes={"main/binary-amd64/Packages":m.pin(b"test"),"main/dep11/icons-64x64@2.tar.gz":m.pin(b"other")}
        rows,receipt=m.release_rows(release("noble-security",hashes),"noble-security",STAMP)
        self.assertEqual(rows,hashes);self.assertFalse(receipt["signedReleaseCurrentFreshnessQualified"])
    def test_release_wrong_pocket_and_duplicate_field(self):
        good=release("noble",{"universe/binary-amd64/Packages":m.pin(b"test")})
        for value,pocket in ((good,"noble-security"),(good+b"origin: Ubuntu\n","noble")):
            with self.assertRaises(m.Refused):m.release_rows(value,pocket,STAMP)
    def test_release_future_or_expired_refused(self):
        good={"universe/binary-amd64/Packages":m.pin(b"test")}
        values=(release("noble",good,date="Mon, 28 Dec 2026 12:01:00 GMT"),
                release("noble",good,until="Mon, 28 Dec 2026 11:59:00 GMT"))
        for value in values:
            with self.assertRaises(m.Refused):m.release_rows(value,"noble",STAMP)
    def test_duplicate_hash_path_refused(self):
        p="universe/binary-amd64/Packages";raw=release("noble",{p:m.pin(b"x")})
        with self.assertRaises(m.Refused):m.release_rows(raw+raw.split(b"SHA256:\n")[1],"noble",STAMP)

class IndexAndPackage(unittest.TestCase):
    def decode(self,packed,plain,*,unpacked_pin=None):
        return m.decoded_index(packed,m.pin(packed),m.pin(plain) if unpacked_pin is None else unpacked_pin,
                               "index",m.time.monotonic()+30)
    def test_index_both_hashes_and_compression_complete(self):
        raw=b"Package: invented\n\n";packed=lzma.compress(raw)
        self.assertEqual(self.decode(packed,raw),(raw,{"xzStreams":1,"xzPaddingBytes":0}))
        with self.assertRaises(m.Refused):m.decoded_index(packed,m.pin(packed+b"x"),m.pin(raw),"index",m.time.monotonic()+30)
        with self.assertRaises(m.Refused):self.decode(packed,raw+b"x")
        with self.assertRaises(m.Refused):self.decode(packed,raw[:-1])
        with self.assertRaises(m.Refused):self.decode(packed,raw,unpacked_pin={"bytes":len(raw),"sha256":"1"*64})
    def test_documented_standalone_concatenation_and_padding(self):
        first=b"Package: invented\n";second=b"Architecture: all\n\n"
        a=lzma.compress(first);b=lzma.compress(second);empty=lzma.compress(b"")
        for packed,plain,count,padding in ((a+b,first+second,2,0),(a+bytes(4),first,1,4),
            (a+bytes(4)+b+bytes(8),first+second,2,12),(a+empty+b,first+second,3,0)):
            with self.subTest(streams=count,padding=padding):
                self.assertEqual(self.decode(packed,plain),(plain,{"xzStreams":count,"xzPaddingBytes":padding}))
    def test_xz_chunk_boundaries_and_buffered_output(self):
        first=b"split-"*40;second=b"next-"*20
        packed=lzma.compress(first)+bytes(8)+lzma.compress(second)+bytes(4)
        with patch.object(m,"XZ_CHUNK",7):
            self.assertEqual(self.decode(packed,first+second),(first+second,{"xzStreams":2,"xzPaddingBytes":12}))
    def test_xz_empty_or_nonzero_or_misaligned_padding_refused(self):
        raw=b"invented";a=lzma.compress(raw);b=lzma.compress(b"next")
        for packed in (bytes(4),bytes(4)+a,a+b"junk",a+bytes(1),a+bytes(2),a+bytes(3),
                       a+bytes(5)+b,a+b"\x00\x00\x00\x01"+b,a+bytes(4)+b"junk"):
            with self.subTest(packed=packed[-16:]),self.assertRaises(m.Refused):self.decode(packed,raw)
    def test_xz_truncated_or_corrupt_later_stream_refused(self):
        first=b"invented";second=b"next";a=lzma.compress(first);b=lzma.compress(second)
        corrupt=bytearray(b);corrupt[-4]^=1
        for packed in (a[:-4],a+b[:-4],a+bytes(corrupt),a+bytes(4)+b[:8]):
            with self.subTest(packed=packed[-16:]),self.assertRaises(m.Refused):self.decode(packed,first+second)
    def test_xz_signed_cumulative_expansion_and_stream_count_limits(self):
        first=b"invented";second=b"next";packed=lzma.compress(first)+lzma.compress(second)
        with self.assertRaises(m.Refused) as cm:self.decode(packed,first)
        self.assertEqual(cm.exception.code,"IndexXzExpandedBeyondSignedLength")
        with patch.object(m,"MAX_XZ_STREAMS",1):
            with self.assertRaises(m.Refused) as cm:self.decode(packed,first+second)
            self.assertEqual(cm.exception.code,"IndexXzStreamLimit")
    def test_xz_signed_memory_and_deadline_limits(self):
        first=b"invented";packed=lzma.compress(first)
        with patch.object(m,"XZ_DECODER_MEMORY",1024):
            with self.assertRaises(m.Refused):self.decode(packed,first)
        with patch.object(m.time,"monotonic",side_effect=[1,1,1,1,31]):
            with self.assertRaises(m.Refused) as cm:
                m.decoded_index(packed,m.pin(packed),m.pin(first),"index",30)
            self.assertEqual(cm.exception.code,"HostedProofDeadline")
    def candidates(self,raw,pocket="noble",component="universe",arch="amd64"):
        return m.index_candidates(raw,pocket,component,arch,m.time.monotonic()+30)
    def test_matching_package_index_row(self):
        name="uidmap";version,arch,*_=m.PACKAGES[name];raw=stanza(name,version,arch,m.exact_pool(name),"a"*64,42)
        self.assertEqual(self.candidates(raw,"noble-security","main","amd64")[0],
                         {name:{"path":m.exact_pool(name),"bytes":42,"sha256":"a"*64}})
    def test_wrong_version_arch_and_pool_path(self):
        name="uidmap";version,arch,*_=m.PACKAGES[name]
        self.assertEqual(self.candidates(stanza(name,"other",arch,m.exact_pool(name),"a"*64,42),"noble-security","main","amd64")[0],{})
        self.assertEqual(self.candidates(stanza(name,version,"arm64",m.exact_pool(name),"a"*64,42),"noble-security","main","amd64")[0],{})
        with self.assertRaises(m.Refused):
            self.candidates(stanza(name,version,arch,"pool/main/other.deb","a"*64,42),"noble-security","main","amd64")
    def test_duplicate_selected_row_and_case_alias_refused(self):
        name="conmon";version,arch,*_=m.PACKAGES[name]
        raw=stanza(name,version,arch,m.exact_pool(name),"a"*64,42)
        for data in (raw+raw,raw.replace(b"SHA256:",b"version: ignored\nSHA256:")):
            with self.assertRaises(m.Refused):self.candidates(data)
    def test_long_unused_values_projection_without_full_value_copy(self):
        name="conmon";version,arch,*_=m.PACKAGES[name]
        base=stanza(name,version,arch,m.exact_pool(name),"a"*64,42)
        large=m.MAX_PARAGRAPH+73
        long_header=b"Unused-List: "+b"x"*large+b"\n"
        long_cont=b" "+b"y"*(m.MAX_LINE+11)+b"\n"
        raw=base.replace(b"Description:",long_header+long_cont+b"Description:")
        class TrackedBytes(bytes):
            def __getitem__(self,key):
                if isinstance(key,slice) and len(range(*key.indices(len(self))))>m.MAX_LINE:
                    raise AssertionError("Unused long value was copied")
                return super().__getitem__(key)
        large_unselected=b"Package: invented-other\n"+long_header+b"\n"
        with self.assertRaises(m.Refused) as cm:list(m.paragraphs(raw,m.MAX_INDEX,"invented"))
        self.assertEqual(cm.exception.code,"ControlLineLimit")
        selected,stats=self.candidates(TrackedBytes(large_unselected+raw))
        self.assertEqual(selected,{name:{"path":m.exact_pool(name),"bytes":42,"sha256":"a"*64}})
        self.assertEqual(stats,{"stanzas":2,"ignoredLongLines":3,"largestIgnoredLongLineBytes":len(long_header)})
    def test_projection_only_six_fields_and_no_final_lf(self):
        fake=b"Package: invented\nVersion: 1\nArchitecture: all\nFilename: pool/x\nSize: 1\nSHA256: "+b"a"*64+b"\nIgnored: words\n continuation"
        stats={"stanzas":0,"ignoredLongLines":0,"largestIgnoredLongLineBytes":0}
        out=list(m.projected_index_rows(fake,"invented",m.time.monotonic()+30,stats))
        self.assertEqual(set(out[0]),{b"package",b"version",b"architecture",b"filename",b"size",b"sha256"})
        self.assertEqual(stats["stanzas"],1)
        self.assertEqual(self.candidates(fake)[0],{})
    def test_long_selected_simple_lines_and_continuations_refused(self):
        name="conmon";version,arch,*_=m.PACKAGES[name]
        raw=stanza(name,version,arch,m.exact_pool(name),"a"*64,42)
        for field in (b"Package",b"Version",b"Architecture",b"Filename",b"Size",b"SHA256"):
            with self.subTest(field=field):
                with self.assertRaises(m.Refused) as cm:self.candidates(raw.replace(field+b":",field+b": "+b"x"*m.MAX_LINE,1))
                self.assertEqual(cm.exception.code,"SelectedIndexLineLimit")
                line=next(x for x in raw.splitlines() if x.startswith(field+b":"))
                with self.assertRaises(m.Refused) as cm:self.candidates(raw.replace(line+b"\n",line+b"\n continuation\n",1))
                self.assertEqual(cm.exception.code,"MultilineSelectedIndexField")
    def test_ignored_duplicate_malformed_and_orphan_structure_refused(self):
        name="conmon";version,arch,*_=m.PACKAGES[name]
        raw=stanza(name,version,arch,m.exact_pool(name),"a"*64,42)
        large=b"x"*(m.MAX_LINE+1)
        for bad in (b"Unused-List: "+large+b"\nuNuSeD-LiSt: duplicate\n",
                    b"Bad Name: "+large+b"\n",b"NoColon"+large+b"\n",b"#not-a-comment\n"):
            with self.subTest(prefix=bad[:20]),self.assertRaises(m.Refused):self.candidates(raw.replace(b"Description:",bad+b"Description:"))
        with self.assertRaises(m.Refused) as cm:self.candidates(b" "+large+b"\n"+raw)
        self.assertEqual(cm.exception.code,"OrphanContinuation")
        with self.assertRaises(m.Refused) as cm:self.candidates(b"Ignored-Only: "+large+b"\n\n"+raw)
        self.assertEqual(cm.exception.code,"MissingOrMultilineField")
    def test_projection_structural_and_global_input_limits(self):
        raw=b"Package: invented\nIgnored: "+b"y"*10000+b"\n"
        with patch.object(m,"MAX_PARAGRAPH",10):
            with self.assertRaises(m.Refused) as cm:self.candidates(raw)
            self.assertEqual(cm.exception.code,"ProjectedIndexParagraphLimit")
        with patch.object(m,"MAX_INDEX",len(raw)-1):
            with self.assertRaises(m.Refused) as cm:self.candidates(raw)
            self.assertEqual(cm.exception.code,"InvalidControlBytes")
        for bad in (raw+b"\r",raw+b"\x00"):
            with self.assertRaises(m.Refused) as cm:self.candidates(bad)
            self.assertEqual(cm.exception.code,"InvalidControlBytes")
    def test_projected_index_deadline_during_scan_and_after_stanza(self):
        raw=b"Package: invented\nIgnored: "+b"x"*(m.MAX_LINE+1)+b"\n\n"
        for pass_before in (0,3,6,9):
            with patch.object(m.time,"monotonic",side_effect=[1]*pass_before+[31]*30):
                with self.assertRaises(m.Refused) as cm:m.index_candidates(raw,"noble","universe","amd64",30)
                self.assertEqual(cm.exception.code,"HostedProofDeadline")
    def test_unknown_continuation_cannot_become_selected_header(self):
        raw=b"Package: invented\nIgnored: "+b"x"*(m.MAX_LINE+1)+b"\n Package: conmon\n\n"
        self.assertEqual(self.candidates(raw)[0],{})
        with self.assertRaises(m.Refused):self.candidates(raw.replace(b" Package:",b"Package:"))
    def test_conflicting_and_missing_exact_index_pins(self):
        rows={n:{"path":m.exact_pool(n),"bytes":42,"sha256":"a"*64} for n in m.PACKAGES}
        matched=m.reconcile_candidates({"first":rows,"second":rows});self.assertEqual(len(matched),6)
        with self.assertRaises(m.Refused) as cm:m.reconcile_candidates({"first":{}})
        self.assertEqual(cm.exception.code,"ExactPackageVersionNotInSelectedAuthenticatedIndexes")
        changed={**rows["conmon"],"sha256":"b"*64}
        with self.assertRaises(m.Refused):m.reconcile_candidates({"first":rows,"second":{"conmon":changed}})
    def test_archive_selected_regular_member_no_extraction(self):
        raw=tar_rows([("./usr/bin/stat",b"invented",tarfile.REGTYPE),("./unselected",b"other",tarfile.REGTYPE)])
        self.assertEqual(m.selected_tar_members(raw,{"usr/bin/stat"},10240,"invented")["usr/bin/stat"]["body"],b"invented")
    def test_archive_duplicate_link_traversal_and_missing_refused(self):
        samples=([("./usr/bin/stat",b"x",tarfile.REGTYPE),("./usr/bin/stat",b"x",tarfile.REGTYPE)],
            [("./usr/bin/stat",b"",tarfile.SYMTYPE)],[("../usr/bin/stat",b"x",tarfile.REGTYPE)],
            [("./other",b"x",tarfile.REGTYPE)])
        for rows in samples:
            with self.assertRaises(m.Refused):m.selected_tar_members(tar_rows(rows),{"usr/bin/stat"},10240,"invented")
    def test_archive_extra_nonzero_after_end_refused(self):
        raw=tar_rows([("./usr/bin/stat",b"x",tarfile.REGTYPE)])+b"x"*512
        with self.assertRaises(m.Refused):m.selected_tar_members(raw,{"usr/bin/stat"},16384,"invented")
    def test_control_identity_and_prior_file_bytes(self):
        packages,bodies=fictional_packages()
        with patch.object(m,"PACKAGES",packages):
            ctrl,data=package_tars("uidmap",bodies["uidmap"])
            self.assertEqual(len(m.verify_package_tars("uidmap",ctrl,data)),2)
            changed=tar_rows([("./"+p,b+b"x",tarfile.REGTYPE) for p,b in bodies["uidmap"].items()])
            with self.assertRaises(m.Refused):m.verify_package_tars("uidmap",ctrl,changed)
            bad_ctl=tar_rows([("./control",b"Package: wrong\nVersion: 1\nArchitecture: amd64\n",tarfile.REGTYPE)])
            with self.assertRaises(m.Refused):m.verify_package_tars("uidmap",bad_ctl,data)
    def test_ordinary_produced_file_not_symlink(self):
        with tempfile.TemporaryDirectory() as root:
            p=Path(root)/"public";m.write_new(p,b"invented")
            self.assertEqual(m.bounded_file(p,10,"invented"),b"invented")
            q=p.with_name("alias");q.symlink_to(p)
            with self.assertRaises(OSError):m.bounded_file(q,10,"invented")
    def test_no_download_on_bad_admission(self):
        with patch.object(m.sys,"argv",["tool","--wrong"]),patch.object(m,"acquire") as acquire,patch("builtins.print") as output:
            self.assertEqual(m.main(),2);acquire.assert_not_called()
            self.assertIn("HostedPublicProofAdmissionRefused",output.call_args.args[0])

class HeldSuppliedCustodyAndDeadline(unittest.TestCase):
    def test_final_held_directory_name_and_membership(self):
        with tempfile.TemporaryDirectory() as base,ExitStack() as stack:
            p=Path(base)/"artifact";p.mkdir(mode=0o700);(p/"receipt.json").write_bytes(b"invented")
            held=m.HeldSuppliedArtifact(p,stack,m.time.monotonic()+30)
            held.membership({"receipt.json"})
            self.assertEqual(held.read("receipt.json",32,"receipt.json"),b"invented")
            held.final({"receipt.json"})
            p.rename(Path(base)/"other");p.mkdir(mode=0o700);(p/"receipt.json").write_bytes(b"invented")
            with self.assertRaises(m.Refused):held.final({"receipt.json"})
    def test_final_all_held_leaf_epochs_after_same_bytes(self):
        with tempfile.TemporaryDirectory() as base,ExitStack() as stack:
            p=Path(base);q=p/"receipt.json";q.write_bytes(b"invented")
            held=m.HeldSuppliedArtifact(p,stack,m.time.monotonic()+30)
            held.membership({"receipt.json"});held.read("receipt.json",32,"receipt.json")
            before=q.stat();os.utime(q,ns=(before.st_atime_ns,before.st_mtime_ns+10000000))
            self.assertEqual(q.read_bytes(),b"invented")
            with self.assertRaises(m.Refused) as cm:held.final({"receipt.json"})
            self.assertEqual(cm.exception.code,"SuppliedArtifactMemberChanged")
    def test_extra_member_after_initial_sample_refused(self):
        with tempfile.TemporaryDirectory() as base,ExitStack() as stack:
            p=Path(base);(p/"receipt.json").write_bytes(b"invented")
            held=m.HeldSuppliedArtifact(p,stack,m.time.monotonic()+30)
            held.membership({"receipt.json"});held.read("receipt.json",32,"receipt.json")
            (p/"extra").write_bytes(b"unselected")
            with self.assertRaises(m.Refused):held.final({"receipt.json"})
    def test_fixed_leaf_symlink_never_ordinary_body(self):
        with tempfile.TemporaryDirectory() as base,ExitStack() as stack:
            p=Path(base);(p/"receipt.json").symlink_to("unselected")
            held=m.HeldSuppliedArtifact(p,stack,m.time.monotonic()+30)
            with self.assertRaises(m.Refused):held.read("receipt.json",32,"receipt.json")
    def test_selected_leaf_off_held_device_refused_before_read(self):
        with tempfile.TemporaryDirectory() as base,ExitStack() as stack:
            p=Path(base);(p/"receipt.json").write_bytes(b"invented")
            held=m.HeldSuppliedArtifact(p,stack,m.time.monotonic()+30)
            same=os.stat("receipt.json",dir_fd=held.fd,follow_symlinks=False)
            different=SimpleNamespace(st_mode=same.st_mode,st_dev=same.st_dev+1)
            real_stat=os.stat
            def selected_stat(path,*args,**kwargs):
                if path=="receipt.json" and kwargs.get("dir_fd")==held.fd:return different
                return real_stat(path,*args,**kwargs)
            with patch.object(m.os,"stat",side_effect=selected_stat),patch.object(m.os,"open") as opened:
                with self.assertRaises(m.Refused) as cm:held.read("receipt.json",32,"receipt.json")
                self.assertEqual(cm.exception.code,"SuppliedArtifactMemberUnqualified")
                opened.assert_not_called()
    def test_deadline_boundary_is_nonpositive(self):
        with patch.object(m.time,"monotonic",return_value=12):
            m.deadline_check(13,"fictional")
            with self.assertRaises(m.Refused) as cm:m.deadline_check(12,"fictional")
            self.assertEqual(cm.exception.code,"HostedProofDeadline")

class CompleteFictionalAcquisition(unittest.TestCase):
    def test_one_coherent_full_chain_orchestration(self):
        packages,bodies=fictional_packages()
        with patch.object(m,"PACKAGES",packages):
            debs={name:("invented archive "+name).encode() for name in packages}
            all_hashes={p:{} for p in m.POCKETS};downloads={}
            for pocket,component,arch in m.fixed_index_specs():
                if arch=="all":continue
                raw=b""
                for name,(version,pkg_arch,pkg_component,_,pockets,_) in packages.items():
                    if component==pkg_component and pocket in pockets:
                        b=debs[name];raw+=stanza(name,version,pkg_arch,m.exact_pool(name),m.sha(b),len(b))
                self.assertTrue(raw)
                if (pocket,component,arch)==("noble","universe","amd64"):
                    # Fully fictitious signed compressed/uncompressed metadata
                    # now exercises the exact later projection on the full chain.
                    long_line=b"Unused-List: "+b"x"*(m.MAX_PARAGRAPH+12)+b"\n"
                    raw=raw.replace(b"Description:",long_line+b"Description:",1)
                packed=lzma.compress(raw)
                base=f"{component}/binary-{arch}/Packages"
                all_hashes[pocket][base]=m.pin(raw);all_hashes[pocket][base+".xz"]=m.pin(packed)
                downloads["dists/"+pocket+"/"+base+".xz"]=packed
            for pocket,hashes in all_hashes.items():downloads["dists/"+pocket+"/InRelease"]=release(pocket,hashes)
            for name,b in debs.items():downloads[m.exact_pool(name)]=b
            class DummyDownload:
                def __init__(self,deadline):self.total=0;self.used=set()
                def get(self,path,limit,label,expected=None):
                    if path in self.used:raise AssertionError("duplicate download")
                    self.used.add(path);raw=downloads[path]
                    if len(raw)>limit or expected is not None and len(raw)!=expected:raise AssertionError("fixture limit")
                    self.total+=len(raw);return raw
            def mock_release(raw,work,pocket,deadline):return m.release_rows(raw,pocket,m.signed_timestamp(status()))
            def mock_deb(raw,work,name,expected,deadline):
                m.exact_digest(raw,{"bytes":expected["bytes"],"sha256":expected["sha256"]},m.MAX_DEB,"DebDigestMismatch",name)
                return m.verify_package_tars(name,*package_tars(name,bodies[name]))
            with tempfile.TemporaryDirectory() as root,patch.object(m,"FixedDownload",DummyDownload),patch.object(m,"verify_release",mock_release),patch.object(m,"verify_deb",mock_deb):
                out=Path(root)/"output";receipt=m.acquire(Path(root)/"work",out,"abcde"*8,12)
                self.assertTrue(receipt["allNineRetainedPriorSampleBytesMatch"])
                self.assertEqual(len(receipt["publicArtifactMembers"]),15)
                self.assertEqual(len(receipt["packageEvidence"]),6)
                self.assertFalse(receipt["actualRuntimeOrActivation"])
                self.assertEqual((out/"receipt.json").read_bytes(),m.canonical(receipt))
                self.assertEqual(len(receipt["indexEvidence"]),7)
                self.assertEqual(receipt["indexEvidence"]["noble-security.universe.all"]["observation"],"SeparateAllIndexNotInSignedRelease")
                self.assertEqual(receipt["indexEvidence"]["noble.universe.amd64"]["xzFormat"],{"xzStreams":1,"xzPaddingBytes":0})
                projection=receipt["indexEvidence"]["noble.universe.amd64"]["indexProjection"]
                self.assertEqual(projection["ignoredLongLines"],1)
                self.assertEqual(projection["largestIgnoredLongLineBytes"],len(long_line))
                self.assertGreater(projection["stanzas"],0)
                with patch.object(m,"FixedDownload",side_effect=AssertionError("supplied proof cannot use network")):
                    verified=m.verify_supplied_public_artifact(out,"abcde"*8,12)
                    self.assertTrue(verified["suppliedPublicArchiveEvidenceMatches"])
                    self.assertFalse(verified["actualNativeAcquisitionIndependentlyProvenByThisFunction"])
                    # Expiry after the final supplied held/name membership
                    # fence, including outer descriptor cleanup, cannot pass.
                    clock=[1.0];old_final=m.HeldSuppliedArtifact.final
                    def late_supplied_final(self,expected):
                        old_final(self,expected);clock[0]=m.PROOF_SECONDS+2
                    with patch.object(m.time,"monotonic",side_effect=lambda:clock[0]),patch.object(m.HeldSuppliedArtifact,"final",late_supplied_final):
                        with self.assertRaises(m.Refused) as cm:m.verify_supplied_public_artifact(out,"abcde"*8,12)
                        self.assertEqual(cm.exception.code,"HostedProofDeadline")
                    with self.assertRaises(m.Refused):m.verify_supplied_public_artifact(out,"abcde"*8,13)
                    (out/"conmon.deb").write_bytes(b"bad invented archive")
                    with self.assertRaises(m.Refused):m.verify_supplied_public_artifact(out,"abcde"*8,12)
                # Fresh fictional acquisition: expiry during the final receipt
                # reread must refuse rather than emit a positive proof.
                clock=[1.0];old_bounded=m.bounded_file
                def late_output_receipt(path,limit,label):
                    raw=old_bounded(path,limit,label)
                    if Path(path).name=="receipt.json":clock[0]=m.PROOF_SECONDS+2
                    return raw
                with patch.object(m.time,"monotonic",side_effect=lambda:clock[0]),patch.object(m,"bounded_file",late_output_receipt):
                    with self.assertRaises(m.Refused) as cm:
                        m.acquire(Path(root)/"late-work",Path(root)/"late-output","abcde"*8,12,deadline=m.PROOF_SECONDS+1)
                    self.assertEqual(cm.exception.code,"HostedProofDeadline")

if __name__=="__main__":unittest.main()
