"""One private TEST selected-catalog handoff on the published image; no sends, no QR."""
import argparse
import base64
import copy
from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
from pathlib import Path
import pty
import re
import secrets
import select
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from threading import Thread
import tty
from uuid import UUID

import azure_test as host
from azure_test import require
from azure_direct_standby import write_once
import catalog_worker_inputs as inputs
import prod_catalog_setup as shared
import standby_candidate as standby
from hosted_release import legacy_bootstrap_image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'direct'))
import onboarding_test_proxy as proxy

GROUP='rg-intelliman-test'
APP='intelliman-catalog-smoke-test'
APP_PATH='Microsoft.App/containerApps/'+APP
ORIGINALS=('Microsoft.App/containerApps/intelliman-onboarding-test','Microsoft.App/containerApps/intelliman-sender-test')
MOUNT='onboarding-sender-test'
PRE_DIAGNOSTIC_BUNDLE='51c3ff4347f43964fefa518193a57576438205be2dfb922a9768411a6b12dd9b'
FAILED_DIAGNOSTIC_BUNDLE='00cb542e572cfbc6ca4e7d263f1ba8e7e9876fe897281ac7143e36c05e924b88'
INERT='setInterval(()=>{},1000);'
# Azure ResourceIdOnly reports Deploy for an existing exact resource even with changed properties.
# https://learn.microsoft.com/en-us/azure/azure-resource-manager/templates/template-deploy-what-if#change-types
EXISTING_PREVIEW=('Deploy','Modify','NoChange')


def scope_for(subscription):
    require(str(UUID(subscription))==subscription,'Expected explicit TEST subscription UUID.')
    account=host.az('account','show','--subscription',subscription)
    require(account['id']==subscription and account['environmentName']=='AzureCloud' and account['state']=='Enabled','Wrong Azure account.')
    if os.environ.get('EXPECTED_CLIENT') or os.environ.get('EXPECTED_TENANT'):
        require(account['tenantId']==os.environ['EXPECTED_TENANT'] and account['user']['type']=='servicePrincipal'
            and account['user']['name']==os.environ['EXPECTED_CLIENT'],'Unexpected TEST workflow identity.')
    group=host.az('group','show','--name',GROUP,'--subscription',subscription)
    scope='/subscriptions/'+subscription+'/resourceGroups/'+GROUP
    require(group['id'].lower()==scope.lower() and group['location']=='westus2' and group['properties']['provisioningState']=='Succeeded','Unexpected TEST group.')
    return scope+'/providers/'


def own_apps(subscription):
    return {a['name']:a for a in host.az('containerapp','list','--subscription',subscription,'-g',GROUP)}


def snapshot(scope):
    return tuple(shared.zero(scope,name) for name in ORIGINALS)


def plan(scope, subscription, model, parameters, change):
    with TemporaryDirectory() as root:
        file=Path(root)/'parameters.json'
        file.write_text(json.dumps({'$schema':'https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#','contentVersion':'1.0.0.0','parameters':parameters}))
        file.chmod(0o600)
        result=host.az('deployment','group','what-if','--subscription',subscription,'--resource-group',GROUP,
           '--template-file',str(model),'--parameters','@'+str(file),'--mode','Incremental','--validation-level','Provider',
           '--no-pretty-print','--no-prompt','--result-format','ResourceIdOnly')
    check_plan(result,scope,change)


def check_plan(result,scope,change):
    require(result.get('status')=='Succeeded' and not any(result.get(k) for k in ('error','diagnostics','potentialChanges')),'Incomplete TEST smoke preview.')
    actual=[]
    for row in result['changes']:
        require(not row.get('unsupportedReason'),'Incomplete TEST smoke resource preview.')
        path=row['resourceId'].lower()
        kind=row['changeType']
        if kind=='Ignore' and path.startswith(scope.lower()): continue
        actual.append((path,kind))
    allowed=(change,) if isinstance(change,str) else tuple(change)
    require((not actual and 'NoChange' in allowed) or
            (len(actual)==1 and actual[0][0]==(scope+APP_PATH).lower() and actual[0][1] in allowed),
            'TEST smoke would change something other than the one intended application.')


def verify_profile(item,scope,image,kind):
    props=item['properties']; template=props['template']; config=props['configuration']
    expected=({'operator':image,'onboarding-waha':shared.VENDOR} if kind=='catalog' else {'dispatcher':image,'supervisor':shared.VENDOR})
    require(props['environmentId'].lower()==(scope+'Microsoft.App/managedEnvironments/intelliman-aca-test').lower()
        and props['workloadProfileName']=='Consumption' and not config.get('ingress') and not config.get('dapr')
        and {key.lower() for key in item['identity']['userAssignedIdentities']} == {(scope+'Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-test-identity').lower()}
        and template['scale']['minReplicas']==1 and template['scale']['maxReplicas']==1 and not template['scale'].get('rules')
        and {c['name']:c['image'] for c in template['containers']}==expected
        and len(template['volumes'])==1 and template['volumes'][0]['storageName']==MOUNT,
        'Unexpected TEST smoke profile.')
    for container in template['containers']:
        if container['name'] in ('dispatcher','operator'):
            values={v['name']:v.get('value') for v in container['env']}
            require(values.get('Intelliman__Environment')=='TEST','Unexpected TEST role environment.')
            if container['name']=='dispatcher':
                require(values.get('Intelliman__Dispatch__Enabled','').lower()=='false','Unexpected TEST dispatcher mode.')
    return props


def verified_reuse(scope,image):
    # Reuse only our previously created, independently stopped exact-image TEST smoke app.
    shared.zero(scope,APP_PATH)
    item=host.read_resource(scope+APP_PATH,host.APP_VERSION)
    containers={c['name'] for c in item['properties']['template']['containers']}
    kind='catalog' if containers=={'operator','onboarding-waha'} else 'sender'
    verify_profile(item,scope,image,kind)
    print('PASS - existing exact-image TEST smoke app is stopped at zero and may be reused.',flush=True)


def ready(scope,image,kind):
    path=scope+APP_PATH
    requested=False
    for _ in range(48):
        item=host.read_resource(path,host.APP_VERSION)
        props=verify_profile(item,scope,image,kind)
        name=props.get('latestReadyRevisionName')
        if props.get('provisioningState')=='Succeeded' and props.get('runningStatus')=='Stopped' and not requested:
            # A new revision of a power-stopped app can remain stopped. Start only the checked no-send profile.
            require(write_once('POST',path+'/start',host.APP_VERSION,None,item.get('etag')) in (200,202),'TEST smoke start unconfirmed.')
            requested=True
        if props.get('provisioningState')=='Succeeded' and props.get('runningStatus')=='Running' and name==props.get('latestRevisionName'):
            active=[r for r in host.get_list(path+'/revisions') if r['properties']['active']]
            if len(active)==1 and active[0]['name']==name and active[0]['properties']['replicas']==1 and len(host.get_list(active[0]['id']+'/replicas'))==1:
                print(f'PASS - exact published TEST {kind} profile has one ready private replica; no queue.',flush=True)
                return
        time.sleep(5)
    raise RuntimeError('TEST smoke application not ready.')


def stop(scope):
    path=scope+APP_PATH
    requested=False
    for _ in range(36):
        old=host.read_resource(path,host.APP_VERSION)
        if old['properties']['runningStatus']=='Running' and not requested:
            require(write_once('POST',path+'/stop',host.APP_VERSION,None,old.get('etag')) in (200,202),'TEST smoke stop unconfirmed.')
            requested=True
        try:
            shared.zero(scope,APP_PATH)
            return
        except RuntimeError:
            time.sleep(5)
    raise RuntimeError('TEST smoke zero replicas not confirmed.')


JSON_TYPES=('application/json; charset=utf-8','application/json')
LINK_STATES={'Linked','Starting','Stopped','ScanQrCode','Failed','Missing','AccountChanged','Pausing','PauseUnconfirmed'}


def pause_stage_receipts(data):
    allowed='manager-stop-enter credentials-save-enter credentials-save-return credentials-save-fault data-store-close-fault auth-store-close-fault manager-stop-fault manager-stop-return socket-close-timeout'.split()
    pattern=re.compile(r'IM-CATALOG-PAUSE stage=('+'|'.join(allowed)+r') elapsedMs=(\d{1,10})\b')
    receipts=[]
    for line in data.splitlines():
        try:row=json.loads(line)
        except (ValueError,TypeError):continue
        if not isinstance(row,dict):continue
        msg=row.get('Log',row.get('Message',''))
        if isinstance(msg,str) and (match:=pattern.search(msg)):
            receipts.append((match[1],int(match[2])))
    return receipts


def catalog_pause_trace(subscription):
    # Optional diagnostics never make a successful pause fail. The existing
    # private TEST operator logs fixed phases only, never a raw provider line.
    argv=['az','containerapp','logs','show','--subscription',subscription,'-g',GROUP,'-n',APP,'--container','onboarding-waha',
          '--type','console','--tail','100','--format','json','--only-show-errors']
    try:result=subprocess.run(argv,capture_output=True,text=True,timeout=20)
    except (OSError,subprocess.TimeoutExpired):
        print('TEST catalog pause phase trace unavailable.',flush=True)
        return
    receipts=pause_stage_receipts(result.stdout) if result.returncode==0 else []
    for stage,elapsed in receipts:
        print(f'TEST catalog provider pause phase: {stage} providerElapsedMs={elapsed}.',flush=True)
    if not receipts:print('TEST catalog pause phase trace unavailable.',flush=True)


def selected_binding(subscription,key,account,alias,trace=False):
    console=proxy.Console(environment='TEST',subscription=subscription,catalog_smoke=True)
    prefix=proxy.BASE+'/api/accounts/'+account
    def call(method,path,body=None):
        return console.request({'method':method,'path':prefix+path,'authorization':'Bearer '+key,
            'body':None if body is None else json.dumps(body)})
    def decode(media,body):
        require(media in JSON_TYPES,'Expected private catalog JSON response.')
        return json.loads(body)
    def start_code(media,body):
        if media not in JSON_TYPES: return 'none'
        try: value=json.loads(body)
        except (ValueError,TypeError): return 'none'
        return 'account-starting' if value=={'code':'account-starting'} else 'none'
    def read_status():
        status,media,body=call('POST','/status',{})
        if status==503:
            print('TEST selected status HTTP 503 (provider unavailable during bounded poll).',flush=True)
            return 'Unavailable'
        require(status==200,f'TEST selected status HTTP {status}; no re-pair.')
        value=decode(media,body)
        require(isinstance(value,dict) and value.get('alias')==account and value.get('status') in LINK_STATES,
            'Unexpected selected TEST account status.')
        print(f'TEST selected status: {value["status"]}.',flush=True)
        return value['status']
    def await_selected_state():
        # ACA TCP readiness alone does not prove the provider API can read its saved session.
        # A verified Stopped session may be resumed by the read-only metadata operation.
        for _ in range(12):
            state=read_status()
            if state in ('Linked','Stopped'):
                return state
            require(state in ('Starting','Unavailable'),'Saved TEST session did not remain linked/starting; no QR requested.')
            time.sleep(5)
        raise RuntimeError('Selected TEST provider did not become readable within the bounded poll; no QR requested.')
    try:
        console.wait_ready()
        status,media,body=call('GET','/groups')
        require(status==200,f'Saved TEST group list HTTP {status}; no provider start or re-pair.')
        groups=decode(media,body)
        require(isinstance(groups,list) and sum(isinstance(group,dict) and group.get('alias')==alias for group in groups)==1,
                'Saved TEST destination alias does not exist uniquely.')
        print('PASS - exact saved linked account and logical group alias exist in TEST catalog.',flush=True)
        await_selected_state()
        for attempt in range(2):
            status,media,body=call('POST','/groups/export',{'aliases':alias})
            if status==200:
                value=decode(media,body)
                selected,aliases=inputs.binding(value,'TEST')
                require(selected['accountAlias']==account and aliases==[alias],'Wrong saved TEST binding.')
                # Export may have resumed the selected linked session. Pause it through
                # the existing identity-checked endpoint before stopping the host.
                pause_begin=time.monotonic()
                pause_deadline=pause_begin+160
                # A lost HTTP reply can mean the provider is still stopping. Submit
                # exactly one pause and reconcile only through identity-checked
                # status reads, including after the runtime's 120 s internal fence.
                try:
                    pause,media,body=call('POST','/pause',{})
                except (OSError,TimeoutError):
                    pause,media,body=None,None,None
                print(f'TEST catalog pause HTTP {pause if pause is not None else "NoReceipt"}, requestMs={round((time.monotonic()-pause_begin)*1000)}.',flush=True)
                state='Unavailable'
                if pause==200:
                    value=decode(media,body)
                    require(isinstance(value,dict) and value.get('alias')==account and value.get('status') in ('Pausing','Stopped'),
                        'Selected saved TEST pause not confirmed.')
                    state=value['status']
                elif pause not in (503,None):
                    raise RuntimeError(f'Selected saved TEST pause HTTP {pause}; do not re-pair.')
                for _ in range(24):
                    print(f'TEST catalog pause state: {state}, totalMs={round((time.monotonic()-pause_begin)*1000)}.',flush=True)
                    if state=='Stopped':
                        print('PASS - same selected saved TEST catalog account paused before host shutdown.',flush=True)
                        return selected
                    require(state in ('Pausing','PauseUnconfirmed','Linked','Starting','Unavailable'),'Saved TEST account changed during pause readback; no QR or second stop.')
                    if time.monotonic()>=pause_deadline:break
                    time.sleep(5)
                    try:
                        state=read_status()
                    except (OSError,TimeoutError):
                        print('TEST selected status transport unavailable during bounded readback.',flush=True)
                        state='Unavailable'
                if trace:
                    # A stopped session is no longer in the provider's fast runtime
                    # map. Its offline metadata read may outlast the Server's 12s
                    # budget. Read the exact same named slot once, with a long
                    # bounded provider GET, before the host is shut down.
                    direct=provider_pause_status(subscription,selected['slot'])
                    if direct=='STOPPED':
                        print('PASS - exact named TEST provider directly reported Stopped before host shutdown; operator status unconfirmed.',flush=True)
                        return selected
                raise RuntimeError('Selected saved TEST account did not pause in the bounded window; no second stop submitted.')
            code=start_code(media,body)
            print(f'TEST selected metadata export HTTP {status}, code {code}.',flush=True)
            require(status==503 and attempt==0,'Saved TEST catalog export not confirmed; no re-pair.')
            # The first request may meet the late-ready provider or the same already-starting account.
            # Only a verified Stopped/Linked state permits one retry; do not call refresh, create or QR.
            await_selected_state()
        raise RuntimeError('Saved TEST binding not confirmed; no re-pair.')
    finally:
        console.close()
        if trace:catalog_pause_trace(subscription)


def exec_capture(subscription,container,command,parse,seconds=44):
    argv=['az','containerapp','exec','--subscription',subscription,'-g',GROUP,'-n',APP,'--container',container,
          '--only-show-errors','--command',command]
    fd,slave=pty.openpty(); tty.setraw(slave)
    child=None; buffer=bytearray()
    try:
        child=subprocess.Popen(argv,stdin=slave,stdout=slave,stderr=slave)
    finally:
        os.close(slave)
    try:
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline and len(buffer)<256*1024:
            readers,_,_=select.select([fd],[],[],max(0,deadline-time.monotonic()))
            if not readers: break
            try: chunk=os.read(fd,8192)
            except OSError: break
            if not chunk: break
            buffer.extend(chunk)
            answer=parse(bytes(buffer))
            if answer is not None: return answer
        return None
    finally:
        os.close(fd)
        if child is not None and child.poll() is None:
            child.terminate()
            try: child.wait(timeout=5)
            except subprocess.TimeoutExpired: child.kill(); child.wait()


def provider_pause_status(subscription,slot):
    require(re.fullmatch(r'im-[a-f0-9]{32}',slot),'Expected exact saved TEST slot.')
    source=(Path(__file__).resolve().parents[1]/'direct'/'catalog-pause-status-readback.cjs').read_text()
    source+="\nmodule.exports.readback(process.argv[2],process.env.WAHA_API_KEY).then(result=>console.log('IM-PAUSE-READBACK '+JSON.stringify(result))).catch(()=>console.log('IM-PAUSE-READBACK unavailable'));\n"
    encoded=base64.b64encode(source.encode()).decode()
    def parse(data):
        match=re.search(rb'IM-PAUSE-READBACK (\{[^\r\n]{1,120}\})',data)
        if not match:return None
        value=json.loads(match[1])
        require(set(value)=={'state','elapsedMs'} and value['state'] in ('WORKING','STARTING','STOPPED','FAILED','SCAN_QR_CODE','Unavailable')
            and type(value['elapsedMs']) is int and 0<=value['elapsedMs']<=120000,'Unexpected TEST pause readback.')
        return value
    receipt=exec_capture(subscription,'onboarding-waha',
        f"node -e eval(Buffer.from(process.argv[1],String.fromCharCode(98,97,115,101,54,52)).toString()) {encoded} {slot}",
        parse,seconds=125)
    print('TEST selected provider bounded read:',json.dumps(receipt or {'state':'Unavailable'},separators=(',',':')),flush=True)
    return receipt['state'] if receipt else 'Unavailable'


def probe(subscription):
    def parse(data):
        if b'Sender command rejected.' in data: return 'Rejected'
        if b'Sender status unavailable.' in data: return 'Unavailable'
        for state in ('Working','Starting','Stopped','Failed','ScanQrCode'):
            if ('Sender status '+state+'.').encode() in data: return state
        return None
    result=exec_capture(subscription,'dispatcher','dotnet /app/Intelliman.Server.dll --sender-session TEST status',parse)
    print('Selected C# sender status:',result or 'NoReceipt',flush=True)
    if result=='Working': return 'working'
    if result in ('Rejected','Failed','ScanQrCode'): return 'blocked'
    return 'pending'


GUARD_DIAGNOSTIC = r"""
(async()=>{const f=require('node:fs'),root='/mnt/sender',slot=process.env.INTELLIMAN_CATALOG_SLOT||'';
 if(!/^im-[a-f0-9]{32}$/.test(slot))throw Error();
 const out={http:0,state:'none',claim:f.existsSync(root+'/owner'),slotConfig:f.existsSync(root+'/noweb/'+slot+'/.waha.session.config.json'),slotCredentials:f.existsSync(root+'/noweb/'+slot+'/creds.json')};
 try{const r=await fetch('http://127.0.0.1:3000/api/sessions/default',{headers:{'X-Api-Key':process.env.WHATSAPP_SENDER_GUARD_KEY},signal:AbortSignal.timeout(7000)});out.http=r.status;
 if(r.ok){const j=await r.json();if(['WORKING','STARTING','STOPPED','FAILED','SCAN_QR_CODE'].includes(j.status))out.state=j.status;}}
 catch{}; console.log('IM-CATALOG-GUARD '+JSON.stringify(out));})().catch(()=>console.log('IM-CATALOG-GUARD unavailable'));
"""


def guard_probe(subscription):
    encoded=base64.b64encode(GUARD_DIAGNOSTIC.encode()).decode()
    def parse(data):
        if b'IM-CATALOG-GUARD unavailable' in data: return {'available':False}
        match=re.search(rb'IM-CATALOG-GUARD (\{[^\r\n]{1,250}\})',data)
        if not match:return None
        value=json.loads(match[1])
        require(set(value)=={'http','state','claim','slotConfig','slotCredentials'} and type(value['http']) is int
            and value['state'] in ('none','WORKING','STARTING','STOPPED','FAILED','SCAN_QR_CODE')
            and all(type(value[x]) is bool for x in ('claim','slotConfig','slotCredentials')),'Unexpected guard diagnostic.')
        return value
    result=exec_capture(subscription,'supervisor',f"node -e eval(Buffer.from(process.argv[1],String.fromCharCode(98,97,115,101,54,52)).toString()) {encoded}",parse,seconds=30)
    print('Selected guard read-only status:',json.dumps(result or {'available':False},separators=(',',':')),flush=True)
    return result


def selected_working(subscription,diagnostic=False):
    # A first private status call acquires the named slot. The observed cold resume may take longer than four quick probes.
    deadline=time.monotonic()+180
    with diagnostic_stream(subscription) if diagnostic else nullcontext([]) as streamed:
        for i in range(12):
            status=probe(subscription)
            if status=='working': return
            require(status!='blocked','Named saved TEST sender refused status; no QR requested.')
            if diagnostic:
                faults=streamed+diagnostic_faults(subscription)
                if faults:
                    for stage,code in sorted(set(faults)): print(f'Selected supervisor startup fault: stage={stage} code={code}',flush=True)
                    raise RuntimeError('Named TEST supervisor emitted a scoped startup fault; no QR requested.')
            if i in (0,3,7):
                receipt=guard_probe(subscription)
                require(not receipt or receipt.get('state') not in ('FAILED','SCAN_QR_CODE'),'Named guard reported unavailable saved session; no QR requested.')
            if time.monotonic()>=deadline:break
            time.sleep(5)
    raise RuntimeError('Named saved TEST sender did not reach Working; no QR requested.')


def diagnostic_template(template,bundle):
    # Preserve the actual references/scale/volume and every dispatcher setting. Only
    # the inspected old supervisor bundle can be updated. Never read secret values.
    new=copy.deepcopy(template)
    dispatcher,=[c for c in new['containers'] if c['name']=='dispatcher']
    supervisor,=[c for c in new['containers'] if c['name']=='supervisor']
    require(supervisor['command']==['/usr/local/bin/node'] and len(supervisor['args'])==2
        and supervisor['args'][0]=='--eval'
        and hashlib.sha256(supervisor['args'][1].encode()).hexdigest()==PRE_DIAGNOSTIC_BUNDLE,
        'The selected TEST supervisor bundle changed.')
    require('IM-CATALOG-FAULT stage=' in bundle and bundle!=supervisor['args'][1],
        'Expected the compiled sanitized fault diagnostics.')
    supervisor['args'][1]=bundle
    # Azure readback may include nullable/read-only imageType properties. Preserve the
    # operational template exactly; this applies no configuration, identity or secret change.
    for container in new['containers']:
        container.pop('imageType',None)
    return {k:v for k,v in new.items() if v is not None}


def fault_lines(data):
    # The selected supervisor never logs vendor output. Only explicit, fixed
    # diagnostic receipts are surfaced; no console line or payload is printed.
    stages='claim-acquire web-version private-root claim-verify vendor-spawn vendor-configure vendor-version vendor-list vendor-selected vendor-identity vendor-start claim-monitor vendor-exit claim-request other'.split()
    codes='EEXIST ENOENT ENOTDIR EACCES EPERM ENOSPC EIO ECONNREFUSED ECONNRESET ETIMEDOUT ERR_ASSERTION ABORT_ERR other'.split()
    pattern=re.compile(r'IM-CATALOG-FAULT stage=('+'|'.join(stages)+r') code=('+'|'.join(codes)+r')\b')
    out=[]
    for line in data.splitlines():
        try: row=json.loads(line)
        except (ValueError,TypeError): continue
        if not isinstance(row,dict): continue
        msg=row.get('Log',row.get('Message',''))
        if isinstance(msg,str) and (match:=pattern.fullmatch(msg.strip())):
            out.append((match[1],match[2]))
    return out


def diagnostic_faults(subscription):
    argv=['az','containerapp','logs','show','--subscription',subscription,'-g',GROUP,'-n',APP,'--container','supervisor',
          '--type','console','--tail','50','--format','json','--only-show-errors']
    try: result=subprocess.run(argv,capture_output=True,text=True,timeout=15)
    except (OSError,subprocess.TimeoutExpired):return []
    if result.returncode:return []
    return fault_lines(result.stdout)



@contextmanager
def diagnostic_stream(subscription):
    # Subscribe to the scoped supervisor before the first status triggers startup.
    # Retain only allowed classifications in memory. Terminate the observation even
    # on a failed status or a stopped container; never save/print arbitrary stdout.
    argv=['az','containerapp','logs','show','--subscription',subscription,'-g',GROUP,'-n',APP,'--container','supervisor',
          '--type','console','--tail','20','--follow','--format','json','--only-show-errors']
    receipts=[]
    child=None
    watcher=None
    def collect():
        for line in child.stdout:
            receipts.extend(fault_lines(line))
    try:
        try: child=subprocess.Popen(argv,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,errors='replace',bufsize=1)
        except OSError: pass
        if child is not None:
            watcher=Thread(target=collect,daemon=True)
            watcher.start()
            time.sleep(3)
        yield receipts
    finally:
        if child is not None:
            if child.poll() is None:
                child.terminate()
                try:child.wait(timeout=5)
                except subprocess.TimeoutExpired:child.kill();child.wait()
            if watcher is not None:watcher.join(timeout=5)
            child.stdout.close()


def resume_selected(scope,subscription,image,account,alias,expected_revision,before,diagnostic_bundle=None):
    # The exact earlier export receipt is verified by the TEST workflow before this path is enabled.
    shared.zero(scope,APP_PATH)
    item=host.read_resource(scope+APP_PATH,host.APP_VERSION)
    props=verify_profile(item,scope,image,'sender')
    require(props['latestRevisionName']==expected_revision,'Selected TEST revision changed since the verified handoff.')
    dispatcher,=[c for c in props['template']['containers'] if c['name']=='dispatcher']
    supervisor,=[c for c in props['template']['containers'] if c['name']=='supervisor']
    values={v['name']:v for v in dispatcher['env']}
    guard={v['name']:v for v in supervisor['env']}
    require(values.get('Intelliman__WhatsApp__AccountAlias',{}).get('value')==account
        and values.get('Intelliman__WhatsApp__Catalog__Enabled',{}).get('value','').lower()=='true'
        and {v for v in values if v.startswith('Intelliman__Destinations__')}=={f'Intelliman__Destinations__{alias}__GroupId'}
        and values[f'Intelliman__Destinations__{alias}__GroupId'].get('secretRef')
        and guard.get('INTELLIMAN_SENDER_MODE',{}).get('value')=='operator'
        and guard.get('INTELLIMAN_CATALOG_SLOT',{}).get('secretRef') and guard.get('INTELLIMAN_CATALOG_ACCOUNT_FINGERPRINT',{}).get('secretRef'),
        'Selected TEST binding/alias configuration changed.')
    require(snapshot(scope)==before,'Original TEST apps changed.')
    try:
        if diagnostic_bundle is not None:
            # The exact previously stopped revision and account are verified above.
            # PATCH only its template; existing secrets, scope and identity remain unchanged.
            new=diagnostic_template(props['template'],diagnostic_bundle)
            require(write_once('PATCH',scope+APP_PATH,host.APP_VERSION,{'template':new},item.get('etag')) in (200,202),'Unconfirmed diagnostic template update.')
            for _ in range(48):
                actual=verify_profile(host.read_resource(scope+APP_PATH,host.APP_VERSION),scope,image,'sender')
                if actual['latestRevisionName']!=expected_revision and actual['provisioningState']=='Succeeded':
                    break
                time.sleep(5)
            else:
                raise RuntimeError('Fresh selected TEST diagnostic revision did not settle.')
        ready(scope,image,'sender')
        if diagnostic_bundle is not None:
            actual=verify_profile(host.read_resource(scope+APP_PATH,host.APP_VERSION),scope,image,'sender')
            require(actual['latestRevisionName']!=expected_revision,'Expected fresh diagnostic revision.')
            readback=next(c for c in actual['template']['containers'] if c['name']=='supervisor')
            require(readback['args']==['--eval',diagnostic_bundle] and readback['env']==supervisor['env']
                and next(c for c in actual['template']['containers'] if c['name']=='dispatcher')==dispatcher,
                'Diagnostic supervisor or selected binding readback changed.')
            require(snapshot(scope)==before,'Original TEST apps changed.')
            selected_working(subscription,diagnostic=True)
        else:
            selected_working(subscription)
        print('PASS - same published image and named account reached Working through selected-sender runtime; queue disabled. No post.',flush=True)
    finally:
        stop(scope)
        print('PASS - isolated TEST smoke app stopped at zero replicas.',flush=True)
        require(snapshot(scope)==before,'Original TEST app state changed; inspect before continuing.')
        print('PASS - original TEST operator and sender remain unchanged and stopped.',flush=True)



def recovery_template(template,repair):
    # The exact previous provider-free revision was independently verified at
    # zero. Replace only this inert TEST supervisor; never modify auth secrets.
    new=copy.deepcopy(template)
    supervisor,=[c for c in new['containers'] if c['name']=='supervisor']
    require(supervisor['command']==['/usr/local/bin/node'] and supervisor['args']==['--eval',INERT],
        'Expected exact inert TEST inspection supervisor.')
    require('module.exports.repairPid1();' in repair and 'IM-CATALOG-REPAIR' in repair,
        'Expected the fixed TEST-only repair program.')
    supervisor['args'][1]=repair
    for container in new['containers']:container.pop('imageType',None)
    return {k:v for k,v in new.items() if v is not None}


def verify_recovery_users(scope,subscription):
    apps=own_apps(subscription)
    users={name for name,item in apps.items() if any(v.get('storageName')==MOUNT for v in item['properties']['template'].get('volumes') or [])}
    require(users=={APP,'intelliman-onboarding-test'},'Unexpected user of the dedicated TEST auth mount.')
    return snapshot(scope)


def repair_receipt(subscription):
    argv=['az','containerapp','logs','show','--subscription',subscription,'-g',GROUP,'-n',APP,'--container','supervisor',
          '--type','console','--tail','30','--format','json','--only-show-errors']
    try: result=subprocess.run(argv,capture_output=True,text=True,timeout=15)
    except (OSError,subprocess.TimeoutExpired):return None
    if result.returncode:return None
    for line in result.stdout.splitlines():
        try: row=json.loads(line)
        except (ValueError,TypeError):continue
        if not isinstance(row,dict):continue
        msg=row.get('Log',row.get('Message',''))
        if not isinstance(msg,str):continue
        if 'IM-CATALOG-REPAIR removed-and-saved-files-present' in msg:return 'removed'
        match=re.search(r'IM-CATALOG-REPAIR refused phase=(process|mount|saved-files|marker|release|saved-files-after)\b',msg)
        if match:
            print('TEST repair refusal stage:',match[1],flush=True)
            return 'refused'
    return None


def recover_stale_claim(scope,subscription,image,account,alias,revision,before):
    # One known incident only. Original TEST applications and all other mount users
    # are stopped at zero; never run a provider during repair. No account or session files are opened.
    require(revision=='intelliman-catalog-smoke-test--0000003','Unexpected incident recovery revision.')
    shared.zero(scope,APP_PATH)
    require(verify_recovery_users(scope,subscription)==before,'Original TEST app state changed.')
    item=host.read_resource(scope+APP_PATH,host.APP_VERSION)
    props=verify_profile(item,scope,image,'sender')
    require(props['latestRevisionName']==revision,'Expected stopped failed diagnostic revision.')
    containers=props['template']['containers']
    dispatcher=next(c for c in containers if c['name']=='dispatcher')
    values={v['name']:v for v in dispatcher['env']}
    require(values.get('Intelliman__WhatsApp__AccountAlias',{}).get('value')==account and
        {v for v in values if v.startswith('Intelliman__Destinations__')}=={f'Intelliman__Destinations__{alias}__GroupId'},
        'Unexpected incident account or logical destination.')
    repair=(Path(__file__).resolve().parents[1]/'direct'/'test-only-catalog-claim-recovery.cjs').read_text()+'\nmodule.exports.repairPid1();\n'
    template=recovery_template(props['template'],repair)
    try:
        require(write_once('PATCH',scope+APP_PATH,host.APP_VERSION,{'template':template},item.get('etag')) in (200,202),
            'Unconfirmed inert TEST ownership inspection.')
        for _ in range(48):
            actual=verify_profile(host.read_resource(scope+APP_PATH,host.APP_VERSION),scope,image,'sender')
            if actual['latestRevisionName']!=revision and actual['provisioningState']=='Succeeded':break
            time.sleep(5)
        else:raise RuntimeError('Inert TEST inspection revision did not settle.')
        ready(scope,image,'sender')
        actual=verify_profile(host.read_resource(scope+APP_PATH,host.APP_VERSION),scope,image,'sender')
        guard=next(c for c in actual['template']['containers'] if c['name']=='supervisor')
        require(guard['args']==['--eval',repair] and actual['latestRevisionName']!=revision
            and next(c for c in actual['template']['containers'] if c['name']=='dispatcher')==dispatcher
            and guard['env']==next(c for c in containers if c['name']=='supervisor')['env'],
            'Expected inert provider-free inspection revision.')
        require(verify_recovery_users(scope,subscription)==before,'Unexpected TEST mount user or original app change.')
        # The public-code maintenance process is the inert PID1. It checks
        # age and exact shape, removes only a stable pre-incident marker, then
        # remains idle until the cloud control-plane stop. No interactive exec.
        for _ in range(20):
            result=repair_receipt(subscription)
            if result is not None:break
            time.sleep(4)
        else:raise RuntimeError('No exact inert TEST repair receipt; do not retry.')
        require(result=='removed','Scoped TEST marker repair refused; no session changes.')
        print('PASS - removed only the checked stale TEST ownership witness and empty owner directory; saved-file metadata confirmed unchanged.',flush=True)

    finally:
        stop(scope)
        require(snapshot(scope)==before,'Original TEST apps changed during recovery.')
        print('PASS - inert recovery app stopped at zero replicas.',flush=True)


def run(root,subscription,account,alias,resume_revision=None,diagnostic=False,recover=False):
    require(re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,63}',account) and re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,63}',alias),'Expected explicit TEST aliases.')
    os.environ['EXPECTED_SUBSCRIPTION']=subscription
    scope=scope_for(subscription)
    before=snapshot(scope)
    existing=APP in own_apps(subscription)
    image=legacy_bootstrap_image(standby.publication(Path(__file__).with_name('catalog-release.json').read_bytes()))
    if recover:
        require(existing and not diagnostic and resume_revision is not None,'Recovery requires existing exact stopped TEST diagnostic.')
        recover_stale_claim(scope,subscription,image,account,alias,resume_revision,before)
        resume_revision=None
    if resume_revision is not None:
        require(existing and re.fullmatch(r'intelliman-catalog-smoke-test--[a-z0-9-]+',resume_revision),'Expected known selected TEST revision.')
        bundle=(root/'catalog-worker-bundle.cjs').read_text() if diagnostic else None
        resume_selected(scope,subscription,image,account,alias,resume_revision,before,bundle)
        return
    require(not diagnostic,'Diagnostic runtime update requires exact stopped revision.')
    if existing: verified_reuse(scope,image)
    digest=image.rsplit(':',1)[1]
    operator=secrets.token_hex(32)
    runtime=secrets.token_hex(32)
    values={k:{'value':v} for k,v in {'operatorKey':operator,'runtimeKey':runtime,'serverDigest':digest,'openOperator':True}.items()}
    model=root/'CatalogSmokeOperatorTest.json'; next_model=root/'CatalogSmokeSenderTest.json'
    run_id=secrets.token_hex(6); attempted=False
    try:
        plan(scope,subscription,model,values,EXISTING_PREVIEW if existing else 'Create')
        require(snapshot(scope)==before,'Original TEST apps changed.')
        attempted=True
        shared.submit(scope,'intelliman-test-catalog-'+run_id,model,values)
        ready(scope,image,'catalog')
        binding=selected_binding(subscription,operator,account,alias,trace=True)
        print('PASS - Published TEST operator exported the same selected saved TEST binding, with no QR or send.',flush=True)
        stop(scope)
        require(snapshot(scope)==before,'Original TEST apps changed.')
        keys={'guardKey':secrets.token_hex(32),'operatorKey':secrets.token_hex(32)}
        params=inputs.parameters(binding,'catalog-smoke-'+run_id,digest,'operator',keys,'TEST')['parameters']
        plan(scope,subscription,next_model,params,EXISTING_PREVIEW)
        shared.submit(scope,'intelliman-test-selected-'+run_id,next_model,params)
        ready(scope,image,'sender')
        selected_working(subscription)
        print('PASS - same published image and named account reached Working through selected-sender runtime; queue disabled. No post.',flush=True)
    finally:
        if attempted and APP in own_apps(subscription):
            stop(scope)
            print('PASS - isolated TEST smoke app stopped at zero replicas.',flush=True)
        require(snapshot(scope)==before,'Original TEST app state changed; inspect before continuing.')
    print('PASS - original TEST operator and sender remain unchanged and stopped.')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('models',type=Path)
    parser.add_argument('subscription')
    parser.add_argument('account_alias')
    parser.add_argument('destination_alias')
    parser.add_argument('--resume-revision',help='Previously verified selected-sender revision; prior export receipt verified by the TEST workflow')
    parser.add_argument('--diagnostic',action='store_true',help='Replace only the previously checked TEST supervisor bundle with current sanitized fault diagnostics')
    parser.add_argument('--recover-claim',action='store_true',help='One verified TEST orphan-marker incident; never change account/session data')
    args=parser.parse_args()
    try:
        run(args.models,args.subscription,args.account_alias,args.destination_alias,args.resume_revision,args.diagnostic,args.recover_claim)
    except (RuntimeError,ValueError,KeyError,TypeError,OSError,TimeoutError) as error:
        print('STOP - TEST smoke unconfirmed. Inspect the exact app and stopped state; do not generate a QR or retry a send.',file=sys.stderr)
        if isinstance(error,RuntimeError): print(str(error),file=sys.stderr)
        sys.exit(2)
