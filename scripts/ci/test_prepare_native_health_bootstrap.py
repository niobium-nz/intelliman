import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from native_health_handoff import PACKAGE
from package_native_health import checked_files,canonical,digest,MANIFEST
from native_health_guardian_bootstrap import DEFINITION
from prepare_native_health_bootstrap import reopen_historical,historical_candidate,prepare,TOOLKIT
from test_native_health_guardian_bootstrap import old_package,SOURCE,NEXT
from test_package_native_health import package


def old_zip():
    old,files,definition=old_package(embedded=False)
    receipt={"source":SOURCE,"packageSha256":digest(old),"files":len(files)-1,"sourceOnly":True,
             "nativeInstallation":False,"activation":False}
    raw=io.BytesIO()
    with zipfile.ZipFile(raw,"w") as z:
        z.writestr(PACKAGE,old);z.writestr("receipt.json",canonical(receipt))
        z.writestr("SHA256SUMS",(digest(old)+"  "+PACKAGE+"\n").encode())
    blob=raw.getvalue()
    selection={"source":SOURCE,"run":123,"artifactId":456,"artifactSize":len(blob),"artifactDigest":"sha256:"+digest(blob)}
    return blob,selection,old,files,definition

class PrepareTests(unittest.TestCase):
    def test_exact_historical_archive_receipt_external_definition_and_zip_hash(self):
        blob,selection,old,files,definition=old_zip()
        got,readback,receipt=reopen_historical(blob,selection,definition)
        self.assertEqual(old,got);self.assertEqual(files,readback);self.assertEqual(digest(files[MANIFEST]),receipt["manifestSha256"])
        with self.assertRaises(ValueError):reopen_historical(blob,selection,b"FILES=()")
        with self.assertRaises(ValueError):reopen_historical(blob,{**selection,"artifactDigest":"sha256:"+"f"*64},definition)

    def test_prepare_only_public_exact_two_archives_fixed_toolkit_and_checksums(self):
        blob,selection,old,files,definition=old_zip()
        old_body,old_files,old_receipt=reopen_historical(blob,selection,definition)
        new=package(source=NEXT)
        receipt={"source":NEXT,"run":124,"artifactId":457,"artifactDigest":"sha256:"+"a"*64,"packageSha256":digest(new)}
        v={"source":NEXT,"packageSha256":digest(new),"manifestSha256":digest(checked_files(new,NEXT,digest(new))[MANIFEST])}
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)/"bundle"
            proof=prepare(directory,"125",NEXT,SOURCE,
                          history=lambda *_:(old_body,old_files,old_receipt,definition),
                          candidate_reader=lambda *_:(new,receipt,v),extras=lambda _,name:("public "+name).encode())
            self.assertTrue(proof["sourceOnly"]);self.assertFalse(proof["activation"] or proof["nativeInstallation"])
            data=json.loads((directory/"bootstrap-input"/"selection.json").read_bytes())
            self.assertEqual(SOURCE,data["prior"]["source"]);self.assertEqual(NEXT,data["candidate"]["source"])
            self.assertEqual(definition,(directory/"bootstrap-input"/"prior-definition.py").read_bytes())
            for name in TOOLKIT:self.assertEqual(("public "+name).encode(),(directory/"toolkit"/name).read_bytes())
            checks=(directory/"SHA256SUMS").read_text().splitlines()
            for line in checks:
                sha,name=line.split("  ",1)
                self.assertEqual(sha,digest((directory/name).read_bytes()))
            self.assertEqual(len(checks)+1,len([p for p in directory.rglob("*") if p.is_file()]))
            with self.assertRaises(ValueError):
                prepare(directory,"125",NEXT,SOURCE,history=lambda *_:self.fail("must not reopen"))

    def test_historical_source_wrong_ancestry_refused_before_any_artifact_access(self):
        with self.assertRaises(ValueError):
            historical_candidate(SOURCE,NEXT,read_api=lambda *_:self.fail("must not access"),is_ancestor=lambda *_:False)

if __name__=="__main__":unittest.main()
