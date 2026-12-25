from copy import deepcopy
from datetime import datetime,timezone,timedelta
import unittest

from notice_fixture_lifecycle import (SDK,PURPOSE,ORDER,TABLE_ROLE,admission,checked_created,
                                     checked_terminal,checked_remaining)
from notice_fixture_preview import PIN,nonce,scope_paths

SCOPE="/subscriptions/12345678-0000-0000-0000-123456789abc/resourceGroups/rg-intelliman-test/providers/"
TENANT="11111111-0000-0000-0000-111111111111"
PRINCIPAL="22222222-0000-0000-0000-222222222222"
CLIENT="33333333-0000-0000-0000-333333333333"
RUN="456";SOURCE="a"*40;NONCE=nonce(RUN,SOURCE)
STARTUP="exact fictional startup"
NOW=datetime(2026,12,25,tzinfo=timezone.utc)


def fixture():
    paths,prefix=scope_paths(SCOPE,NONCE)
    grant=prefix+"dddddddd-0000-0000-0000-dddddddddddd"
    preview={"status":"Succeeded","changes":[{"resourceId":i,"changeType":"Create"} for i in [*paths,grant]]}
    spec=admission(SCOPE,RUN,SOURCE,"b"*64,STARTUP,preview)
    ids=spec.ids
    identity={"id":ids["identity"],"location":"westus2","tags":spec.tags,
              "properties":{"tenantId":TENANT,"principalId":PRINCIPAL,"clientId":CLIENT}}
    assignment={"id":ids["assignment"],"properties":{"scope":ids["table"],"roleDefinitionId":spec.role,
                "principalId":PRINCIPAL,"principalType":"ServicePrincipal"}}
    table={"id":ids["table"],"type":"Microsoft.Storage/storageAccounts/tableServices/tables","properties":{}}
    template={"containers":[{"name":"proof","image":SDK,"command":["/bin/bash","-c"],
                "args":[STARTUP,"im124h-fixture",PIN,"intellimanstdtest",NONCE,CLIENT],
                "resources":{"cpu":1.0,"memory":"2Gi"}}]}
    job={"id":ids["job"],"location":"West US 2","tags":spec.tags,"identity":{"type":"UserAssigned",
                  "userAssignedIdentities":{ids["identity"]:{"principalId":PRINCIPAL,"clientId":CLIENT}}},
         "properties":{"environmentId":spec.environment,"provisioningState":"Succeeded","workloadProfileName":"Consumption",
             "configuration":{"triggerType":"Manual","replicaTimeout":600,"replicaRetryLimit":0,
                 "manualTriggerConfig":{"parallelism":1,"replicaCompletionCount":1},
                 "identitySettings":[{"identity":ids["identity"],"lifecycle":"Main"}]},"template":template}}
    role={"id":ids["assignment"],"scope":ids["table"],"roleDefinitionId":spec.role,"principalId":PRINCIPAL}
    return spec,{"job":job,"assignment":assignment,"table":table,"identity":identity},[role]


def execution(spec,resources,*,state="Succeeded",elapsed=106):
    return {"name":spec.name+"-abcd1234","properties":{"startTime":NOW.isoformat(),
                "endTime":(NOW+timedelta(seconds=elapsed)).isoformat(),"status":state,
                "template":deepcopy(resources["job"]["properties"]["template"])}}


class NativeNoticeLifecycleTests(unittest.TestCase):
    def test_exact_four_readbacks_and_one_table_scope(self):
        spec,resources,roles=fixture();identity=checked_created(resources,spec,TENANT,roles)
        self.assertEqual({"principal":PRINCIPAL,"client":CLIENT},identity)
        for tamper in (lambda r:r["job"]["properties"]["template"]["containers"][0]["args"].__setitem__(3,"foreign"),
                       lambda r:r["job"]["properties"]["configuration"].update(replicaRetryLimit=1),
                       lambda r:r["job"]["properties"]["configuration"].update(triggerType="Schedule"),
                       lambda r:r["job"]["properties"]["configuration"].update(secrets=[{"name":"unexpected"}]),
                       lambda r:r["job"]["identity"]["userAssignedIdentities"].update({"foreign":{}}),
                       lambda r:r["assignment"]["properties"].update(scope=SCOPE),
                       lambda r:r["assignment"]["properties"].update(principalId=CLIENT),
                       lambda r:r["identity"]["properties"].update(tenantId=CLIENT),
                       lambda r:r["table"].update(id=spec.ids["table"]+"foreign"),
                       lambda r:r["job"].update(tags={"purpose":PURPOSE,"trial":"another"})):
            malformed=deepcopy(resources);tamper(malformed)
            with self.assertRaises(ValueError):checked_created(malformed,spec,TENANT,roles)
        with self.assertRaises(ValueError):checked_created(resources,spec,TENANT,roles+roles)

    def test_one_exact_terminal_execution_from_list_and_point_not_a_fast_green(self):
        spec,resources,roles=fixture();identity=checked_created(resources,spec,TENANT,roles)
        row=execution(spec,resources)
        result=checked_terminal([row],deepcopy(row),spec,identity,NOW)
        self.assertTrue(result["physicalAssertionsPassed"])
        for bad in (execution(spec,resources,state="Failed"),execution(spec,resources,elapsed=12)):
            self.assertFalse(checked_terminal([bad],bad,spec,identity,NOW)["physicalAssertionsPassed"])
        for row1,row2 in (([row,row],row),([row],execution(spec,resources,state="Running")),
                          ([row],execution(spec,resources,elapsed=107)),([],row)):
            with self.assertRaises(ValueError):checked_terminal(row1,row2,spec,identity,NOW)
        altered=deepcopy(row);altered["properties"]["template"]["containers"][0]["image"]="foreign"
        with self.assertRaises(ValueError):checked_terminal([row],altered,spec,identity,NOW)
        old=deepcopy(row);old["properties"].update(startTime=(NOW-timedelta(minutes=100)).isoformat())
        with self.assertRaises(ValueError):checked_terminal([old],old,spec,identity,NOW)

    def test_only_exact_remaining_cleanup_suffix_and_no_later_dependency_missing(self):
        spec,resources,roles=fixture();identity=checked_created(resources,spec,TENANT,roles)
        self.assertEqual(list(ORDER),checked_remaining(resources,spec,TENANT,identity,roles))
        for i,name in enumerate(ORDER):
            resources[name]=None
            expected=list(ORDER[i+1:])
            self.assertEqual(expected,checked_remaining(resources,spec,TENANT,identity,
                             roles if "assignment" in expected else []))
        spec,resources,roles=fixture();resources["table"]=None
        with self.assertRaises(ValueError):checked_remaining(resources,spec,TENANT,identity,roles)
        spec,resources,roles=fixture();resources["job"]=None;resources["assignment"]["properties"]["principalId"]=CLIENT
        with self.assertRaises(ValueError):checked_remaining(resources,spec,TENANT,identity,roles)


if __name__=="__main__":unittest.main()

# Pure one-attempt orchestration fixture: no ARM or storage connections.
from notice_fixture_lifecycle import exact_plan,run_fixture,reconcile_fixture

class Journal:
    def __init__(self):self.events={}
    def get(self,key):return deepcopy(self.events.get(key))
    def create(self,key,value):
        if key in self.events:raise AssertionError("attempted overwrite")
        self.events[key]=deepcopy(value)

class Port:
    def __init__(self,spec,resources,roles):
        self.spec=spec;self.target=resources;self.grants=roles
        self.state={name:None for name in ORDER}
        self.deployed=False;self.started=False;self.events=[];self.base="f"*64
        self.fail_start=False;self.fail_deploy=False;self.pending=False;self.fail_delete=None;self.partial=False
        self.foreign=False;self.final_state="Succeeded"
    def resources(self):return deepcopy(self.state)
    def deployment_absent(self):return not self.deployed
    def baseline_digest(self):return self.base
    def deploy_once(self):
        self.events.append("deploy");self.deployed=True
        self.state=deepcopy(self.target)
        if self.partial:self.state["job"]=None
        if self.fail_deploy:raise OSError("simulated lost response")
    def await_exact_deployment(self,ids):
        if self.partial or ids!=self.spec.ids:raise ValueError("no complete deployment")
    def roles_for_new_identity(self):return self.roles(PRINCIPAL)
    def roles(self,principal):
        if principal!=PRINCIPAL:raise AssertionError("foreign principal")
        return deepcopy(self.grants if self.state["assignment"] is not None else [])
    def executions(self):
        return [self.row()] if self.started else []
    def row(self):
        return execution(self.spec,self.target,state=self.final_state)
    def start_once(self):
        self.events.append("start");self.started=True
        if self.fail_start:raise OSError("simulated lost response")
    def await_terminal(self,attempted):
        if self.pending:raise ValueError("execution not terminal")
        return self.executions(),self.row()
    def execution(self,name):
        if name!=self.row()["name"]:raise AssertionError("foreign execution")
        return self.row()
    def delete_once(self,name):
        self.events.append("delete-"+name)
        if self.fail_delete==name:raise OSError("unconfirmed delete")
        self.state[name]=None
    def await_absent(self,name):
        if self.state[name] is not None:raise ValueError("not absent")

class NativeNoticeOrchestrationTests(unittest.TestCase):
    def test_lost_deployment_and_start_response_never_repeats_and_cleanup_exact_order(self):
        spec,resources,roles=fixture();port=Port(spec,resources,roles);journal=Journal()
        port.fail_deploy=True;port.fail_start=True
        result=run_fixture(journal,port,spec,TENANT,lambda:NOW)
        self.assertTrue(result["physicalAssertionsPassed"] and result["finalAbsent"])
        self.assertEqual(["deploy","start"]+["delete-"+n for n in ORDER],port.events)
        self.assertTrue(reconcile_fixture(journal,port,spec,TENANT,apply=False)["finalAbsent"])
        with self.assertRaises(ValueError):run_fixture(journal,port,spec,TENANT,lambda:NOW)

    def test_planned_interruption_never_starts_job_and_all_own_resources_cleaned(self):
        spec,resources,roles=fixture();port=Port(spec,resources,roles);journal=Journal()
        result=run_fixture(journal,port,spec,TENANT,lambda:NOW,interrupt_after_readback=True)
        self.assertTrue(result["plannedInterruptionAfterReadback"] and result["finalAbsent"])
        self.assertFalse(result["oneExecution"])
        self.assertNotIn("start",port.events)

    def test_active_or_unknown_execution_blocks_cleanup_until_exact_terminal_reconciliation(self):
        spec,resources,roles=fixture();port=Port(spec,resources,roles);journal=Journal();port.pending=True
        with self.assertRaises(ValueError):run_fixture(journal,port,spec,TENANT,lambda:NOW)
        self.assertEqual(["deploy","start"],port.events)
        port.pending=False
        before=deepcopy(journal.events)
        self.assertFalse(reconcile_fixture(journal,port,spec,TENANT,apply=False)["finalAbsent"])
        self.assertEqual(before,journal.events)
        self.assertTrue(reconcile_fixture(journal,port,spec,TENANT,apply=True)["finalAbsent"])
        self.assertEqual(1,port.events.count("start"))

    def test_partial_creation_and_foreign_targets_never_deleted(self):
        spec,resources,roles=fixture();port=Port(spec,resources,roles);journal=Journal();port.partial=True
        with self.assertRaises(ValueError):run_fixture(journal,port,spec,TENANT,lambda:NOW)
        self.assertEqual(["deploy"],port.events)
        with self.assertRaises(ValueError):reconcile_fixture(journal,port,spec,TENANT,apply=True)
        spec,resources,roles=fixture();port=Port(spec,resources,roles);journal=Journal()
        port.state["table"]={"foreign":True}
        with self.assertRaises(ValueError):run_fixture(journal,port,spec,TENANT,lambda:NOW)
        self.assertEqual([],port.events)

    def test_unconfirmed_delete_not_retried_by_reconciliation(self):
        spec,resources,roles=fixture();port=Port(spec,resources,roles);journal=Journal();port.fail_delete="assignment"
        with self.assertRaises(ValueError):run_fixture(journal,port,spec,TENANT,lambda:NOW)
        self.assertEqual(["deploy","start","delete-job","delete-assignment"],port.events)
        with self.assertRaises(ValueError):reconcile_fixture(journal,port,spec,TENANT,apply=True)
        self.assertEqual(1,port.events.count("delete-assignment"))
        # Independent readback can establish that the uncertain deletion
        # actually reached ARM. Only remaining exact resources are removed.
        port.state["assignment"]=None
        self.assertTrue(reconcile_fixture(journal,port,spec,TENANT,apply=True)["finalAbsent"])
        self.assertEqual(1,port.events.count("delete-assignment"))


    def test_terminal_original_interrupted_after_complete_deploy_before_creation_receipt(self):
        spec,resources,roles=fixture();port=Port(spec,resources,roles);journal=Journal()
        journal.create("plan",exact_plan(spec,port.base));port.deploy_once()
        before=deepcopy(journal.events)
        preview=reconcile_fixture(journal,port,spec,TENANT,apply=False)
        self.assertEqual(4,preview["remainingResources"])
        self.assertEqual(before,journal.events)
        self.assertTrue(reconcile_fixture(journal,port,spec,TENANT,apply=True)["finalAbsent"])
        self.assertNotIn("start",port.events)

    def test_original_stopped_before_attempt_can_prove_actual_absence_without_new_mutation(self):
        spec,resources,roles=fixture();port=Port(spec,resources,roles);journal=Journal()
        journal.create("plan",exact_plan(spec,port.base))
        result=reconcile_fixture(journal,port,spec,TENANT,apply=False)
        self.assertTrue(result["finalAbsent"])
        self.assertFalse(result["createdFourVerified"])
        self.assertEqual([],port.events)
