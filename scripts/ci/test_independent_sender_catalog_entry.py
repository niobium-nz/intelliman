"""Invented original Git, runner command-file and isolated source-loader tests."""
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import independent_sender_catalog_entry as entry

_SOURCE=Path(entry.__file__).read_bytes()
_FLAGS=("actual_provenance_verified","actual_completeness_verified","actual_currentness_verified","actual_continuity_verified",
        "actual_permission_verified","actual_approval_verified","actual_custody_verified","actual_provider_membership_verified","authority_verified")
_CATEGORY={"stage":"private-catalog-candidate-derived",**{f:False for f in _FLAGS}}
_BOOT=("from invented_catalog_original import candidate\n"
       "def _preflight(env):\n return {'stage':'protected-source-preflight-complete','authority_verified':False}\n"
       "def _run(env):\n return candidate\n"
       "def _categorical(result):\n return "+repr(_CATEGORY)+"\n").encode()


def pin(raw):return hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()


class Fiction:
    def __init__(self,test,body=_BOOT):
        old=os.umask(0o077);test.addCleanup(os.umask,old)
        self.tmp=tempfile.TemporaryDirectory();test.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)/"_work/intelliman/intelliman";self.root=root;self.ci=root/"scripts/ci";self.ci.mkdir(parents=True)
        self.temp=root.parents[1]/"_temp";self.temp.mkdir();self.commands=self.temp/"_runner_file_commands";self.commands.mkdir()
        self.command=self.commands/"set_env_12345678-1234-1234-1234-123456789abc";self.command.touch()
        self.env=dict(entry._GIT_ENV,GIT_AUTHOR_NAME="invented",GIT_AUTHOR_EMAIL="invented@example.invalid",GIT_COMMITTER_NAME="invented",GIT_COMMITTER_EMAIL="invented@example.invalid")
        self.git("init","-q");(self.ci/entry._ENTRY).write_bytes(_SOURCE);(self.ci/entry._BOOTSTRAP).write_bytes(body)
        (self.ci/"invented_catalog_original.py").write_bytes(b"candidate = 'invented private binding'\n")
        self.git("add","scripts/ci");self.git("-c","core.hooksPath=/dev/null","commit","-qm","invented")
        self.source=self.git("rev-parse","HEAD").decode().strip()
        self.runner={"GITHUB_ACTIONS":"true","GITHUB_REPOSITORY":"niobium-nz/intelliman","GITHUB_REPOSITORY_ID":"1495945697",
          "GITHUB_REF":"refs/heads/main","GITHUB_REF_TYPE":"branch","GITHUB_REF_PROTECTED":"true","GITHUB_RUN_ATTEMPT":"1",
          "GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_JOB":"sender-native-readback","GITHUB_WORKFLOW_SHA":self.source,"GITHUB_SHA":self.source,"GITHUB_RUN_ID":"22",
          "GITHUB_WORKFLOW_REF":"niobium-nz/intelliman/.github/workflows/independent-sender-native-readback.yml@refs/heads/main",
          "GITHUB_SERVER_URL":"https://github.com","GITHUB_API_URL":"https://api.github.com","STAGE":"TEST","RESOURCE_GROUP":"rg-intelliman-test",
          "LOCATION":"westus2","AZURE_RESOURCE_PREFIX":"intelliman","INTELLIMAN_SENDER_NATIVE_OPERATION":"collect-sender-catalog",
          "INTELLIMAN_SENDER_CATALOG_INTENT_SHA256":"9"*64,"GITHUB_WORKSPACE":str(root),"RUNNER_TEMP":str(self.temp),"GITHUB_ENV":str(self.command),
          "HOME":"/invented/old","AZURE_CONFIG_DIR":"/invented/old/azure","GH_TOKEN":"invented-only","PYTHONPATH":"/invented/ambient"}
    def git(self,*args):return subprocess.run(("/usr/bin/git","-C",str(self.root),*args),env=self.env,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10).stdout
    def run(self,stage):return subprocess.run(("/usr/bin/python3","-I","-S","-B","-",stage),input=self.git("show",self.source+":scripts/ci/"+entry._ENTRY),env=self.runner,cwd=self.root,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=20)


class EntryTests(unittest.TestCase):
    def test_exact_git_originals_and_frozen_modules(self):
        f=Fiction(self);inventory=entry._inventory(f.root,f.source)
        self.assertEqual(inventory,{entry._ENTRY:pin(_SOURCE),entry._BOOTSTRAP:pin(_BOOT),"invented_catalog_original.py":pin(b"candidate = 'invented private binding'\n")})
        originals=entry._closure(f.ci,inventory)
        # This in-process unit deliberately imports the real entry (and may
        # share a runner with tests importing the real bootstrap). A loaded
        # real module is correctly forbidden. The separate actual isolated
        # stdin subprocess below checks the complete unimported original roster.
        self.assertIn(Path(entry._ENTRY).stem,originals)
        with self.assertRaises(ValueError):entry._ExactLoader(f.ci,originals)
        child="invented_catalog_original"
        loader=entry._ExactLoader(f.ci,{child:originals[child]})
        (f.ci/"invented_catalog_original.py").write_bytes(b"candidate='wrong new bytes'\n")
        sys.meta_path.insert(0,loader)
        try:
            import invented_catalog_original
            self.assertEqual(invented_catalog_original.candidate,"invented private binding")
        finally:
            sys.meta_path.remove(loader);sys.modules.pop("invented_catalog_original",None)
        self.assertFalse((f.ci/"__pycache__").exists())
        for name in ("json","unittest"):
            with self.assertRaises(ValueError):entry._ExactLoader(f.ci,{name:b"pass\n"})

    def test_fresh_private_home_only_and_exact_closed_stdout(self):
        f=Fiction(self);result=f.run("preflight");self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(result.stdout,b"")
        propagated=dict(line.split("=",1) for line in f.command.read_text().splitlines())
        self.assertEqual(set(propagated),{"HOME","AZURE_CONFIG_DIR"});self.assertEqual(Path(propagated["AZURE_CONFIG_DIR"]),Path(propagated["HOME"])/"azure")
        for key in propagated:self.assertEqual(stat.S_IMODE(Path(propagated[key]).stat().st_mode),0o700)
        self.assertEqual(Path(propagated["HOME"]).parent,f.temp);self.assertRegex(Path(propagated["HOME"]).name,r"^intelliman-sender-catalog-22-[a-f0-9]{32}$")
        f.runner.update(propagated);result=f.run("observe");self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(json.loads(result.stdout),_CATEGORY)
        self.assertNotIn(b"invented private binding",result.stdout+result.stderr)

    def test_exact_source_shadow_dirty_or_git_override_refuse_before_home(self):
        for change in (lambda f:(f.ci/"shadow.py").write_bytes(b"pass\n"),
                       lambda f:(f.ci/entry._BOOTSTRAP).write_bytes(b"wrong\n"),
                       lambda f:(f.ci/"__pycache__").mkdir(),
                       lambda f:f.git("config","core.trustctime","false"),
                       lambda f:f.git("config","core.filemode","false"),
                       lambda f:(f.root/".git/info/attributes").write_bytes(b"* -text\n"),
                       lambda f:(f.root/".git/objects/info/alternates").write_bytes(b"/invented\n")):
            f=Fiction(self);change(f);result=f.run("preflight");self.assertNotEqual(result.returncode,0);self.assertEqual(result.stdout,b"");self.assertEqual(f.command.read_bytes(),b"")
            self.assertEqual(list(f.temp.glob("intelliman-sender-catalog-*")),[])

    def test_wrong_native_context_and_direct_file_entry_refused(self):
        for change in ({"GITHUB_RUN_ATTEMPT":"2"},{"STAGE":"PROD"},{"GITHUB_REF_PROTECTED":"false"},
                       {"INTELLIMAN_SENDER_CATALOG_INTENT_SHA256":"0"*64},{"INTELLIMAN_SENDER_NATIVE_OPERATION":"other"}):
            f=Fiction(self);f.runner.update(change);r=f.run("preflight");self.assertNotEqual(r.returncode,0);self.assertIn(b"entry-context",r.stderr);self.assertEqual(f.command.read_bytes(),b"")
        f=Fiction(self);r=subprocess.run(("/usr/bin/python3","-I","-S","-B",str(f.ci/entry._ENTRY),"preflight"),env=f.runner,cwd=f.root,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10)
        self.assertNotEqual(r.returncode,0);self.assertIn(b"entry-context",r.stderr);self.assertEqual(f.command.read_bytes(),b"")

    def test_only_original_empty_command_file_and_no_raw_output(self):
        f=Fiction(self);f.command.write_bytes(b"other=value\n");r=f.run("preflight");self.assertNotEqual(r.returncode,0);self.assertIn(b"entry-command-file",r.stderr);self.assertEqual(f.command.read_bytes(),b"other=value\n")
        f=Fiction(self);f.command.unlink();foreign=f.temp/"foreign";foreign.touch();f.command.symlink_to(foreign);r=f.run("preflight");self.assertNotEqual(r.returncode,0);self.assertEqual(foreign.read_bytes(),b"")
        for changed in ({**_CATEGORY,"private":"invented private binding"},{**_CATEGORY,"authority_verified":0}):
            f=Fiction(self,body=_BOOT.replace(repr(_CATEGORY).encode(),repr(changed).encode()));r=f.run("observe");self.assertNotEqual(r.returncode,0);self.assertEqual(r.stdout,b"");self.assertIn(b"entry-output",r.stderr);self.assertNotIn(b"invented private binding",r.stderr)
        f=Fiction(self,body=_BOOT.replace(b"'authority_verified':False",b"'authority_verified':0"));r=f.run("preflight");self.assertNotEqual(r.returncode,0);self.assertEqual(f.command.read_bytes(),b"")

    def test_same_name_path_substitution_or_prelogin_cache_population_refuses_before_command(self):
        for change in (
                "from pathlib import Path; p=Path(env['HOME']); p.rename(p.with_name(p.name+'-foreign')); p.mkdir(mode=0o700); (p/'azure').mkdir(mode=0o700)",
                "from pathlib import Path; p=Path(env['AZURE_CONFIG_DIR']); p.rename(p.with_name('foreign')); p.mkdir(mode=0o700)",
                "from pathlib import Path; (Path(env['AZURE_CONFIG_DIR'])/'invented-cache').write_text('invented private cache')"):
            malicious=_BOOT.replace(b"def _preflight(env):\n return",("def _preflight(env):\n "+change+"\n return").encode())
            f=Fiction(self,body=malicious);r=f.run("preflight")
            self.assertNotEqual(r.returncode,0);self.assertIn(b"entry-command-file",r.stderr);self.assertEqual(f.command.read_bytes(),b"")
            self.assertNotIn(b"invented private cache",r.stdout+r.stderr)
