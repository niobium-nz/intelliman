"""Separate optional TEST session-notice configuration; offline models only."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

import catalog_test_models as models
import catalog_worker_inputs as catalog
import gated_dispatch_test_models as gated
import reliability_test_models as direct
import preprocessor_test_models as mixed

CHECK=catalog.checks.require
MODEL='CatalogSessionNoticeTest.bicep'
MIXED_MODEL='CatalogSessionNoticePreprocessorDispatchTest.bicep'

def alias(value):
    catalog.checks.check_aliases([value])
    return value

def private_notice(value):
    CHECK(isinstance(value,dict) and set(value) in ({'environment','from','to','resendApiKey'},
          {'environment','from','to','resendApiKey','maintenance'}) and value['environment']=='TEST',
          'private TEST notification settings')
    result=deepcopy(value)
    for field in ('from','to'):
        v=value[field]
        CHECK(isinstance(v,str) and len(v)<=254 and re.fullmatch(r'[A-Za-z0-9.!#$%&*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+',v)
              and '..' not in v and not v.startswith('.') and '.@' not in v, 'one explicit mailbox address')
    key=value['resendApiKey']
    CHECK(isinstance(key,str) and 1<=len(key)<=4096 and key==key.strip()
          and all(32<=ord(c)<127 for c in key), 'explicit notification credential')
    if 'maintenance' in value:
        m=value['maintenance']
        CHECK(isinstance(m,dict) and set(m)=={'revision','anchorUtc','intervalDays'},'maintenance fields')
        alias(m['revision'])
        v=m['anchorUtc']
        CHECK(isinstance(v,str) and re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)',v),
              'UTC maintenance anchor')
        timestamp=datetime.fromisoformat(v.replace('Z','+00:00'))
        CHECK(timestamp.utcoffset()==timezone.utc.utcoffset(timestamp) and timestamp.year>1,
              'nondefault UTC anchor')
        CHECK(type(m['intervalDays']) is int and 1<=m['intervalDays']<=365,'maintenance interval')
    return result

def reader_catalog(edge, projection):
    root=direct.folded(direct.folded(edge)['intelliman'])
    expected={r['sourceId'] for r in projection['routes'] if r['kind']=='WhatsApp'}
    watcher=direct.folded(direct.folded(root['watchers']).get('whatsapp',{}))
    if not expected:
        CHECK(watcher.get('enabled',False) is False,'no phantom WhatsApp Reader')
        return {},None,None
    CHECK(watcher.get('enabled') is True,'enabled WhatsApp sources')
    sources=watcher['sources']; direct.folded(sources)
    CHECK(set(sources)==expected,'exact existing WhatsApp source routes')
    legacy=watcher.get('accountalias')
    if legacy is not None: alias(legacy)
    accounts={}; seen_groups=set()
    for source_id,record in sources.items():
        r=direct.folded(record); owner=alias(r.get('accountalias',legacy))
        group=r.get('groupid')
        CHECK(isinstance(group,str) and re.fullmatch(r'[0-9]{1,32}(?:-[0-9]{1,32})?@g\.us',group)
              and (owner,group) not in seen_groups,'exact one group per reader source')
        seen_groups.add((owner,group))
        accounts.setdefault(owner,[]).append('1-'+alias(source_id))
    catalog.checks.check_aliases(list(accounts))
    runtime=direct.folded(watcher.get('runtime',{}))
    selected=runtime.get('accountalias',legacy)
    if selected is None and len(accounts)==1: selected=next(iter(accounts))
    CHECK(isinstance(selected,str) and selected in accounts,'current isolated Reader runtime selection')
    fingerprint=runtime.get('accountfingerprint')
    CHECK(fingerprint is None or catalog.checks.matches(r'[a-f0-9]{64}',fingerprint),'existing private runtime fingerprint')
    return accounts,selected,fingerprint

def replace_section(parent,name,value):
    old=next((k for k in parent if k.lower()==name.lower()),name)
    parent[old]=value

def edge_projection(edge, notice, accounts, selected, actor):
    result=deepcopy(edge)
    root=direct.folded(result)['intelliman']
    relay=direct.folded(root)['relay']
    current=direct.folded(relay)
    # This generator owns notice settings. Old manual secret-bearing or competing
    # notice projections must not be silently copied into the Reader.
    old=direct.folded(current.get('sessionnotices',{}))
    CHECK(not old or old=={'enabled':False},'canonical Edge has no competing notice settings')
    if notice is None or selected is None:
        return result
    old_control=direct.folded(current.get('recoverycontrol',{}))
    CHECK(not old_control or old_control=={'enabled':False},'no competing Reader actor metadata')
    settings={'Enabled':True}
    if 'maintenance' in notice:
        m=notice['maintenance']
        settings['Maintenance']={'Revision':m['revision'],'AnchorUtc':m['anchorUtc'],'IntervalDays':m['intervalDays']}
    replace_section(relay,'SessionNotices',settings)
    # Reader never enables dispatcher-only recovery control.
    replace_section(relay,'RecoveryControl',{'Enabled':False,'OperatorTenantId':actor['tenantId'],
                    'OperatorSubjectId':actor['subjectId']})
    return result

def parameters(binding,edge,digest,keys,enable_worker=False,operator=None,
               profiles=None,provider_key=None,notice=None,target_history=False,target_retry=None):
    sender,pre=gated.parameters(binding,edge,digest,keys,enable_worker,operator,profiles,provider_key,target_history,target_retry)
    validated=private_notice(notice) if notice is not None else None
    CHECK(validated is None or enable_worker,'notice mode requires explicitly consuming gated Dispatcher')
    if validated:
        CHECK(validated['resendApiKey'] not in keys.values() and validated['resendApiKey']!=provider_key,
              'independent notice provider credential')
        routes=sender['parameters']['routeProjection']['value']
        accounts,selected,_=reader_catalog(edge,routes)
        actor=sender['parameters']['recoveryActor']['value']
        # Only logical reader aliases and routed source keys go to Dispatcher.
        payload={'enabled':True,**validated,'readerAccounts':[
            {'alias':name,'sources':sources} for name,sources in accounts.items()]}
        source=edge_projection(edge,validated,accounts,selected,actor)
    else:
        payload={}
        source=edge_projection(edge,None,{},None,None)
    sender['parameters']['noticeProjection']={'value':payload}
    return sender,pre,source

def notice_model(source):
    replace=models.replace_one
    source=replace(source,'param recoveryActor object = {}','''param recoveryActor object = {}
@secure()
param noticeProjection object = {}''')
    index=source.index('var destinations =')
    source=source[:index]+'''var noticesEnabled = consuming && (noticeProjection.?enabled ?? false) && (noticeProjection.?environment ?? '') == 'TEST' && !empty(noticeProjection.?from ?? '') && !empty(noticeProjection.?to ?? '') && !empty(noticeProjection.?resendApiKey ?? '')
var noticeMaintenance = noticeProjection.?maintenance ?? {}
var noticeEnv = noticesEnabled ? concat([
  { name: 'Intelliman__Relay__SessionNotices__Enabled', value: 'true' }
  { name: 'Intelliman__Relay__SessionNotices__From', secretRef: 'notice-from' }
  { name: 'Intelliman__Relay__SessionNotices__To', secretRef: 'notice-to' }
  { name: 'Intelliman__Relay__SessionNotices__ResendApiKey', secretRef: 'notice-provider-key' }
], empty(noticeMaintenance) ? [] : [
  { name: 'Intelliman__Relay__SessionNotices__Maintenance__Revision', value: noticeMaintenance.revision }
  { name: 'Intelliman__Relay__SessionNotices__Maintenance__AnchorUtc', value: noticeMaintenance.anchorUtc }
  { name: 'Intelliman__Relay__SessionNotices__Maintenance__IntervalDays', value: string(noticeMaintenance.intervalDays) }
], flatten(map(noticeProjection.?readerAccounts ?? [], account => map(range(0, length(account.sources)), index => {
  name: 'Intelliman__Relay__SessionNotices__ReaderAccounts__${account.alias}__Sources__${index}'
  value: account.sources[index]
})))) : []

'''+source[index:]
    source=replace(source,"      ] : [], map(range(0, length(destinationAliases)), index => {",'''      ] : [], noticesEnabled ? [
        { name: 'notice-from', value: noticeProjection.from }
        { name: 'notice-to', value: noticeProjection.to }
        { name: 'notice-provider-key', value: noticeProjection.resendApiKey }
      ] : [], map(range(0, length(destinationAliases)), index => {''')
    return replace(source,'            ...recoveryControlEnv\n','            ...recoveryControlEnv\n            ...noticeEnv\n')

def materialize(output,preprocessing=False):
    gated.materialize(output,preprocessing)
    path=Path(output)
    old=path/(gated.MIXED_MODEL if preprocessing else gated.MODEL)
    (path/(MIXED_MODEL if preprocessing else MODEL)).write_text(notice_model(old.read_text()))
    old.unlink()

def check_compiled(path,base):
    result,previous=gated.read_compiled(path),gated.read_compiled(base)
    params=result['parameters']
    CHECK(params['noticeProjection']=={'type':'secureObject','defaultValue':{}},'protected optional notice config')
    CHECK({k:v for k,v in params.items() if k!='noticeProjection'}==previous['parameters'],'unchanged base params')
    vars,orig=result['variables'],previous['variables']
    CHECK(all(vars[k]==v for k,v in orig.items()),'unchanged gated route and consuming flags')
    CHECK(set(vars)==set(orig)|{'noticesEnabled','noticeEnv','noticeMaintenance'},'only separate notice variables')
    expr=vars['noticesEnabled']
    CHECK(all(v in expr for v in ("variables('consuming')","parameters('noticeProjection')","'enabled'","'TEST'","'from'","'to'","'resendApiKey'")),'explicit notice mode')
    env=vars['noticeEnv']
    CHECK(env.startswith("[if(variables('noticesEnabled'),") and all(v in env for v in (
          '__SessionNotices__Enabled','__SessionNotices__From','__SessionNotices__To','__SessionNotices__ResendApiKey',
          '__Maintenance__Revision','__Maintenance__AnchorUtc','__Maintenance__IntervalDays',
          '__ReaderAccounts__','__Sources__', "lambdaVariables('account').sources")), 'typed private notice config')
    ap=lambda d:next(r for r in d['resources'] if r['type']=='Microsoft.App/containerApps')
    a,b=deepcopy(ap(previous)),deepcopy(ap(result))
    ac,bc=a['properties']['configuration'],b['properties']['configuration']
    secrets=bc['secrets']
    addition=", if(variables('noticesEnabled'), createArray(createObject('name', 'notice-from', 'value', parameters('noticeProjection').from), createObject('name', 'notice-to', 'value', parameters('noticeProjection').to), createObject('name', 'notice-provider-key', 'value', parameters('noticeProjection').resendApiKey)), createArray())"
    CHECK(addition in secrets and secrets.replace(addition,'')==ac['secrets'],'only protected notice secrets')
    bc['secrets']=ac['secrets']
    ae=a['properties']['template']['containers'][0]['env'];be=b['properties']['template']['containers'][0]['env']
    CHECK("variables('noticeEnv')" in be and be.replace(", variables('noticeEnv')",'')==ae,'only notice config added')
    b['properties']['template']['containers'][0]['env']=ae
    CHECK(a==b,'unchanged private app identity, role, queue/cron, publisher and replica')
    CHECK([r for r in result['resources'] if r['type']!='Microsoft.App/containerApps']==
          [r for r in previous['resources'] if r['type']!='Microsoft.App/containerApps'],'unchanged scale module')

def main():
    parser=argparse.ArgumentParser(description=__doc__);commands=parser.add_subparsers(dest='command',required=True)
    mat=commands.add_parser('materialize');mat.add_argument('output',type=Path);mat.add_argument('--mixed',action='store_true')
    ver=commands.add_parser('check-compiled');ver.add_argument('model',type=Path);ver.add_argument('base',type=Path)
    par=commands.add_parser('parameters')
    for f in ('binding','edge_settings'):par.add_argument(f,type=Path)
    par.add_argument('--digest',required=True);par.add_argument('--keys',type=Path,required=True)
    par.add_argument('--operator-metadata',type=Path);par.add_argument('--private-profiles',type=Path)
    par.add_argument('--provider-key-file',type=Path);par.add_argument('--private-notice',type=Path)
    par.add_argument('--enable-worker',action='store_true');par.add_argument('--target-history',action='store_true');par.add_argument('--output',type=Path,required=True)
    direct.add_retry_arguments(par)
    args=parser.parse_args()
    try:
        if args.command=='materialize':materialize(args.output,args.mixed)
        elif args.command=='check-compiled':check_compiled(args.model,args.base)
        else:
            read=lambda p: catalog.read(p) if p else None
            key=read(args.provider_key_file)
            if key is not None:CHECK(isinstance(key,dict) and set(key)=={'providerKey'},'separate provider key')
            sender,pre,edge=parameters(read(args.binding),read(args.edge_settings),args.digest,read(args.keys),
                args.enable_worker,read(args.operator_metadata),read(args.private_profiles),
                key['providerKey'] if key else None,read(args.private_notice),args.target_history,direct.retry_arguments(args))
            args.output.mkdir(mode=0o700,parents=True,exist_ok=False)
            catalog.create(args.output/'dispatcher.parameters.json',sender)
            catalog.create(args.output/'edge-settings.json',edge)
            values=sender['parameters']
            catalog.create(args.output/'edge-references.json',catalog.references(values['binding']['value'],
                           values['configurationVersion']['value'],'TEST'))
            if pre is not None:catalog.create(args.output/'preprocessor.parameters.json',pre)
        print('PASS - optional TEST session notice model/config prepared offline. No deployment requested.')
        return 0
    except (ValueError,TypeError,KeyError,OSError,AttributeError,RecursionError):
        print('Invalid or unavailable TEST session notice configuration. No deployment requested.',file=sys.stderr)
        return 2

if __name__=='__main__':sys.exit(main())
