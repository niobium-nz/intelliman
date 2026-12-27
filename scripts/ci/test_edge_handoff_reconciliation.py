from copy import deepcopy
from contextlib import redirect_stdout
from io import BytesIO, StringIO
from http.client import HTTPMessage, HTTPResponse
import json
import os
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import edge_handoff_reconciliation as reconciliation
from edge_handoff_reconciliation import (
    WORKFLOW_ID, WORKFLOW_PATH, REPOSITORY, observe, one_file, prior, reconcile
)
from edge_handoff_store import MAX_BUNDLE, Store, checksum, create, key
from prepared_routing import reopen
from stopped_routing_preparation import canonical, context
from test_prepared_routing import Fixture
from test_stopped_routing_preparation import results

IMAGE = "docker.io/niobiumnz/intelliman@sha256:" + "c"*64


def scope(stage):
    f = Fixture(stage)
    f.draft["sources"].pop()
    f.draft["routes"].pop()
    f.payload["readers"] = []
    f.payload["workerSettings"] = {k:v for k,v in f.settings.items() if ":WhatsApp:" not in k}
    f.save()
    verified = reopen(f.read, stage, f.rev)
    expected = create(verified, IMAGE)
    ctx = context(stage, f.rev, "e"*40, IMAGE, 123)
    metadata = {"id":123,"run_attempt":1,"event":"workflow_dispatch","head_branch":"main",
                "head_sha":"e"*40,"status":"completed","conclusion":"failure","path":WORKFLOW_PATH,
                "workflow_id":WORKFLOW_ID,"repository":REPOSITORY,"head_repository":REPOSITORY}
    rows = results(ctx)
    rows["verify"].update(sourceCount=1,routeCount=1,readerCount=0,edgeProfiles=1,pageProfiles=1)
    rows["sender-preview"].update(sourceProfiles=1,change="Deploy",optionalPreprocessQueue="VerifiedAbsent")
    rows["sender-install"].update(rows["sender-preview"],dispatcherStoppedVerified=True)
    rows["edge-preview"].update(profileCount=1,handoffDigest=checksum(expected))
    plan = {"schema":3,"context":ctx,"activation":False,"results":{n:rows[n] for n in ("verify","sender-preview","edge-preview")}}
    journal = {"schema":3,"context":ctx,"activation":False,"stages":[
        {"stage":"sender-install","status":"verified","receipt":rows["sender-install"]},
        {"stage":"edge-stage","status":"intent"}]}
    return metadata, plan, journal, expected, verified


class SyntheticResponse:
    def __init__(self, status, code=None, raw=b"", headers=None):
        self.status=status; self.raw=raw; self.code=code
        self.headers = HTTPMessage()
        for name, value in {"Content-Length":str(len(raw)), **(headers or {})}.items():
            self.headers[name] = value
        self.reads=[]
    def getheader(self,key):
        return self.code if key=="x-ms-error-code" else self.headers.get(key)
    def read(self, size):
        self.reads.append(size)
        return self.raw[:size]
    def __enter__(self):return self
    def __exit__(self,*args):return False


class FakeConnection:
    def __init__(self, response, calls, fail=False):
        self.response=response;self.calls=calls;self.fail=fail;self.closed=False
    def request(self,method,path,**kwargs):
        self.calls.append((method,path,kwargs))
        if self.fail:raise OSError("fictional disconnect; must not emit")
    def getresponse(self):return self.response
    def close(self):self.closed=True


class ReconciliationTests(unittest.TestCase):
    def test_exact_halted_journal_and_readonly_observation_both_environments(self):
        for stage in ("TEST","PROD"):
            meta,p,j,expected,verified=scope(stage)
            rec=prior(meta,canonical(p),canonical(j),stage,IMAGE,"123")
            calls=[]
            response=SyntheticResponse(200,raw=expected,headers={"Content-Length":str(len(expected))})
            connection=FakeConnection(response,calls)
            def connect(host,timeout):
                self.assertEqual("intellimanstd"+stage.lower()+".blob.core.windows.net",host)
                self.assertEqual(30,timeout)
                return connection
            result=reconcile(rec,"456",lambda a,b:verified,lambda a:Store(a,"fictional",connect))
            self.assertEqual("ExactPresent",result["observation"])
            self.assertTrue(result["privateHandoffVerified"])
            self.assertFalse(result["nativeStagingVerified"])
            self.assertFalse(result["activated"])
            self.assertTrue(result["readOnly"])
            self.assertEqual([( "GET", key(stage,verified["revision"],IMAGE))],[(m,p) for m,p,_ in calls])
            self.assertTrue(connection.closed)
            self.assertEqual([MAX_BUNDLE+1],response.reads)
            serialized=json.dumps(result)
            for hidden in ("fictional","@g.us","north","news-relay"):
                self.assertNotIn(hidden,serialized)

    def test_prior_fails_closed_wrong_run_source_or_journal(self):
        meta,p,j,_,_=scope("TEST")
        for changes in ({"id":124},{"run_attempt":True},{"run_attempt":2},{"event":"push"},
                        {"head_branch":"feature/wrong"},{"head_sha":"f"*40},{"path":"wrong"},
                        {"workflow_id":1},{"head_repository":"other/repo"},{"repository":"other/repo"},
                        {"conclusion":"success"},{"status":"in_progress"}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                prior(dict(meta,**changes),canonical(p),canonical(j),"TEST",IMAGE,"123")
        for name,change in (
            ("wrong sender fingerprint",lambda v:v["stages"][0]["receipt"].update(currentFingerprint="f"*64)),
            ("missing sender proof",lambda v:v["stages"][0].update(status="intent")),
            ("unverified sender",lambda v:v["stages"][0]["receipt"].update(dispatcherStoppedVerified=False)),
            ("other step",lambda v:v["stages"][1].update(stage="verify")),
            ("already verified",lambda v:v["stages"][1].update(status="verified")),
            ("activation",lambda v:v.update(activation=True)),
            ("other revision",lambda v:v["context"].update(revision="r-"+"a"*64))):
            altered=deepcopy(j);change(altered)
            with self.subTest(name=name),self.assertRaises(ValueError):
                prior(meta,canonical(p),canonical(altered),"TEST",IMAGE,"123")
        for plan,journal,stage,image in ((canonical(p)+b" ",canonical(j),"TEST",IMAGE),
                                        (canonical(p),canonical(j)+b" ","TEST",IMAGE),
                                        (canonical(p),canonical(j),"PROD",IMAGE),
                                        (canonical(p),canonical(j),"TEST","docker.io/niobiumnz/intelliman@sha256:"+"f"*64)):
            with self.assertRaises(ValueError):
                prior(meta,plan,journal,stage,image,"123")

    def test_readonly_get_finite_classes_no_raw_values_or_retries(self):
        _,_,_,expected,verified=scope("PROD")
        cases=(
            (SyntheticResponse(404,"BlobNotFound"),"VerifiedAbsent"),
            (SyntheticResponse(404,"ContainerNotFound"),"StorageContainerMissing"),
            (SyntheticResponse(404,"unknown"),"StorageReadUnconfirmed"),
            (SyntheticResponse(403,"AuthorizationPermissionMismatch"),"StorageAccessDenied"),
            (SyntheticResponse(401,"AuthenticationFailed"),"StorageAccessDenied"),
            (SyntheticResponse(503), "StorageReadUnconfirmed"),
            (SyntheticResponse(200,raw=b"some unrelated private bytes"),"Different"),
            (SyntheticResponse(200,raw=b"x"*(MAX_BUNDLE+1)),"StorageReadUnconfirmed"),
            (SyntheticResponse(200,raw=expected,headers={"Content-Length":"not-size"}),"StorageReadUnconfirmed"),
            (SyntheticResponse(200,raw=expected,headers={"Content-Range":"partial"}),"StorageReadUnconfirmed"),
            (SyntheticResponse(200,code="Unexpected",raw=expected),"StorageReadUnconfirmed"),
            (SyntheticResponse(206,raw=expected),"StorageReadUnconfirmed"),
        )
        for response,state in cases:
            calls=[]
            c=FakeConnection(response,calls)
            store=Store("PROD","fictional",lambda host,timeout:c)
            self.assertEqual(state,observe(store,"PROD",verified["revision"],IMAGE,expected))
            self.assertEqual(1,len(calls));self.assertEqual("GET",calls[0][0]);self.assertTrue(c.closed)
        calls=[]
        c=FakeConnection(None,calls,fail=True)
        self.assertEqual("StorageReadUnconfirmed",observe(Store("PROD","fictional",lambda h,timeout:c),"PROD",
                       verified["revision"],IMAGE,expected))
        self.assertEqual(1,len(calls));self.assertTrue(c.closed)

    def test_ambiguous_blob_framing_never_confirms_presence_or_absence(self):
        _, _, _, expected, verified = scope("TEST")
        for status, body, code in ((200, expected, ""), (404, b"error", "x-ms-error-code: BlobNotFound\r\n")):
            length = f"Content-Length: {len(body)}\r\n"
            chunks = f"{len(body):x}\r\n".encode() + body + b"\r\n0\r\n"
            for headers, payload in ((length + "Transfer-Encoding: chunked\r\n", chunks),
                                     ("Transfer-Encoding: chunked\r\n", chunks),
                                     (length + length, body), ("", body), (length, body[:-1])):
                def connect(host, timeout):
                    socket = Mock()
                    wire = f"HTTP/1.1 {status} Response\r\n{code}{headers}\r\n".encode() + payload
                    socket.makefile.return_value = BytesIO(wire)
                    response = HTTPResponse(socket)
                    response.begin()
                    return FakeConnection(response, calls)

                calls = []
                store = Store("TEST", "fictional", connect)
                with self.subTest(status=status, headers=headers):
                    self.assertEqual("StorageReadUnconfirmed",
                                     observe(store, "TEST", verified["revision"], IMAGE, expected))
                    with self.assertRaises(ValueError):
                        store.get(verified["revision"], IMAGE)
                    self.assertEqual(["GET", "GET"], [m for m, _, _ in calls])

    def test_drift_catalog_and_identity_never_get_or_qualify(self):
        meta,p,j,_,verified=scope("TEST")
        rec=prior(meta,canonical(p),canonical(j),"TEST",IMAGE,"123")
        def fail_store(_):raise AssertionError("must not obtain storage authority")
        altered=deepcopy(verified)
        altered["workerSettings"]["Watchers:FacebookPage:Sources:news:PageId"]="987"
        result=reconcile(rec,"456",lambda *_:altered,fail_store)
        self.assertEqual("CurrentProjectionChanged",result["observation"])
        wrong_counts=deepcopy(rec)
        wrong_counts["verifiedPlan"]["sourceCount"]=2
        self.assertEqual("CurrentProjectionChanged",reconcile(wrong_counts,"456",lambda *_:verified,fail_store)["observation"])
        self.assertFalse(result["privateHandoffVerified"]);self.assertFalse(result["currentProjectionVerified"])
        for exc,status in ((PermissionError(),"CatalogAccessDenied"),(ValueError(),"CatalogBindingUnconfirmed")):
            def loader(*_):raise exc
            self.assertEqual(status,reconcile(rec,"456",loader,fail_store)["observation"])
        def no_identity(_):raise RuntimeError("fictional private error")
        result=reconcile(rec,"456",lambda *_:verified,no_identity)
        self.assertEqual("StorageIdentityUnconfirmed",result["observation"])
        self.assertTrue(result["currentProjectionVerified"]);self.assertFalse(result["activated"])
        with self.assertRaises(ValueError):reconcile(rec,"123",lambda *_:verified,fail_store)

    def test_only_one_canonical_fixed_aggregate_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            p=root/"run.json";p.write_text("{}")
            self.assertEqual(b"{}",one_file(root,"run.json"))
            extra=root/"unrelated";extra.write_text("fixture")
            with self.assertRaises(ValueError):one_file(root,"run.json")
            p.unlink();p.symlink_to(extra)
            extra.unlink()
            with self.assertRaises(ValueError):one_file(root,"run.json")



    def test_real_entrypoint_keeps_finite_receipt_separate_from_scope_diagnostics(self):
        for stage in ("TEST","PROD"):
            for state in ("present","absent","invalid-prior"):
                with self.subTest(stage=stage,state=state),tempfile.TemporaryDirectory() as temp:
                    root=Path(temp).resolve()
                    meta,plan,journal,expected,verified=scope(stage)
                    custody=root/"edge-reconciliation"
                    custody.mkdir()
                    for name in ("metadata","plan","journal"):
                        (custody/name).mkdir()
                    (custody/"metadata"/"run.json").write_text(json.dumps(meta))
                    (custody/"plan"/"stopped-routing-plan.json").write_bytes(canonical(plan))
                    if state=="invalid-prior":
                        journal["stages"][0]["status"]="intent"
                    (custody/"journal"/"stopped-routing-preparation.json").write_bytes(canonical(journal))
                    output=root/"output";output.touch()
                    summary=root/"summary";summary.touch()
                    env={"GITHUB_REPOSITORY":REPOSITORY,"GITHUB_REF":"refs/heads/main","GITHUB_REF_PROTECTED":"true",
                         "GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_RUN_ATTEMPT":"1","GITHUB_RUN_ID":"456",
                         "PRIOR_RUN":"123","STAGE":stage,"RUNNER_TEMP":str(root),"GITHUB_SHA":"b"*40,
                         "GITHUB_OUTPUT":str(output),"GITHUB_STEP_SUMMARY":str(summary)}
                    env.update(GITHUB_WORKFLOW_REF=reconciliation.RECONCILE_REF,GITHUB_WORKFLOW_SHA=env["GITHUB_SHA"])
                    if state!="invalid-prior":
                        record=prior(meta,canonical(plan),canonical(journal),stage,IMAGE,"123")
                        env["PRIOR_EVIDENCE_SHA256"]=reconciliation.digest(canonical(record))
                    calls=[]
                    response=SyntheticResponse(200,raw=expected) if state=="present" else SyntheticResponse(404,"BlobNotFound")
                    def loader(actual_stage,revision):
                        self.assertEqual(stage,actual_stage)
                        self.assertEqual(verified["revision"],revision)
                        # Representative fixed existing scope helper stdout;
                        # even an unexpected diagnostic must not enter public evidence.
                        print("PASS scope fixture diagnostic; unrelated private marker")
                        return verified
                    def store(actual_stage):
                        self.assertEqual(stage,actual_stage)
                        return Store(stage,"fictional",lambda host,timeout:FakeConnection(response,calls))
                    captured=StringIO()
                    with patch.dict(os.environ,env,clear=True),patch.object(reconciliation,"publication",return_value={"image":IMAGE}), \
                         patch.object(reconciliation,"load",side_effect=loader),patch.object(reconciliation,"storage",side_effect=store),redirect_stdout(captured):
                        if state=="invalid-prior":
                            with self.assertRaises(ValueError):reconciliation.main()
                        elif state=="absent":
                            with self.assertRaises(SystemExit):reconciliation.main()
                        else:
                            reconciliation.main()
                    self.assertEqual("",captured.getvalue())
                    artifact=root/"edge-reconciliation-result.json"
                    if state=="invalid-prior":
                        self.assertFalse(artifact.exists())
                        self.assertEqual("",output.read_text())
                        self.assertEqual([],calls)
                    else:
                        raw=artifact.read_bytes()
                        value=json.loads(raw)
                        self.assertEqual(canonical(value),raw)
                        self.assertEqual("ExactPresent" if state=="present" else "VerifiedAbsent",value["observation"])
                        self.assertEqual("receiptWritten=true\n",output.read_text())
                        self.assertIn(raw.decode("utf-8"),summary.read_text())
                        self.assertNotIn("unrelated private marker",summary.read_text())
                        self.assertEqual(1,len(calls))
