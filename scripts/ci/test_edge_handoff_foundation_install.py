"""Fictional exact custody/admission/readback tests; no Azure or GitHub contact."""
from copy import deepcopy
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from test_edge_handoff_foundation_inventory import Fixture, SUB, TENANT, CLIENT, DEPLOY, EDGE, bearer, resource
from test_edge_handoff_foundation_preview import context_fixture, context, result
import edge_handoff_foundation_install as m

PRIOR = "a" * 40
HEAD = "b" * 40
RUN = "456"
PREVIEW = "123"
ENVIRONMENT = 123456
WORKFLOW = 234567
ACTOR = {"login":"fictional-author","id":1234}
REVIEWER = {"login":"5he11","id":965517}


def run(id, source, stage, *, preview):
    return {"id":int(id), "head_sha":source,"head_branch":"main","run_attempt":1,"event":"workflow_dispatch",
            "display_title":("Read-only Edge foundation model preview" if preview else "Install reviewed stopped Edge foundation")+f" ({stage.lower()})",
            "path":m.PREVIEW_PATH if preview else m.INSTALL_PATH,"workflow_id":m.PREVIEW_WORKFLOW if preview else WORKFLOW,
            "repository":{"full_name":m.REPOSITORY},"head_repository":{"full_name":m.REPOSITORY},
            "actor":ACTOR,"status":"completed" if preview else "in_progress","conclusion":"success" if preview else None}


def approval(stage):
    return {"state":"approved","user":REVIEWER,"environments":[{"id":ENVIRONMENT,"name":stage.lower()}]}


def jobs(source, names):
    return {"total_count":len(names),"jobs":[{"head_sha":source,"run_attempt":1,"name":name,"status":status,
          "conclusion":conclusion} for name,status,conclusion in names]}


def github_fixture(stage):
    low=stage.lower()
    current_path="actions/runs/"+RUN
    prior_path="actions/runs/"+PREVIEW
    current=run(RUN,HEAD,stage,preview=False)
    prior=run(PREVIEW,PRIOR,stage,preview=True)
    passed=("completed","success")
    data={
      prior_path:prior,current_path:current,
      prior_path+"/jobs?per_page=100":jobs(PRIOR,[("validate",*passed),
          ("Verify the expected missing-foundation model with one read-only what-if",*passed)]),
      current_path+"/jobs?per_page=100":jobs(HEAD,[("validate",*passed),(m.INSTALL_JOB,*passed),
          (m.READBACK_JOB,"in_progress",None)]),
      prior_path+"/approvals":[approval(stage)], current_path+"/approvals":[approval(stage)],
      "environments/"+low:{"id":ENVIRONMENT,"name":low,"can_admins_bypass":False,
          "deployment_branch_policy":{"protected_branches":False,"custom_branch_policies":True},
          "protection_rules":[{"type":"required_reviewers","prevent_self_review":True,
               "reviewers":[{"type":"User","reviewer":REVIEWER}]}]},
      "environments/"+low+"/deployment-branch-policies?per_page=100":{"total_count":1,
          "branch_policies":[{"type":"branch","name":"main"}]},
      f"actions/workflows/{WORKFLOW}/runs?event=workflow_dispatch&per_page=100":{"total_count":1,"workflow_runs":[current]},
    }
    env={"GITHUB_REPOSITORY":m.REPOSITORY,"GITHUB_REF":"refs/heads/main","GITHUB_REF_PROTECTED":"true",
         "GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_RUN_ATTEMPT":"1","GITHUB_SHA":HEAD,
         "GITHUB_RUN_ID":RUN,"PREVIEW_RUN":PREVIEW,"STAGE":stage,"EXPECTED_TENANT":TENANT,
         "EXPECTED_SUBSCRIPTION":SUB,"EXPECTED_CLIENT":CLIENT,"RESOURCE_GROUP":"rg-intelliman-"+low}
    return data,env


class CustodyTests(unittest.TestCase):
    def test_same_gated_contract_in_both_stages(self):
        for stage in ("TEST","PROD"):
            data,env=github_fixture(stage)
            for phase in ("validate","install","readback"):
                ext,main=Mock(),Mock()
                self.assertEqual(PRIOR,m.custody(env,phase=phase,get=data.__getitem__,extension=ext,main=main))
                ext.assert_called_once_with(PRIOR,HEAD)
                main.assert_called_once_with(HEAD)

    def test_wrong_preview_policy_approval_or_duplicate_holds(self):
        for change in (
          lambda d:d["actions/runs/"+PREVIEW].update(conclusion="failure"),
          lambda d:d["actions/runs/"+PREVIEW].update(display_title="Read-only Edge foundation model preview (test)"),
          lambda d:d["actions/runs/"+PREVIEW].update(workflow_id=999),
          lambda d:d["actions/runs/"+PREVIEW+"/approvals"][0]["user"].update(login="unrelated"),
          lambda d:d["actions/runs/"+RUN+"/approvals"].clear(),
          lambda d:d["environments/prod"].update(can_admins_bypass=True),
          lambda d:d["environments/prod"]["protection_rules"][0].update(prevent_self_review=False),
          lambda d:d["environments/prod/deployment-branch-policies?per_page=100"]["branch_policies"][0].update(name="other"),
          lambda d:d[f"actions/workflows/{WORKFLOW}/runs?event=workflow_dispatch&per_page=100"].update(total_count=2),
        ):
            data,env=github_fixture("PROD")
            data=deepcopy(data)
            change(data)
            with self.assertRaises(ValueError):
                m.custody(env,phase="install",get=data.__getitem__,extension=Mock(),main=Mock())

    def test_prior_duplicate_any_conclusion_holds(self):
        data,env=github_fixture("PROD")
        listing=data[f"actions/workflows/{WORKFLOW}/runs?event=workflow_dispatch&per_page=100"]
        duplicate=run("789",HEAD,"PROD",preview=False);duplicate.update(status="completed",conclusion="failure")
        listing.update(total_count=2,workflow_runs=[listing["workflow_runs"][0],duplicate])
        with self.assertRaises(ValueError):m.custody(env,phase="install",get=data.__getitem__,extension=Mock(),main=Mock())

    def test_previous_source_extension_exact_only(self):
        additions="\n".join("A\t"+name for name in sorted(m.ONLY_ADDITIONS)).encode()
        with patch.object(m,"command",side_effect=[b"",additions]):
            m.source_extension(PRIOR,HEAD)
        with patch.object(m,"command",side_effect=[b"",additions+b"\nM\t.github/workflows/preview-edge-handoff-foundation.yml"]):
            with self.assertRaises(ValueError):m.source_extension(PRIOR,HEAD)


class InstalledFixture(Fixture):
    def get(self,path,version,*,principal=None):
        if version == m.ROLE_API and principal is None:
            assert path.startswith(self.scope) and "/providers/"+m.ASSIGNMENT+"/" in path
            self.calls.append((path,version,principal))
            return self.rows[(path,None)]
        return super().get(path,version,principal=principal)


def installed_fixture(stage):
    f=InstalledFixture(stage)
    f.rows[(f.storage,None)][1].update(kind="StorageV2",sku={"name":"Standard_LRS"})
    ctx=context(context_fixture(stage))
    for path,(target,principal,definition) in m.role_bindings(ctx).items():
        f.rows[(path,None)]=("Read",resource(path,m.ASSIGNMENT,{"scope":target,"principalId":principal,
           "principalType":"ServicePrincipal","roleDefinitionId":definition}))
    return f,ctx


class ReadbackTests(unittest.TestCase):
    def test_exact_two_containers_four_roles_both_stages(self):
        for stage in ("TEST","PROD"):
            f,ctx=installed_fixture(stage)
            self.assertEqual(ctx,m.installed_context(f.scope,stage,TENANT,CLIENT,bearer(),f,1000))
            self.assertEqual(9,len(f.calls))
            self.assertTrue(all(principal is None for _,_,principal in f.calls))

    def test_wrong_condition_identity_scope_and_missing_refuse(self):
        for kind in ("principal","scope","condition","role","absent","denied","public"):
            f,ctx=installed_fixture("PROD")
            target=next(iter(m.role_bindings(ctx)))
            role=f.rows[(target,None)][1]["properties"]
            if kind=="principal":role["principalId"]=DEPLOY if role["principalId"]==EDGE else EDGE
            if kind=="scope":role["scope"]=ctx["group"]
            if kind=="condition":role["condition"]="fictional"
            if kind=="role":role["roleDefinitionId"]=ctx["subscription"]+"/providers/Microsoft.Authorization/roleDefinitions/77777777-7777-7777-7777-777777777777"
            if kind=="absent":f.rows[(target,None)]=("NotFound",None)
            if kind=="denied":f.rows[(target,None)]=("ManagementAccessDenied",None)
            if kind=="public":f.rows[(f.handoffs,None)][1]["properties"]["publicAccess"]="Blob"
            with self.assertRaises(ValueError):
                m.installed_context(f.scope,"PROD",TENANT,CLIENT,bearer(),f,1000)

    def test_only_existing_native_stopped_boundary(self):
        f,ctx=installed_fixture("PROD")
        identity=f.scope+m.EDGE_KIND+"/intelliman-dispatcher-prod-identity"
        f.rows[(identity,None)]=("Read",resource(identity,m.EDGE_KIND,{"tenantId":TENANT,"clientId":CLIENT},location="westus2"))
        with patch.object(m,"Native") as native:
            native.return_value.boundary.return_value="VerifiedAbsent"
            self.assertEqual("VerifiedAbsent",m.stopped_boundary(f.scope,"PROD",TENANT,f))
            native.assert_called_once_with(f.scope,"PROD",CLIENT)
            self.assertEqual([unittest.mock.call.boundary(0)],native.return_value.mock_calls)


class OperationTests(unittest.TestCase):
    def test_ordinary_provider_validation_and_exact_single_create(self):
        ctx=context(context_fixture("PROD"))
        az=Mock(return_value={"properties":{"provisioningState":"Succeeded"}})
        m.provider_validate(ctx,"PROD","fixture.json",RUN,az=az)
        az.assert_called_once_with("deployment","group","validate",*m.deployment_options(ctx,"PROD","fixture.json",RUN),
                                   "--validation-level","Provider")
        name="intelliman-edge-foundation-install-"+RUN
        az=Mock(return_value={"id":ctx["group"]+"/providers/Microsoft.Resources/deployments/"+name,"name":name,
                              "properties":{"provisioningState":"Succeeded"}})
        self.assertTrue(m.deploy_once(ctx,"PROD","fixture.json",RUN,az=az))
        az.assert_called_once_with("deployment","group","create",*m.deployment_options(ctx,"PROD","fixture.json",RUN),"--no-prompt")
        for operation in (m.provider_validate,m.deploy_once):
            az=Mock(side_effect=RuntimeError("fictional denial"))
            with self.assertRaises(RuntimeError):operation(ctx,"PROD","fixture.json",RUN,az=az)
            self.assertEqual(1,az.call_count)

    def test_readback_or_prewrite_denial_never_calls_create(self):
        f=context_fixture("PROD");ctx=context(f)
        _,env=github_fixture("PROD")
        source=Path(__file__).resolve().parents[2]/"src/Intelliman.AppHost/EdgeRoutingHandoff.bicep"
        raw=b"fictional fixture model"
        template=Mock();template.read_bytes.return_value=raw
        for mode in ("provider_denied","plan_denied","drift","success","write_uncertain","readback"):
            with self.subTest(mode=mode), redirect_stdout(io.StringIO()), patch.dict(os.environ,env,clear=True), patch.object(m,"custody"), \
                    patch.object(m,"model_files",return_value=(source,template,raw)), patch.object(m,"require_scope",return_value=f.scope), \
                    patch.object(m.azure,"az",return_value=bearer()),patch.object(m,"ArmReader",return_value=f), \
                    patch.object(m,"checked_context",return_value=ctx) as contexts, \
                    patch.object(m,"stopped_boundary",return_value="VerifiedAbsent"), \
                    patch.object(m,"provider_validate") as validate,patch.object(m,"what_if_once",return_value=result(ctx)), \
                    patch.object(m,"checked_what_if",return_value=True) as what_if,patch.object(m,"deploy_once",return_value=True) as deploy, \
                    patch.object(m,"installed_context") as installed,patch.object(m,"current_main"):
                if mode=="provider_denied":validate.side_effect=RuntimeError("fictional")
                if mode=="plan_denied":what_if.side_effect=ValueError("fictional")
                if mode=="drift":contexts.side_effect=[ctx,{**ctx,"deploy":EDGE}]
                if mode=="write_uncertain":deploy.side_effect=RuntimeError("fictional")
                if mode in ("provider_denied","plan_denied","drift","write_uncertain"):
                    with self.assertRaises(SystemExit):m.main("install")
                elif mode=="readback":
                    m.main("readback");installed.assert_called_once()
                else:m.main("install")
                self.assertEqual(1 if mode in ("success","write_uncertain") else 0,deploy.call_count)


if __name__=="__main__":
    unittest.main()
