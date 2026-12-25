import base64
import io
import json
import unittest
import zipfile

from native_health_handoff import JOBS, PACKAGE, REPO, WORKFLOW, PackageStore, key, reopen, select, verify_source_files
from package_native_health import FILES, MANIFEST, checked_files, digest, verify
from test_package_native_health import SOURCE, package


class Fixture:
    def __init__(self):
        self.body=package();self.sha=digest(self.body)
        data=io.BytesIO()
        with zipfile.ZipFile(data,"w") as z:
            z.writestr(PACKAGE,self.body);z.writestr("receipt.json",json.dumps(verify(self.body,SOURCE,self.sha)))
            z.writestr("SHA256SUMS",self.sha+"  "+PACKAGE+"\n")
        self.archive=data.getvalue()
        repo={"full_name":REPO,"id":98}
        self.run={"id":123,"run_number":7,"run_attempt":1,"path":WORKFLOW,"head_sha":SOURCE,"head_branch":"main",
                  "event":"push","status":"completed","conclusion":"success","repository":repo,"head_repository":repo}
        self.jobs={"total_count":3,"jobs":[{"name":name,"head_sha":SOURCE,"run_id":123,"run_attempt":1,
             "status":"completed","conclusion":"success"} for name in sorted(JOBS)]}
        self.artifacts={"total_count":1,"artifacts":[{"id":456,"name":"native-health-test-source-"+SOURCE,"expired":False,
                        "size_in_bytes":len(self.archive),"digest":"sha256:"+digest(self.archive)}]}
        self.files=checked_files(self.body,SOURCE,self.sha)

    def api(self,path):
        if path.startswith("actions/workflows/"):return {"workflow_runs":[self.run]}
        if path=="actions/runs/123/attempts/1":return self.run
        if path=="actions/runs/123/attempts/1/jobs?per_page=10":return self.jobs
        if path=="actions/runs/123/artifacts?per_page=10":return self.artifacts
        if path.startswith("contents/"):
            name,ref=path[len("contents/"):].split("?ref=");assert ref==SOURCE and name!=MANIFEST
            body=self.files[name]
            return {"type":"file","encoding":"base64","size":len(body),"content":base64.b64encode(body).decode()}
        raise AssertionError(path)


class MemoryStore(PackageStore):
    def __init__(self,lost=False):self.value=None;self.puts=0;self.lost=lost
    def get(self,source,sha):
        assert key(source,sha).startswith("/routing-edge-handoffs/native-health-packages/")
        return self.value
    def put(self,source,sha,body):
        assert self.value is None and digest(body)==sha and source==SOURCE
        self.puts+=1;self.value=body
        if self.lost:raise OSError("lost response")


class NativeHealthHandoffTests(unittest.TestCase):
    def test_exact_run_archive_independent_source_blob_verification(self):
        f=Fixture();sel=select(f.api,SOURCE);body,receipt=reopen(f.archive,sel)
        self.assertEqual(456,receipt["artifactId"])
        self.assertEqual(len(FILES),receipt["files"])
        self.assertEqual(f.sha,receipt["packageSha256"])
        self.assertEqual(receipt,verify_source_files(f.api,body,receipt))
        self.assertFalse(receipt["nativeInstallation"] or receipt["activation"])
        f.files[FILES[0]]=b"different"
        with self.assertRaises(ValueError):verify_source_files(f.api,body,receipt)

    def test_reject_wrong_run_scope_job_or_artifact_and_tamper(self):
        for change in ("head", "repo", "job", "expired", "archive"):
            f=Fixture()
            if change=="head":f.run["head_sha"]="b"*40
            if change=="repo":f.run["head_repository"]={"full_name":"fork/intelliman","id":12}
            if change=="job":f.jobs["jobs"][0]["conclusion"]="skipped"
            if change=="expired":f.artifacts["artifacts"][0]["expired"]=True
            with self.subTest(change=change),self.assertRaises(ValueError):
                selected=select(f.api,SOURCE)
                if change=="archive":reopen(f.archive+b"unexpected",selected)
        with self.assertRaises(ValueError):key("../other","c"*64)

    def test_conditional_stage_one_write_idempotent_reopen_and_foreign_refused(self):
        f=Fixture();body,receipt=reopen(f.archive,select(f.api,SOURCE))
        for lost in (False,True):
            store=MemoryStore(lost)
            result=store.stage(body,receipt)
            self.assertTrue(result["privatePackageVerified"])
            self.assertFalse(result["alreadyPresent"] or result["activation"])
            self.assertTrue(store.stage(body,receipt)["alreadyPresent"])
            self.assertEqual(1,store.puts)
        foreign=MemoryStore();foreign.value=b"foreign"
        with self.assertRaises(ValueError):foreign.stage(body,receipt)
        self.assertEqual(0,foreign.puts);self.assertEqual(b"foreign",foreign.value)

    def test_fixed_binary_http_boundary_uses_only_conditional_create(self):
        f=Fixture();body,receipt=reopen(f.archive,select(f.api,SOURCE));seen=[];saved=[]
        class Response:
            def __init__(self,status,data=b""):self.status=status;self.data=data
            def __enter__(self):return self
            def __exit__(self,*_):pass
            def getheader(self,name):return "BlobNotFound" if self.status==404 and name=="x-ms-error-code" else None
            def read(self,limit):return self.data[:limit]
        class Connection:
            def __init__(self,host,timeout):
                self_test.assertEqual("intellimanstdtest.blob.core.windows.net",host)
                self_test.assertEqual(25,timeout)
            def request(self,method,path,body=None,headers=None):
                self_test.assertEqual(key(SOURCE,f.sha),path)
                self_test.assertEqual("Bearer fictional",headers["Authorization"])
                seen.append(method)
                if method=="GET":self.response=Response(200,saved[0]) if saved else Response(404)
                else:
                    self_test.assertEqual("PUT",method);self_test.assertEqual("*",headers["If-None-Match"])
                    self_test.assertEqual("application/gzip",headers["Content-Type"])
                    self_test.assertEqual("BlockBlob",headers["x-ms-blob-type"])
                    self_test.assertNotIn("If-Match",headers);self_test.assertEqual(f.body,body)
                    saved.append(body);self.response=Response(201)
            def getresponse(self):return self.response
            def close(self):pass
        self_test=self
        result=PackageStore("fictional",connect=Connection).stage(body,receipt)
        self.assertTrue(result["privatePackageVerified"]);self.assertEqual(["GET","PUT","GET"],seen)


if __name__=="__main__":unittest.main()
