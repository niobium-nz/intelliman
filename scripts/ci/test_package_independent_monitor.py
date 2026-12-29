"""Pure public package and placed-file custody checks, no native host."""
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import package_independent_monitor as package

SOURCE, TREE, RUN = "1" * 40, "2" * 40, 12345
RECORD = {"source": "3" * 40, "run": 111, "attempt": 1,
          "image": "docker.io/niobiumnz/intelliman@sha256:" + "4" * 64,
          "image_id": "sha256:" + "5" * 64, "role": "monitor",
          "environment": "TEST", "queueContract": "SourcePublicationV3"}


def examples():
    files = {name: ("fictional public " + name + "\n").encode() for name in package.FILES}
    files[package.PIN] = (json.dumps(RECORD, sort_keys=True, indent=2) + "\n").encode()
    return files


def expected(files, body):
    return dict(expected_source=SOURCE, expected_tree=TREE, expected_fixture_run=RUN,
                expected_record_sha256=package.digest(files[package.PIN]), expected_package_sha256=package.digest(body))


def selected(files):
    return files | {package.MANIFEST: package.canonical(package.manifest(files, SOURCE, TREE, RUN))}


def archived(raw):
    blob = io.BytesIO()
    with gzip.GzipFile(filename="", fileobj=blob, mode="wb", compresslevel=9, mtime=0) as out:
        out.write(raw)
    return blob.getvalue()


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.files = examples()
        self.body = package.create(self.files, SOURCE, TREE, RUN)

    def test_exact_canonical_public_package_deterministic(self):
        self.assertEqual(self.body, package.create(dict(reversed(list(self.files.items()))), SOURCE, TREE, RUN))
        checked, files = package.verify(self.body, **expected(self.files, self.body))
        self.assertEqual(files, self.files)
        self.assertEqual(checked["monitorRecord"], RECORD)
        self.assertEqual(set(checked["files"]), set(package.FILES))
        self.assertFalse(checked["actualNativeRegistrationVerified"])
        self.assertFalse(checked["actualInstallation"])
        self.assertFalse(checked["activation"])
        self.assertNotIn("scripts/ci/catalog-release.json", files)
        self.assertNotIn("scripts/ci/direct-release.json", files)

    def test_protected_exact_workflow_first_attempt_package_gate(self):
        valid = {"GITHUB_ACTIONS":"true","GITHUB_REPOSITORY":"niobium-nz/intelliman",
                 "GITHUB_REF":"refs/heads/main","GITHUB_REF_PROTECTED":"true",
                 "GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_RUN_ATTEMPT":"1",
                 "GITHUB_WORKFLOW_REF":"niobium-nz/intelliman/.github/workflows/edge-staging.yml@refs/heads/main",
                 "GITHUB_WORKFLOW_SHA":SOURCE,"GITHUB_SHA":SOURCE,"GITHUB_RUN_ID":str(RUN),
                 "INDEPENDENT_MONITOR_PACKAGE":"true"}
        for name,bad in [("GITHUB_RUN_ATTEMPT","2"),("GITHUB_REF_PROTECTED","false"),
                         ("GITHUB_WORKFLOW_REF","another"),("GITHUB_WORKFLOW_SHA","a"*40),
                         ("GITHUB_EVENT_NAME","push"),("INDEPENDENT_MONITOR_PACKAGE","false")]:
            with self.subTest(name=name),patch.dict(os.environ,valid|{name:bad},clear=True), \
                    patch.object(package,"git_read") as git, self.assertRaises(ValueError):
                package.main("/fictional/no-output")
            git.assert_not_called()

    def test_single_bounded_member_and_expected_identity(self):
        for key, wrong in [("expected_source", "a" * 40), ("expected_tree", "b" * 40),
                           ("expected_fixture_run", RUN + 1), ("expected_record_sha256", "0" * 64),
                           ("expected_package_sha256", "0" * 64)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                package.verify(self.body, **(expected(self.files, self.body) | {key: wrong}))
        for raw in [self.body + b"extra", self.body + self.body, self.body[:-1], b"not-gzip",
                    archived(b"0" * (package.MAX_TAR + 1)),
                    archived(package.canonical_tar(selected(self.files)) + b"\x00" * 512)]:
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                package.verify(raw, **expected(self.files, raw))

    def test_refuse_wrong_role_noncanonical_record_and_extra_members(self):
        for field, value in [("role","sender"), ("environment","PROD"), ("queueContract","legacy"),
                             ("attempt", True), ("run", -1)]:
            files = self.files | {package.PIN: (json.dumps(RECORD | {field:value},indent=2,sort_keys=True)+"\n").encode()}
            with self.subTest(field=field), self.assertRaises(ValueError):
                package.create(files,SOURCE,TREE,RUN)
        for files in [self.files | {"other.json": b"not permitted"},
                      {key:value for key,value in self.files.items() if key != package.PIN},
                      self.files | {package.PIN: json.dumps(RECORD).encode()}]:
            with self.assertRaises(ValueError):
                package.create(files,SOURCE,TREE,RUN)
        for name in ["/outside", "../outside", "scripts/ci/catalog-release.json"]:
            raw=archived(package.canonical_tar(selected(self.files)|{name:b"private invented"}))
            with self.assertRaises(ValueError):
                package.verify(raw,**expected(self.files,raw))

    def test_links_wrong_modes_duplicate_and_pax_are_not_package(self):
        for kind in ["symlink","hardlink","mode","duplicate","pax"]:
            buf=io.BytesIO()
            with tarfile.open(fileobj=buf,mode="w",format=tarfile.PAX_FORMAT) as archive:
                for name, data in sorted(selected(self.files).items()):
                    info=tarfile.TarInfo(name);info.mode=0o644;info.size=len(data)
                    if name == package.PIN:
                        if kind=="symlink": info.type=tarfile.SYMTYPE
                        if kind=="hardlink": info.type=tarfile.LNKTYPE
                        if kind in ("symlink","hardlink"): info.linkname="other";info.size=0
                        if kind=="mode": info.mode=0o777
                        if kind=="pax": info.pax_headers={"comment":"invented"}
                    archive.addfile(info,io.BytesIO(data) if info.isfile() else None)
                    if name==package.PIN and kind=="duplicate": archive.addfile(info,io.BytesIO(data))
            raw=archived(buf.getvalue())
            with self.subTest(kind=kind),self.assertRaises(ValueError):
                package.verify(raw,**expected(self.files,raw))

    def place(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for name,data in selected(self.files).items():
            path=root/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data);path.chmod(0o644)
        return root

    def test_placed_package_refuses_effective_uid_and_nested_directory_replacement(self):
        root=self.place()
        guard=package.VerifiedLocalPackage(root,self.body,**expected(self.files,self.body))
        with patch.object(package.os,"geteuid",return_value=os.getuid()+1),self.assertRaises(ValueError):
            guard.check()
        original=package.held_checked_leaf
        displaced=root/"scripts/ci"
        old=Path(self.enterContext(tempfile.TemporaryDirectory()))/"displaced"
        moved=False

        def replace_after_sample(parent,leaf,**kwargs):
            nonlocal moved
            data=original(parent,leaf,**kwargs)
            if not moved:
                moved=True
                # Harmless local fixture: equal member bytes in a replaced
                # directory are not the same held directory attachment.
                displaced.rename(old)
                displaced.mkdir()
                for path in old.iterdir():
                    (displaced/path.name).write_bytes(path.read_bytes())
                    (displaced/path.name).chmod(0o644)
            return data

        with patch.object(package,"held_checked_leaf",side_effect=replace_after_sample),self.assertRaises(ValueError):
            guard.check()
        self.assertTrue(moved)

    def test_late_in_place_selected_leaf_drift_does_not_hide_behind_stable_directory(self):
        root=self.place()
        guard=package.VerifiedLocalPackage(root,self.body,**expected(self.files,self.body))
        first=root/package.FILES[0]
        parent_before=package.epoch(first.parent.lstat())
        original=package.held_checked_leaf
        opened=[]
        calls=0

        def drift_after_earlier_read(parent,leaf,**kwargs):
            nonlocal calls
            fd,identity,raw=original(parent,leaf,**kwargs)
            opened.append(fd);calls+=1
            if calls==2:
                # Same-byte-count in-place fictional modification of the
                # previously read file; no directory entry changes.
                old=first.read_bytes()
                first.write_bytes(b"z"+old[1:])
                self.assertEqual(package.epoch(first.parent.lstat()),parent_before)
            return fd,identity,raw

        with patch.object(package,"held_checked_leaf",side_effect=drift_after_earlier_read),self.assertRaises(ValueError):
            guard.check()
        self.assertGreaterEqual(calls,2)
        # Every expected opened leaf is closed even after a late refusal.
        for fd in opened:
            with self.assertRaises(OSError): os.fstat(fd)

    def test_placed_membership_rejects_foreign_names_without_arbitrary_walk(self):
        root=self.place()
        guard=package.VerifiedLocalPackage(root,self.body,**expected(self.files,self.body))
        (root/"scripts/ci"/"unexpected").write_text("invented")
        with patch.object(package.os,"walk",side_effect=AssertionError("arbitrary walk")),self.assertRaises(ValueError):
            guard.check()

    def test_placed_package_checks_all_bytes_and_metadata(self):
        root=self.place()
        guard=package.VerifiedLocalPackage(root,self.body,**expected(self.files,self.body))
        guard.check()
        exposed=guard.summary;exposed["monitorRecord"]["image"]="changed"
        self.assertEqual(guard.summary["monitorRecord"],RECORD)
        pin=root/package.PIN;old=pin.read_bytes()
        for raw in [old+b" ", old.replace(b'"monitor"',b'"sender"')]:
            pin.write_bytes(raw)
            with self.assertRaises(ValueError): guard.check()
        pin.write_bytes(old)
        pin.chmod(0o600)
        with self.assertRaises(ValueError): guard.check()
        pin.chmod(0o644)
        extra=root/"extra"
        extra.write_bytes(b"invented")
        with self.assertRaises(ValueError): guard.check()
        extra.unlink()
        (root/"foreign").mkdir()
        with self.assertRaises(ValueError): guard.check()
        (root/"foreign").rmdir()
        pin.unlink();pin.symlink_to(root/package.MANIFEST)
        with self.assertRaises((ValueError,OSError)): guard.check()
