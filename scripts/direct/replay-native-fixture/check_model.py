#!/usr/bin/env python3
"""Read-only exact compiled fixture model check; no Azure operations."""
import hashlib,json,re,sys
from pathlib import Path
p=Path(__file__).parent
x=json.loads(Path(sys.argv[1]).read_text()); v=x['variables'];r=x['resources']; receipt=json.loads((p/'receipt.json').read_text())
assert [i['type'] for i in r]==['Microsoft.Storage/storageAccounts/tableServices/tables']*2+['Microsoft.ManagedIdentity/userAssignedIdentities']+['Microsoft.Authorization/roleAssignments']*2+['Microsoft.App/jobs']
assert v['fixture']=="[format('im31replay-{0}', parameters('nonce'))]" and v['tableName']=="[format('im31replay{0}', parameters('nonce'))]"
assert r[0]['name']=="[format('{0}/{1}/{2}', 'intellimanstdtest', 'default', variables('tableName'))]"
assert r[1]['name']=="[format('{0}/{1}/{2}', 'intellimanstdtest', 'default', variables('gateName'))]"
assert v['gateName']=="[format('im31gate{0}', parameters('nonce'))]"
assert r[2]['name']=="[format('{0}-mi', variables('fixture'))]"
assert r[3]['scope']=="[resourceId('Microsoft.Storage/storageAccounts/tableServices/tables', 'intellimanstdtest', 'default', variables('tableName'))]"
assert '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3' in v['role'];assert r[3]['properties']['principalType']=='ServicePrincipal'
assert r[4]['scope']=="[resourceId('Microsoft.Storage/storageAccounts/tableServices/tables', 'intellimanstdtest', 'default', variables('gateName'))]"
assert r[4]['properties']['principalType']=='ServicePrincipal'
assert r[5]['identity']['type']=='UserAssigned' and len(r[5]['identity']['userAssignedIdentities'])==1
q=r[5]['properties'];assert 'intelliman-aca-test' in q['environmentId'] and q['workloadProfileName']=='Consumption'
c=q['configuration'];assert c['triggerType']=='Manual' and c['replicaRetryLimit']==0 and c['replicaTimeout']==900 and c['manualTriggerConfig']=={'parallelism':1,'replicaCompletionCount':1} and not c.get('secrets') and not c.get('registries') and len(c['identitySettings'])==1 and c['identitySettings'][0]['lifecycle']=='Main'
assert len(q['template']['containers'])==1;z=q['template']['containers'][0]; assert z['name']=='proof' and z['command']==['/bin/bash','-c'] and len(z['args'])==10 and not z.get('env') and not z.get('volumeMounts');assert z['resources']=={'cpu':"[json('1.0')]",'memory':'2Gi'}
assert v['sdkImage']=='mcr.microsoft.com/dotnet/sdk@sha256:cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17';assert v['startup'].encode()==(p/'job-start.sh').read_bytes()
match=re.fullmatch(r"\[variables\('(\$fxv#[0-9]+)'\)\]",v['receipt']);assert match and v[match.group(1)]==receipt
for k,f in [('packages','packages.sha256'),('locks','locks.sha256'),('build','restore-build.sh'),('downloader','downloader.sha256')]: assert receipt[k]==hashlib.sha256((p/f).read_bytes()).hexdigest()
assert receipt['packageCount']==len((p/'packages.sha256').read_text().splitlines())==138 and receipt['lockCount']==len((p/'locks.sha256').read_text().splitlines())==4
print('Exact six-resource TEST model, two nonce tables and two child roles, one UAMI, one zero-retry manual job; hash-bound startup/package/lock graph.')
