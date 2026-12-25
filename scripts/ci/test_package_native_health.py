import gzip
import io
import json
from pathlib import Path
import tempfile
import tarfile
import unittest

from package_native_health import FILES, MANIFEST, canonical, digest, stage, verify

SOURCE="a"*40


def package(extra=None, link=False, bad_manifest=False):
    files={name:("fictional source "+name).encode() for name in FILES}
    manifest={"schema":1,"source":SOURCE,"files":{name:{"sha256":digest(content),"length":len(content)} for name,content in files.items()}}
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


if __name__=="__main__":
    unittest.main()
