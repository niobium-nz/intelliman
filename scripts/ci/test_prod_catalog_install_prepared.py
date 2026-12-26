import copy
import os
import unittest
from pathlib import Path
from unittest.mock import patch
import prod_catalog_install_prepared as catalog

SCOPE='/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/rg-intelliman-prod/providers/'
ROLE_PATH=SCOPE+catalog.TABLE+'/providers/Microsoft.Authorization/roleAssignments/00000000-0000-0000-0000-000000000002'
IMAGE='docker.io/niobiumnz/intelliman@sha256:'+'a'*64

class PreparedInstallTests(unittest.TestCase):
    def test_exact_prepared_direct_role_excludes_inherited_admin_and_never_writes(self):
        pid='dispatcher-fictional'
        table=SCOPE+catalog.TABLE
        role={'id':ROLE_PATH,'properties':{'scope':table,'principalId':pid,
            'roleDefinitionId':SCOPE.split('/resourceGroups/',1)[0]+'/providers/Microsoft.Authorization/roleDefinitions/'+catalog.ROLE,
            'principalType':'ServicePrincipal'}}
        inherited={'id':'inherited-human-grant','properties':{'scope':SCOPE.split('/resourceGroups/',1)[0],'principalId':'fictional-human'}}
        entries={'value':[inherited,role]}
        with patch.object(catalog.host,'read_resource',side_effect=[{'id':table},{'properties':{'principalId':pid}},role]),patch.object(catalog.host,'az',return_value=entries),patch.object(catalog,'submit') as write:
            self.assertEqual(catalog.verify_prepared_catalog(SCOPE),ROLE_PATH)
            write.assert_not_called()
        for label in ('missing','extra','wrong-path','wrong-principal','wrong-role','wrong-scope','wrong-type','pagination'):
            candidate=copy.deepcopy(role);listed=copy.deepcopy(entries)
            if label=='missing':listed['value']=[inherited]
            elif label=='extra':listed['value'].append(copy.deepcopy(role))
            elif label=='wrong-path':listed['value'][1]['id']='unexpected'
            elif label=='wrong-principal':candidate['properties']['principalId']='some-other-workload'
            elif label=='wrong-role':candidate['properties']['roleDefinitionId']='wrong'
            elif label=='wrong-scope':candidate['properties']['scope']=SCOPE
            elif label=='wrong-type':candidate['properties']['principalType']='User'
            elif label=='pagination':listed['nextLink']='unexpected-next-page'
            with self.subTest(label=label),patch.object(catalog.host,'read_resource',side_effect=[{'id':table},{'properties':{'principalId':pid}},candidate]),patch.object(catalog.host,'az',return_value=listed),patch.object(catalog,'submit') as write,self.assertRaises(RuntimeError):
                catalog.verify_prepared_catalog(SCOPE)
                write.assert_not_called()


    def test_prepared_install_submits_only_stopped_host_and_preserves_grant(self):
        share={'properties':{'shareQuota':1,'enabledProtocols':'SMB'}}
        mount={'properties':{'azureFile':{'shareName':'onboarding-sender-prod','accountName':catalog.hosting.ACCOUNT,'accessMode':'ReadWrite'}}}
        with (patch.dict(os.environ,{'RELEASE_REVISION':'same','GITHUB_SHA':'same'}),
            patch.object(catalog.preview,'policy'),patch.object(catalog.preview,'checked_group',return_value=SCOPE),
            patch.object(catalog.standby,'publication',return_value={'image':IMAGE}),patch.object(catalog,'legacy_bootstrap_image',return_value=IMAGE),patch.object(Path,'read_bytes',return_value=b'fixture'),
            patch.object(catalog,'zero',return_value=('template','config','revision')),patch.object(catalog,'empty_queue'),
            patch.object(catalog,'verify_prepared_catalog',return_value=ROLE_PATH) as checked,patch.object(catalog,'plan') as preview,
            patch.object(catalog,'submit') as submit,patch.object(catalog,'stopped_operator') as stopped,
            patch.object(catalog.host,'read_resource',side_effect=[share,mount])):
            catalog.run(Path('/fixture'))
            self.assertEqual(checked.call_count,3)
            self.assertEqual(preview.call_count,1)
            self.assertEqual(preview.call_args.args[1],Path('/fixture/OnboardingHostProd.json'))
            self.assertEqual(preview.call_args.args[3],{catalog.APP,catalog.SHARE,catalog.MOUNT})
            submit.assert_called_once()
            self.assertEqual(submit.call_args.args[1],'intelliman-prod-onboarding-operator')
            self.assertEqual(submit.call_args.args[2],Path('/fixture/OnboardingHostProd.json'))
            self.assertFalse(submit.call_args.args[3]['openOperator']['value'])
            stopped.assert_called_once_with(SCOPE,IMAGE)


    def test_common_release_cannot_enter_old_bootstrap(self):
        with (patch.dict(os.environ,{"RELEASE_REVISION":"same","GITHUB_SHA":"same"}),
              patch.object(catalog.preview,"policy"),patch.object(catalog.preview,"checked_group",return_value=SCOPE),
              patch.object(Path,"read_bytes",return_value=b"fixture"),
              patch.object(catalog.standby,"publication",return_value={"image":IMAGE,"source":"a"*40}),
              patch.object(catalog,"legacy_bootstrap_image",side_effect=ValueError("common schema requires representative model")),
              patch.object(catalog,"submit") as submit,patch.object(catalog,"plan") as plan):
            with self.assertRaises(ValueError):catalog.run(Path('/fixture'))
            submit.assert_not_called();plan.assert_not_called()

if __name__=='__main__': unittest.main()
