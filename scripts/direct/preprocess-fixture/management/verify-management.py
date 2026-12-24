#!/usr/bin/env python3
"""Fail-closed source-only verifier. Reads JSON/files only; never invokes Azure."""
import argparse, collections, hashlib, json, pathlib, re, uuid
MODEL='8272bd851aeb10590fa7affaab3d7b9f9000e86fbd9efbab728e2a68e551f41f'
STARTUP='021dad6284d87b119b6d6c2353f236739e55385918b35238f5eab52a542b593f'
APP='98a56b0ebbae2a4775deabe4314bb3c6357fb493'; SHARED='97a5384e5ebee254d0b79418cc7a8bad0aa54234'; AI='76fd9c55d0b32d8dc4a0f589310abf05c70b8b16'
IMAGE='mcr.microsoft.com/dotnet/sdk@sha256:cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17'
DAPR='a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35'
ROLE={'queueSender':'69a216fc-b8fb-44d8-bc22-1f3c2cd27a39','queueReceiver':'4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0','tableContributor':'0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3','tableReader':'76199698-9eea-4c19-bc75-cec21354c6b6','blobContributor':'ba92f5b4-2d11-453d-a403-e96b0029c9fe','blobReader':'2a2b9908-6ea1-4ae2-8e65-a410df84e7d1'}
GRANTS=[('edge','inputQueue','queueSender'),('edge','inputTable','tableContributor'),('edge','container','blobContributor'),('worker','inputQueue','queueReceiver'),('worker','outputQueue','queueSender'),('worker','inputTable','tableContributor'),('worker','resultTable','tableContributor'),('worker','dispatchTable','tableContributor'),('worker','container','blobContributor'),('dispatcher','outputQueue','queueReceiver'),('dispatcher','inputTable','tableReader'),('dispatcher','resultTable','tableReader'),('dispatcher','dispatchTable','tableReader'),('dispatcher','container','blobReader')]
TYPES={'Microsoft.Authorization/roleAssignments':14,'Microsoft.Storage/storageAccounts/tableServices/tables':3,'Microsoft.ManagedIdentity/userAssignedIdentities':3,'Microsoft.ServiceBus/namespaces/queues':2,'Microsoft.ServiceBus/namespaces':1,'Microsoft.Storage/storageAccounts/blobServices/containers':1,'Microsoft.App/jobs':1}
COUNTS=('activeMessageCount','deadLetterMessageCount','scheduledMessageCount','transferDeadLetterMessageCount','transferMessageCount')
EVIDENCE='EVIDENCE inputs=2 rewrite=1 dispatch=1 blobs=4 preprocessCompleted=2 preprocessDLQ=1 dispatchCompleted=1 dispatchDLQ=0 modelCalls=2 valid=1 invalid=1 publisherAttempts=2 actualNextHopPublishes=1 duplicateNoRewrite=true beforeSendFailureRecovered=true exactDispatcherCustody=true'
PASS='PASS isolated actual Basic/Dapr preprocess-to-dispatch custody; scripted typed model only; no provider or sender'

def require(ok,label):
    if not ok: raise ValueError(label)
def read(path):return json.loads(pathlib.Path(path).read_text())
def lower(x):return str(x).lower()
def same(a,b):return lower(a)==lower(b)
def guid(x):return str(uuid.UUID(x))
def norm_id(x):return lower(x).rstrip('/')
def resource_ids(subscription,nonce):
    require(re.fullmatch(r'[a-f0-9]{16}',nonce) is not None,'nonce')
    sub=guid(subscription);prefix=f'/subscriptions/{sub}/resourceGroups/rg-intelliman-test/providers/';f='im126-'+nonce
    ns=prefix+'Microsoft.ServiceBus/namespaces/'+f;storage=prefix+'Microsoft.Storage/storageAccounts/intellimanstdtest'
    out={'job':prefix+'Microsoft.App/jobs/'+f,'namespace':ns,'inputQueue':ns+'/queues/preprocesspostcommand','outputQueue':ns+'/queues/dispatchpostcommand','inputTable':storage+'/tableServices/default/tables/Im126Input'+nonce,'resultTable':storage+'/tableServices/default/tables/Im126Result'+nonce,'dispatchTable':storage+'/tableServices/default/tables/Im126Dispatch'+nonce,'container':storage+'/blobServices/default/containers/'+f}
    for who in ['edge','worker','dispatcher']:out[who]=prefix+'Microsoft.ManagedIdentity/userAssignedIdentities/'+f+'-'+who
    return out

def model(path):
    b=pathlib.Path(path).read_bytes();require(hashlib.sha256(b).hexdigest()==MODEL,'compiled model digest');j=json.loads(b);resources=j['resources'];require(collections.Counter(r['type'] for r in resources)==TYPES,'exact type counts');require(all(r.get('scope') and any(t in r['scope'] for t in ('storageAccounts/tableServices/tables','storageAccounts/blobServices/containers','namespaces/queues')) for r in resources if r['type']=='Microsoft.Authorization/roleAssignments'),'child role scope');require(j['variables']['sourceRevision']==APP and j['variables']['frameworkRevision']==SHARED and j['variables']['aiRevision']==AI and j['variables']['sdkImage']==IMAGE,'pin');require(hashlib.sha256(j['variables']['startup'].encode()).hexdigest()==STARTUP,'startup');print('PASS pinned 25-resource model; 14 exact child-scope grants')

def make_plan(whatif,sub,tenant,nonce):
    ids=resource_ids(sub,nonce);tenant=guid(tenant);doc=read(whatif);changes=doc.get('changes',doc.get('properties',{}).get('changes'));require(isinstance(changes,list),'What-if changes');c=collections.Counter(x['changeType'] for x in changes);require(c['Create']==25 and set(c)<={'Create','Ignore','NoChange'},'What-if exactly 25 Create, no unrelated changes');creates=[x for x in changes if x['changeType']=='Create'];seen={norm_id(x['resourceId']) for x in creates};require(len(seen)==25 and {norm_id(x) for x in ids.values()}<=seen,'exact 11 fixture resource IDs');remaining=[x for x in creates if norm_id(x['resourceId']) not in {norm_id(v) for v in ids.values()}];require(len(remaining)==14,'assignment count');grants=[];used=set()
    for who,scope,role in GRANTS:
        target=norm_id(ids[scope]);iid=norm_id(ids[who]);roleid=ROLE[role];matches=[]
        for item in remaining:
            rid=norm_id(item['resourceId']);a=item.get('after') or {};p=a.get('properties') or {};ref=lower(p.get('principalId',''))
            if rid.startswith(target+'/providers/microsoft.authorization/roleassignments/') and rid.rsplit('/',1)[0]==target+'/providers/microsoft.authorization/roleassignments' and lower(p.get('roleDefinitionId','')).endswith('/'+roleid) and iid in ref:matches.append(item)
        require(len(matches)==1,'What-if grant '+who+'/'+scope+'/'+role);rid=matches[0]['resourceId'];guid(rid.rsplit('/',1)[1]);require(norm_id(rid) not in used,'duplicate grant');used.add(norm_id(rid));grants.append({'id':rid,'identity':who,'scope':scope,'role':role})
    require(used=={norm_id(x['resourceId']) for x in remaining},'all exact grants');return {'nonce':nonce,'subscription':guid(sub),'tenant':tenant,'ids':ids,'grants':grants,'whatIf':dict(c)}

def baseline(snapshot):
    require(snapshot['originalBefore']==snapshot['originalAfter'],'original baseline projections unchanged')
    x=snapshot['originalBefore'];require(set(x)=={'resources','apps','queues','jobs','roles','storage','environment','namespace'},'baseline projection groups');require(len(x['apps'])==5 and all(a['running']=='Stopped' for a in x['apps']),'five stopped apps');require(len(x['queues'])==2 and all(all(q['counts'][k]==0 for k in COUNTS) for q in x['queues']),'two original empty queues');require(x['storage']['kind']=='StorageV2' and x['storage']['allowSharedKeyAccess'] is False and x['storage']['sku']=='Standard_LRS','selected storage type/auth');require(x['environment']['profiles']==['Consumption'],'existing consumption environment');require(x['namespace']['sku']=='Basic','existing namespace baseline')

def queue_counts(q,dead):
    p=q['properties'];require(p['status']=='Active' and p['maxDeliveryCount']==3 and p['lockDuration']=='PT1M' and p['defaultMessageTimeToLive']=='PT30M' and p['enablePartitioning'] is False and p['requiresSession'] is False and p['requiresDuplicateDetection'] is False and p['deadLetteringOnMessageExpiration'] is False and p['maxSizeInMegabytes']==1024,'fixture queue config');counts=p['countDetails'];require(all(counts[k]==(dead if k=='deadLetterMessageCount' else 0) for k in COUNTS),'fixture queue counts')

def resource_readback(plan,s,after=False):
    ids=plan['ids'];nonce=plan['nonce'];sub=plan['subscription'];r=s['resources'];require(set(r)==set(ids),'all 11 resource readbacks');require(all(same(r[k]['id'],ids[k]) for k in ids),'exact recorded resource IDs');require(same(s['account']['id'],sub) and same(s['account']['tenantId'],plan['tenant']) and s['account']['state']=='Enabled','authorized account scope');baseline(s)
    tags={'purpose':'im126-preprocess-fixture','trial':nonce};ns=r['namespace'];require(ns['sku']['name']=='Basic' and ns['sku']['tier']=='Basic' and ns['tags']==tags and ns['properties']['disableLocalAuth'] is True and ns['properties']['minimumTlsVersion']=='1.2' and ns['properties']['publicNetworkAccess']=='Enabled' and ns['properties']['provisioningState']=='Succeeded','fixture Basic namespace');queue_counts(r['inputQueue'],1 if after else 0);queue_counts(r['outputQueue'],0)
    for k in ['inputTable','resultTable','dispatchTable']:require(not r[k].get('properties',{}).get('signedIdentifiers'),'private table')
    require(r['container']['properties'].get('publicAccess')=='None' or (r['container']['properties'].get('publicAccess') is None and s['originalBefore']['storage'].get('allowBlobPublicAccess') is False),'private blob container')
    mi={k:r[k]['properties'] for k in ['edge','worker','dispatcher']};require(all(r[k]['tags']==tags and same(mi[k]['tenantId'],plan['tenant']) for k in mi),'fixture identity tags/tenant');require(len({guid(x['clientId']) for x in mi.values()})==3 and len({guid(x['principalId']) for x in mi.values()})==3,'three identities')
    grants={norm_id(g['id']):g for g in s['grants']};require(len(grants)==14 and set(grants)=={norm_id(g['id']) for g in plan['grants']},'exact fourteen role assignments');by_identity={k:set() for k in mi}
    for g in plan['grants']:
        p=grants[norm_id(g['id'])]['properties'];who=g['identity'];require(same(p['scope'],ids[g['scope']]) and same(p['principalId'],mi[who]['principalId']) and lower(p['roleDefinitionId']).endswith('/'+ROLE[g['role']]) and p['principalType']=='ServicePrincipal','grant scope/role/principal');by_identity[who].add(norm_id(g['id']))
    for who,sets in s['effectiveAssignments'].items():
        require(who in mi and set(sets)=={'all','inherited','groups'},'complete assignment listings');
        for entries in sets.values():require({norm_id(g['id']) for g in entries}==by_identity[who] and all(same(g['principalId'],mi[who]['principalId']) for g in entries),'only intended effective grants')
    require(set(s['effectiveAssignments'])==set(mi) and [len(by_identity[k]) for k in ['edge','worker','dispatcher']]==[3,6,5],'3/6/5 grant split')
    job=r['job'];p=job['properties'];conf=p['configuration'];require(job['tags']==tags and job['identity']['type']=='UserAssigned' and {norm_id(k) for k in job['identity']['userAssignedIdentities']}=={norm_id(ids[k]) for k in mi},'exact job identities');require(p['environmentId'].lower().endswith('/managedenvironments/intelliman-aca-test') and p['workloadProfileName']=='Consumption' and p['provisioningState']=='Succeeded','job existing environment profile');require(conf['triggerType']=='Manual' and conf['replicaTimeout']==1200 and conf['replicaRetryLimit']==0 and conf['manualTriggerConfig']=={'parallelism':1,'replicaCompletionCount':1},'one bounded manual job');require({norm_id(x['identity']) for x in conf['identitySettings']}=={norm_id(ids[k]) for k in mi} and len(conf['identitySettings'])==3 and all(x['lifecycle']=='Main' for x in conf['identitySettings']),'three Main identity settings');require(not any(conf.get(key) for key in ['secrets','registries','scheduleTriggerConfig','eventTriggerConfig']),'no credentials or alternate triggers');t=p['template'];require(len(t['containers'])==1 and not t.get('initContainers') and not t.get('volumes'),'single container');c=t['containers'][0];require(c['name']=='proof' and c['image']==IMAGE and c['command']==['/bin/bash','-c'] and c['resources']['cpu']==2.0 and c['resources']['memory']=='4Gi' and not c.get('env') and not c.get('volumeMounts'),'exact official image/runtime limits and no overrides');args=c['args'];require(len(args)==6 and hashlib.sha256(args[0].encode()).hexdigest()==STARTUP and args[1]=='im126-fixture' and args[3:]==[APP,SHARED,AI],'exact pinned bootstrap and source');m=json.loads(args[2]);expected={'tenantId':plan['tenant'],'subscriptionId':sub,'nonce':nonce,'namespaceResourceId':ids['namespace'],'inputQueueResourceId':ids['inputQueue'],'outputQueueResourceId':ids['outputQueue'],'container':'im126-'+nonce,'inputTable':'Im126Input'+nonce,'resultTable':'Im126Result'+nonce,'dispatchTable':'Im126Dispatch'+nonce,'daprBinary':'/tmp/im126/bin/daprd','daprBinarySha256':DAPR};expected.update({k:{'clientId':mi[k]['clientId'],'principalId':mi[k]['principalId']} for k in mi});require(m==expected,'exact fixture manifest');
    if not after:require(s['executions']==[],'zero previous executions');print('PASS exact fixture management readback; zero executions, 3/6/5 effective child grants, queues empty')
    else:
        executions=s['executions'];require(len(executions)==1 and executions[0]['status']=='Succeeded' and executions[0]['name'].startswith('im126-'+nonce+'-'),'one successful terminal execution');require(len(s['replicas'])==1,'one replica');logs=s['sanitizedConsole'];require(logs.count(EVIDENCE)==1 and logs.count(PASS)==1,'exact direct SDK evidence and success');print('PASS terminal management readback, input DLQ=1/output DLQ=0; actual direct SDK evidence present')

def cleanup(plan,s):
    expected={norm_id(v):{'ResourceNotFound'} for v in plan['ids'].values()};
    for key in ('inputQueue','outputQueue'):expected[norm_id(plan['ids'][key])]|={'ParentResourceNotFound','MessagingEntityNotFound'}
    expected[norm_id(plan['ids']['container'])]|={'ContainerNotFound'}
    expected.update({norm_id(g['id']):({'RoleAssignmentNotFound','ParentResourceNotFound'} if g['scope'] in ('inputQueue','outputQueue') else {'RoleAssignmentNotFound'}) for g in plan['grants']});actual={norm_id(a['id']):a['errorCode'] for a in s['absence']};require(set(actual)==set(expected) and len(s['absence'])==25 and all(actual[k] in expected[k] for k in expected),'exact 25 absence statuses');require(set(s['residualAssignments'])=={'edge','worker','dispatcher'} and all(x==[] for x in s['residualAssignments'].values()),'zero residual principal grants');baseline(s);print('PASS all 25 exact owned resources absent and original baseline unchanged')

def selftest(model_path):
    model(model_path);sub='11111111-1111-1111-1111-111111111111';tenant='22222222-2222-2222-2222-222222222222';nonce='0123456789abcdef';ids=resource_ids(sub,nonce);require(len(ids)==11 and len(GRANTS)==14,'exact fixture matrix');import tempfile
    with tempfile.TemporaryDirectory() as d:
        path=pathlib.Path(d)/'whatif.json';changes=[{'resourceId':x,'changeType':'Create'} for x in ids.values()];
        for i,(who,scope,role) in enumerate(GRANTS):
            changes.append({'resourceId':ids[scope]+'/providers/Microsoft.Authorization/roleAssignments/'+str(uuid.UUID(int=i+1)),'changeType':'Create','after':{'properties':{'principalId':"[reference('"+ids[who]+"','2024-11-30').principalId]",'roleDefinitionId':'/subscriptions/'+sub+'/providers/Microsoft.Authorization/roleDefinitions/'+ROLE[role]}}})
        path.write_text(json.dumps({'changes':changes}));p=make_plan(path,sub,tenant,nonce);require(len(p['grants'])==14,'synthetic what-if')
        # Fabricated ARM readbacks only; exercise every verifier stage and one negative state.
        tags={'purpose':'im126-preprocess-fixture','trial':nonce};mi={k:{'clientId':str(uuid.UUID(int=100+i)), 'principalId':str(uuid.UUID(int=200+i)), 'tenantId':tenant} for i,k in enumerate(['edge','worker','dispatcher'])};r={k:{'id':v,'properties':{}} for k,v in ids.items()};r['namespace'].update({'sku':{'name':'Basic','tier':'Basic'},'tags':tags,'properties':{'disableLocalAuth':True,'minimumTlsVersion':'1.2','publicNetworkAccess':'Enabled','provisioningState':'Succeeded'}})
        q={'status':'Active','maxDeliveryCount':3,'lockDuration':'PT1M','defaultMessageTimeToLive':'PT30M','enablePartitioning':False,'requiresSession':False,'requiresDuplicateDetection':False,'deadLetteringOnMessageExpiration':False,'maxSizeInMegabytes':1024,'countDetails':{k:0 for k in COUNTS}}
        import copy;r['inputQueue']['properties']=copy.deepcopy(q);r['outputQueue']['properties']=copy.deepcopy(q);r['container']['properties']['publicAccess']='None'
        for k in mi:r[k].update({'tags':tags,'properties':mi[k]})
        manifest={'tenantId':tenant,'subscriptionId':sub,'nonce':nonce,'namespaceResourceId':ids['namespace'],'inputQueueResourceId':ids['inputQueue'],'outputQueueResourceId':ids['outputQueue'],'container':'im126-'+nonce,'inputTable':'Im126Input'+nonce,'resultTable':'Im126Result'+nonce,'dispatchTable':'Im126Dispatch'+nonce,'daprBinary':'/tmp/im126/bin/daprd','daprBinarySha256':DAPR,**{k:{'clientId':v['clientId'],'principalId':v['principalId']} for k,v in mi.items()}}
        r['job'].update({'tags':tags,'identity':{'type':'UserAssigned','userAssignedIdentities':{ids[k]:{} for k in mi}},'properties':{'environmentId':'/fixture/managedEnvironments/intelliman-aca-test','workloadProfileName':'Consumption','provisioningState':'Succeeded','configuration':{'triggerType':'Manual','replicaTimeout':1200,'replicaRetryLimit':0,'manualTriggerConfig':{'parallelism':1,'replicaCompletionCount':1},'identitySettings':[{'identity':ids[k],'lifecycle':'Main'} for k in mi]},'template':{'containers':[{'name':'proof','image':IMAGE,'command':['/bin/bash','-c'],'resources':{'cpu':2,'memory':'4Gi'},'args':[read(model_path)['variables']['startup'],'im126-fixture',json.dumps(manifest),APP,SHARED,AI]}]}}})
        grants=[];eff={k:{n:[] for n in ['all','inherited','groups']} for k in mi}
        for g in p['grants']:
            who=g['identity'];principal=mi[who]['principalId'];grants.append({'id':g['id'],'properties':{'scope':ids[g['scope']],'principalId':principal,'roleDefinitionId':'/roleDefinitions/'+ROLE[g['role']],'principalType':'ServicePrincipal'}})
            for n in eff[who]:eff[who][n].append({'id':g['id'],'principalId':principal})
        base={'resources':[],'apps':[{'running':'Stopped'} for _ in range(5)],'queues':[{'counts':{k:0 for k in COUNTS}} for _ in range(2)],'jobs':[],'roles':[],'storage':{'kind':'StorageV2','allowSharedKeyAccess':False,'sku':'Standard_LRS'},'environment':{'profiles':['Consumption']},'namespace':{'sku':'Basic'}}
        snap={'account':{'id':sub,'tenantId':tenant,'state':'Enabled'},'resources':r,'grants':grants,'effectiveAssignments':eff,'executions':[],'originalBefore':base,'originalAfter':base}
        resource_readback(p,snap);snap['executions']=[{'status':'Succeeded','name':'im126-'+nonce+'-fixture'}];snap['replicas']=[{'name':'fixture'}];snap['sanitizedConsole']=EVIDENCE+'\n'+PASS;r['inputQueue']['properties']['countDetails']['deadLetterMessageCount']=1;resource_readback(p,snap,True)
        r['outputQueue']['properties']['countDetails']['deadLetterMessageCount']=1;bad_queue=False
        try:resource_readback(p,snap,True)
        except ValueError:bad_queue=True
        require(bad_queue,'unexpected queue count rejected')
        cleanup(p,{'absence':[{'id':id,'errorCode':'ResourceNotFound'} for id in p['ids'].values()]+[{'id':g['id'],'errorCode':'RoleAssignmentNotFound'} for g in p['grants']],'residualAssignments':{k:[] for k in mi},'originalBefore':base,'originalAfter':base})
        changes[0]['changeType']='Modify';path.write_text(json.dumps({'changes':changes}));rejected=False
        try:make_plan(path,sub,tenant,nonce)
        except ValueError:rejected=True
        require(rejected,'modify rejected')
    print('PASS source-only synthetic what-if test; no Azure calls')

def main():
    parser=argparse.ArgumentParser();s=parser.add_subparsers(dest='mode',required=True)
    a=s.add_parser('model');a.add_argument('compiled');a=s.add_parser('selftest');a.add_argument('compiled');a=s.add_parser('plan');a.add_argument('compiled');a.add_argument('whatif');a.add_argument('--subscription',required=True);a.add_argument('--tenant',required=True);a.add_argument('--nonce',required=True);a.add_argument('--out',required=True)
    for mode in ['before','after','cleanup']:
        a=s.add_parser(mode);a.add_argument('plan');a.add_argument('snapshot')
    args=parser.parse_args()
    if args.mode=='model':model(args.compiled)
    elif args.mode=='selftest':selftest(args.compiled)
    elif args.mode=='plan':model(args.compiled);p=make_plan(args.whatif,args.subscription,args.tenant,args.nonce);pathlib.Path(args.out).write_text(json.dumps(p,indent=2));print('PASS exact What-if plan, 25 Creates only')
    elif args.mode=='cleanup':cleanup(read(args.plan),read(args.snapshot))
    else:resource_readback(read(args.plan),read(args.snapshot),args.mode=='after')

if __name__=='__main__':
    try:main()
    except (ValueError,KeyError,TypeError,IndexError) as e:raise SystemExit('Fixture management verification refused: '+str(e))
