"""No real storage, account, provider or native graph."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import unittest

from edge_handoff import compact, profile_digest
from edge_handoff_store import create, checksum
from native_routing_stage_request import make_request, profile_plan, read_request, request_id
from prepared_routing import reopen
from stopped_routing_preparation import context
from test_prepared_routing import Fixture
from test_stopped_routing_preparation import results

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
IMAGE = "docker.io/niobiumnz/intelliman@sha256:" + "c" * 64


def fixture(stage, kind="pages", *, backend="LurkApiPublic"):
    f = Fixture(stage)
    if kind == "pages":
        f.draft["pageSettings"]["backend"] = backend
        f.settings["Watchers:FacebookPage:Backend"] = backend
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
                    self.assertEqual(1,plan["sourceCount"])
                    self.assertEqual(1,plan["destinationCount"])
                    self.assertEqual(kind,request["profileKind"])
                    self.assertEqual(["dapr","server"] if kind=="pages" else ["dapr","reader","server"], plan["containerRoles"])
                    if kind=="pages":
                        self.assertEqual("lurk-pages-key",plan["providerReference"])
                        self.assertIsNone(plan["readerBinding"])
                    else:
                        self.assertIsNone(plan["providerReference"])
                        self.assertIsNotNone(plan["readerBinding"])
                    self.assertNotIn(b"@g.us",body)
                    self.assertNotIn(b"destinationGroups",body)

    def test_preparation_run_requires_same_integer_representation(self):
        bundle, ctx, receipt = fixture("TEST")
        receipt["context"] = dict(ctx, run=123.0)
        with self.assertRaises(ValueError):
            make_request(receipt, ctx, bundle, "456", "b" * 40, NOW)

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

    def test_aggregate_kind_and_counts_must_match_exact_private_profile(self):
        raw,ctx,receipt=fixture("TEST")
        for mutation in ("kind","sources","destinations"):
            altered=deepcopy(receipt)
            verify=altered["stages"][2]["receipt"]
            if mutation=="kind":verify.update(pageProfiles=0,readerCount=1)
            elif mutation=="sources":verify.update(sourceCount=2,routeCount=2)
            else:
                verify["destinationCount"]=2
                altered["stages"][0]["receipt"]["destinationCount"]=2
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):
                make_request(altered,ctx,raw,"456","b"*40,NOW)
        value=read_request(make_request(receipt,ctx,raw,"456","b"*40,NOW),"TEST",NOW)
        for changes in ({"profileKind":"reader"},{"sourceCount":2,"routeCount":2},{"destinationCount":2}):
            altered={**value,**changes}
            altered["requestId"]=request_id({k:v for k,v in altered.items() if k!="requestId"})
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                profile_plan(altered,raw,"TEST",NOW)

    @staticmethod
    def rewrite_profile(raw, receipt, change):
        bundle=json.loads(raw)
        profile=bundle["profiles"][0]
        payload=json.loads(profile["payload"])
        change(payload)
        profile["payload"]=compact(payload).decode("ascii")
        profile["sha256"]=profile_digest(payload)
        body=compact(bundle)
        amended=deepcopy(receipt)
        amended["stages"][1]["receipt"]["handoffDigest"]=checksum(body)
        return body,amended

    def test_even_correctly_digested_private_nested_unknowns_fail_closed(self):
        raw,ctx,receipt=fixture("PROD")
        def page(p):return p["settings"]["Intelliman"]["Watchers"]["FacebookPage"]
        def routes(p):return p["settings"]["Intelliman"]["Routes"]["FacebookPage"]
        def src(p):return page(p)["Sources"]["news"]
        mutations=(
            lambda p:page(p)["Polling"].update(TimeoutSeconds=True),
            lambda p:page(p)["Polling"].update(BatchLimit=2**31),
            lambda p:page(p)["Polling"].update(IntervalSeconds=0),
            lambda p:page(p)["Polling"].update(Unexpected="fixture"),
            lambda p:src(p).update(PageId="not-a-number"),
            lambda p:src(p).update(WatchStartUtc="2026-13-25T00:00:00Z"),
            lambda p:src(p).update(Url="https://example.invalid/fixture"),
            lambda p:src(p).update(IntervalSeconds=86401),
            lambda p:src(p).update(TrialPostId="fixture"),
            lambda p:routes(p).update({"bad:alias":routes(p).pop("news-relay")}),
            lambda p:routes(p)["news-relay"].update(SourceId="other"),
            lambda p:routes(p)["news-relay"]["NextHop"]["Destinations"].append(
                {"AccountAlias":"north","GroupAlias":"same"}),
            lambda p:p["routingReferences"].update(destinationAliases=["same","unused"]),
            lambda p:page(p)["Sources"].update({"bad:alias":page(p)["Sources"].pop("news")}),
            lambda p:page(p)["Polling"].update(IntervalSeconds=86401),
            lambda p:page(p)["Polling"].update(TimeoutSeconds=86401),
            lambda p:src(p).update(WatchStartUtc="0001-01-01T00:00:00Z"),
            lambda p:p["settings"]["Intelliman"]["Relay"].update(Enabled=1),
        )
        for i,change in enumerate(mutations):
            body,amended=self.rewrite_profile(raw,receipt,change)
            if i==12:
                amended["stages"][0]["receipt"]["destinationCount"]=2
                amended["stages"][2]["receipt"]["destinationCount"]=2
            with self.subTest(i=i),self.assertRaises(ValueError):
                make_request(amended,ctx,body,"456","b"*40,NOW)

    def test_two_distinct_sources_in_one_profile_and_duplicate_runtime_id(self):
        for kind,scope_name,first,field,replacement in (
            ("pages","FacebookPage","news","PageId","456"),
            ("reader","WhatsApp","inbox","GroupId","201@g.us")):
            raw,ctx,receipt=fixture("TEST",kind)
            def change(payload):
                root=payload["settings"]["Intelliman"]
                sources=root["Watchers"][scope_name]["Sources"]
                routes=root["Routes"][scope_name]
                source=deepcopy(sources[first])
                source[field]=replacement
                route=deepcopy(next(iter(routes.values())))
                route["SourceId"]="second"
                sources["second"]=source
                routes["second-relay"]=route
            body,amended=self.rewrite_profile(raw,receipt,change)
            amended["stages"][2]["receipt"].update(sourceCount=2,routeCount=2)
            request=read_request(make_request(amended,ctx,body,"456","b"*40,NOW),"TEST",NOW)
            self.assertEqual(2,profile_plan(request,body,"TEST",NOW)["sourceCount"])
            def duplicate(payload):
                sources=payload["settings"]["Intelliman"]["Watchers"][scope_name]["Sources"]
                sources["second"][field]=sources[first][field]
            bad,bad_receipt=self.rewrite_profile(body,amended,duplicate)
            with self.subTest(kind=kind),self.assertRaises(ValueError):
                make_request(bad_receipt,ctx,bad,"456","b"*40,NOW)

    def test_receiving_alias_dotnet_environment_normalization(self):
        original,ctx,receipt=fixture("PROD")
        for name in ("bad__alias","bad_"):
            def change(payload):
                payload["routingReferences"]["destinationAliases"]=[name]
                payload["settings"]["Intelliman"]["Routes"]["FacebookPage"]["news-relay"]["NextHop"]["Destinations"][0]["GroupAlias"]=name
            raw,amended=self.rewrite_profile(original,receipt,change)
            with self.subTest(name=name),self.assertRaises(ValueError):
                make_request(amended,ctx,raw,"456","b"*40,NOW)

    def test_reader_grammar_and_capture_true(self):
        raw,ctx,receipt=fixture("TEST","reader")
        def watcher(p):return p["settings"]["Intelliman"]["Watchers"]["WhatsApp"]
        for i,change in enumerate((
            lambda p:watcher(p)["Sources"]["inbox"].update(GroupId="123@c.us"),
            lambda p:watcher(p)["Sources"]["inbox"].update(Unknown="fixture"),
            lambda p:watcher(p)["Capture"].update(Enabled=1),
            lambda p:watcher(p)["Runtime"].update(Extra="fixture"),
        )):
            body,amended=self.rewrite_profile(raw,receipt,change)
            with self.subTest(i=i),self.assertRaises(ValueError):
                make_request(amended,ctx,body,"456","b"*40,NOW)

    def test_multi_profile_or_queue_does_not_silently_stage_subset(self):
        for kind in ("multiple","reader-queue"):
            raw,ctx,receipt=fixture("TEST",kind)
            with self.subTest(kind=kind),self.assertRaises(ValueError):
                make_request(receipt,ctx,raw,"456","b"*40,NOW)
