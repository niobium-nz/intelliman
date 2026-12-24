#!/usr/bin/env python3
"""Future read-only Azure management snapshot collector; no deploy/start/delete/data calls."""
import argparse,json,pathlib,re,subprocess,sys
RG='rg-intelliman-test'; STORAGE='intellimanstdtest'; ENV='intelliman-aca-test'; BUS='intelliman-sb-test'
VERSION={'job':'2025-07-01','namespace':'2024-01-01','inputQueue':'2024-01-01','outputQueue':'2024-01-01','inputTable':'2024-01-01','resultTable':'2024-01-01','dispatchTable':'2024-01-01','container':'2024-01-01','edge':'2024-11-30','worker':'2024-11-30','dispatcher':'2024-11-30'}
ROLE_VERSION='2022-04-01'
def require(ok,label):
    if not ok:raise ValueError(label)
def run(*args):
    r=subprocess.run(['az',*args,'--only-show-errors','-o','json'],capture_output=True,text=True)
    if r.returncode:raise ValueError('Azure management read failed: '+args[0]+' '+args[1])
    return json.loads(r.stdout)
def read(path):return json.loads(pathlib.Path(path).read_text())
def sort(rows):return sorted(rows,key=lambda x:x['id'].lower())
def norm(x):return str(x).lower().rstrip('/')
def account():return run('account','show','--query','{id:id,tenantId:tenantId,state:state}')
def guard(plan):
    a=account();require(a['state']=='Enabled' and norm(a['id'])==norm(plan['subscription']) and norm(a['tenantId'])==norm(plan['tenant']),'current authorized account/tenant differs');return a

def resource(id,version):return run('resource','show','--ids',id,'--api-version',version)
def all_ids(plan):return {**plan['ids'],**{'grant-'+str(i):g['id'] for i,g in enumerate(plan['grants'])}}
def baseline(exclude=()):
    excluded={norm(v) for v in exclude}
    def clean(rows):return sort([r for r in rows if norm(r['id']) not in excluded])
    resources=clean(run('resource','list','-g',RG,'--query','[].{name:name,type:type,location:location,id:id}'))
    apps=clean(run('containerapp','list','-g',RG,'--query','[].{id:id,name:name,profile:properties.workloadProfileName,running:properties.runningStatus,provisioning:properties.provisioningState,revision:properties.latestRevisionName,identity:identity.type,identityIds:keys(identity.userAssignedIdentities || `{}`),dapr:properties.configuration.dapr.{enabled:enabled,appId:appId,appPort:appPort},scale:properties.template.scale.{minReplicas:minReplicas,maxReplicas:maxReplicas,rules:rules[].{name:name,type:custom.type}}}'))
    queues=clean(run('servicebus','queue','list','-g',RG,'--namespace-name',BUS,'--query','[].{id:id,name:name,status:status,counts:countDetails,lock:lockDuration,maxDelivery:maxDeliveryCount,ttl:defaultMessageTimeToLive}'))
    jobs=clean(run('containerapp','job','list','-g',RG,'--query','[].{id:id,name:name,trigger:properties.configuration.triggerType}'))
    roles=clean(run('role','assignment','list','--all','--fill-principal-name','false','--query',"[?contains(scope, 'rg-intelliman-test')].{id:id,scope:scope,principalId:principalId,roleDefinitionId:roleDefinitionId}"))
    storage=run('storage','account','show','-g',RG,'-n',STORAGE,'--query','{id:id,kind:kind,location:location,sku:sku.name,state:provisioningState,publicNetworkAccess:publicNetworkAccess,networkRuleSet:networkRuleSet,allowSharedKeyAccess:allowSharedKeyAccess,allowBlobPublicAccess:allowBlobPublicAccess,table:primaryEndpoints.table,blob:primaryEndpoints.blob}')
    environment=run('containerapp','env','show','-g',RG,'-n',ENV,'--query','{id:id,location:location,state:properties.provisioningState,profiles:properties.workloadProfiles[].name,network:properties.vnetConfiguration,publicNetworkAccess:properties.publicNetworkAccess}')
    namespace=run('servicebus','namespace','show','-g',RG,'-n',BUS,'--query','{id:id,sku:sku.name,location:location,state:provisioningState,disableLocalAuth:disableLocalAuth,minimumTlsVersion:minimumTlsVersion,publicNetworkAccess:publicNetworkAccess}')
    return {'resources':resources,'apps':apps,'queues':queues,'jobs':jobs,'roles':roles,'storage':storage,'environment':environment,'namespace':namespace}

def absent(plan):
    result=[]
    for key,id in all_ids(plan).items():
        role=key.startswith('grant-');version=ROLE_VERSION if role else VERSION[key]
        r=subprocess.run(['az','resource','show','--ids',id,'--api-version',version,'--query','id','--only-show-errors','-o','tsv'],capture_output=True,text=True)
        error=r.stderr+r.stdout; allowed={'RoleAssignmentNotFound'} if role else {'ResourceNotFound'}
        if key in ('inputQueue','outputQueue'):allowed|={'ParentResourceNotFound','MessagingEntityNotFound'}
        if key=='container':allowed|={'ContainerNotFound'}
        if role and plan['grants'][int(key.split('-')[1])]['scope'] in ('inputQueue','outputQueue'):
            require(any(norm(x['id'])==norm(plan['ids']['namespace']) for x in result),'namespace absence must be verified first')
            if '(ParentResourceNotFound)' in error:
                require(norm(plan['ids']['namespace']) in norm(error),'exact namespace parent absent')
                rows=run('role','assignment','list','--all','--fill-principal-name','false','--query','[].{id:id,scope:scope}')
                require(not any(norm(x['id'])==norm(id) or norm(x['scope']).startswith(norm(plan['ids']['namespace'])) for x in rows),'residual namespace assignment')
                allowed|={'ParentResourceNotFound'}

        matches=[code for code in allowed if '('+code+')' in error];require(r.returncode!=0 and 'AuthorizationFailed' not in error and len(matches)==1,'expected exact resource absent: '+key)
        result.append({'id':id,'errorCode':matches[0]})
    return result

def assignments(plan,resources):
    output={}
    for who in ('edge','worker','dispatcher'):
        principal=resources[who]['properties']['principalId'];scope=[plan['ids'][g['scope']] for g in plan['grants'] if g['identity']==who]
        all_rows=run('role','assignment','list','--all','--assignee-object-id',principal,'--fill-principal-name','false');groups=run('role','assignment','list','--assignee',principal,'--include-groups','--all','--include-inherited','--fill-principal-name','false');inherited={}
        for id in scope:
            for row in run('role','assignment','list','--scope',id,'--include-inherited','--assignee-object-id',principal,'--fill-principal-name','false'):inherited[norm(row['id'])]=row
        output[who]={'all':all_rows,'groups':groups,'inherited':list(inherited.values())}
    return output

def snapshot(plan,before,mode,logs=None):
    a=guard(plan);ids=plan['ids'];resources={k:resource(id,VERSION[k]) for k,id in ids.items()};grants=[resource(g['id'],ROLE_VERSION) for g in plan['grants']];effective=assignments(plan,resources)
    job='im126-'+plan['nonce'];dep=run('deployment','group','show','-g',RG,'-n',job,'--query','{state:properties.provisioningState,outputs:properties.outputs}')
    require(dep['state']=='Succeeded','deployment not succeeded');outputs=dep['outputs']['cleanupIds']['value'];flat=[outputs['job'],outputs['namespace'],*outputs['queues'],*outputs['tables'],outputs['container'],*outputs['identities'],*outputs['grants']];require(len(flat)==25 and {norm(v) for v in flat}=={norm(v) for v in all_ids(plan).values()},'deployment outputs differ from plan')
    executions=run('containerapp','job','execution','list','-g',RG,'-n',job,'--query','[].{name:name,status:properties.status,start:properties.startTime,end:properties.endTime}')
    result={'account':a,'resources':resources,'grants':grants,'effectiveAssignments':effective,'executions':executions,'originalBefore':before,'originalAfter':baseline(all_ids(plan).values())}
    if mode=='after':
        require(len(executions)==1 and executions[0]['status']=='Succeeded','one terminal success required before final readback')
        result['replicas']=run('containerapp','job','replica','list','-g',RG,'-n',job,'--execution',executions[0]['name'],'--query','[].{name:name,phase:properties.runningState}')
        require(logs is not None,'sanitized exact console required');result['sanitizedConsole']=pathlib.Path(logs).read_text()
    return result

def cleanup(plan,before,prestart):
    guard(plan);absence=absent(plan);residual={}
    for who in ['edge','worker','dispatcher']:
        principal=prestart['resources'][who]['properties']['principalId'];residual[who]=run('role','assignment','list','--all','--assignee-object-id',principal,'--fill-principal-name','false')
    return {'absence':absence,'residualAssignments':residual,'originalBefore':before,'originalAfter':baseline()}

def main():
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['baseline','absent','before','after','cleanup']);p.add_argument('--plan');p.add_argument('--subscription');p.add_argument('--tenant');p.add_argument('--baseline');p.add_argument('--prestart');p.add_argument('--logs');p.add_argument('--out',required=True);a=p.parse_args()
    if a.mode=='baseline':
        require(a.subscription is not None and a.tenant is not None,'authorized subscription/tenant inputs required');guard({'subscription':a.subscription,'tenant':a.tenant});out=baseline()
    else:
        require(a.plan is not None,'plan required');plan=read(a.plan);guard(plan)
        if a.mode=='absent':out=absent(plan)
        elif a.mode=='cleanup':out=cleanup(plan,read(a.baseline),read(a.prestart))
        else:out=snapshot(plan,read(a.baseline),a.mode,a.logs)
    pathlib.Path(a.out).write_text(json.dumps(out,indent=2));print('Read-only management snapshot saved:',a.mode)

if __name__=='__main__':
    try:main()
    except (ValueError,KeyError,TypeError,IndexError) as e:raise SystemExit('Management collection refused: '+str(e))
