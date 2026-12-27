"""Optional #24/#31 named TEST Dispatcher recovery gate, offline source projection only."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import sys
from uuid import UUID

import catalog_test_models as models
import catalog_worker_inputs as catalog
import reliability_test_models as direct
import preprocessor_test_models as mixed

CHECK = catalog.checks.require
MODEL = 'CatalogGatedReliabilityTest.bicep'
MIXED_MODEL = 'CatalogGatedPreprocessorDispatchTest.bicep'
EMPTY = '00000000-0000-0000-0000-000000000000'


def actor(value):
    CHECK(isinstance(value, dict) and set(value) == {'environment', 'tenantId', 'subjectId'}
          and value['environment'] == 'TEST', 'verified TEST operator identity metadata')
    result = dict(value)
    for field in ('tenantId', 'subjectId'):
        v = value[field]
        CHECK(isinstance(v, str) and len(v) == 36, 'operator identity UUID')
        parsed = UUID(v)
        CHECK(str(parsed) == v.lower() and parsed.int != 0, 'nonempty canonical operator UUID')
        result[field] = str(parsed)
    return result


def gate_model(source):
    replace = models.replace_one
    source = replace(source, 'param binding object', '''param binding object
@secure()
param recoveryActor object = {}
param targetHistoryEnabled bool = false''')
    start = source.index('var consuming = ')
    end = source.index('\n', start)
    condition = '''(recoveryActor.?environment ?? '') == 'TEST' && length(recoveryActor.?tenantId ?? '') == 36 && (recoveryActor.?tenantId ?? '') != '00000000-0000-0000-0000-000000000000' && length(recoveryActor.?subjectId ?? '') == 36 && (recoveryActor.?subjectId ?? '') != '00000000-0000-0000-0000-000000000000' '''.strip()
    source = source[:end] + ' && ' + condition + source[end:]
    # Actor metadata is a private protected input, not another credential. No
    # actor secret or flag remains in a stopped worker, and no new operator key.
    source = replace(source, '      ], map(range(0, length(destinationAliases)), index => {', '''      ], consuming ? [
        { name: 'recovery-operator-tenant', value: recoveryActor.tenantId }
        { name: 'recovery-operator-subject', value: recoveryActor.subjectId }
      ] : [], map(range(0, length(destinationAliases)), index => {''')
    index = source.index('var destinations =')
    source = source[:index] + '''// The same worker condition owns queue/cron, WAHA, and recovery admission.
var targetHistoryActive = consuming && targetHistoryEnabled
var recoveryControlEnv = consuming ? [
  { name: 'Intelliman__Relay__RecoveryControl__Enabled', value: 'true' }
  { name: 'Intelliman__Relay__RecoveryControl__OperatorTenantId', secretRef: 'recovery-operator-tenant' }
  { name: 'Intelliman__Relay__RecoveryControl__OperatorSubjectId', secretRef: 'recovery-operator-subject' }
] : []

''' + source[index:]
    source = replace(source, '            ...routeEnv\n', '            ...routeEnv\n            ...recoveryControlEnv\n')
    # One typed input controls both the actual Dispatcher and its existing
    # private supervisor proof endpoint. Node compares to the exact lowercase
    # literal. Do not rely on ARM's Boolean-to-string casing.
    source = replace(source, "            { name: 'Intelliman__Relay__DurableDispatch__Enabled', value: string(consuming) }",
                     """            { name: 'Intelliman__Relay__DurableDispatch__Enabled', value: string(consuming) }
            { name: 'Intelliman__Relay__HistoryRecovery__TargetEnabled', value: targetHistoryActive ? 'true' : 'false' }""")
    return replace(source, "            { name: 'INTELLIMAN_SENDER_MODE', value: consuming ? 'worker' : 'standby' }",
                     """            { name: 'INTELLIMAN_SENDER_MODE', value: consuming ? 'worker' : 'standby' }
            { name: 'INTELLIMAN_TARGET_HISTORY_ENABLED', value: targetHistoryActive ? 'true' : 'false' }""")


def materialize(output, preprocessing=False):
    path = Path(output)
    path.mkdir(mode=0o700, parents=True, exist_ok=False)
    raw = (models.ROOT / 'CatalogWorkerProd.bicep').read_text()
    base = mixed.sender_model(raw) if preprocessing else direct.model(raw)
    (path / (MIXED_MODEL if preprocessing else MODEL)).write_text(gate_model(base))
    if preprocessing:
        (path / mixed.PREPROCESS_MODEL).write_text(mixed.preprocessor_model((models.ROOT / mixed.PREPROCESS_SOURCE).read_text()))
    shutil.copyfile(models.ROOT / direct.SCALE, path / direct.SCALE)
    (path / 'catalog-worker-bundle.cjs').write_text(direct.bundler.bundle('./catalog-worker-runtime.cjs'))


def parameters(binding, edge, digest, keys, enable_worker=False, operator=None,
               profiles=None, provider_key=None, target_history=False, target_retry=None):
    CHECK(type(enable_worker) is bool and type(target_history) is bool, 'explicit worker mode')
    CHECK(not target_history or enable_worker, 'target history belongs to consuming TEST Dispatcher only')
    canonical_actor = actor(operator) if operator is not None else None
    CHECK(not enable_worker or canonical_actor is not None, 'gated worker requires verified actor metadata')
    if profiles is None:
        CHECK(provider_key is None, 'no provider key in Direct mode')
        sender = direct.parameters(binding, edge, digest, keys, 'worker' if enable_worker else 'standby', target_retry)
        preprocessor = None
    else:
        sender, preprocessor = mixed.parameters(binding, edge, profiles, digest, keys, enable_worker, provider_key, target_retry)
    sender['parameters']['recoveryActor'] = {'value': canonical_actor if enable_worker else {}}
    sender['parameters']['targetHistoryEnabled'] = {'value': target_history}
    return sender, preprocessor


def read_compiled(path):
    return json.loads(Path(path).read_bytes())


def check_compiled(gated, base):
    """Compare exact compiled ARM against its ordinary sibling; only gate changes."""
    previous, result = read_compiled(base), read_compiled(gated)
    check = CHECK
    check(result['parameters']['recoveryActor'] == {'type': 'secureObject', 'defaultValue': {}}, 'optional private actor')
    check(result['parameters']['targetHistoryEnabled'] == {'type': 'bool', 'defaultValue': False}, 'target history off by default')
    check({k:v for k,v in result['parameters'].items() if k not in ('recoveryActor','targetHistoryEnabled')} == previous['parameters'], 'unchanged base parameters')
    vars, orig = result['variables'], previous['variables']
    check(vars['consuming'].startswith('[and(') and all(v in vars['consuming'] for v in (
        "parameters('recoveryActor')", "'environment'", "'TEST'", "'tenantId'", "'subjectId'", EMPTY)), 'actor admission guard')
    # Compiled Bicep can flatten nested and() arguments; verify exact old
    # guard operands are retained as an ordered text prefix after punctuation.
    check(orig['consuming'][1:-1] in vars['consuming'], 'unchanged base consumption prerequisites')
    check(all(vars[k]==v for k,v in orig.items() if k!='consuming'), 'unchanged route and mode projections')
    check(set(vars)==set(orig)|{'recoveryControlEnv','targetHistoryActive'}, 'single gated worker and history projection')
    check(vars['targetHistoryActive'] == "[and(variables('consuming'), parameters('targetHistoryEnabled'))]", 'same consuming gate owns both history flags')
    env=vars['recoveryControlEnv']
    check(env.startswith("[if(variables('consuming'),") and all(x in env for x in (
        '__RecoveryControl__Enabled', "'value', 'true'", '__RecoveryControl__OperatorTenantId',
        "'secretRef', 'recovery-operator-tenant'", '__RecoveryControl__OperatorSubjectId',
        "'secretRef', 'recovery-operator-subject'")), 'mode-gated private operator metadata')
    ap=lambda model: next(r for r in model['resources'] if r['type']=='Microsoft.App/containerApps')
    old,new=deepcopy(ap(previous)),deepcopy(ap(result))
    oldconf,newconf=old['properties']['configuration'],new['properties']['configuration']
    secrets=newconf['secrets']
    check(all(x in secrets for x in ("if(variables('consuming')", 'recovery-operator-tenant', 'recovery-operator-subject',
          "parameters('recoveryActor').tenantId", "parameters('recoveryActor').subjectId", 'operator-key')), 'private bound actor metadata')
    addition=", if(variables('consuming'), createArray(createObject('name', 'recovery-operator-tenant', 'value', parameters('recoveryActor').tenantId), createObject('name', 'recovery-operator-subject', 'value', parameters('recoveryActor').subjectId)), createArray())"
    check(secrets.replace(addition,'')==oldconf['secrets'], 'no other secret change')
    newconf['secrets']=oldconf['secrets']
    oldenv=old['properties']['template']['containers'][0]['env']
    newenv=new['properties']['template']['containers'][0]['env']
    check("variables('recoveryControlEnv')" in newenv, 'gate env included')
    history = ", createObject('name', 'Intelliman__Relay__HistoryRecovery__TargetEnabled', 'value', if(variables('targetHistoryActive'), 'true', 'false'))"
    check(history in newenv and newenv.replace(", variables('recoveryControlEnv')", '').replace(history,'')==oldenv,
          'only gated and target-history environment added')
    oldsuper=old['properties']['template']['containers'][1]['env']
    newsuper=new['properties']['template']['containers'][1]['env']
    supervisor_history={'name':'INTELLIMAN_TARGET_HISTORY_ENABLED','value':"[if(variables('targetHistoryActive'), 'true', 'false')]"}
    check(newsuper.count(supervisor_history)==1 and [v for v in newsuper if v!=supervisor_history]==oldsuper,
          'exact same supervisor history switch without other changes')
    new['properties']['template']['containers'][1]['env']=oldsuper
    new['properties']['template']['containers'][0]['env']=oldenv
    check(old==new, 'identical app identity, mount, Dapr, queue, flags and scale')
    check([r for r in previous['resources'] if r['type']!='Microsoft.App/containerApps']==
          [r for r in result['resources'] if r['type']!='Microsoft.App/containerApps'], 'identical nested scale resources')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    material=commands.add_parser('materialize'); material.add_argument('output',type=Path)
    material.add_argument('--mixed',action='store_true')
    verify=commands.add_parser('check-compiled'); verify.add_argument('gated',type=Path); verify.add_argument('base',type=Path)
    params=commands.add_parser('parameters')
    for field in ('binding','edge_settings'): params.add_argument(field,type=Path)
    params.add_argument('--digest',required=True); params.add_argument('--keys',type=Path,required=True)
    params.add_argument('--operator-metadata',type=Path); params.add_argument('--private-profiles',type=Path)
    params.add_argument('--provider-key-file',type=Path); params.add_argument('--enable-worker',action='store_true')
    params.add_argument('--target-history',action='store_true')
    direct.add_retry_arguments(params)
    params.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    try:
        if args.command=='materialize': materialize(args.output,args.mixed)
        elif args.command=='check-compiled': check_compiled(args.gated,args.base)
        else:
            read=lambda v: catalog.read(v) if v else None
            key=read(args.provider_key_file)
            if key is not None: CHECK(isinstance(key,dict) and set(key)=={'providerKey'},'separate provider key')
            sender,pre=parameters(read(args.binding),read(args.edge_settings),args.digest,read(args.keys),
                                  args.enable_worker,read(args.operator_metadata),read(args.private_profiles),
                                  key['providerKey'] if key is not None else None,args.target_history,direct.retry_arguments(args))
            args.output.mkdir(mode=0o700,parents=True,exist_ok=False)
            catalog.create(args.output/'dispatcher.parameters.json',sender)
            if pre is not None: catalog.create(args.output/'preprocessor.parameters.json',pre)
        print('PASS - private gated TEST model prepared/verified offline. No deployment requested.')
        return 0
    except (ValueError,TypeError,KeyError,OSError,AttributeError,RecursionError):
        print('Invalid or unavailable gated TEST inputs/model. No deployment requested.',file=sys.stderr)
        return 2


if __name__=='__main__': sys.exit(main())
