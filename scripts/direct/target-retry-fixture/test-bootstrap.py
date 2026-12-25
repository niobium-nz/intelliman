#!/usr/bin/env python3
"""Provider-free exact public-download helper/diagnostic gate regression."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE=Path(__file__).parent
PAYLOAD=b'exact fictional package bytes\n'
CURL='''#!/usr/bin/env python3
import json,os,sys
from pathlib import Path
args=sys.argv[1:]
assert args[:10]==['--fail','--silent','--show-error','--location','--proto','=https','--proto-redir','=https','--connect-timeout','10']
assert args[10:12]==['--max-time','30'] and args[-2]=='-o' and args[-3].startswith('https://api.nuget.org/v3-flatcontainer/')
state=Path(os.environ['FIXTURE_CURL_STATE']);rows=json.loads(state.read_text()) if state.exists() else []
file=Path(args[-1]);name=file.name;rows.append(name);state.write_text(json.dumps(rows))
mode=os.environ['FIXTURE_CURL_MODE']
if mode in ('transient','two_transient') and (name=='pkg01.1.0.0.nupkg' or mode=='two_transient' and name=='pkg02.1.0.0.nupkg') and rows.count(name)==1:
 file.write_bytes(b'partial');sys.exit(28)
if mode=='http_error' and name=='pkg01.1.0.0.nupkg':sys.exit(22)
file.write_bytes(b'wrong' if mode=='bad_hash' and name=='pkg01.1.0.0.nupkg' else b'exact fictional package bytes\\n')
'''

class DownloadTests(unittest.TestCase):
    def run_case(self,mode,expected=89,malformed=False,nonempty=False):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);feed=base/'feed';feed.mkdir();bin=base/'bin';bin.mkdir();curl=bin/'curl';curl.write_text(CURL);curl.chmod(0o700)
            state=base/'state.json';manifest=base/'manifest';sha=hashlib.sha256(PAYLOAD).hexdigest()
            manifest.write_text(''.join(f'{sha}  ./pkg{i:02}/1.0.0/pkg{i:02}.1.0.0.nupkg\n' for i in range(expected)))
            if malformed:manifest.write_text(manifest.read_text().replace('./pkg00/','../pkg00/',1))
            if nonempty:(feed/'existing').write_text('unchanged')
            env={**os.environ,'PATH':str(bin)+os.pathsep+os.environ['PATH'],'FIXTURE_CURL_STATE':str(state),'FIXTURE_CURL_MODE':mode}
            r=subprocess.run(['bash',str(HERE/'public-feed.sh'),str(feed),str(manifest)],capture_output=True,text=True,timeout=25,env=env)
            count=len(json.loads(state.read_text())) if state.exists() else 0
            return r.returncode,r.stdout+r.stderr,count
    def test_success_and_one_global_transport_retry(self):
        r,log,count=self.run_case('ok');self.assertEqual((r,count),(0,89));self.assertIn('packages=89 retryUsed=0',log)
        r,log,count=self.run_case('transient');self.assertEqual((r,count),(0,90));self.assertIn('retryUsed=1',log);self.assertEqual(log.count('retry=1'),1)
    def test_reject_second_transport_http_and_hash(self):
        for mode,want,count,stage in [('two_transient',28,4,'package-transport-3'),('http_error',22,2,'package-transport-2'),('bad_hash',1,2,'package-hash-2')]:
            with self.subTest(mode=mode):
                r,log,actual=self.run_case(mode);self.assertEqual((r,actual),(want,count));self.assertIn(stage,log)
    def test_reject_manifest_and_feed_before_network(self):
        for kw in ({'expected':88},{'malformed':True},{'nonempty':True}):
            r,log,count=self.run_case('ok',**kw);self.assertNotEqual(r,0);self.assertEqual(count,0);self.assertIn('FAIL bootstrap stage=',log)
    def test_job_argv_and_missing_identity_fail_before_source_fetch(self):
        env={k:v for k,v in os.environ.items() if k not in ('IDENTITY_ENDPOINT','IDENTITY_HEADER')}
        good=['f'*40,'intellimanstdtest','a'*16,'11111111-1111-1111-1111-111111111111']
        for args,label in [([*good[:1],'intellimanstdprod',*good[2:]],'arguments'),(good,'identity-readiness')]:
            r=subprocess.run(['bash',str(HERE/'job-start.sh'),*args],capture_output=True,text=True,env=env,timeout=10)
            self.assertNotEqual(r.returncode,0);self.assertIn('FAIL bootstrap stage='+label,r.stdout+r.stderr);self.assertNotIn('public-source-fetch',r.stdout+r.stderr)

if __name__=='__main__':unittest.main()
