from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

import bundle_catalog_runtime as bundler
from onboarding_vendor_provenance import ENTRY, MODULES, RECIPE, git_digest, verified_vendor_sha256

ROOT = Path(__file__).resolve().parents[2]
SOURCE = "a" * 40
ACTUAL_VENDOR = sha256(bundler.bundle(ENTRY).encode()).hexdigest()


def blob(path, data):
    return {"path":path,"type":"file","encoding":"base64","size":len(data),
            "sha":git_digest(data),"content":b64encode(data).decode("ascii")}


def vendor_fixture(source, overrides=None):
    values={}
    for p in (RECIPE, *(path for _,path in MODULES)):
        raw=(ROOT / p).read_bytes() if not overrides or p not in overrides else overrides[p]
        values[f"contents/{p}?ref={source}"]=blob(p,raw)
    return values


class VendorProvenanceTests(unittest.TestCase):
    def test_actual_checkout_matches_independent_immutable_blob_reconstruction(self):
        self.assertEqual(ACTUAL_VENDOR,verified_vendor_sha256(SOURCE,vendor_fixture(SOURCE).__getitem__))

    def test_exact_source_unicode_and_universal_newline_matches_original_bundler(self):
        changed=MODULES[0][1]
        data="/* fictional é */\r\nmodule.exports = {};\r".encode("utf-8")
        responses=vendor_fixture(SOURCE,{changed:data})
        with TemporaryDirectory() as folder:
            file=Path(folder)/"claim.cjs";file.write_bytes(data)
            with patch.dict(bundler.MODULES,{MODULES[0][0]:file}):
                wanted=sha256(bundler.bundle(ENTRY).encode()).hexdigest()
        self.assertNotEqual(ACTUAL_VENDOR,wanted)
        self.assertEqual(wanted,verified_vendor_sha256(SOURCE,responses.__getitem__))

    def test_unrecognized_recipe_and_wrong_blob_metadata_never_qualify(self):
        responses=vendor_fixture(SOURCE,{RECIPE:b"# other recipe"})
        with self.assertRaises(ValueError):verified_vendor_sha256(SOURCE,responses.__getitem__)
        for field,value in (("sha","c"*40),("size",7),("encoding","utf-8"),("type","symlink"),("content","@@@")):
            responses=vendor_fixture(SOURCE)
            responses[f"contents/{MODULES[1][1]}?ref={SOURCE}"][field]=value
            with self.assertRaises(ValueError):verified_vendor_sha256(SOURCE,responses.__getitem__)
        with self.assertRaises(ValueError):verified_vendor_sha256("main",self.fail)
        missing=vendor_fixture(SOURCE);missing.pop(f"contents/{MODULES[2][1]}?ref={SOURCE}")
        with self.assertRaises(KeyError):verified_vendor_sha256(SOURCE,missing.__getitem__)


if __name__=="__main__":unittest.main()
