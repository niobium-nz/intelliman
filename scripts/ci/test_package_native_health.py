import gzip
import io
import json
import tarfile
import unittest

from package_native_health import FILES, MANIFEST, canonical, digest, verify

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


if __name__=="__main__":
    unittest.main()
