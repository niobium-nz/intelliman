"""Invented full local Git fixtures only; no native access or credentials."""
import os
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from checked_release_pin import role_normalized
from onboarding_vendor_provenance import git_digest
import independent_sender_catalog_checkout as checkout
import independent_sender_native_caller as native
import poc_operator_checkout_status as status


class CheckoutTests(unittest.TestCase):
    def setUp(self):
        previous=os.umask(0o022);self.addCleanup(os.umask,previous)
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)/"project";self.root.mkdir()
        self.home=Path(temp.name)/"private";self.home.mkdir(mode=0o700)
        self.env=native._basic_env(str(self.home)) | checkout._GIT_ENV | {
            "GIT_AUTHOR_NAME":"fixture","GIT_AUTHOR_EMAIL":"fixture@example.invalid",
            "GIT_COMMITTER_NAME":"fixture","GIT_COMMITTER_EMAIL":"fixture@example.invalid"}
        self.git("init","-q")
        self.file=self.root/"src/Example.cs";self.file.parent.mkdir()
        self.original=b"// invented\r\nclass Example {}\r\n";self.file.write_bytes(self.original)
        self.other=self.root/"other.md";self.other.write_bytes(b"invented tracked ordinary source\n")
        self.git("add","src/Example.cs","other.md");self.git("commit","-qm","original")
        (self.root/".gitattributes").write_text("*.cs text eol=crlf\n")
        self.git("add",".gitattributes");self.git("commit","-qm","build source")
        self.build=self.git("rev-parse","HEAD").decode().strip()
        self.workflow=b"# invented protected workflow source only\n";self.workflow_blob=git_digest(self.workflow)
        wf=self.root/native._WORKFLOW;wf.parent.mkdir(parents=True);wf.write_bytes(self.workflow)
        self.record=role_normalized({"source":self.build,"run":42,"attempt":1,"image":"docker.io/niobiumnz/intelliman@sha256:"+"a"*64,
                                    "image_id":"sha256:"+"b"*64,"role":"sender","environment":"TEST","queueContract":"SourcePublicationV3"},"sender-test")
        target=self.root/checkout._RELEASE;target.parent.mkdir(parents=True);target.write_bytes(self.record)
        self.git("add",native._WORKFLOW,checkout._RELEASE);self.git("commit","-qm","fixed role source")
        self.source=self.git("rev-parse","HEAD").decode().strip()
        self.file.unlink();self.git("checkout","HEAD","--","src/Example.cs")
        self.assertEqual(self.git(*status._STATUS),b" M src/Example.cs\0")

    def git(self,*args):
        return subprocess.run(("/usr/bin/git","--no-replace-objects","-C",str(self.root),*args),env=self.env,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True).stdout

    def verify(self,source=None,workflow=None,record=None):
        return checkout._local_checkout(self.root,self.home,self.source if source is None else source,
              self.workflow_blob if workflow is None else workflow,self.record if record is None else record,self.git)

    def refuse(self,**kwargs):
        with self.assertRaises((ValueError,subprocess.CalledProcessError,OSError)):
            self.verify(**kwargs)

    def test_exact_raw_original_crlf_and_role_release(self):
        self.assertEqual(self.verify(),self.build)
        self.assertEqual(self.file.read_bytes(),self.original)
        self.assertEqual(self.git(*status._STATUS),b" M src/Example.cs\0")
        self.refuse(workflow="c"*40);self.refuse(record=self.record+b"\n");self.refuse(source=self.build)

    def test_true_raw_mode_and_index_dirt_refused(self):
        self.file.write_bytes(self.original+b"// changed\r\n");self.refuse()
        self.file.write_bytes(self.original);self.file.chmod(0o755);self.refuse();self.file.chmod(0o644)
        self.git("add","src/Example.cs");self.refuse()

    def test_dirty_other_and_ignored_source_refused(self):
        p=self.root/native._WORKFLOW;p.write_bytes(self.workflow+b"# changed\n");self.refuse();p.write_bytes(self.workflow)
        untracked=self.root/"hidden";untracked.write_bytes(b"invented");self.refuse()
        (self.root/".git/info/exclude").write_text("hidden\n");self.refuse();untracked.unlink()
        self.assertEqual(self.verify(),self.build)

    def test_local_global_and_git_configuration_overrides_refused(self):
        attr=self.home/".config/git/attributes";attr.parent.mkdir(parents=True);attr.write_text("*.cs -text\n");self.refuse();attr.unlink()
        attr=self.root/".git/info/attributes";attr.write_text("*.cs -text\n");self.refuse();attr.unlink()
        for name,value in (("core.filemode","false"),("core.sparsecheckout","true"),("core.ignorecase","true"),
                           ("core.excludesfile","/invented/ignored"),("http.proxy","http://invented.invalid"),
                           ("remote.origin.promisor","true"),("credential.helper","invented")):
            self.git("config","--local",name,value);self.refuse();self.git("config","--local","--unset-all",name)
            if name=="core.filemode":self.git("config","--local",name,"true")
        self.assertEqual(self.verify(),self.build)

    def test_actual_same_size_dirt_masked_from_clean_git_status_refused(self):
        # Establish an invented normalized C# build followed by its new exact
        # sender record so the baseline itself is both fresh and clean.
        self.git("add","src/Example.cs");self.git("commit","-qm","normalized build")
        self.build=self.git("rev-parse","HEAD").decode().strip()
        record=json.loads(self.record);record["source"]=self.build;self.record=role_normalized(record,"sender-test")
        (self.root/checkout._RELEASE).write_bytes(self.record);self.git("add",checkout._RELEASE);self.git("commit","-qm","fresh release record")
        self.source=self.git("rev-parse","HEAD").decode().strip()
        self.file.unlink();self.git("checkout","HEAD","--","src/Example.cs")
        p=self.other;old=p.stat();before=old.st_mtime_ns-10_000_000_000
        os.utime(p,ns=(old.st_atime_ns,before));self.git("update-index","--refresh")
        self.assertEqual(self.git(*status._STATUS),b"");self.assertEqual(self.verify(),self.build)
        self.git("config","--local","core.trustctime","false");self.git("config","--local","core.checkStat","minimal")
        original=p.read_bytes();altered=bytes([original[0]^1])+original[1:];p.write_bytes(altered)
        os.utime(p,ns=(old.st_atime_ns,before))
        self.assertNotEqual(p.read_bytes(),original);self.assertEqual(len(altered),len(original))
        self.assertEqual(self.git(*status._STATUS),b"")  # real Git stat override hides changed bytes
        self.refuse()
        for key in ("core.trustctime","core.checkStat"):self.git("config","--local","--unset-all",key)
        # The actual status cache may still report clean after the unsafe
        # override is removed; independently rehashing every original tracked
        # file is required to refuse the hidden ordinary non-selected path.
        self.refuse()

    def test_unknown_stat_and_cache_local_overrides_refuse(self):
        for key,value in (("core.trustctime","false"),("core.checkStat","minimal"),("core.untrackedCache","true"),("feature.manyFiles","true")):
            self.git("config","--local",key,value);self.refuse();self.git("config","--local","--unset-all",key)
        self.assertEqual(self.verify(),self.build)

    def test_preexisting_untracked_cache_extension_cannot_hide_new_untracked_or_ignored(self):
        # An index extension can remain even with no local cache setting.
        # Fixed read adapter explicitly disables it for *every* status read.
        self.git("update-index","--untracked-cache")
        self.assertIn(b"UNTR",(self.root/".git/index").read_bytes())
        self.git(*status._STATUS)
        self.assertEqual(self.verify(),self.build)
        original=self.root.stat();p=self.root/"new-untracked";p.write_bytes(b"invented")
        os.utime(self.root,ns=(original.st_atime_ns,original.st_mtime_ns));self.refuse();p.unlink()
        (self.root/".git/info/exclude").write_text("new-ignored\n")
        original=self.root.stat();p=self.root/"new-ignored";p.write_bytes(b"invented")
        os.utime(self.root,ns=(original.st_atime_ns,original.st_mtime_ns));self.refuse();p.unlink()
        self.assertEqual(self.verify(),self.build)

    def test_replacement_partial_and_graft_paths_refused(self):
        self.git("replace",self.source,self.build);self.refuse();self.git("replace","-d",self.source)
        for name in ("shallow","info/sparse-checkout","info/grafts","objects/info/alternates","objects/pack/fixture.promisor"):
            p=self.root/".git"/name;p.write_bytes(b"invented\n");self.refuse();p.unlink()
        self.assertEqual(self.verify(),self.build)

    def test_actual_changed_build_inputs_refused_even_when_current_clean(self):
        self.file.write_bytes(self.original+b"// changed build\r\n");self.git("add","src/Example.cs");self.git("commit","-qm","stale build")
        self.source=self.git("rev-parse","HEAD").decode().strip()
        self.refuse()

    def test_selected_workflow_and_record_raw_bytes_required_independently_of_status(self):
        # Invented status seam falsely reports the prior ordinary inventory
        # while a selected file has changed after that read. Raw selected
        # identity remains mandatory rather than depending on status alone.
        for path in (native._WORKFLOW,checkout._RELEASE):
            p=self.root/path;original=p.read_bytes();exact=self.git
            def misleading(*args):
                if args==("-c","core.untrackedCache=false",*status._STATUS):return b" M src/Example.cs\0"
                return exact(*args)
            p.write_bytes(original+b" ")
            with patch.object(self,"git",side_effect=misleading):self.refuse()
            p.write_bytes(original)
            self.assertEqual(self.verify(),self.build)

    def test_repeated_original_mode_and_private_config_change_refused(self):
        exact=status._source_bytes;calls=0
        def late(root,name):
            nonlocal calls
            calls+=1
            if calls==3:self.file.write_bytes(self.original+b"// late\r\n")
            return exact(root,name)
        with patch.object(status,"_source_bytes",side_effect=late):self.refuse()
        self.assertGreaterEqual(calls,3)

    def test_fixed_wrapper_categorical_error_and_no_ambient_env(self):
        commands=[]
        def command(args,env,deadline):
            commands.append(args)
            self.assertEqual(args[:4],("/usr/bin/git","--no-replace-objects","-c","core.untrackedCache=false"))
            self.assertEqual(env,native._basic_env(str(self.home)) | checkout._GIT_ENV)
            return self.git(*args[2:])
        with patch.object(native,"_ROOT",self.root),patch.object(native,"_trusted_executable",return_value="/usr/bin/git"),patch.object(native,"_bounded_command",side_effect=command):
            self.assertEqual(checkout._verify_checkout(self.source,self.workflow_blob,self.record,str(self.home),10**12),self.build)
            self.file.write_bytes(self.original+b"// changed\r\n")
            with self.assertRaisesRegex(ValueError,"^Independent protected TEST sender catalog checkout is unconfirmed[.]$") as err:
                checkout._verify_checkout(self.source,self.workflow_blob,self.record,str(self.home),10**12)
            self.assertIsNone(err.exception.__cause__);self.assertIsNone(err.exception.__context__)
        self.assertTrue(commands)


if __name__=="__main__":unittest.main()
