from copy import deepcopy
from datetime import datetime,timedelta,timezone
from unittest.mock import patch
from types import SimpleNamespace
import json
import unittest

import azure_native_retention as c
import azure_native_edge_health as health_verifier
from edge_control import make_receipt
from edge_handoff import compact
from owner_retention_split import Binding,collect_candidate
from package_native_health import canonical,digest
from test_owner_retention_split import stopped
from test_native_retention_binding import MemoryStore,Presence,proof,CONTROLLER,EDGE,NOW
from operations_health import QUEUES

SCOPE="/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/rg-intelliman-test/providers/"
EDGE_OID="22222222-2222-2222-2222-222222222222"
DEPLOY_OID="33333333-3333-3333-3333-333333333333"
TENANT="44444444-4444-4444-4444-444444444444"
CLIENT="55555555-5555-5555-5555-555555555555"
ACL={"fictional":"exact"}
HOOK=b"from native_retention_host import tick_native as tick_native_retention\ndef main():\n    tick_native_retention(token, lock, remaining_seconds)\n"


def env():
    return {"GITHUB_REPOSITORY":c.REPO,"GITHUB_REF":"refs/heads/main","GITHUB_REF_PROTECTED":"true",
            "GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_RUN_ATTEMPT":"1","RUNNER_KIND":"github-hosted",
            "GITHUB_SHA":EDGE.source,"GITHUB_RUN_ID":EDGE.run}


def role(path,who,kind,number):
    return {"id":path+"/providers/Microsoft.Authorization/roleAssignments/"+str(number)*8+"-1111-1111-1111-111111111111",
            "scope":path,"principalId":who,"roleDefinitionId":"/subscriptions/11111111-1111-1111-1111-111111111111/providers/Microsoft.Authorization/roleDefinitions/"+kind,
            "principalType":"ServicePrincipal"}


class Clock:
    def __init__(self):self.value=NOW
    def now(self):return self.value
    def sleep(self,seconds):self.value+=timedelta(seconds=seconds)


def health():
    return {"environment":"TEST","engineVerified":True,"readOnly":True,"providerContact":False,"mutations":0,
            "allOwnedPodsStopped":True,"graphFreeBytes":13_000_000_000,"memoryFreeBytes":2_000_000_000,
            "observedOwnPods":2,"observedRunningPods":0,"unconfirmedOwnPods":0,"additionalPodCount":0}


class HealthStore:
    def __init__(self,clock,legacy=False):self.clock=clock;self.legacy=legacy;self.calls=[]
    def publish(self,body,now):
        from edge_control import read_request
        self.calls.append("health-request")
        self.request=read_request(body,"TEST",now)
        return self.request
    def get_request(self):return compact(self.request),'"health"'
    def get_receipt(self,request):
        if request!=self.request:raise AssertionError("foreign health request")
        self.calls.append("health-receipt")
        return make_receipt(request,health(),self.clock.now(),None if self.legacy else CONTROLLER)


class NativeStore(MemoryStore):
    def __init__(self,clock,held=False,tamper=False):
        super().__init__();self.clock=clock;self.held=held;self.tamper=tamper
    def publish(self,body,now):
        request=super().publish(body,now)
        self.clock.sleep(1)
        if self.held:
            self.record_final(request,None,None,None,self.clock.now(),reason="native-unavailable")
            return request
        before=self.record_phase(request,"before",proof(),self.clock.now())
        self.clock.sleep(1)
        raw=collect_candidate(EDGE,Presence(),clock=self.clock.now)
        self.clock.sleep(1)
        after=self.record_phase(request,"after",proof(),self.clock.now())
        self.clock.sleep(1)
        self.record_final(request,before,after,raw,self.clock.now())
        if self.tamper:
            path=self.path(request,"after")
            body,etag=self.values[path]
            data=json.loads(body);data["proof"]["custodyDigest"]="a"*64
            self.values[path]=(compact(data),etag)
        return request


def fake_verify(controller,review):
    if controller!=CONTROLLER or review!=EDGE:raise ValueError("foreign source")
    return controller


class ControllerTests(unittest.TestCase):
    def test_checked_context_and_current_unintegrated_source_fails(self):
        self.assertEqual(EDGE,c.binding_from_env(env()))
        for key,value in (("GITHUB_REF","refs/heads/feature"),("GITHUB_RUN_ATTEMPT","2"),
                          ("GITHUB_EVENT_NAME","schedule"),("RUNNER_KIND","self-hosted")):
            with self.assertRaises(ValueError):c.binding_from_env({**env(),key:value})
        with patch.object(c,"FILES",tuple(name for name in c.FILES if name!="scripts/ci/native_retention_mailbox.py")), \
             patch.object(c,"capability") as capability,patch.object(c.azure,"az") as az:
            with self.assertRaises(ValueError):c.check_source(EDGE)
            capability.assert_not_called();az.assert_not_called()

    def test_capability_and_immutable_manifest_from_exact_ancestor(self):
        files=tuple(sorted(c.REQUIRED|{c.PACKAGE_DEFINITION}))
        source=CONTROLLER["source"]
        bodies={name:b"# public checked source\n" for name in files}
        bodies[c.PACKAGE_DEFINITION]=("FILES = "+repr(files)).encode()
        bodies[c.HOST]=HOOK
        manifest=canonical({"schema":1,"source":source,"files":{name:{"sha256":digest(body),"length":len(body)}
                    for name,body in bodies.items()}})
        controller={"source":source,"manifestSha256":digest(manifest),"filesVerified":len(files)+1}
        def read(s,name):
            if s!=source:raise AssertionError("wrong source")
            return bodies[name]
        with patch.object(health_verifier,"FILES",files),patch.object(c,"FILES",files):
            self.assertEqual(controller,c.checked_selected(controller,EDGE,read,lambda s,r:s==source and r==EDGE.source))
            with self.assertRaises(ValueError):c.checked_selected({**controller,"manifestSha256":"9"*64},EDGE,read,lambda *_:True)
            with self.assertRaises(ValueError):c.checked_selected(controller,EDGE,read,lambda *_:False)
            for raw in (b"def main(): pass",HOOK.replace(b"remaining_seconds",b"999"),HOOK+HOOK):
                bodies[c.HOST]=raw
                with self.assertRaises(ValueError):c.capability(source,EDGE.source,read,lambda *_:True)

    def test_exact_private_pairs_management_only(self):
        storage=SCOPE+c.azure.STORAGE+"/blobServices/default/containers/"
        request,receipt=storage+"routing-edge-handoffs",storage+"edge-control-receipts"
        handoff=[role(request,EDGE_OID,c.READER,1),role(request,DEPLOY_OID,c.WRITER,2)]
        receipts=[role(receipt,EDGE_OID,c.WRITER,3),role(receipt,DEPLOY_OID,c.READER,4)]
        edge_id=SCOPE+"Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-edge-storage-test-identity"
        edge={"id":edge_id,"properties":{"tenantId":TENANT,"principalId":EDGE_OID,"clientId":CLIENT}}
        containers=[{"id":request,"properties":{"publicAccess":"None"}},{"id":receipt,"properties":{"publicAccess":"None"}}]
        with patch.dict(c.os.environ,{"EXPECTED_TENANT":TENANT}),patch.object(c.azure,"read_resource",side_effect=[edge,*containers]), \
             patch.object(c.azure,"verify"),patch.object(c.azure,"az",side_effect=[handoff,receipts]) as az:
            self.assertEqual(DEPLOY_OID,c.authority(SCOPE)["deploymentCounterpart"])
            self.assertTrue(all(call.args[:3]==("role","assignment","list") for call in az.call_args_list))
        for bad in (handoff[:1],handoff+[role(request,CLIENT,c.WRITER,5)],
                    [{**handoff[0],"condition":"opaque"},handoff[1]],
                    [{**handoff[0],"roleDefinitionId":handoff[1]["roleDefinitionId"]},handoff[1]]):
            with self.assertRaises(ValueError):c.role_records(bad,request,EDGE_OID,(c.READER,c.WRITER))
        # A known inherited receipt writer for the counterpart must not be
        # treated as the separately scoped receipt Reader.
        parent="/subscriptions/11111111-1111-1111-1111-111111111111"
        wrong=receipts+[role(parent,DEPLOY_OID,c.WRITER,5)]
        with patch.dict(c.os.environ,{"EXPECTED_TENANT":TENANT}),patch.object(c.azure,"read_resource",side_effect=[edge,*containers]), \
             patch.object(c.azure,"verify"),patch.object(c.azure,"az",side_effect=[handoff,wrong]):
            with self.assertRaises(ValueError):c.authority(SCOPE)

    def test_exact_owner_receipt_qualified_using_actual_phase_digest(self):
        time=Clock();hs=HealthStore(time);rs=NativeStore(time);clouds=[]
        def observe(scope,stage):
            self.assertEqual((SCOPE,"TEST"),(scope,stage));clouds.append(time.now())
            return stopped(),list(QUEUES)
        result=c.inspect(EDGE,SCOPE,hs,rs,clock=time.now,sleep=time.sleep,
                         authority_read=lambda _:deepcopy(ACL),cloud_observe=observe,verify=fake_verify)
        self.assertEqual("qualified-sampled-observation",result["status"])
        self.assertEqual(3,len(clouds));self.assertLess(clouds[1],clouds[2])
        self.assertEqual(3,len(hs.calls))
        self.assertIsNone(result["knownReferenceMetadata"]);self.assertIsNone(result["unreferencedSuggestions"])
        raw=json.dumps(result)
        for private in (proof()["custodyDigest"],CONTROLLER["manifestSha256"],"fictional-private-source-row","private-key"):
            self.assertNotIn(private,raw)
        from native_retention_mailbox import read_request
        request=read_request(rs.get_request()[0])
        before=rs.phase(request,"before");after=rs.phase(request,"after")
        final=rs.final(request,before,after)
        self.assertEqual(before["proof"]["custodyDigest"],after["proof"]["custodyDigest"])
        self.assertNotEqual(before["evidenceId"],after["evidenceId"])
        self.assertEqual("candidate-ready",final["status"])

    def test_cloud_record_tamper_and_health_reopen_refused(self):
        time=Clock()
        record=c.cloud_sample(EDGE,SCOPE,"before",observe=lambda *_:(stopped(),list(QUEUES)),clock=time.now)
        self.assertEqual(record,c.checked_cloud_record(record,EDGE,"before"))
        with self.assertRaises(ValueError):c.checked_cloud_record({**record,"phase":"after"},EDGE,"after")
        with self.assertRaises(ValueError):c.checked_cloud_record({**record,"report":{**record["report"],"otherAppCount":1}},EDGE,"before")
        class ChangedHealth(HealthStore):
            def get_request(self):
                old=super().get_request()
                return old if len(self.calls)<2 else (old[0],'"changed"')
        with self.assertRaises(ValueError):c.health_before(EDGE,ChangedHealth(time),time.now,time.sleep,fake_verify)

    def test_legacy_health_and_tampered_receipt_refused(self):
        for legacy,tamper in ((True,False),(False,True)):
            time=Clock();rs=NativeStore(time,tamper=tamper)
            with self.subTest(legacy=legacy,tamper=tamper),self.assertRaises(ValueError):
                c.inspect(EDGE,SCOPE,HealthStore(time,legacy=legacy),rs,clock=time.now,sleep=time.sleep,
                    authority_read=lambda _:ACL,cloud_observe=lambda *_:(stopped(),list(QUEUES)),verify=fake_verify)
            if legacy:self.assertEqual([],rs.writes)

    def test_held_and_cloud_or_acl_drift_never_qualifies(self):
        time=Clock();rs=NativeStore(time,held=True)
        result=c.inspect(EDGE,SCOPE,HealthStore(time),rs,clock=time.now,sleep=time.sleep,
                        authority_read=lambda _:ACL,cloud_observe=lambda *_:(stopped(),list(QUEUES)),verify=fake_verify)
        self.assertEqual("held",result["status"]);self.assertIsNone(result["tablePresence"])
        time=Clock();rs=NativeStore(time);count=0
        def drift(*_):
            nonlocal count
            count+=1;report=stopped()
            if count==3:report["apps"]["sender"]["power"]="Running"
            return report,list(QUEUES)
        with self.assertRaises(ValueError):
            c.inspect(EDGE,SCOPE,HealthStore(time),rs,clock=time.now,sleep=time.sleep,
                      authority_read=lambda _:ACL,cloud_observe=drift,verify=fake_verify)
        time=Clock();rs=NativeStore(time);records=iter([ACL,ACL,{"changed":True}])
        with self.assertRaises(ValueError):
            c.inspect(EDGE,SCOPE,HealthStore(time),rs,clock=time.now,sleep=time.sleep,
                      authority_read=lambda _:next(records),cloud_observe=lambda *_:(stopped(),list(QUEUES)),verify=fake_verify)


if __name__=="__main__":unittest.main()
