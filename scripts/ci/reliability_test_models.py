"""Offline #23 TEST named-sender recovery projection. Never deploy or start a worker."""
import argparse
import json
from pathlib import Path
import shutil
import sys

import bundle_catalog_runtime as bundler
import catalog_test_models as models
import catalog_worker_inputs as catalog

APP = 'intelliman-sender-test'
BUS = 'intelliman-sender-test-bus'
MODEL = 'CatalogReliabilityTest.bicep'
SCALE = 'PublicationRecoveryTestScale.bicep'
# Common operator inputs for the opt-in Dispatcher, matching TargetRetryPolicy.
TARGET_RETRY = (
    ('targetMaximumAttemptsPerOperation', 'MaximumAttemptsPerOperation', 'target-max-attempts', 3, 10),
    ('targetInitialRetryBackoffSeconds', 'InitialRetryBackoffSeconds', 'target-initial-backoff-seconds', 30, 300),
    ('targetMaximumRetryBackoffSeconds', 'MaximumRetryBackoffSeconds', 'target-max-backoff-seconds', 300, 300),
)


def add_retry_arguments(parser):
    for _, _, flag, default, limit in TARGET_RETRY:
        parser.add_argument('--' + flag, type=int, metavar='N',
                            help=f'Durable Dispatcher only (1–{limit}, default {default})')


def retry_arguments(args):
    return tuple(getattr(args, flag.replace('-', '_')) for _, _, flag, _, _ in TARGET_RETRY)


def retry_parameters(values, consuming):
    # No extra output parameters for the ordinary standby or default worker.
    if values is None or values == (None, None, None):
        return {}
    check = catalog.checks.require
    check(consuming and isinstance(values, tuple) and len(values) == len(TARGET_RETRY),
          'target retry policy belongs to consuming TEST Dispatcher only')
    effective = tuple(default if value is None else value
                      for value, (_, _, _, default, _) in zip(values, TARGET_RETRY))
    check(all(type(value) is int and 1 <= value <= limit
              for value, (_, _, _, _, limit) in zip(effective, TARGET_RETRY))
          and effective[2] >= effective[1], 'bounded target retry policy')
    return {name: {'value': value} for (name, _, _, _, _), value in zip(TARGET_RETRY, effective)}


def model(source):
    """Derive a distinct TEST sender from the actual named-slot catalog model."""
    replace = models.replace_one
    source = replace(source, '// #17/18: replace only the stopped PROD dispatcher using a private catalog binding.\n'
                             '// The binding is exported by the selected PROD account in the operator UI.',
                     '// #23: existing TEST sender only, with a validated current canonical route snapshot.')
    source = replace(source, "@allowed(['standby', 'operator', 'worker'])", "@allowed(['standby', 'worker'])")
    source = replace(source, "param binding object", "param binding object\n@secure()\nparam routeProjection object")
    source = replace(source, "var stage = 'PROD'", "var stage = 'TEST'")
    source = replace(source, "var senderName = 'intelliman-sender-${suffix}'", f"var senderName = '{APP}'")
    source = replace(source, "name: 'onboarding-sender-prod'", "name: 'onboarding-sender-test'")
    source = replace(source, "name: '${senderName}-bus'", f"name: '{BUS}'")
    # Even a crossed raw binding passed directly to ARM cannot wake the supervisor.
    source = replace(source, "var consuming = mode == 'worker'", "var consuming = mode == 'worker' && binding.environment == stage && targetMaximumRetryBackoffSeconds >= targetInitialRetryBackoffSeconds")
    retry_params = ''.join(f'\n@minValue(1)\n@maxValue({limit})\nparam {name} int = {default}'
                           for name, _, _, default, limit in TARGET_RETRY)
    source = replace(source, 'param routeProjection object', 'param routeProjection object' + retry_params)
    # Construct only route configuration paths: input cannot supply arbitrary environment-variable names.
    source = replace(source, "var destinations = [for (alias, index) in destinationAliases: {", """module recoveryScale 'PublicationRecoveryTestScale.bicep' = {
  name: '${senderName}-recovery-scale'
  params: {
    mode: consuming ? 'consume' : 'standby'
    recoveryEnabled: consuming
  }
}

// Preserve the Edge's exact ordered destination-reference shape, including
// legacy unscoped commands. Adding an account to those commands changes identity.
var routeEnv = flatten(map(routeProjection.routes, route => concat([
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__SourceId'
    value: route.sourceId
  }
], route.explicit ? [
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__NextHop__Kind'
    value: 'Destination'
  }
] : [], flatten(map(range(0, length(route.targets)), index => route.scoped ? [
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__NextHop__Destinations__${index}__AccountAlias'
    value: route.targets[index].accountAlias
  }
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__NextHop__Destinations__${index}__GroupAlias'
    value: route.targets[index].groupAlias
  }
] : [
  {
    name: 'Intelliman__Routes__${route.kind}__${route.routeId}__${route.explicit ? 'NextHop__' : ''}Destinations__${index}'
    value: route.targets[index].groupAlias
  }
])))))

var destinations = [for (alias, index) in destinationAliases: {""")
    retry_env = 'var targetRetryEnv = consuming ? [\n' + ''.join(
        f"  {{ name: 'Intelliman__Relay__DurableDispatch__{field}', value: string({name}) }}\n"
        for name, field, _, _, _ in TARGET_RETRY) + '] : []\n\n'
    source = replace(source, 'var routeEnv =', retry_env + 'var routeEnv =')
    scale_start = source.index('      scale: {')
    scale_end = source.index('      volumes: [', scale_start)
    source = source[:scale_start] + '      scale: recoveryScale.outputs.scale\n' + source[scale_end:]
    source = replace(source, "            { name: 'Intelliman__Relay__Enabled', value: 'true' }", """            { name: 'Intelliman__Relay__Enabled', value: string(consuming) }
            { name: 'Intelliman__Relay__PublicationRecovery__Enabled', value: string(consuming) }
            { name: 'Intelliman__Relay__DurableDispatch__Enabled', value: string(consuming) }""")
    source = replace(source, "            { name: 'Intelliman__Storage__Media', value: storage.properties.primaryEndpoints.blob }",
                     """            { name: 'Intelliman__Storage__Media', value: storage.properties.primaryEndpoints.blob }
            { name: 'Intelliman__Storage__ApplicationState', value: storage.properties.primaryEndpoints.table }""")
    source = replace(source, "            { name: 'Intelliman__WhatsApp__Catalog__Enabled', value: 'true' }",
                     """            { name: 'Intelliman__WhatsApp__Catalog__Enabled', value: string(consuming) }
            { name: 'Intelliman__WhatsApp__CatalogAccountFingerprint', secretRef: 'catalog-account-fingerprint' }""")
    source = replace(source, "string(mode != 'standby')", "string(consuming)")
    source = replace(source, "            { name: 'Intelliman__Dapr__PubSubName', value: component.name }",
                     """            { name: 'Intelliman__Dapr__PubSubName', value: component.name }
            { name: 'Intelliman__Dapr__RecoveryPublisherAppId', value: senderName }""")
    source = replace(source, "            ...destinations", "            ...targetRetryEnv\n            ...routeEnv\n            ...destinations")
    source = replace(source, "{ name: 'INTELLIMAN_SENDER_MODE', value: mode }",
                     "{ name: 'INTELLIMAN_SENDER_MODE', value: consuming ? 'worker' : 'standby' }")
    # Scale wiring now owns these two literals; no duplicate rule definition here.
    source = replace(source, "var bus = 'intelliman-sb-${suffix}'\n", "")
    source = replace(source, "var queue = 'dispatchpostcommand'\n", "")
    return source


def materialize(output):
    path = Path(output)
    path.mkdir(mode=0o700, parents=True, exist_ok=False)
    (path / MODEL).write_text(model((models.ROOT / 'CatalogWorkerProd.bicep').read_text()))
    shutil.copyfile(models.ROOT / SCALE, path / SCALE)
    (path / 'catalog-worker-bundle.cjs').write_text(bundler.bundle('./catalog-worker-runtime.cjs'))


def check_compiled(path):
    """Inspect pinned Bicep's compiled ARM, including the real nested scale template."""
    with Path(path).open() as stream:
        compiled = json.load(stream)
    check = catalog.checks.require
    params = compiled['parameters']
    check(params['mode'] == {'type': 'string', 'defaultValue': 'standby',
                              'allowedValues': ['standby', 'worker']}, 'standby mode')
    check(params['binding']['type'] == params['routeProjection']['type'] == 'secureObject',
          'private route and binding')
    variables = compiled['variables']
    check(variables['stage'] == 'TEST' and variables['senderName'] == APP, 'existing TEST app')
    check(variables['consuming'] == "[and(and(equals(parameters('mode'), 'worker'), "
          "equals(parameters('binding').environment, variables('stage'))), greaterOrEquals(parameters('targetMaximumRetryBackoffSeconds'), parameters('targetInitialRetryBackoffSeconds')))]", 'TEST consumption guard')
    app, scale = compiled['resources']
    check(app['type'] == 'Microsoft.App/containerApps' and
          scale['type'] == 'Microsoft.Resources/deployments', 'only existing app and output-only scale module')
    config = app['properties']['configuration']
    template = app['properties']['template']
    check(app['name'] == "[variables('senderName')]" and config['ingress'] is None and
          config['activeRevisionsMode'] == 'Single' and config['dapr'] ==
          "[if(variables('consuming'), createObject('enabled', true(), 'appId', variables('senderName'), "
          "'appPort', 8080, 'appProtocol', 'http'), null())]", 'private exact Dapr host')
    check("format('intelliman-dispatcher-{0}-identity', variables('suffix'))" in str(app['identity']),
          'existing Dispatcher identity')
    check(template['volumes'] == [{'name': 'sender', 'storageType': 'AzureFile',
                                   'storageName': 'onboarding-sender-test'}], 'existing TEST auth share')
    check(template['scale'] ==
          "[reference(resourceId('Microsoft.Resources/deployments', format('{0}-recovery-scale', "
          "variables('senderName'))), '2025-04-01').outputs.scale.value]", 'consumed scale output')
    nested = scale['properties']['template']
    inputs = scale['properties']['parameters']
    check(inputs == {'mode': "[if(variables('consuming'), createObject('value', 'consume'), "
                      "createObject('value', 'standby'))]",
                     'recoveryEnabled': {'value': "[variables('consuming')]"}}, 'scale mode pair')
    check(nested['resources'] == [], 'scale module has no provider resources')
    check(nested['variables']['queueRule'] == {'name': 'queue', 'custom': {'type': 'azure-servicebus',
          'identity': "[resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', "
                      "'intelliman-dispatcher-test-identity')]",
          'metadata': {'namespace': 'intelliman-sb-test', 'queueName': 'dispatchpostcommand', 'messageCount': '1'}}},
          'exact existing queue rule')
    check(nested['variables']['cronRule'] == {'name': 'publication-recovery', 'custom': {'type': 'cron',
          'metadata': {'timezone': 'Etc/UTC', 'start': '0 * * * *', 'end': '15 * * * *', 'desiredReplicas': '1'}}},
          'existing bounded cron projection')
    check(nested['outputs']['scale']['value'] == {'minReplicas': 0, 'maxReplicas': 1,
          'rules': "[if(equals(parameters('mode'), 'consume'), concat(createArray(variables('queueRule')), "
                   "if(parameters('recoveryEnabled'), createArray(variables('cronRule')), createArray())), "
                   "createArray())]"}, 'inert standby and bounded worker scaling')
    server, supervisor = template['containers']
    check(server['name'] == 'dispatcher' and supervisor['name'] == 'supervisor', 'catalog worker composition')
    env = server['env']
    check_retry_compiled(compiled, env)
    for flag in ('Relay__Enabled', 'Relay__PublicationRecovery__Enabled', 'Relay__DurableDispatch__Enabled',
                 'WhatsApp__Runtime__Enabled', 'Dispatch__Enabled'):
        check(f"createObject('name', 'Intelliman__{flag}', 'value', string(variables('consuming')))" in env,
              'mode-gated runtime flag')
    for item in (
        "'Intelliman__RoutingRevision', 'value', parameters('configurationVersion')",
        "'Intelliman__WhatsApp__AccountAlias', 'value', parameters('binding').accountAlias",
        "'Intelliman__WhatsApp__CatalogAccountFingerprint', 'secretRef', 'catalog-account-fingerprint'",
        "'Intelliman__Dapr__PubSubName', 'value', 'intelliman-sender-test-bus'",
        "'Intelliman__Dapr__RecoveryPublisherAppId', 'value', variables('senderName')",
        "'Intelliman__Dapr__PublisherAppId', 'value', format('intelliman-edge-{0}', variables('suffix'))",
        "'Intelliman__Dapr__PublisherComponent', 'value', 'intelliman-edge-queues'",
        "'Intelliman__Storage__ApplicationState', 'value', reference(resourceId('Microsoft.Storage/storageAccounts', "
        "format('intellimanstd{0}', variables('suffix'))), '2024-01-01').primaryEndpoints.table",
        "variables('routeEnv')", "variables('destinations')",
    ):
        check(item in env, 'exact route, account, storage and Dapr contract')
    check({'name': 'INTELLIMAN_SENDER_MODE', 'value': "[if(variables('consuming'), 'worker', 'standby')]"}
          in supervisor['env'], 'inert supervisor mode')
    check(not any(flag in env for flag in ('__PreprocessorDispatch__', '__HistoryRecovery__', '__RecoveryControl__',
                                           '__SessionNotices__', '__LegacyCatalog__')), 'no optional runtime flags')
    route_env = variables['routeEnv']
    check(all(part in route_env for part in ("parameters('routeProjection').routes",
          '__SourceId', '__NextHop__Kind', '__NextHop__Destinations__{2}__AccountAlias',
          '__NextHop__Destinations__{2}__GroupAlias', "lambdaVariables('route').targets",
          "lambdaVariables('route').explicit", "lambdaVariables('route').scoped")), 'ordered typed route names')


def check_retry_compiled(compiled, env):
    check = catalog.checks.require
    for name, _, _, default, limit in TARGET_RETRY:
        check(compiled['parameters'][name] == {'type': 'int', 'defaultValue': default,
                                              'minValue': 1, 'maxValue': limit}, 'bounded typed retry input')
    expected = "[if(variables('consuming'), createArray(" + ', '.join(
        f"createObject('name', 'Intelliman__Relay__DurableDispatch__{field}', 'value', string(parameters('{name}')))"
        for name, field, _, _, _ in TARGET_RETRY) + "), createArray())]"
    check(compiled['variables']['targetRetryEnv'] == expected and env.count("variables('targetRetryEnv')") == 1,
          'retry policy emitted only by consuming durable Dispatcher')
    check("greaterOrEquals(parameters('targetMaximumRetryBackoffSeconds'), parameters('targetInitialRetryBackoffSeconds'))"
          in compiled['variables']['consuming'], 'invalid raw retry pair cannot activate Dispatcher')


def folded(value):
    """Case-insensitive .NET configuration paths, without ambiguous flattened segments."""
    catalog.checks.require(isinstance(value, dict), 'configuration object')
    result = {}
    for key, item in value.items():
        catalog.checks.require(isinstance(key, str) and key.isascii() and ':' not in key and '__' not in key
                               and key.lower() not in result, 'ambiguous configuration path')
        result[key.lower()] = item
    return result


def route_projection(edge_config, selected):
    checks = catalog.checks
    root = folded(folded(edge_config)['intelliman'])
    checks.require(root.get('environment') == 'TEST' and root.get('role') == 'Edge'
                   and root.get('pipelinemode') == 'Direct', 'current TEST Direct Edge settings')
    # Alias transition is supported, but only one authoritative revision is supplied.
    revisions = [root[key] for key in ('routingrevision', 'configurationversion') if key in root]
    checks.require(len(revisions) == 1, 'one routing revision')
    revision = checks.check_revision(revisions[0])
    switches = [folded(root[key]).get('enabled') for key in ('relay', 'direct') if key in root]
    checks.require(bool(switches) and all(flag is True for flag in switches), 'enabled Direct Edge')
    storage = folded(root['storage'])
    for kind, service in (('applicationstate', 'table'), ('media', 'blob')):
        endpoint = f'https://intellimanstdtest.{service}.core.windows.net'
        checks.require(storage.get(kind) in (endpoint, endpoint + '/'), 'TEST storage endpoint')
    checks.require(folded(root['dapr']).get('pubsubname') == 'intelliman-edge-queues', 'TEST Edge queue component')
    routes = folded(root['routes'])
    watchers = folded(root['watchers'])
    kinds = {'whatsapp': 'WhatsApp', 'facebookpage': 'FacebookPage'}
    checks.require(set(routes) <= kinds.keys() and set(watchers) <= kinds.keys() and routes, 'route providers')
    enabled = set()
    for kind, watcher in watchers.items():
        flag = folded(watcher).get('enabled')
        checks.require(type(flag) is bool, 'explicit watcher state')
        if flag:
            enabled.add(kind)
    checks.require(set(routes) == enabled, 'routes must match enabled Edge watchers')
    result, route_names = [], set()
    for kind, configured in routes.items():
        folded(configured)
        checks.check_aliases(list(configured))
        sources = folded(folded(watchers[kind])['sources'])
        source_names = list(folded(watchers[kind])['sources'])
        checks.check_aliases(source_names)
        checks.require(bool(sources), 'configured Edge sources')
        used = set()
        for route_id, raw in configured.items():
            route = folded(raw)
            checks.require(route_id.lower() not in route_names and
                           set(route) in ({'sourceid', 'destinations'}, {'sourceid', 'nexthop'}), 'unique direct route shape')
            source = route['sourceid']
            checks.require(isinstance(source, str) and source in source_names and source not in used, 'one route per source')
            explicit = 'nexthop' in route
            if explicit:
                hop = folded(route['nexthop'])
                checks.require(set(hop) == {'kind', 'destinations'} and hop['kind'] == 'Destination', 'Destination next hop only')
                targets = hop['destinations']
            else:
                targets = route['destinations']
            checks.require(isinstance(targets, list) and bool(targets), 'ordered destination references')
            scoped = isinstance(targets[0], dict)
            checks.require(not scoped or explicit, 'scoped targets require explicit Destination')
            groups = []
            normalized = []
            for target in targets:
                if scoped:
                    target = folded(target)
                    checks.require(set(target) == {'groupalias', 'accountalias'} and
                                   target['accountalias'] == selected['accountAlias'], 'selected sender only')
                    group = target['groupalias']
                else:
                    group = target
                checks.require(isinstance(group, str) and group in selected['destinationGroups'], 'known selected group alias')
                groups.append(group)
                normalized.append({'groupAlias': group, 'accountAlias': selected['accountAlias'] if scoped else ''})
            checks.check_aliases(groups)
            result.append({'kind': kinds[kind], 'routeId': route_id, 'sourceId': source, 'explicit': explicit,
                           'scoped': scoped, 'targets': normalized})
            used.add(source)
            route_names.add(route_id.lower())
        checks.require(used == set(source_names), 'every configured source needs its route')
    return revision, {'routes': result}


def parameters(binding, edge_config, digest, keys, mode='standby', target_retry=None):
    selected, _ = catalog.binding(binding, 'TEST')
    catalog.checks.require(mode in ('standby', 'worker'), 'TEST reliability mode')
    revision, projection = route_projection(edge_config, selected)
    # Keep the legacy TEST no-send helper's mode contract intact. Reuse its exact
    # selected binding/revision/release/credential checks with the inert mode,
    # and only here select the separate reliability template's worker mode.
    output = catalog.parameters(selected, revision, digest, 'standby', keys, 'TEST')
    output['parameters']['mode']['value'] = mode
    output['parameters']['routeProjection'] = {'value': projection}
    output['parameters'].update(retry_parameters(target_retry, mode == 'worker'))
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    material = commands.add_parser('materialize')
    material.add_argument('output', type=Path)
    verify = commands.add_parser('check-compiled')
    verify.add_argument('model', type=Path)
    params = commands.add_parser('parameters')
    params.add_argument('binding', type=Path)
    params.add_argument('edge_settings', type=Path)
    params.add_argument('--digest', required=True)
    params.add_argument('--keys', type=Path, required=True)
    params.add_argument('--mode', choices=('standby', 'worker'), default='standby')
    add_retry_arguments(params)
    params.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == 'materialize':
            materialize(args.output)
        elif args.command == 'check-compiled':
            check_compiled(args.model)
            print('PASS - distinct compiled TEST reliability model; no deployment requested.')
            return 0
        else:
            output = parameters(catalog.read(args.binding), catalog.read(args.edge_settings),
                                args.digest, catalog.read(args.keys), args.mode, retry_arguments(args))
            catalog.create(args.output, output)
        print('Private TEST reliability model/parameters prepared offline. No deployment requested.')
        return 0
    except (ValueError, KeyError, TypeError, OSError, AttributeError, RecursionError):
        print('Invalid or unavailable TEST reliability inputs. No deployment requested.', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
