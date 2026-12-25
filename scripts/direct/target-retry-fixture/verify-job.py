#!/usr/bin/env python3
"""Verify exact local compiled four-create public target retry model. No Azure calls."""
import hashlib
import json
from pathlib import Path
import sys


def check(condition,label):
    if not condition: raise ValueError(label)


def verify(model,script):
    check(model['parameters']=={'nonce':{'type':'string','minLength':16,'maxLength':16}},'only nonce input')
    variables=model['variables']
    role="[subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')]"
    check(variables=={'fixture':"[format('im116r-{0}', parameters('nonce'))]",'tableName':"[format('im116r{0}', parameters('nonce'))]",
        'location':'westus2','purpose':'im116r-public-target-retry-fixture','revision':'fe1a2428f06bac64fda0487d80707364163f49d3',
        'sdkImage':'mcr.microsoft.com/dotnet/sdk@sha256:cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17','startup':script,'role':role},'exact source, variables and official image')
    table_type='Microsoft.Storage/storageAccounts/tableServices/tables';mi_type='Microsoft.ManagedIdentity/userAssignedIdentities';job_type='Microsoft.App/jobs';grant_type='Microsoft.Authorization/roleAssignments'
    table_id="resourceId('Microsoft.Storage/storageAccounts/tableServices/tables', 'intellimanstdtest', 'default', variables('tableName'))"
    mi_id="resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', format('{0}-mi', variables('fixture')))"
    grant_name=f"guid({table_id}, {mi_id}, variables('role'))"
    grant_id=f"extensionResourceId({table_id}, '{grant_type}', {grant_name})"
    tags={'purpose':"[variables('purpose')]",'trial':"[parameters('nonce')]"}
    expected=[
        {'type':table_type,'apiVersion':'2024-01-01','name':"[format('{0}/{1}/{2}', 'intellimanstdtest', 'default', variables('tableName'))]",'properties':{}},
        {'type':mi_type,'apiVersion':'2024-11-30','name':"[format('{0}-mi', variables('fixture'))]",'location':"[variables('location')]",'tags':tags},
        {'type':grant_type,'apiVersion':'2022-04-01','scope':f'[{table_id}]','name':f'[{grant_name}]',
         'properties':{'roleDefinitionId':"[variables('role')]",'principalId':f"[reference({mi_id}, '2024-11-30').principalId]",'principalType':'ServicePrincipal'},'dependsOn':[f'[{mi_id}]',f'[{table_id}]']},
        {'type':job_type,'apiVersion':'2025-07-01','name':"[variables('fixture')]",'location':"[variables('location')]",'tags':tags,
         'identity':{'type':'UserAssigned','userAssignedIdentities':{f"[format('{{0}}', {mi_id})]":{}}},
         'properties':{'environmentId':"[resourceId('Microsoft.App/managedEnvironments', 'intelliman-aca-test')]",'workloadProfileName':'Consumption',
                       'configuration':{'triggerType':'Manual','replicaTimeout':600,'replicaRetryLimit':0,'manualTriggerConfig':{'parallelism':1,'replicaCompletionCount':1},'identitySettings':[{'identity':f'[{mi_id}]','lifecycle':'Main'}]},
                       'template':{'containers':[{'name':'proof','image':"[variables('sdkImage')]",'command':['/bin/bash','-c'],
                          'args':["[variables('startup')]",'im116r-fixture',"[variables('revision')]",'intellimanstdtest',"[parameters('nonce')]",f"[reference({mi_id}, '2024-11-30').clientId]"],
                          'resources':{'cpu':"[json('1.0')]",'memory':'2Gi'}}]}},'dependsOn':[f'[{grant_id}]',f'[{mi_id}]']}
    ]
    check(model['resources']==expected,'exact four resources and no unrelated changes')
    check(model['outputs']=={'cleanupIds':{'type':'object','value':{'job':"[resourceId('Microsoft.App/jobs', variables('fixture'))]",'table':f'[{table_id}]','identity':f'[{mi_id}]','assignment':f'[{grant_id}]'}}},'exact cleanup IDs')
    check(set(model)=={'$schema','contentVersion','metadata','parameters','variables','resources','outputs'},'no extra ARM structures')
    check(model['metadata']['_generator']['version'].startswith('0.49.2.'),'pinned Bicep')


if __name__=='__main__':
    data=Path(sys.argv[1]).read_bytes();script=(Path(__file__).parent/'job-start.sh').read_text()
    verify(json.loads(data),script)
    print(f'PASS exact four-create public target retry job model; SHA256={hashlib.sha256(data).hexdigest()}; no Azure action')
