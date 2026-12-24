"""Offline #26 mixed TEST route projection; no deploy, account, provider or worker operation."""
import argparse
from copy import deepcopy
import ipaddress
import json
from pathlib import Path
import shutil
import sys
import unicodedata
from urllib.parse import urlsplit

import catalog_worker_inputs as catalog
import catalog_test_models as models
import reliability_test_models as reliability

SENDER_MODEL = 'CatalogPreprocessorDispatchTest.bicep'
PREPROCESS_MODEL = 'PreprocessorReliabilityTest.bicep'
EDGE_APP = 'intelliman-edge-test'
EDGE_BUS = 'intelliman-edge-queues'
PREPROCESS_APP = 'intelliman-preprocessor-test'
PREPROCESS_BUS = 'intelliman-preprocessor-test-bus'
QUEUE = 'preprocesspostcommand'
DISPATCH = 'dispatchpostcommand'
CHECK = catalog.checks.require


def alias(value):
    catalog.checks.check_aliases([value])
    return value


def mixed_routes(edge_config, selected):
    """Single current canonical Edge snapshot. Reuse #23's exact group/source/route checks."""
    # Preserve casing for all aliases and route identifiers in the validation copy.
    edge = deepcopy(edge_config)
    root = reliability.folded(reliability.folded(edge)['intelliman'])
    relay = reliability.folded(root['relay'])
    CHECK(reliability.folded(relay['publicationoutbox']).get('enabled') is True
          and reliability.folded(relay['preprocesssource']).get('enabled') is True,
          'explicit durable TEST preprocessing source')
    queue_routes = {}
    # Only replace Queue routes in a *validation copy* with their exact
    # eventual explicit Destination projection. The output below restores
    # Queue semantics and the typed profile/version; original Edge input
    # is unchanged and never flattened into a direct-dispatch command.
    for kind, configured in reliability.folded(root['routes']).items():
        reliability.folded(configured)
        for route_id, raw in list(configured.items()):
            route = reliability.folded(raw)
            if 'nexthop' not in route:
                continue
            hop = reliability.folded(route['nexthop'])
            if hop.get('kind') != 'Queue':
                continue
            CHECK(set(route) == {'sourceid', 'nexthop', 'preprocess'}
                  and set(hop) == {'kind', 'queue'} and hop['queue'] == QUEUE,
                  'exact canonical preprocessing Queue next hop')
            rewrite = reliability.folded(route['preprocess'])
            CHECK(set(rewrite) == {'profileid', 'profileversion', 'destinations'},
                  'exact typed rewrite route profile and eventual destinations')
            profile, version = alias(rewrite['profileid']), alias(rewrite['profileversion'])
            queue_routes[(kind, route_id)] = (profile, version)
            configured[route_id] = {'SourceId': route['sourceid'], 'NextHop':
                {'Kind': 'Destination', 'Destinations': rewrite['destinations']}}
    CHECK(bool(queue_routes), 'at least one Queue preprocessing source')
    revision, projection = reliability.route_projection(edge, selected)
    result = []
    for route in projection['routes']:
        preprocess = queue_routes.get((route['kind'].lower(), route['routeId']))
        result.append({**route, 'queue': preprocess is not None,
                       'profileId': preprocess[0] if preprocess else '',
                       'profileVersion': preprocess[1] if preprocess else ''})
    CHECK(sum(route['queue'] for route in result) == len(queue_routes), 'all queue routes preserved')
    return revision, {'environment': 'TEST', 'role': 'Edge', 'routingRevision': revision,
                      'preprocessingEnabled': True, 'routes': result}


def profiles(private_config, route_projection):
    """Use only the Preprocessor's private noncredential configuration."""
    root = reliability.folded(reliability.folded(private_config)['intelliman'])
    CHECK(set(reliability.folded(private_config)) == {'intelliman'}
          and set(root) == {'environment', 'role', 'pipelinemode', 'preprocessing'}
          and root['environment'] == 'TEST' and root['role'] == 'Preprocessor'
          and root['pipelinemode'] == 'Direct', 'private TEST Preprocessor settings only')
    settings = reliability.folded(root['preprocessing'])
    CHECK(set(settings) == {'provider', 'endpoint', 'model', 'profiles'}
          and settings['provider'] == 'OpenAI', 'implemented provider and profile settings')
    endpoint, model = settings['endpoint'], settings['model']
    CHECK(isinstance(endpoint, str) and endpoint == endpoint.strip()
          and not any(c.isspace() or ord(c) < 32 for c in endpoint)
          and '?' not in endpoint and '#' not in endpoint and '\\' not in endpoint, 'explicit HTTPS provider endpoint')
    parsed = urlsplit(endpoint)
    CHECK(parsed.scheme == 'https' and parsed.hostname and parsed.username is None and parsed.password is None
          and parsed.port != 0 and parsed.hostname.lower().rstrip('.') != 'localhost', 'explicit HTTPS provider endpoint')
    try:
        address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        address = None
    CHECK(address is None or not address.is_loopback, 'remote provider endpoint')
    CHECK(isinstance(model, str) and 1 <= len(model) <= 128
          and all(not c.isspace() and unicodedata.category(c) != 'Cc' for c in model), 'explicit provider model')
    original = settings['profiles']
    reliability.folded(original)
    catalog.checks.check_aliases(list(original))
    result = []
    for name, raw in original.items():
        p = reliability.folded(raw)
        CHECK(set(p) in ({'version', 'instructions', 'maximumtextlength'},
                         {'version', 'instructions', 'maximumtextlength', 'requiredverbatim'}), 'typed rewrite profile')
        version = alias(p['version'])
        instructions, maximum, literals = p['instructions'], p['maximumtextlength'], p.get('requiredverbatim', [])
        CHECK(isinstance(instructions, str) and bool(instructions.strip())
              and type(maximum) is int and 1 <= maximum <= 2_147_483_647
              and isinstance(literals, list) and all(isinstance(v, str) and v.strip() for v in literals)
              and len(literals) == len(set(literals)), 'valid profile instructions, limit and literals')
        result.append({'id': name, 'version': version, 'instructions': instructions,
                       'maximumTextLength': maximum, 'requiredVerbatim': literals})
    available = {(p['id'], p['version']) for p in result}
    CHECK(all((r['profileId'], r['profileVersion']) in available for r in route_projection['routes'] if r['queue']),
          'every queue route resolves exact configured profile and version')
    return {'provider': 'OpenAI', 'endpoint': endpoint, 'model': model, 'profiles': result}


# Same typed environment projection used in *both* generated Bicep models.
# No arbitrary environment names, root configuration injection or duplicated
# route matrices. Destination shape remains unchanged for ordinary Direct.
ROUTE_ENV = """var routeEnv = flatten(map(routeProjection.?routes ?? [], route => concat([
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__SourceId'
    value: route.sourceId
  }
], route.queue ? [
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__NextHop__Kind'
    value: 'Queue'
  }
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__NextHop__Queue'
    value: 'preprocesspostcommand'
  }
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__Preprocess__ProfileId'
    value: route.profileId
  }
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__Preprocess__ProfileVersion'
    value: route.profileVersion
  }
] : route.explicit ? [
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__NextHop__Kind'
    value: 'Destination'
  }
] : [], flatten(map(range(0, length(route.targets)), index => route.scoped ? [
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__${route.queue ? 'Preprocess__' : 'NextHop__'}Destinations__${index}__AccountAlias'
    value: route.targets[index].accountAlias
  }
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__${route.queue ? 'Preprocess__' : 'NextHop__'}Destinations__${index}__GroupAlias'
    value: route.targets[index].groupAlias
  }
] : [
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__${route.queue ? 'Preprocess__' : route.explicit ? 'NextHop__' : ''}Destinations__${index}'
    value: route.targets[index].groupAlias
  }
])))))
"""

# These gates are defense against accidental parameter mixing, not a substitute
# for the offline validation of canonical source/profile/binding before deployment.
ROUTE_GATE = """(routeProjection.?environment ?? '') == 'TEST' && (routeProjection.?role ?? '') == 'Edge' && (routeProjection.?routingRevision ?? '') == configurationVersion && (routeProjection.?preprocessingEnabled ?? false) && length(filter(routeProjection.?routes ?? [], route => route.queue)) > 0"""


def sender_model(source):
    source = reliability.model(source)
    replace = models.replace_one
    source = replace(source, "var consuming = mode == 'worker' && binding.environment == stage",
                     f"var consuming = mode == 'worker' && binding.environment == stage && {ROUTE_GATE}")
    begin, end = source.index('var routeEnv ='), source.index('var destinations =')
    source = source[:begin] + ROUTE_ENV + """
var preprocessEnv = consuming ? [
  { name: 'Intelliman__Relay__PreprocessorDispatch__Enabled', value: 'true' }
  { name: 'Intelliman__Dapr__PreprocessorPublisherAppId', value: 'intelliman-preprocessor-test' }
  { name: 'Intelliman__Dapr__PreprocessorPublisherComponent', value: 'intelliman-preprocessor-test-bus' }
] : []

""" + source[end:]
    return replace(source, '            ...routeEnv\n', '            ...routeEnv\n            ...preprocessEnv\n')


def preprocessor_model(source):
    replace = models.replace_one
    # Reuse role names, permissions, tables and existing queue/cron model.
    source = replace(source, "@description('Private exact route projection, profile and provider environment settings. Do not include the credential or another role.')\nparam privateSettings object = {}",
                     """@description('Exact shared canonical Edge route snapshot; no provider secrets or physical group addresses.')
param routeProjection object = {}
param configurationVersion string = ''
@secure()
@description('Private typed provider settings and profiles, only this role.')
param profileProjection object = {}
""")
    source = replace(source, "var component = '${appId}-bus'\n", """var component = '${appId}-bus'
var consuming = enableWorker && """ + ROUTE_GATE + """ && (profileProjection.?provider ?? '') == 'OpenAI' && !empty(profileProjection.?endpoint ?? '') && !empty(profileProjection.?model ?? '') && !empty(profileProjection.?profiles ?? []) && !empty(providerKey)
""" + ROUTE_ENV + """
var profileEnv = flatten(map(profileProjection.?profiles ?? [], profile => concat([
  { name: 'Intelliman__Preprocessing__Profiles__${profile.id}__Version', value: profile.version }
  { name: 'Intelliman__Preprocessing__Profiles__${profile.id}__Instructions', value: profile.instructions }
  { name: 'Intelliman__Preprocessing__Profiles__${profile.id}__MaximumTextLength', value: string(profile.maximumTextLength) }
], map(range(0, length(profile.requiredVerbatim)), index => {
  name: 'Intelliman__Preprocessing__Profiles__${profile.id}__RequiredVerbatim__${index}'
  value: profile.requiredVerbatim[index]
}))))
""")
    source = replace(source, "      {\n        name: 'maxActiveMessages'", """      {
        name: 'allowedTopics'
        value: 'preprocesspostcommand,dispatchpostcommand'
      }
      {
        name: 'publishingScopes'
        value: '${appId}=dispatchpostcommand'
      }
      {
        name: 'subscriptionScopes'
        value: '${appId}=preprocesspostcommand'
      }
      {
        name: 'maxActiveMessages'""")
    source = replace(source, "      activeRevisionsMode: 'Single'\n", "      activeRevisionsMode: 'Single'\n      ingress: null\n")
    source = replace(source, 'enabled: enableWorker', 'enabled: consuming')
    source = replace(source, 'secrets: enableWorker ?', 'secrets: consuming ?')
    source = replace(source, "value: enableWorker ? 'true' : 'false'", "value: string(consuming)")
    source = replace(source, '], enableWorker ? concat(privateSettings.?environment ?? [], [', """], consuming ? concat(routeEnv, profileEnv, [
            { name: 'Intelliman__RoutingRevision', value: configurationVersion }
            { name: 'Intelliman__Dapr__PublisherAppId', value: 'intelliman-edge-test' }
            { name: 'Intelliman__Dapr__PublisherComponent', value: 'intelliman-edge-queues' }
            { name: 'Intelliman__Preprocessing__Provider', value: profileProjection.provider }
            { name: 'Intelliman__Preprocessing__Endpoint', value: profileProjection.endpoint }
            { name: 'Intelliman__Preprocessing__Model', value: profileProjection.model }""")
    return replace(source, 'rules: enableWorker ?', 'rules: consuming ?')


def materialize(output):
    path = Path(output)
    path.mkdir(mode=0o700, parents=True, exist_ok=False)
    (path / SENDER_MODEL).write_text(sender_model((models.ROOT / 'CatalogWorkerProd.bicep').read_text()))
    (path / PREPROCESS_MODEL).write_text(preprocessor_model((models.ROOT / 'PreprocessorTest.bicep').read_text()))
    shutil.copyfile(models.ROOT / reliability.SCALE, path / reliability.SCALE)
    (path / 'catalog-worker-bundle.cjs').write_text(reliability.bundler.bundle('./catalog-worker-runtime.cjs'))


def parameters(binding, edge_config, private_config, digest, keys, enable_worker=False, provider_key=None, target_retry=None):
    CHECK(type(enable_worker) is bool, 'explicit worker selection')
    selected, _ = catalog.binding(binding, 'TEST')
    revision, route_projection = mixed_routes(edge_config, selected)
    profile_projection = profiles(private_config, route_projection)
    CHECK(not enable_worker or isinstance(provider_key, str) and bool(provider_key.strip()),
          'active Preprocessor requires protected credential')
    CHECK(provider_key is None or isinstance(provider_key, str) and 0 < len(provider_key) <= 4096
          and provider_key == provider_key.strip() and all(ord(c) >= 32 for c in provider_key),
          'provider credential shape')
    # Keep only exact eventual configured destinations used by these routes.
    # The canonical projection already preserves ordering per route; derive
    # one deduplicated binding from the catalog without a separate alias list.
    targets = {t['groupAlias'] for route in route_projection['routes'] for t in route['targets']}
    selected = {**selected, 'destinationGroups': {
        alias: group for alias, group in selected['destinationGroups'].items() if alias in targets}}
    sender = catalog.parameters(selected, revision, digest, 'standby', keys, 'TEST')
    CHECK(provider_key is None or provider_key not in keys.values(), 'independent provider credential')
    sender['parameters']['mode']['value'] = 'worker' if enable_worker else 'standby'
    sender['parameters']['routeProjection'] = {'value': route_projection}
    sender['parameters'].update(reliability.retry_parameters(target_retry, enable_worker))
    preprocessor = {'$schema': sender['$schema'], 'contentVersion': '1.0.0.0',
                    'parameters': {key: {'value': value} for key, value in {
        'serverImage': 'docker.io/niobiumnz/intelliman@sha256:' + digest,
        'enableWorker': enable_worker, 'configurationVersion': revision,
        'routeProjection': route_projection, 'profileProjection': profile_projection,
        # Never write a credential into standby output, even if supplied.
        'providerKey': provider_key if enable_worker else ''
    }.items()}}
    return sender, preprocessor


def check_compiled(sender_path, preprocessor_path):
    """Verify the compiled private role projections without ARM or provider access."""
    with Path(sender_path).open() as stream:
        sender = json.load(stream)
    with Path(preprocessor_path).open() as stream:
        pre = json.load(stream)
    sp, pp = sender['parameters'], pre['parameters']
    sv, pv = sender['variables'], pre['variables']
    CHECK(sp['mode']['defaultValue'] == 'standby' and pp['enableWorker']['defaultValue'] is False,
          'both worker modes explicitly inert by default')
    CHECK(sp['binding']['type'] == sp['routeProjection']['type'] == pp['routeProjection']['type']
          == pp['profileProjection']['type'] == 'secureObject'
          and pp['providerKey']['type'] == 'securestring' and pp['providerKey']['defaultValue'] == '',
          'protected route, profile and provider inputs')
    CHECK('providerKey' not in sp and 'profileProjection' not in sp
          and 'binding' not in pp and 'guardKey' not in pp and 'operatorKey' not in pp,
          'separate role input ownership')
    CHECK(sv['senderName'] == reliability.APP and sv['stage'] == 'TEST'
          and pv['appId'] == PREPROCESS_APP, 'exact independent TEST apps')
    CHECK(sv['routeEnv'] == pv['routeEnv']
          and all(part in sv['routeEnv'] for part in ('__NextHop__Queue', QUEUE,
                '__Preprocess__ProfileId', '__Preprocess__ProfileVersion', 'Preprocess__', 'NextHop__',
                'Destinations__{3}', "lambdaVariables('route').targets",
                "lambdaVariables('route').scoped", "lambdaVariables('route').explicit")),
          'identical typed, ordered route projection')
    for expression in (sv['consuming'], pv['consuming']):
        CHECK(all(x in expression for x in ("'environment'", "'TEST'", "'role'", "'Edge'", "'routingRevision'",
              "'preprocessingEnabled'", "lambdaVariables('route').queue")), 'common TEST route consumption guard')
    CHECK("parameters('providerKey')" in pv['consuming'] and "'OpenAI'" in pv['consuming'], 'provider guard')
    CHECK(sv['preprocessEnv'].startswith("[if(variables('consuming'),") and
          all(x in sv['preprocessEnv'] for x in ('__PreprocessorDispatch__Enabled',
                 '__PreprocessorPublisherAppId', PREPROCESS_APP, '__PreprocessorPublisherComponent', PREPROCESS_BUS)),
          'mode-gated exact Preprocessor publisher')
    sender_app = next(r for r in sender['resources'] if r['type'] == 'Microsoft.App/containerApps')
    pre_app = next(r for r in pre['resources'] if r['type'] == 'Microsoft.App/containerApps')
    component = next(r for r in pre['resources'] if r['type'] == 'Microsoft.App/managedEnvironments/daprComponents')
    sender_env = sender_app['properties']['template']['containers'][0]['env']
    pre_env = pre_app['properties']['template']['containers'][0]['env']
    reliability.check_retry_compiled(sender, sender_env)
    CHECK(not any(name in pp for name, _, _, _, _ in reliability.TARGET_RETRY)
          and 'targetRetryEnv' not in pre_env, 'retry config belongs to Dispatcher only')
    CHECK("variables('routeEnv')" in sender_env and "variables('preprocessEnv')" in sender_env
          and '__RecoveryPublisherAppId' in sender_env and 'intelliman-edge-queues' in sender_env
          and 'OPENAI_API_KEY' not in sender_env and 'profileProjection' not in sender_env,
          'Dispatcher retains Edge and recovery authority without provider settings')
    CHECK("variables('routeEnv')" in pre_env and "variables('profileEnv')" in pre_env
          and "'Intelliman__Role', 'value', 'Preprocessor'" in pre_env
          and "'Intelliman__Dapr__PublisherAppId', 'value', 'intelliman-edge-test'" in pre_env
          and "'Intelliman__Dapr__PublisherComponent', 'value', 'intelliman-edge-queues'" in pre_env
          and "'OPENAI_API_KEY', 'secretRef', 'preprocess-provider-key'" in pre_env
          and 'WHATSAPP_' not in pre_env and 'CatalogAccountFingerprint' not in pre_env and '__Destinations__' not in pre_env,
          'Preprocessor owns provider credential but no sender/account configuration')
    template=pre_app['properties']['template']
    CHECK(len(template['containers'])==1 and not template.get('volumes')
          and pre_app['properties']['configuration'].get('ingress') is None
          and pre_app['properties']['configuration']['dapr']['enabled']=="[variables('consuming')]",
          'separate private Preprocessor host')
    scale=template['scale']
    CHECK(scale['minReplicas']==0 and scale['maxReplicas']==1
          and scale['rules'].startswith("[if(variables('consuming'),")
          and "createArray())]" in scale['rules']
          and QUEUE in scale['rules'] and 'preprocess-recovery' in scale['rules'],
          'inert standby, exact input queue and recovery scale')
    CHECK(component['properties']['scopes']==["[variables('appId')]"], 'owned Dapr component')
    metadata={v['name']:v['value'] for v in component['properties']['metadata']}
    CHECK(metadata['allowedTopics']==QUEUE+','+DISPATCH
          and metadata['publishingScopes']=="[format('{0}=dispatchpostcommand', variables('appId'))]"
          and metadata['subscriptionScopes']=="[format('{0}=preprocesspostcommand', variables('appId'))]"
          and metadata['disableEntityManagement']=='true', 'exact directional queue scopes')
    CHECK(len(sender['resources'])==2 and len(pre['resources'])==14, 'unchanged template resource counts')

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    material = commands.add_parser('materialize')
    material.add_argument('output', type=Path)
    verify = commands.add_parser('check-compiled')
    verify.add_argument('sender', type=Path)
    verify.add_argument('preprocessor', type=Path)
    params = commands.add_parser('parameters')
    for name in ('binding', 'edge_settings', 'private_profiles'):
        params.add_argument(name, type=Path)
    params.add_argument('--digest', required=True)
    params.add_argument('--keys', type=Path, required=True)
    params.add_argument('--provider-key-file', type=Path)
    params.add_argument('--enable-worker', action='store_true')
    reliability.add_retry_arguments(params)
    params.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == 'materialize':
            materialize(args.output)
        elif args.command == 'check-compiled':
            check_compiled(args.sender,args.preprocessor)
            print('PASS - compiled separate TEST roles and exact shared route projection. No deployment requested.')
            return 0
        else:
            provider_key = None
            if args.provider_key_file:
                data = catalog.read(args.provider_key_file)
                CHECK(isinstance(data, dict) and set(data) == {'providerKey'}, 'separate private provider key file')
                provider_key = data['providerKey']
            sender, preprocessor = parameters(catalog.read(args.binding), catalog.read(args.edge_settings),
                                           catalog.read(args.private_profiles), args.digest, catalog.read(args.keys),
                                           args.enable_worker, provider_key, reliability.retry_arguments(args))
            args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
            catalog.create(args.output / 'dispatcher.parameters.json', sender)
            catalog.create(args.output / 'preprocessor.parameters.json', preprocessor)
            values=sender['parameters']
            catalog.create(args.output / 'edge-references.json',
                           catalog.references(values['binding']['value'],values['configurationVersion']['value'],'TEST'))
        print('Private TEST preprocessing models/parameters prepared offline. No deployment requested.')
        return 0
    except (ValueError, KeyError, TypeError, OSError, AttributeError, RecursionError):
        print('Invalid or unavailable TEST preprocessing inputs. No deployment requested.', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
