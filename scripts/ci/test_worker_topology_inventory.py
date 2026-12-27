"""Fictional fixed management metadata only; no Azure, provider or data plane."""
import copy
from contextlib import redirect_stdout
import io
import json
import os
import unittest
from unittest.mock import patch

import worker_topology_inventory as top

SUB = "11111111-1111-4111-8111-111111111111"
TENANT = "22222222-2222-4222-8222-222222222222"
SCOPE = f"/subscriptions/{SUB}/resourceGroups/rg-intelliman-test/providers/"
ENV = SCOPE + "Microsoft.App/managedEnvironments/" + top.ENVIRONMENT
BUS = SCOPE + "Microsoft.ServiceBus/namespaces/" + top.NAMESPACE
PIN = "docker.io/niobiumnz/intelliman@sha256:" + "a"*64
OTHER = "docker.io/niobiumnz/intelliman@sha256:" + "b"*64
SENDER_ID = ("33333333-3333-4333-8333-333333333333", "44444444-4444-4444-8444-444444444444")
PRE_ID = ("55555555-5555-4555-8555-555555555555", "66666666-6666-4666-8666-666666666666")


def resource(path,kind,properties,**other):
    return {"id":path,"name":path.rsplit("/",1)[1],"type":kind,"location":"West US 2",
            "properties":properties,**other}


def env(name,value):return {"name":name,"value":value}


def rule(role,name):
    return {"name":name,"custom":{"type":"azure-servicebus","identity":top.identity_scope(SCOPE,role),
            "metadata":{"namespace":top.NAMESPACE,"queueName":role.queue,"messageCount":"1"},"auth":[]}}


def cron(role):
    return {"name":"preprocess-recovery" if role==top.PRE else "publication-recovery",
            "custom":{"type":"cron","metadata":{"timezone":"Etc/UTC","start":"0 * * * *",
                        "end":"15 * * * *","desiredReplicas":"1"},"identity":None}}


class Fixture:
    def __init__(self,*,legacy=False,active=False):
        self.rows={};self.calls=[]
        self.put(ENV,top.APP_API,resource(ENV,"Microsoft.App/managedEnvironments",{}))
        self.put(BUS,top.BUS_API,resource(BUS,"Microsoft.ServiceBus/namespaces",{"disableLocalAuth":True},sku={"name":"Basic"}))
        for queue in (top.DISPATCH,top.PREPROCESS):
            path=BUS+"/queues/"+queue
            self.put(path,top.BUS_API,resource(path,"Microsoft.ServiceBus/namespaces/queues",{
                "status":"Active","lockDuration":"PT1M","maxDeliveryCount":10,"requiresSession":False,
                "requiresDuplicateDetection":False,"forwardTo":None,"forwardDeadLetteredMessagesTo":None}))
        for role,identity in ((top.SENDER,SENDER_ID),(top.PRE,PRE_ID)):
            path=top.identity_scope(SCOPE,role)
            self.put(path,top.IDENTITY_API,resource(path,"Microsoft.ManagedIdentity/userAssignedIdentities",{
                "tenantId":TENANT,"clientId":identity[0],"principalId":identity[1]}))
        self.app(top.SENDER,SENDER_ID,image=OTHER if legacy else PIN,active=active)
        self.app(top.PRE,PRE_ID,image=top.LEGACY_IMAGE if legacy else PIN,legacy=legacy,active=active)
        self.app(top.PROBE,SENDER_ID,image=top.LEGACY_IMAGE,legacy=True)
        self.grant(top.DISPATCH,SENDER_ID,top.RECEIVE,"77777777-7777-4777-8777-777777777777")
        self.grant(top.PREPROCESS,PRE_ID,top.RECEIVE,"88888888-8888-4888-8888-888888888888")
        self.grant(top.DISPATCH,PRE_ID,top.SEND,"99999999-9999-4999-8999-999999999999")

    def put(self,path,api,value,principal=None):self.rows[(path,api,principal)]=value

    def get(self,path,api,*,principal=None):
        self.calls.append((path,api,principal));assert (path,api,principal) in self.rows, (path,api,principal)
        v=self.rows[(path,api,principal)]
        return ("Read",copy.deepcopy(v)) if v is not None else ("ManagementAccessDenied",None)

    def app_path(self,role):return SCOPE+"Microsoft.App/containerApps/"+role.app

    def app(self,role,identity,*,image,legacy=False,active=False):
        path=self.app_path(role);component_path=ENV+"/daprComponents/"+role.component
        values=[env("Intelliman__Environment","TEST"),env("Intelliman__Role",role.role),
                env("FictionalPrivateAlias","never-output-private-value"),{"name":"OPENAI_API_KEY","secretRef":"never-output-secret-name"}]
        if legacy:values.append(env("Intelliman__TransportProbeRunId",top.LEGACY_PROBE))
        else:
            values += [env("AZURE_CLIENT_ID",identity[0]),env("Intelliman__Dapr__PubSubName",role.component)]
            if role==top.PRE:
                values += [env("Intelliman__Dapr__AppId",role.app),env("Intelliman__Preprocessing__Enabled",str(active).lower())]
            else:
                values.append(env("Intelliman__Dispatch__Enabled",str(active).lower()))
                if active:values += [env("Intelliman__Relay__PreprocessorDispatch__Enabled","true"),
                          env("Intelliman__Dapr__PreprocessorPublisherAppId",top.PRE.app),
                          env("Intelliman__Dapr__PreprocessorPublisherComponent",top.PRE.component)]
        rules=[rule(role,"queue")] if legacy else ([rule(role,"preprocess-queue" if role==top.PRE else "queue"),cron(role)] if active else [])
        template={"containers":[{"name":role.container,"image":image,"env":values}],"scale":{"minReplicas":0,"maxReplicas":1,"rules":rules}}
        d={"enabled":active or legacy,"appId":role.app,"appPort":8080,"appProtocol":"http"}
        revision=role.app+"--rev1"
        app=resource(path,"Microsoft.App/containerApps",{"environmentId":ENV,"workloadProfileName":"Consumption",
                     "provisioningState":"Succeeded","runningStatus":"Stopped","latestRevisionName":revision,"latestReadyRevisionName":revision,
                     "configuration":{"activeRevisionsMode":"Single","ingress":None,"dapr":d,"secrets":[{"name":"private-name","value":"never-output-secret-value"}]},
                     "template":template},identity={"type":"UserAssigned","userAssignedIdentities":{top.identity_scope(SCOPE,role):{
                         "clientId":identity[0],"principalId":identity[1]}}})
        self.put(path,top.APP_API,app)
        self.put(path+"/revisions",top.APP_API,{"value":[resource(path+"/revisions/"+revision,"Microsoft.App/containerApps/revisions",{
            "active":True,"replicas":0,"template":copy.deepcopy(template)})]})
        metadata={"namespaceName":top.NAMESPACE+".servicebus.windows.net","azureClientId":identity[0],"disableEntityManagement":"true",
                  "maxActiveMessages":"1","maxConcurrentHandlers":"1","lockRenewalInSec":"20","handlerTimeoutInSec":"60"}
        if role==top.PRE and not legacy:metadata.update(allowedTopics=top.PREPROCESS+","+top.DISPATCH,
            publishingScopes=role.app+"="+top.DISPATCH,subscriptionScopes=role.app+"="+top.PREPROCESS,lockRenewalInSec="30",handlerTimeoutInSec="115")
        self.put(component_path,top.APP_API,resource(component_path,"Microsoft.App/managedEnvironments/daprComponents",{
            "componentType":"pubsub.azure.servicebus.queues","version":"v1","ignoreErrors":False,
            "scopes":[role.app],"metadata":[{"name":k,"value":v} for k,v in metadata.items()]}))

    def grant(self,queue,identity,role_id,assignment):
        path=BUS+"/queues/"+queue
        value={"id":path+"/providers/Microsoft.Authorization/roleAssignments/"+assignment,"name":assignment,
               "properties":{"scope":path,"principalId":identity[1],"principalType":"ServicePrincipal",
                             "roleDefinitionId":"/subscriptions/"+SUB+"/providers/Microsoft.Authorization/roleDefinitions/"+role_id,"condition":None}}
        self.put(path+"/providers/Microsoft.Authorization/roleAssignments",top.ROLE_API,{"value":[value]},identity[1])

    def result(self):return top.collect(SCOPE,TENANT,PIN,self)
    def app_body(self,role):return self.rows[(self.app_path(role),top.APP_API,None)]
    def revision(self,role):return self.rows[(self.app_path(role)+"/revisions",top.APP_API,None)]["value"][0]["properties"]


class WorkerTopologyTests(unittest.TestCase):
    def test_actual_legacy_fixture_shape_is_not_product_acceptance(self):
        f=Fixture(legacy=True);r=f.result();roles=r["roles"]
        self.assertTrue(r["legacyFixtureObserved"]);self.assertTrue(r["productIdentitiesDistinct"])
        self.assertTrue(r["legacyDispatcherSharesProductIdentity"])
        self.assertEqual("legacy-f06-probe",roles["preprocessor"]["release"])
        self.assertEqual("legacy-f06-probe",roles["legacyDispatcherProbe"]["release"])
        self.assertEqual("other-public-product-role-image",roles["productDispatcher"]["release"])
        self.assertFalse(r["configuredProductShapeObserved"]);self.assertFalse(r["stoppedProductPreparationObserved"])
        self.assertFalse(r["representativeRuntimeAcceptance"])
        public=json.dumps(r)
        for value in (SUB,TENANT,*SENDER_ID,*PRE_ID,"never-output","private-name"):
            self.assertNotIn(value,public)
        self.assertEqual(len(set(f.calls)),len(f.calls))

    def test_selected_current_roles_prepared_stopped_not_active(self):
        r=Fixture().result()
        self.assertTrue(r["stoppedProductPreparationObserved"])
        self.assertFalse(r["configuredProductShapeObserved"]);self.assertFalse(r["representativeRuntimeAcceptance"])
        self.assertTrue(all(v is True for v in r["directExpectedQueueAssignments"].values()))
        self.assertEqual("preprocessor-scoped",r["roles"]["preprocessor"]["component"])

    def test_exact_configured_roles_not_runtime_or_effective_permission_proof(self):
        r=Fixture(active=True).result()
        self.assertTrue(r["configuredProductShapeObserved"]);self.assertFalse(r["stoppedProductPreparationObserved"])
        for key in ("representativeRuntimeAcceptance","effectiveDataPlaneAuthorityProven","providerCall","runtimeStarted","resourceMutation"):
            self.assertFalse(r[key])
        self.assertEqual("queue-and-hourly-recovery",r["roles"]["preprocessor"]["scale"])

    def test_missing_and_different_metadata_never_qualifies(self):
        def bad_identity(f):f.app_body(top.PRE)["identity"]["userAssignedIdentities"]={top.identity_scope(SCOPE,top.SENDER):{
            "clientId":SENDER_ID[0],"principalId":SENDER_ID[1]}}
        def bad_component(f):f.rows[(ENV+"/daprComponents/"+top.PRE.component,top.APP_API,None)]["properties"]["scopes"]=[top.SENDER.app]
        def bad_queue(f):f.rows[(BUS+"/queues/"+top.PREPROCESS,top.BUS_API,None)]["properties"]["requiresSession"]=True
        def denied_grant(f):f.rows[(BUS+"/queues/"+top.PREPROCESS+"/providers/Microsoft.Authorization/roleAssignments",top.ROLE_API,PRE_ID[1])]=None
        def bad_revision(f):f.revision(top.PRE)["template"]["containers"][0]["image"]=OTHER
        def bad_scope(f):f.app_body(top.PRE)["properties"]["environmentId"]=ENV+"-other"
        def bad_scaler(f):f.app_body(top.PRE)["properties"]["template"]["scale"]["rules"][0]["custom"]["metadata"]["queueName"]=top.DISPATCH
        for alteration in (bad_identity,bad_component,bad_queue,denied_grant,bad_revision,bad_scope,bad_scaler):
            f=Fixture(active=True);alteration(f);r=f.result()
            self.assertFalse(r["configuredProductShapeObserved"],alteration.__name__)
            self.assertFalse(r["representativeRuntimeAcceptance"])

    def test_queue_only_consumer_is_not_recovery_ready(self):
        f=Fixture(active=True)
        for model in (f.app_body(top.SENDER)["properties"]["template"],f.revision(top.SENDER)["template"]):
            model["scale"]["rules"]=[rule(top.SENDER,"queue")]
        r=f.result()
        self.assertEqual("legacy-or-direct-queue",r["roles"]["productDispatcher"]["scale"])
        self.assertFalse(r["configuredProductShapeObserved"])

    def test_inherited_role_is_not_an_expected_direct_queue_assignment(self):
        f=Fixture(active=True)
        path=BUS+"/queues/"+top.PREPROCESS+"/providers/Microsoft.Authorization/roleAssignments"
        body=f.rows[(path,top.ROLE_API,PRE_ID[1])];direct=body["value"][0]
        inherited=copy.deepcopy(direct);inherited["name"]="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        rg=SCOPE.split("/providers/",1)[0]
        inherited["id"]=rg+"/providers/Microsoft.Authorization/roleAssignments/"+inherited["name"]
        inherited["properties"]["scope"]=rg
        body["value"].append(inherited)
        self.assertTrue(f.result()["directExpectedQueueAssignments"]["preprocessorReceive"])
        body["value"]=[inherited]
        result=f.result()
        self.assertFalse(result["directExpectedQueueAssignments"]["preprocessorReceive"])
        self.assertFalse(result["configuredProductShapeObserved"])
        self.assertFalse(result["effectiveDataPlaneAuthorityProven"])

    def test_old_image_without_probe_flag_cannot_be_product(self):
        f=Fixture(legacy=True)
        entry=f.app_body(top.PRE)["properties"]["template"]["containers"][0]["env"]
        entry[:]=[x for x in entry if x["name"]!="Intelliman__TransportProbeRunId"]
        self.assertEqual("legacy-f06-image",f.result()["roles"]["preprocessor"]["release"])

    def test_malformed_known_env_and_ambiguous_revision_are_not_verified(self):
        for mutate in (lambda e:e.append(env("intelliman__role","Preprocessor")),
                       lambda e:e.append(env("Intelliman__Role","Preprocessor")),
                       lambda e:e.append({"name":"AZURE_CLIENT_ID","secretRef":"private"})):
            f=Fixture();mutate(f.app_body(top.PRE)["properties"]["template"]["containers"][0]["env"])
            self.assertFalse(f.result()["stoppedProductPreparationObserved"])
        f=Fixture();value=f.rows[(f.app_path(top.PRE)+"/revisions",top.APP_API,None)]["value"]
        value.append(copy.deepcopy(value[0]));self.assertFalse(f.result()["stoppedProductPreparationObserved"])

    def test_bound_starts_no_more_management_reads_after_budget(self):
        f=Fixture();ticks=iter([0,0,91,91])
        reader=top.BoundedReader(f,now=lambda:next(ticks))
        self.assertEqual((top.UNKNOWN,None),reader.get(ENV,top.APP_API))
        self.assertEqual((top.UNKNOWN,None),reader.get(BUS,top.BUS_API));self.assertEqual(1,len(f.calls))

    def test_native_entry_requires_explicit_test_mode_before_identity(self):
        base={"GITHUB_REPOSITORY":top.REPOSITORY,"GITHUB_REF":"refs/heads/main","GITHUB_REF_PROTECTED":"true",
              "GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_RUN_ATTEMPT":"1","STAGE":"TEST",
              "VERIFY_ROLE_TOPOLOGY":"true","GITHUB_SHA":"a"*40,"GITHUB_RUN_ID":"123"}
        for changed in ({"STAGE":"PROD"},{"VERIFY_ROLE_TOPOLOGY":"false"},{"GITHUB_EVENT_NAME":"schedule"},{"GITHUB_RUN_ATTEMPT":"2"}):
            with patch.dict(os.environ,{**base,**changed},clear=True),patch("worker_topology_inventory.require_scope",side_effect=AssertionError("No identity admission")),self.assertRaises(ValueError):
                top.main()


if __name__=="__main__":unittest.main()
