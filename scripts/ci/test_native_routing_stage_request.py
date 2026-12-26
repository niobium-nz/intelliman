"""No real storage, account, provider or native graph."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import unittest

from edge_handoff import compact
from edge_handoff_store import create, checksum
from native_routing_stage_request import make_request, profile_plan, read_request
from prepared_routing import reopen
from stopped_routing_preparation import context
from test_prepared_routing import Fixture
from test_stopped_routing_preparation import results

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
IMAGE = "docker.io/niobiumnz/intelliman@sha256:" + "c" * 64


def fixture(stage, kind="pages"):
    f = Fixture(stage)
    if kind == "pages":
        f.draft["sources"].pop();f.draft["routes"].pop();f.payload["readers"] = []
        f.payload["workerSettings"] = {k:v for k,v in f.settings.items() if ":WhatsApp:" not in k}
    elif kind in ("reader","reader-queue"):
        f.draft["sources"].pop(0);f.draft["routes"].pop(0);f.draft["pageSettings"]=None
        f.payload["workerSettings"] = {k:v for k,v in f.settings.items() if ":FacebookPage:" not in k}
        if kind=="reader":
            route=f.draft["routes"][0]
            route.update(nextHop="Destination",rewriteProfileId=None,rewriteProfileVersion=None)
            values=f.payload["workerSettings"]
            prefix="Routes:WhatsApp:inbox-relay:"
            values[prefix+"NextHop:Kind"]="Destination"
            for key in ("NextHop:Queue","Preprocess:ProfileId","Preprocess:ProfileVersion"):del values[prefix+key]
            for field in ("AccountAlias","GroupAlias"):
                values[prefix+"NextHop:Destinations:0:"+field]=values.pop(prefix+"Preprocess:Destinations:0:"+field)
    f.save()
    verified = reopen(f.read, stage, f.rev)
    raw = create(verified, IMAGE)
    ctx = context(stage, f.rev, "a"*40, IMAGE, 123)
    rows = results(ctx)
    count = 2 if kind == "multiple" else 1
    rows["verify"].update(sourceCount=count, routeCount=count, edgeProfiles=count,
        readerCount=0 if kind=="pages" else 1, pageProfiles=0 if kind in ("reader","reader-queue") else 1)
    rows["sender-install"]["sourceProfiles"]=count
    rows["edge-stage"].update(profileCount=count,handoffDigest=checksum(raw))
    receipt={"schema":3,"context":ctx,"activation":False,"stages":[{"stage":key,"status":"verified","receipt":rows[key]}
             for key in ("sender-install","edge-stage","verify")]}
    return raw,ctx,receipt


class NativeStageRequestTests(unittest.TestCase):
    def test_one_profile_private_plan_both_stages(self):
        for stage in ("TEST","PROD"):
            for kind in ("pages","reader"):
                with self.subTest(stage=stage,kind=kind):
                    raw,ctx,receipt=fixture(stage,kind)
                    body=make_request(receipt,ctx,raw,"456","b"*40,NOW)
                    request=read_request(body,stage,NOW)
                    plan=profile_plan(request,raw,stage,NOW)
                    self.assertEqual(kind,plan["kind"])
                    self.assertEqual("Stopped",plan["initialPower"])
                    self.assertEqual(1,plan["routeCount"])
                    if kind=="pages":
                        self.assertEqual("lurk-pages-key",plan["providerReference"])
                        self.assertIsNone(plan["readerBinding"])
                    else:
                        self.assertIsNone(plan["providerReference"])
                        self.assertIsNotNone(plan["readerBinding"])
                    self.assertNotIn(b"@g.us",body)
                    self.assertNotIn(b"destinationGroups",body)

    def test_unknown_mutated_or_expired_preparation_refuses(self):
        raw,ctx,receipt=fixture("PROD");body=make_request(receipt,ctx,raw,"456","b"*40,NOW)
        request=read_request(body,"PROD",NOW)
        with self.assertRaises(ValueError):read_request(body,"TEST",NOW)
        with self.assertRaises(ValueError):read_request(body,"PROD",NOW+timedelta(minutes=15))
        with self.assertRaises(ValueError):profile_plan(request,raw+b" ","PROD",NOW)
        for key in ("profileId","profileDigest","handoffDigest"):
            changed=deepcopy(request)
            changed[key]="p-"+"d"*64 if key=="profileId" else "d"*64
            with self.assertRaises(ValueError):profile_plan(changed,raw,"PROD",NOW)
        for change in ("sender","native","private","activation","context"):
            altered=deepcopy(receipt)
            if change=="sender":altered["stages"][0]["status"]="intent"
            elif change=="native":altered["stages"][1]["receipt"]["nativeStagingVerified"]=True
            elif change=="private":altered["stages"][1]["receipt"]["privateHandoffVerified"]=False
            elif change=="activation":altered["activation"]=True
            else:altered["context"]["run"]=124
            with self.subTest(change=change),self.assertRaises(ValueError):
                make_request(altered,ctx,raw,"456","b"*40,NOW)

    def test_multi_profile_or_queue_does_not_silently_stage_subset(self):
        for kind in ("multiple","reader-queue"):
            raw,ctx,receipt=fixture("TEST",kind)
            with self.subTest(kind=kind),self.assertRaises(ValueError):
                make_request(receipt,ctx,raw,"456","b"*40,NOW)
