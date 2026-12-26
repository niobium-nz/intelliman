import copy
from contextlib import redirect_stderr
from io import StringIO
import subprocess
from unittest.mock import patch
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from stopped_routing_preparation import context,canonical,preview,prepare,read_plan,run_native

CTX=context("TEST","r-"+"b"*64,"a"*40,"docker.io/niobiumnz/intelliman@sha256:"+"c"*64,123)
REV=CTX["revision"]

def results(ctx=CTX):
    stage=ctx["environment"];rev=ctx["revision"]
    check={"environment":stage,"revision":rev,"state":"PreparedBindingsVerified","sourceCount":2,"routeCount":2,
        "readerCount":1,"destinationCount":1,"runtimeStarted":False,"activated":False,"edgeProfiles":2,
        "pageProfiles":1,"queueRoutes":0,"requiresInstalledPreprocessor":False,"stoppedPlanPrepared":True}
    sender={"environment":stage,"revision":rev,"change":"Modify","dispatcherStoppedVerified":False,"edgeStaged":False,
        "destinationCount":1,"sourceProfiles":2,"deploymentAlreadyMatched":False,"optionalPreprocessQueue":"PresentEmpty",
        "currentModel":"VerifiedDifferent","currentFingerprint":"e"*64,"activation":False}
    edge={"environment":stage,"routingRevision":rev,"serverImage":ctx["image"],"handoffDigest":"d"*64,"profileCount":2,
        "privateHandoffVerified":False,"nativeStagingVerified":False,"activated":False}
    return {"verify":check,"sender-preview":sender,"edge-preview":edge,
        "sender-install":dict(sender,dispatcherStoppedVerified=True),"edge-stage":dict(edge,privateHandoffVerified=True)}

class Fake:
    def __init__(self):
        self.rows=results();self.calls=[];self.fail=None
        self.install_observed=None;self.change_observed=None;self.model_observed=None;self.approved=[];self.changes=[];self.models=[];self.writes=[]
    def __call__(self,key,expected_optional_queue=None,expected_change=None,expected_model=None,expected_fingerprint=None):
        self.calls.append(key)
        if key==self.fail:raise RuntimeError("uncertain fixed operation")
        if key=="sender-install":
            self.approved.append(expected_optional_queue);self.changes.append(expected_change);self.models.append((expected_model,expected_fingerprint))
            if self.model_observed is not None and self.model_observed!=(expected_model,expected_fingerprint):
                raise ValueError("fresh native model drifted before write")
            if self.change_observed is not None and self.change_observed!=expected_change:
                raise ValueError("fresh native what-if changed before write")
            if self.install_observed is not None and self.install_observed!=expected_optional_queue:
                raise ValueError("first native state changed before write")
            if expected_model=="VerifiedDifferent":self.writes.append(key)
        elif key=="edge-stage":
            if any(x is not None for x in (expected_optional_queue,expected_change,expected_model,expected_fingerprint)):raise AssertionError("not a sender prerequisite")
            self.writes.append(key)
        elif any(x is not None for x in (expected_optional_queue,expected_change,expected_model,expected_fingerprint)):raise AssertionError("unexpected reviewed state on read")
        return copy.deepcopy(self.rows[key])

class PreparationTests(unittest.TestCase):
    def test_readonly_plan_same_review_and_stopped_preparation(self):
        fixture=Fake();approved=preview(CTX,fixture)
        self.assertEqual(fixture.calls,["verify","sender-preview","edge-preview"])
        raw=canonical(approved);value=read_plan(raw,hashlib.sha256(raw).hexdigest(),CTX)
        self.assertEqual(approved,value)
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"journal.json";receipt=prepare(CTX,value,fixture,p)
            self.assertEqual(receipt,json.loads(p.read_bytes()))
            self.assertEqual(fixture.calls,["verify","sender-preview","edge-preview"]*2+["sender-install","edge-stage","verify"])
            self.assertFalse(receipt["activation"])
            self.assertTrue(all(x["status"]=="verified" for x in receipt["stages"]))
            self.assertTrue(receipt["stages"][0]["receipt"]["dispatcherStoppedVerified"])
            self.assertTrue(receipt["stages"][1]["receipt"]["privateHandoffVerified"])

    def test_queue_route_or_wrong_scope_never_reaches_writes(self):
        for diff in ({"queueRoutes":1,"requiresInstalledPreprocessor":True},{"environment":"PROD"},{"runtimeStarted":True},
                     {"activated":True},{"routeCount":3},{"destinationCount":True}):
            f=Fake();f.rows["verify"].update(diff)
            with self.subTest(diff=diff),self.assertRaises(ValueError):preview(CTX,f)
            self.assertEqual(f.calls,["verify"])

    def test_changed_review_or_incomplete_readback_refuses_before_next_write(self):
        approved=preview(CTX,Fake())
        with tempfile.TemporaryDirectory() as t:
            f=Fake();f.rows["edge-preview"]["handoffDigest"]="f"*64
            with self.assertRaises(ValueError):prepare(CTX,approved,f,Path(t)/"preview-drift")
            self.assertEqual(f.calls,["verify","sender-preview","edge-preview"])
            g=Fake();g.rows["sender-install"]["dispatcherStoppedVerified"]=False
            path=Path(t)/"sender"
            with self.assertRaises(ValueError):prepare(CTX,approved,g,path)
            self.assertEqual(g.calls,["verify","sender-preview","edge-preview","sender-install"])
            self.assertEqual(json.loads(path.read_bytes())["stages"],[{"stage":"sender-install","status":"intent"}])

    def test_uncertain_edge_stage_is_not_repeated_and_sender_is_already_verified(self):
        approved=preview(CTX,Fake());f=Fake();f.fail="edge-stage"
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/"journal"
            with self.assertRaises(RuntimeError):prepare(CTX,approved,f,path)
            value=json.loads(path.read_bytes())
            self.assertEqual(value["stages"][0]["status"],"verified")
            self.assertEqual(value["stages"][1],{"stage":"edge-stage","status":"intent"})
            self.assertEqual(f.calls[-2:],["sender-install","edge-stage"])
            with self.assertRaises(ValueError):prepare(CTX,approved,f,path)
            self.assertEqual(f.calls.count("sender-install"),1)

    def test_approved_artifact_source_hash_scope_and_binding_mismatch_rejected(self):
        approved=preview(CTX,Fake());raw=canonical(approved);h=hashlib.sha256(raw).hexdigest()
        with self.assertRaises(ValueError):read_plan(raw,"0"*64,CTX)
        with self.assertRaises(ValueError):read_plan(raw,h,dict(CTX,source="f"*40))
        with self.assertRaises(ValueError):read_plan(raw,h,dict(CTX,environment="PROD"))
        bad=copy.deepcopy(approved);bad["results"]["edge-preview"]["routingRevision"]="r-"+"e"*64
        encoded=canonical(bad)
        with self.assertRaises(ValueError):read_plan(encoded,hashlib.sha256(encoded).hexdigest(),CTX)

    def test_optional_queue_state_is_bound_to_exact_plan_and_stopped_write_receipt(self):
        for state in ("PresentEmpty", "VerifiedAbsent"):
            fixture=Fake()
            for key in ("sender-preview", "sender-install"):
                fixture.rows[key]["optionalPreprocessQueue"]=state
            approved=preview(CTX,fixture)
            raw=canonical(approved)
            self.assertEqual(3, approved["schema"])
            self.assertEqual(approved,read_plan(raw,hashlib.sha256(raw).hexdigest(),CTX))
            with tempfile.TemporaryDirectory() as t:
                self.assertTrue(prepare(CTX,approved,fixture,Path(t)/"paired")["stages"][0]["status"]=="verified")
                drift=Fake()
                drift.rows["sender-preview"]["optionalPreprocessQueue"]=state
                drift.rows["sender-install"]["optionalPreprocessQueue"]="VerifiedAbsent" if state=="PresentEmpty" else "PresentEmpty"
                with self.assertRaises(ValueError):prepare(CTX,approved,drift,Path(t)/"changed")
                self.assertEqual("sender-install",drift.calls[-1])
                self.assertNotIn("edge-stage",drift.calls)
        for value in ("unknown", "", None, [], True):
            fixture=Fake();fixture.rows["sender-preview"]["optionalPreprocessQueue"]=value
            with self.subTest(value=value),self.assertRaises(ValueError):preview(CTX,fixture)
        fixture=Fake();del fixture.rows["sender-preview"]["optionalPreprocessQueue"]
        with self.assertRaises(ValueError):preview(CTX,fixture)

    def test_child_failure_emits_fixed_substage_and_allowlisted_reason_only(self):
        for key, stderr, expected in (("sender-preview", b"STOP - stopped sender admission: optional-queue-state-unconfirmed\nfictional secret", "optional-queue-state-unconfirmed"),
                                      ("sender-preview", b"STOP - stopped sender admission: fictional secret", "unconfirmed"),
                                      ("sender-install", b"STOP - stopped sender admission: stopped-revision-unchanged\nfictional secret", "stopped-revision-unchanged"),
                                      ("sender-preview", b"STOP - stopped sender admission: scope-unconfirmed\nSTOP - stopped sender admission: optional-queue-state-unconfirmed", "unconfirmed"),
                                      ("edge-preview", b"STOP - stopped sender admission: optional-queue-state-unconfirmed", "unconfirmed")):
            out=StringIO()
            with self.subTest(key=key,expected=expected),patch.dict("os.environ",{"GITHUB_SHA":CTX["source"]}), \
                    patch("stopped_routing_preparation.subprocess.run", side_effect=[subprocess.CompletedProcess([],0,CTX["source"].encode(),b""),
                            subprocess.CompletedProcess([],1,b"fictional private stdout",stderr)]),redirect_stderr(out),self.assertRaises(ValueError):
                if key=="sender-install":run_native(key,"PresentEmpty","Deploy","VerifiedDifferent","e"*64)
                else:run_native(key)
            self.assertEqual("STOP - stopped routing substage: "+key+" / "+expected+"\n",out.getvalue())

    def test_parent_binds_approved_state_before_child_first_observation_or_edge_write(self):
        for stage in ("TEST","PROD"):
            ctx=dict(CTX,environment=stage)
            for state in ("PresentEmpty","VerifiedAbsent"):
                f=Fake();f.rows=results(ctx)
                f.rows["sender-preview"]["optionalPreprocessQueue"]=state
                f.rows["sender-install"]["optionalPreprocessQueue"]=state
                f.install_observed="VerifiedAbsent" if state=="PresentEmpty" else "PresentEmpty"
                approved=preview(ctx,f)
                with self.subTest(stage=stage,state=state),tempfile.TemporaryDirectory() as t:
                    path=Path(t)/"journal"
                    with self.assertRaises(ValueError):prepare(ctx,approved,f,path)
                    self.assertEqual([state],f.approved)
                    self.assertEqual([],f.writes)
                    self.assertNotIn("edge-stage",f.calls)
                    self.assertEqual([{"stage":"sender-install","status":"intent"}],json.loads(path.read_bytes())["stages"])

    def test_resource_id_only_change_bound_to_plan_before_any_child_write(self):
        for stage in ("TEST","PROD"):
            ctx=dict(CTX,environment=stage)
            f=Fake();f.rows=results(ctx)
            for key in ("sender-preview","sender-install"):f.rows[key]["change"]="Deploy"
            approved=preview(ctx,f);raw=canonical(approved)
            self.assertEqual(approved,read_plan(raw,hashlib.sha256(raw).hexdigest(),ctx))
            with tempfile.TemporaryDirectory() as t:
                receipt=prepare(ctx,approved,f,Path(t)/"paired")
                self.assertEqual(["Deploy"],f.changes)
                self.assertEqual("Deploy",receipt["stages"][0]["receipt"]["change"])
                for case in ("child-observation","child-receipt"):
                    drift=Fake();drift.rows=results(ctx)
                    for key in ("sender-preview","sender-install"):drift.rows[key]["change"]="Deploy"
                    if case=="child-observation":drift.change_observed="Modify"
                    else:drift.rows["sender-install"]["change"]="Modify"
                    with self.assertRaises(ValueError):prepare(ctx,approved,drift,Path(t)/case)
                    self.assertNotIn("edge-stage",drift.calls)
                    if case=="child-observation":self.assertEqual([],drift.writes)
        for value in ("Create","Delete","Unknown",[],None):
            f=Fake();f.rows["sender-preview"]["change"]=value
            with self.subTest(value=value),self.assertRaises(ValueError):preview(CTX,f)

    def test_current_model_and_fingerprint_are_immutable_pre_write_fences(self):
        for stage in ("TEST","PROD"):
            ctx=dict(CTX,environment=stage)
            for state in ("VerifiedMatched","VerifiedDifferent"):
                f=Fake();f.rows=results(ctx)
                for key in ("sender-preview","sender-install"):
                    f.rows[key]["change"]="Deploy";f.rows[key]["currentModel"]=state
                f.rows["sender-install"]["deploymentAlreadyMatched"]=state=="VerifiedMatched"
                approved=preview(ctx,f);raw=canonical(approved)
                self.assertEqual(approved,read_plan(raw,hashlib.sha256(raw).hexdigest(),ctx))
                with tempfile.TemporaryDirectory() as t:
                    receipt=prepare(ctx,approved,f,Path(t)/"paired")
                    self.assertEqual([(state,"e"*64)],f.models)
                    self.assertEqual(state,receipt["stages"][0]["receipt"]["currentModel"])
                    for case in ("first-model-drift","first-fingerprint-drift","receipt-fingerprint-drift"):
                        drift=Fake();drift.rows=copy.deepcopy(f.rows)
                        if case=="first-model-drift":drift.model_observed=("VerifiedDifferent" if state=="VerifiedMatched" else "VerifiedMatched","e"*64)
                        elif case=="first-fingerprint-drift":drift.model_observed=(state,"f"*64)
                        else:drift.rows["sender-install"]["currentFingerprint"]="f"*64
                        with self.assertRaises(ValueError):prepare(ctx,approved,drift,Path(t)/case)
                        self.assertNotIn("edge-stage",drift.calls)
                        if case.startswith("first-"):self.assertEqual([],drift.writes)
        for row in ({"currentModel":"Unknown"},{"currentFingerprint":"not-hash"},{"change":"NoChange","currentModel":"VerifiedDifferent"}):
            f=Fake();f.rows["sender-preview"].update(row)
            with self.assertRaises(ValueError):preview(CTX,f)

    def test_fixed_child_environment_passes_only_reviewed_state_to_sender_install(self):
        full=("VerifiedAbsent","Deploy","VerifiedDifferent","e"*64)
        for key,queue,change,model,fingerprint in (("sender-install",*full),("sender-install","PresentEmpty","Modify","VerifiedDifferent","f"*64),
                                 ("sender-preview",None,None,None,None),("edge-stage",None,None,None,None)):
            with self.subTest(key=key,queue=queue,change=change),patch.dict("os.environ",{"GITHUB_SHA":CTX["source"],"GH_TOKEN":"fictional",
                    "APPROVED_OPTIONAL_PREPROCESS_QUEUE":"unexpected","APPROVED_SENDER_WHAT_IF_CHANGE":"unexpected",
                    "APPROVED_SENDER_CURRENT_MODEL":"unexpected","APPROVED_SENDER_CURRENT_FINGERPRINT":"unexpected"}), \
                    patch("stopped_routing_preparation.subprocess.run",side_effect=[subprocess.CompletedProcess([],0,CTX["source"].encode(),b""),
                        subprocess.CompletedProcess([],0,b"{}",b"")]) as run:
                self.assertEqual({},run_native(key,queue,change,model,fingerprint))
                env=run.call_args.kwargs["env"]
                self.assertNotIn("GH_TOKEN",env)
                self.assertEqual(queue,env.get("APPROVED_OPTIONAL_PREPROCESS_QUEUE"))
                self.assertEqual(change,env.get("APPROVED_SENDER_WHAT_IF_CHANGE"))
                self.assertEqual(model,env.get("APPROVED_SENDER_CURRENT_MODEL"))
                self.assertEqual(fingerprint,env.get("APPROVED_SENDER_CURRENT_FINGERPRINT"))
        for key,queue,change,model,fingerprint in (("sender-install",None,None,None,None),("sender-install","unknown",*full[1:]),
                                  ("sender-install",full[0],None,*full[2:]),("sender-install",full[0],"Create",*full[2:]),
                                  ("sender-install",*full[:2],None,full[3]),("sender-install",*full[:3],"wrong"),
                                  ("sender-preview",*full),("sender-preview",None,None,full[2],full[3])):
            with self.subTest(key=key,queue=queue,change=change),patch.dict("os.environ",{"GITHUB_SHA":CTX["source"]}), \
                    patch("stopped_routing_preparation.subprocess.run",return_value=subprocess.CompletedProcess([],0,CTX["source"].encode(),b"")) as run:
                with self.assertRaises(ValueError):run_native(key,queue,change,model,fingerprint)
                self.assertEqual(1,run.call_count)
