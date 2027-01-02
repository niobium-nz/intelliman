"""Invented native-shaped actual local Git checkout; no network/credentials."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import poc_operator_checkout_status as status


class LocalCheckoutTests(unittest.TestCase):
    def setUp(self):
        previous = os.umask(0o022)
        self.addCleanup(os.umask, previous)
        self.temp = tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)/"intelliman/intelliman";self.root.mkdir(parents=True)
        self.env={"PATH":"/usr/bin:/bin","HOME":"/nonexistent","LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1",
                  "GIT_CONFIG_GLOBAL":"/dev/null","GIT_ATTR_NOSYSTEM":"1","GIT_NO_LAZY_FETCH":"1","GIT_ALLOW_PROTOCOL":"",
                  "GIT_AUTHOR_NAME":"fixture","GIT_AUTHOR_EMAIL":"fixture@example.invalid","GIT_COMMITTER_NAME":"fixture","GIT_COMMITTER_EMAIL":"fixture@example.invalid"}
        self.git("init","-q")
        p = self.root/"src/Example.cs";p.parent.mkdir();self.original = b"// invented\r\nclass Example {}\r\n";p.write_bytes(self.original);self.file=p
        # Reproduce an actual tracked CRLF original predating the text/eol rule.
        self.git("add","src/Example.cs"); self.git("-c","core.hooksPath=/dev/null","commit","-qm","invented original")
        (self.root/".gitattributes").write_text("*.cs text eol=crlf\n")
        self.git("add",".gitattributes");self.git("-c","core.hooksPath=/dev/null","commit","-qm","invented attributes")
        self.source=self.git("rev-parse","HEAD").decode().strip()
        # Re-materialize the exact original current source in a real Git worktree.
        self.file.unlink();self.git("checkout","HEAD","--","src/Example.cs")
        self.assertEqual(self.file.read_bytes(),self.original)
        self.assertEqual(self.git(*status._STATUS),b" M src/Example.cs\0")

    def git(self,*args):
        return subprocess.run(("/usr/bin/git","--no-replace-objects","-C",str(self.root),*args),env=self.env,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True).stdout

    def verify(self):
        return status.verify_historical_checkout_status(self.root,self.source,self.git)

    def refuse(self):
        with self.assertRaisesRegex(status.CheckoutStatusError,"^Historical checkout status is unconfirmed[.]$") as error:
            self.verify()
        self.assertIsNone(error.exception.__cause__);self.assertIsNone(error.exception.__context__)

    def test_exact_original_raw_false_positive_only(self):
        self.assertIsNone(self.verify());self.assertEqual(self.file.read_bytes(),self.original)
        self.assertEqual(self.git(*status._STATUS),b" M src/Example.cs\0")
        self.file.write_bytes(self.original.replace(b"\r\n",b"\n"));self.refuse()

    def test_true_change_alias_and_staging_refuse(self):
        self.file.write_bytes(self.original+b"// actual different bytes\r\n");self.refuse()
        self.file.write_bytes(self.original);self.file.chmod(0o755);self.refuse();self.file.chmod(0o644)
        alias=self.root/"alias.cs";alias.write_bytes(self.original);self.file.unlink();self.file.symlink_to(alias);self.refuse()
        self.file.unlink();self.file.hardlink_to(alias);self.refuse();self.file.unlink();alias.unlink();self.file.write_bytes(self.original)
        self.git("add","src/Example.cs");self.refuse()

    def test_untracked_ignored_or_non_csharp_status_refuses(self):
        p=self.root/"unexpected";p.write_bytes(b"invented");self.refuse();p.unlink()
        ignored=self.root/"hidden";ignored.write_bytes(b"invented")
        (self.root/".git/info/exclude").write_text("hidden\n");self.refuse();ignored.unlink()
        attr=self.root/".git/info/attributes";attr.write_text("*.cs -text\n");self.refuse();attr.unlink()
        self.git("config","--local","core.attributesfile",str(self.root/"fictional-global-attributes"));self.refuse()

    def test_disabled_or_ambiguous_filemode_refuses_even_empty_status(self):
        # Make the current C# original normalized in this separate invented
        # commit so the ordinary status is genuinely empty before mode drift.
        self.git("add","src/Example.cs");self.git("-c","core.hooksPath=/dev/null","commit","-qm","invented normal tracked file")
        self.source=self.git("rev-parse","HEAD").decode().strip()
        self.file.unlink();self.git("checkout","HEAD","--","src/Example.cs")
        self.assertEqual(self.git(*status._STATUS),b"")
        self.assertIsNone(self.verify())
        self.git("config","--local","core.filemode","false")
        self.file.chmod(0o755)
        self.assertEqual(self.git(*status._STATUS),b"")
        self.refuse()
        self.file.chmod(0o644)
        self.git("config","--local","core.filemode","true")
        self.git("config","--local","--add","core.filemode","true")
        self.refuse()

    def test_disabled_filemode_cannot_mask_other_tracked_path(self):
        # An unrelated tracked executable-bit change is hidden while the
        # original CRLF C# false-positive status stays exactly the same.
        self.git("config","--local","core.filemode","false")
        (self.root/".gitattributes").chmod(0o755)
        self.assertEqual(self.git(*status._STATUS),b" M src/Example.cs\0")
        self.refuse()

    def test_repeated_raw_status_guard_detects_same_status_drift(self):
        exact=status._source_bytes;calls=0
        def drift(root,name):
            nonlocal calls
            calls+=1
            if calls==2:self.file.write_bytes(self.original+b"// changed after first read\r\n")
            return exact(root,name)
        with patch.object(status,"_source_bytes",side_effect=drift):self.refuse()
        self.assertEqual(calls,2)


if __name__ == "__main__":unittest.main()
