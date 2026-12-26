"""Fictional management contexts and exact six-resource what-if replies."""
from copy import deepcopy
import unittest
from unittest.mock import Mock

from edge_handoff_foundation_inventory import CONTRIBUTOR, READER
import edge_handoff_foundation_preview as p
from test_edge_handoff_foundation_inventory import Fixture, SUB, TENANT, CLIENT, DEPLOY, EDGE, bearer


def context_fixture(stage):
    f = Fixture(stage)
    f.rows[(f.storage,None)][1].update(kind="StorageV2", sku={"name":"Standard_LRS"})
    f.rows[(f.handoffs,None)] = ("NotFound",None)
    f.rows[(f.receipts,None)] = ("NotFound",None)
    return f


def context(f):
    return p.checked_context(f.scope, f.stage, TENANT, CLIENT, bearer(), f, 1000)


def result(ctx):
    # The fixture constructs the documented v5 resource names independently
    # of the reviewed expected_resources() helper.
    from uuid import UUID, uuid5
    namespace=UUID("11fb06fb-712d-4ddd-98c7-e71bbd588830")
    rows=[]
    for target, deployed_role, edge_role in (
            (ctx["containers"][0], CONTRIBUTOR, READER), (ctx["containers"][1], READER, CONTRIBUTOR)):
        rows.append({"resourceId":target,"changeType":"Create"})
        for identity,role in ((ctx["deploy"],deployed_role),(ctx["edgePath"],edge_role)):
            role_def=ctx["subscription"]+"/providers/Microsoft.Authorization/roleDefinitions/"+role
            name=str(uuid5(namespace,target+"-"+identity+"-"+role_def))
            rows.append({"resourceId":target+"/providers/"+p.ASSIGNMENT+"/"+name,"changeType":"Create"})
    return {"status":"Succeeded","changes":rows}


class PreviewTests(unittest.TestCase):
    def test_same_model_in_both_stages(self):
        for stage in ("TEST","PROD"):
            f=context_fixture(stage)
            ctx=context(f)
            self.assertEqual((DEPLOY,EDGE),(ctx["deploy"],ctx["edge"]))
            self.assertEqual(5,len(f.calls))
            self.assertTrue(p.checked_what_if(result(ctx),ctx))
            # This is not a data-plane or role-list request.
            self.assertTrue(all(principal is None for _,_,principal in f.calls))

    def test_context_refuses_unconfirmed_or_existing_container(self):
        for status in ("ManagementAccessDenied", "Unconfirmed", "Read"):
            f=context_fixture("PROD")
            if status=="Read":
                original=Fixture("PROD")
                f.rows[(f.handoffs,None)]=original.rows[(original.handoffs,None)]
            else:
                f.rows[(f.handoffs,None)]=(status,None)
            with self.assertRaises(ValueError):
                context(f)

    def test_context_refuses_bad_model_or_wrong_id(self):
        for flag,value in (("allowBlobPublicAccess",True),("allowSharedKeyAccess",True),
                           ("minimumTlsVersion","TLS1_0"),("supportsHttpsTrafficOnly",False)):
            f=context_fixture("PROD")
            f.rows[(f.storage,None)][1]["properties"][flag]=value
            with self.assertRaises(ValueError):
                context(f)
        f=context_fixture("PROD")
        f.rows[(f.edge,None)][1]["properties"]["principalId"]=DEPLOY
        with self.assertRaises(ValueError):
            context(f)

    def test_exact_six_only_no_other_change_or_missing(self):
        ctx=context(context_fixture("PROD"))
        for change in (
            lambda r:r["changes"].pop(),
            lambda r:r["changes"].append(deepcopy(r["changes"][0])),
            lambda r:r["changes"][0].update(changeType="Modify"),
            lambda r:r["changes"][0].update(changeType="Ignore"),
            lambda r:r["changes"][0].update(before={"fictional":True}),
            lambda r:r["changes"][0].update(unsupportedReason="fictional"),
            lambda r:r.update(diagnostics=[{"fictional":True}]),
            lambda r:r.update(potentialChanges=[{"fictional":True}]),
            lambda r:r.update(status="Failed"),
        ):
            value=result(ctx);change(value)
            with self.assertRaises(ValueError):
                p.checked_what_if(value,ctx)

    def test_roles_exact_deterministic_scope_identity_and_role_ids(self):
        ctx=context(context_fixture("PROD"))
        output=result(ctx)
        for replacement in (
                {**ctx,"deploy":EDGE}, {**ctx,"edgePath":ctx["edgePath"]+"-different"},
                {**ctx,"containers":tuple(reversed(ctx["containers"]))}):
            with self.assertRaises(ValueError):
                p.checked_what_if(output,replacement)
        for change in (
            lambda x:x["changes"][1].update(resourceId=ctx["group"]+"/providers/"+p.ASSIGNMENT+"/77777777-7777-7777-7777-777777777777"),
            lambda x:x["changes"][1].update(resourceId=x["changes"][2]["resourceId"]),
            lambda x:x["changes"][1].update(resourceId=x["changes"][1]["resourceId"]+"-different"),
            lambda x:x["changes"][1].update(after={"unexpected":"fictional"}),
            lambda x:x["changes"][1].update(identifiers={"unexpected":"fictional"}),
        ):
            value=result(ctx);change(value)
            with self.assertRaises(ValueError):
                p.checked_what_if(value,ctx)

    def test_model_hash_refuses_unrecognized_template(self):
        for raw in (b'{}',b'{"resources":[]}',b'{"a":1,"a":2}'):
            with self.assertRaises(ValueError):
                p.checked_model(raw)

    def test_one_preview_call_only_no_create_no_retry(self):
        ctx=context(context_fixture("PROD"))
        az=Mock(return_value=result(ctx))
        self.assertTrue(p.checked_what_if(p.what_if_once(ctx,"PROD","fixture.json","123",az=az),ctx))
        az.assert_called_once_with("deployment","group","what-if","--resource-group","rg-intelliman-prod",
            "--subscription",SUB,"--name","intelliman-edge-foundation-preview-123","--mode","Incremental",
            "--validation-level","ProviderNoRbac","--template-file","fixture.json","--parameters",
            "stage=prod","deploymentObjectId="+DEPLOY,"--result-format","ResourceIdOnly",
            "--exclude-change-types","Ignore","--no-pretty-print","--no-prompt")
        az=Mock(side_effect=RuntimeError("fictional"))
        with self.assertRaises(RuntimeError):
            p.what_if_once(ctx,"PROD","fixture.json","123",az=az)
        self.assertEqual(1,az.call_count)


if __name__=="__main__":
    unittest.main()
