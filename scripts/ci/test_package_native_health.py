import gzip
import io
import json
from pathlib import Path
import tempfile
import tarfile
import unittest
from unittest.mock import patch

from package_native_health import FILES, MANIFEST, UNITS, canonical, change_current, checked_files, current_controller, digest, stage, verify

SOURCE="a"*40


def package(extra=None, link=False, bad_manifest=False, source=SOURCE, changes=None):
    files={name:("fictional source "+name).encode() for name in FILES}
    files.update(changes or {})
    manifest={"schema":1,"source":source,"files":{name:{"sha256":digest(content),"length":len(content)} for name,content in files.items()}}
    if bad_manifest:manifest["source"]="b"*40
    files[MANIFEST]=canonical(manifest)
    if extra:files[extra]=b"unapproved"
    out=io.BytesIO()
    with gzip.GzipFile(fileobj=out,mode="wb",mtime=0,filename="") as compressed:
        with tarfile.open(fileobj=compressed,mode="w",format=tarfile.USTAR_FORMAT) as tar:
            for index,(name,content) in enumerate(sorted(files.items())):
                p=tarfile.TarInfo(name);p.mode=0o644;p.size=len(content)
                if link and index==0:
                    p.type=tarfile.SYMTYPE;p.linkname="/unrelated";p.size=0
                    tar.addfile(p)
                else:tar.addfile(p,io.BytesIO(content))
    return out.getvalue()


class NativeHealthPackageTests(unittest.TestCase):
    def test_exact_source_only_manifest(self):
        body=package()
        result=verify(body,SOURCE,digest(body))
        self.assertEqual(len(FILES),result["files"])
        self.assertTrue(result["sourceOnly"])
        self.assertFalse(result["nativeInstallation"])
        self.assertFalse(result["activation"])

    def test_wrong_digest_source_links_and_extra_members_refused(self):
        body=package()
        for candidate,source,checksum in ((body,"b"*40,digest(body)),(body,SOURCE,"f"*64),
                                          (package(extra="../unexpected"),SOURCE,None),
                                          (package(link=True),SOURCE,None),(package(bad_manifest=True),SOURCE,None)):
            with self.assertRaises(ValueError):
                verify(candidate,source,checksum or digest(candidate))

    def test_stage_exact_inactive_version_and_idempotent_readback(self):
        body=package()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);prior=root/("b"*40);prior.mkdir(mode=0o700)
            (root/"current").symlink_to(prior,target_is_directory=True)
            first=stage(root,body,SOURCE,digest(body),minimum_free=0)
            self.assertTrue(first["staged"])
            self.assertFalse(first["alreadyStaged"] or first["activation"] or first["serviceChanged"])
            self.assertEqual(len(FILES)+1,first["filesVerified"])
            self.assertEqual(prior,(root/"current").resolve())
            before={p.relative_to(root/SOURCE):p.stat().st_ino for p in (root/SOURCE).rglob("*")}
            readback=stage(root,body,SOURCE,digest(body),minimum_free=0)
            self.assertTrue(readback["alreadyStaged"])
            self.assertEqual(before,{p.relative_to(root/SOURCE):p.stat().st_ino for p in (root/SOURCE).rglob("*")})

    def test_stage_refuses_tampered_partial_foreign_and_symlink_without_overwrite(self):
        body=package()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            with self.assertRaises(ValueError):stage(root,body,SOURCE,"f"*64,minimum_free=0)
            self.assertEqual([],list(root.iterdir()))
            target=root/SOURCE;target.mkdir(mode=0o700)
            marker=target/"preserve";marker.write_bytes(b"foreign")
            with self.assertRaises(ValueError):stage(root,body,SOURCE,digest(body),minimum_free=0)
            self.assertEqual(b"foreign",marker.read_bytes())
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);outside=root/"other";outside.mkdir(mode=0o700)
            (root/SOURCE).symlink_to(outside,target_is_directory=True)
            with self.assertRaises(ValueError):stage(root,body,SOURCE,digest(body),minimum_free=0)
            self.assertEqual([],list(outside.iterdir()))
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);stage(root,body,SOURCE,digest(body),minimum_free=0)
            file=root/SOURCE/FILES[0];file.write_bytes(b"changed")
            with self.assertRaises(ValueError):stage(root,body,SOURCE,digest(body),minimum_free=0)
            self.assertEqual(b"changed",file.read_bytes())


    def test_current_controller_matches_executing_path_and_all_installed_files(self):
        body=package()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            stage(root,body,SOURCE,digest(body),minimum_free=0)
            target=root/SOURCE
            (root/"current").symlink_to(target,target_is_directory=True)
            manifest=checked_files(body,SOURCE,digest(body))[MANIFEST]
            self.assertEqual({"source":SOURCE,"manifestSha256":digest(manifest),"filesVerified":len(FILES)+1},
                             current_controller(root,target))
            with self.assertRaises((ValueError,OSError)):
                current_controller(root,root/("b"*40))
            actual=target/FILES[0];original=actual.read_bytes()
            actual.write_bytes(b"changed content")
            with self.assertRaises((ValueError,OSError)):
                current_controller(root,target)
            actual.write_bytes(original);actual.chmod(0o644)
            with self.assertRaises((ValueError,OSError)):
                current_controller(root,target)
            actual.chmod(0o600)
            unexpected=target/"unexpected";unexpected.write_bytes(b"foreign")
            with self.assertRaises((ValueError,OSError)):
                current_controller(root,target)
            self.assertEqual(b"foreign",unexpected.read_bytes())

    def test_current_controller_refuses_symlink_and_wrong_manifest_source(self):
        body=package()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);stage(root,body,SOURCE,digest(body),minimum_free=0)
            target=root/SOURCE
            (root/"current").symlink_to(target,target_is_directory=True)
            snapshot=(target/MANIFEST).read_bytes()
            invalid=json.loads(snapshot);invalid["source"]="b"*40
            (target/MANIFEST).write_bytes(canonical(invalid))
            with self.assertRaises((ValueError,OSError)):
                current_controller(root,target)
            (target/MANIFEST).write_bytes(snapshot)
            path=target/FILES[0];payload=path.read_bytes()
            outside=root/"outside";outside.write_bytes(payload);outside.chmod(0o600)
            path.unlink();path.symlink_to(outside)
            with self.assertRaises((ValueError,OSError)):
                current_controller(root,target)
            self.assertEqual(payload,outside.read_bytes())

class TransitionTests(unittest.TestCase):
    def fixture(self,directory,changes=None):
        root=Path(directory)/"health";root.mkdir(mode=0o700)
        units=Path(directory)/"units";units.mkdir(mode=0o700)
        old=package()
        target="b"*40
        new=package(source=target,changes=changes or {"scripts/ci/package_native_health.py":b"fictional new inspected source"})
        before=(SOURCE,digest(old),old);after=(target,digest(new),new)
        for source,sha,body in (before,after):stage(root,body,source,sha,minimum_free=0)
        (root/"current").symlink_to(root/SOURCE,target_is_directory=True)
        for name,data in checked_files(old,SOURCE,digest(old)).items():
            if name in UNITS:
                f=units/Path(name).name;f.write_bytes(data);f.chmod(0o600)
        return root,units,before,after

    def test_one_checked_transition_and_exact_rollback_preserve_both_versions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root,units,before,after=self.fixture(temporary)
            old_inode=(root/SOURCE).stat().st_ino
            new_inode=(root/after[0]).stat().st_ino
            unit_files={p.name:p.read_bytes() for p in units.iterdir()}
            first=change_current(root,units,"123",before,after,minimum_free=0)
            self.assertFalse(first["alreadyChanged"] or first["runtimeActivated"] or first["unitChanged"])
            self.assertEqual(after[0],(root/"current").resolve().name)
            repeated=change_current(root,units,"123",before,after,minimum_free=0)
            self.assertTrue(repeated["alreadyChanged"])
            self.assertEqual(first["transitionId"],repeated["transitionId"])
            with self.assertRaises(ValueError):change_current(root,units,"124",before,after,minimum_free=0)
            restored=change_current(root,units,"125",after,before,rollback_of=first["transitionId"],minimum_free=0)
            self.assertEqual("rollback",restored["operation"])
            self.assertEqual(SOURCE,(root/"current").resolve().name)
            self.assertEqual(2,len(list((root/"transitions").iterdir())))
            self.assertEqual(old_inode,(root/SOURCE).stat().st_ino)
            self.assertEqual(new_inode,(root/after[0]).stat().st_ino)
            self.assertEqual(unit_files,{p.name:p.read_bytes() for p in units.iterdir()})

    def test_refuses_changed_units_tampered_target_and_foreign_current(self):
        with tempfile.TemporaryDirectory() as temporary:
            root,units,before,after=self.fixture(temporary,{UNITS[0]:b"changed unit"})
            with self.assertRaises(ValueError):change_current(root,units,"123",before,after,minimum_free=0)
            self.assertEqual(SOURCE,(root/"current").resolve().name)
            self.assertFalse((root/"transitions").exists())
        with tempfile.TemporaryDirectory() as temporary:
            root,units,before,after=self.fixture(temporary)
            path=root/after[0]/FILES[0];path.write_bytes(b"altered")
            with self.assertRaises(ValueError):change_current(root,units,"123",before,after,minimum_free=0)
            self.assertEqual(SOURCE,(root/"current").resolve().name)
            self.assertEqual(b"altered",path.read_bytes())
        with tempfile.TemporaryDirectory() as temporary:
            root,units,before,after=self.fixture(temporary)
            (root/"current").unlink();(root/"current").symlink_to(Path(temporary),target_is_directory=True)
            with self.assertRaises(ValueError):change_current(root,units,"123",before,after,minimum_free=0)
            self.assertEqual(Path(temporary),(root/"current").resolve())
        with tempfile.TemporaryDirectory() as temporary:
            root,units,before,after=self.fixture(temporary)
            units_file=units/Path(UNITS[0]).name;units_file.write_bytes(b"local change")
            with self.assertRaises(ValueError):change_current(root,units,"123",before,after,minimum_free=0)
            self.assertEqual(SOURCE,(root/"current").resolve().name)

    def test_failed_atomic_replace_is_not_retried_and_prior_is_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root,units,before,after=self.fixture(temporary)
            with patch("package_native_health.os.replace",side_effect=OSError("interrupted")) as replace:
                with self.assertRaises(OSError):change_current(root,units,"123",before,after,minimum_free=0)
                self.assertEqual(1,replace.call_count)
            self.assertEqual(SOURCE,(root/"current").resolve().name)
            self.assertEqual(1,len(list((root/"transitions").iterdir())))
            with patch("package_native_health.os.replace") as replace:
                with self.assertRaises(ValueError):change_current(root,units,"123",before,after,minimum_free=0)
                replace.assert_not_called()

    def test_lost_reply_after_replace_only_reconciles_existing_transition(self):
        with tempfile.TemporaryDirectory() as temporary:
            root,units,before,after=self.fixture(temporary)
            import os
            original=os.replace
            def lost_reply(*args):
                original(*args)
                raise OSError("lost after commit")
            with patch("package_native_health.os.replace",side_effect=lost_reply):
                with self.assertRaises(OSError):change_current(root,units,"123",before,after,minimum_free=0)
            with patch("package_native_health.os.replace") as replace:
                observed=change_current(root,units,"123",before,after,minimum_free=0)
                replace.assert_not_called()
            self.assertTrue(observed["alreadyChanged"])
            self.assertEqual(after[0],(root/"current").resolve().name)

    def test_rollback_only_reverses_exact_original_intent(self):
        with tempfile.TemporaryDirectory() as temporary:
            root,units,before,after=self.fixture(temporary)
            first=change_current(root,units,"123",before,after,minimum_free=0)
            other_source="c"*40;body=package(source=other_source)
            other=(other_source,digest(body),body)
            stage(root,body,other_source,other[1],minimum_free=0)
            with self.assertRaises(ValueError):
                change_current(root,units,"124",after,other,rollback_of=first["transitionId"],minimum_free=0)
            self.assertEqual(after[0],(root/"current").resolve().name)


if __name__=="__main__":
    unittest.main()
