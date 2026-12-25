import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from stopped_routing_preparation import context,canonical,preview,prepare,read_plan

CTX=context("TEST","r-"+"b"*64,"a"*40,"docker.io/niobiumnz/intelliman@sha256:"+"c"*64,123)
REV=CTX["revision"]

def results(ctx=CTX):
    stage=ctx["environment"];rev=ctx["revision"]
    check={"environment":stage,"revision":rev,"state":"PreparedBindingsVerified","sourceCount":2,"routeCount":2,
        "readerCount":1,"destinationCount":1,"runtimeStarted":False,"activated":False,"edgeProfiles":2,
        "pageProfiles":1,"queueRoutes":0,"requiresInstalledPreprocessor":False,"stoppedPlanPrepared":True}
    sender={"environment":stage,"revision":rev,"change":"Modify","dispatcherStoppedVerified":False,"edgeStaged":False,
        "destinationCount":1,"sourceProfiles":2,"deploymentAlreadyMatched":False,"activation":False}
    edge={"environment":stage,"routingRevision":rev,"serverImage":ctx["image"],"handoffDigest":"d"*64,"profileCount":2,
        "privateHandoffVerified":False,"nativeStagingVerified":False,"activated":False}
    return {"verify":check,"sender-preview":sender,"edge-preview":edge,
        "sender-install":dict(sender,dispatcherStoppedVerified=True),"edge-stage":dict(edge,privateHandoffVerified=True)}

class Fake:
    def __init__(self):self.rows=results();self.calls=[];self.fail=None
    def __call__(self,key):
        self.calls.append(key)
        if key==self.fail:raise RuntimeError("uncertain fixed operation")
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
