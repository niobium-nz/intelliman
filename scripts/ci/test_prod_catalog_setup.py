import copy
import unittest
from unittest.mock import patch
import prod_catalog_setup as catalog

SCOPE='/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/rg-intelliman-prod/providers/'
ROLE_PATH=SCOPE+catalog.TABLE+'/providers/Microsoft.Authorization/roleAssignments/00000000-0000-0000-0000-000000000002'
IMAGE='docker.io/niobiumnz/intelliman@sha256:'+'a'*64


def row(path,kind='Create'):
    return {'resourceId':path,'changeType':kind}


def plan(*rows): return {'status':'Succeeded','changes':list(rows)}


class ProdCatalogSetupTests(unittest.TestCase):
    def test_exact_catalog_and_operator_creates(self):
        result=plan(row(SCOPE+catalog.TABLE),row(ROLE_PATH),row(SCOPE+catalog.hosting.APP,'Ignore'))
        self.assertEqual(catalog.creates(result,SCOPE,{catalog.TABLE},catalog=True),ROLE_PATH)
        self.assertIsNone(catalog.creates(plan(*(row(SCOPE+x) for x in (catalog.APP,catalog.SHARE,catalog.MOUNT))),
            SCOPE,{catalog.APP,catalog.SHARE,catalog.MOUNT}))

    def test_refuses_missing_unrelated_destructive_extra_grant_or_unknown_preview(self):
        base=[row(SCOPE+catalog.TABLE),row(ROLE_PATH)]
        cases=[plan(base[0]),plan(*base,row(SCOPE+catalog.hosting.APP,'Modify')),
               plan(*base,row(ROLE_PATH.replace('0002','0003'))), plan(*base,row('elsewhere','Create')),
               plan(*base,row(SCOPE+catalog.TABLE)), {**plan(*base),'potentialChanges':['unknown']},
               plan(row(SCOPE+catalog.TABLE,'Delete'),base[1]), plan(*base,row('elsewhere','Ignore'))]
        for fixture in cases:
            with self.subTest(fixture=fixture),self.assertRaises(RuntimeError):
                catalog.creates(fixture,SCOPE,{catalog.TABLE},catalog=True)

    def test_stop_only_verified_new_operator_with_zero_replica_readback(self):
        app={'identity':{'userAssignedIdentities':{SCOPE+catalog.hosting.IDENTITY:{}}},'properties':{
            'environmentId':SCOPE+catalog.hosting.ENVIRONMENT,'workloadProfileName':'Consumption',
            'configuration':{'ingress':None,'dapr':None},'runningStatus':'Running',
            'template':{'scale':{'minReplicas':0,'maxReplicas':1,'rules':[]},
                        'containers':[{'name':'operator','image':IMAGE},{'name':'onboarding-waha','image':catalog.VENDOR}],
                        'volumes':[{'name':'onboarding-auth','storageType':'AzureFile','storageName':'onboarding-sender-prod'}]}}}
        with patch.object(catalog.host,'read_resource',return_value=app),patch.object(catalog,'write_once',return_value=202) as write,patch.object(catalog,'zero') as zero:
            catalog.stopped_operator(SCOPE,IMAGE)
            write.assert_called_once_with('POST',SCOPE+catalog.APP+'/stop',catalog.host.APP_VERSION,None,None)
            zero.assert_called_once_with(SCOPE,catalog.APP)
        for modify in ('queue','ingress','scale','image','mount'):
            bad=copy.deepcopy(app); props=bad['properties']; template=props['template']
            if modify=='queue': props['configuration']['dapr']={'enabled':True}
            if modify=='ingress': props['configuration']['ingress']={'external':True}
            if modify=='scale': template['scale']['minReplicas']=1
            if modify=='image': template['containers'][0]['image']='wrong'
            if modify=='mount': template['volumes'][0]['storageName']='wrong'
            with self.subTest(modify=modify),patch.object(catalog.host,'read_resource',return_value=bad),patch.object(catalog,'write_once') as write:
                with self.assertRaises(RuntimeError): catalog.stopped_operator(SCOPE,IMAGE)
                write.assert_not_called()

    def test_zero_requires_actual_replica_list(self):
        app={'properties':{'provisioningState':'Succeeded','runningStatus':'Stopped','template':{},'configuration':{},'latestRevisionName':'one'}}
        rev={'id':SCOPE+catalog.APP+'/revisions/one','properties':{'replicas':0}}
        with patch.object(catalog.host,'read_resource',return_value=app),patch.object(catalog.host,'get_list',side_effect=[[rev],[]]):
            catalog.zero(SCOPE,catalog.APP)
        with patch.object(catalog.host,'read_resource',return_value=app),patch.object(catalog.host,'get_list',side_effect=[[rev],[{'name':'still-alive'}]]):
            with self.assertRaises(RuntimeError): catalog.zero(SCOPE,catalog.APP)

if __name__=='__main__': unittest.main()
