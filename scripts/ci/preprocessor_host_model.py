"""Pure shared Preprocessor context and compiled authority checks.

Explicit same-environment protected configuration supplies physical names.
This validates the offline model, not real Azure ownership, a deployment
request or provider authorization. No credential or live resource access.
"""
from copy import deepcopy
import json
from pathlib import Path
import re

import catalog_worker_inputs as catalog

SOURCE = 'PreprocessorHost.bicep'
EXACT_CONTRACT = Path(__file__).with_name('preprocessor-host-compiled-contract.json')
QUEUE = 'preprocesspostcommand'
DISPATCH = 'dispatchpostcommand'
CHECK = catalog.checks.require
IDENTITIES = ('edgeStorageIdentityName', 'edgePublisherIdentityName',
              'dispatcherIdentityName', 'preprocessorIdentityName')
CONTEXT_NAMES = {'deploymentLocation', 'preprocessorAppName', 'hostingEnvironmentName', *IDENTITIES,
                 'storageAccountName', 'serviceBusNamespaceName', 'edgePublisherAppName', 'edgePublisherComponentName'}


def host_context(stage, names):
    """Validate the common model's owning deployment context, not a stage-derived naming guess."""
    CHECK(stage in ('TEST', 'PROD') and isinstance(names, dict) and set(names) == CONTEXT_NAMES,
          'explicit owning Preprocessor context')
    patterns = {
        'deploymentLocation': r'[a-z0-9]{1,32}',
        'storageAccountName': r'[a-z0-9]{3,24}',
        # Keep the same namespace grammar as ConfiguredDeadLetterCustody.
        'serviceBusNamespaceName': r'[a-z][a-z0-9-]{4,48}[a-z0-9]',
        **{name: r'[a-z0-9][a-z0-9-]{1,126}[a-z0-9]' for name in IDENTITIES},
        'preprocessorAppName': r'[a-z][a-z0-9-]{0,30}[a-z0-9]',
        'edgePublisherAppName': r'[a-z][a-z0-9-]{0,30}[a-z0-9]',
        'edgePublisherComponentName': r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',
    }
    CHECK(all(isinstance(value, str) and re.fullmatch(patterns.get(name, r'[a-z0-9][a-z0-9-]{0,126}[a-z0-9]'), value)
              for name, value in names.items()), 'bounded configured physical names')
    identities = [names[key] for key in IDENTITIES]
    CHECK(len(set(identities)) == 4 and names['preprocessorAppName'] != names['edgePublisherAppName']
          and names['preprocessorAppName'] + '-bus' != names['edgePublisherComponentName'],
          'independent scoped role identities and publisher pairs')
    return {'deploymentStage': stage, **names}


def compiled_contract(model):
    """Complete pinned compiler projection; omit only the generated hash.

    The stored model contains unbound public ARM expressions, no actual
    parameter values, secrets, live resource data or deployment approval.
    """
    value = deepcopy(model)
    generator = value.get('metadata', {}).get('_generator', {})
    CHECK(isinstance(generator.get('templateHash'), str), 'pinned compiled model hash metadata')
    generator.pop('templateHash')
    # Keep all other top-level fields, metadata, generator name/version,
    # parameter types/defaults, variables, resource properties, and outputs.
    return value


def canonical(value):
    # Python equality alone conflates booleans and integers.
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def check_common_preprocessor_model(pre):
    """Independently check the full compiled authority projection and role invariants."""
    expected = json.loads(EXACT_CONTRACT.read_text(encoding='utf-8'))
    CHECK(canonical(compiled_contract(pre)) == canonical(expected),
          'exact compiled common Preprocessor contract differs; review intended source and model changes')
    pp, pv = pre['parameters'], pre['variables']
    names = CONTEXT_NAMES | {"deploymentStage"}
    CHECK(set(pp) == names | {'provision','serverImage','enableWorker','providerKey','routeProjection',
                            'configurationVersion','profileProjection'}
          and pp['deploymentStage']['allowedValues'] == ['TEST','PROD']
          and all(pp[key]['type'] == 'string' and 'defaultValue' not in pp[key] for key in names)
          and pp['provision']['type'] == 'bool' and pp['provision']['defaultValue'] is False
          and pp['enableWorker']['defaultValue'] is False, 'explicit common context and separate default-off gates')
    bounds = {'serviceBusNamespaceName': (6, 50), 'storageAccountName': (3, 24),
              **{name: (3, 128) for name in IDENTITIES}}
    CHECK(all(canonical(pp[key]) == canonical({'type': 'string', 'minLength': low, 'maxLength': high})
              for key, (low, high) in bounds.items()), 'shared resource name bounds')
    CHECK(pv['appId'] == "[parameters('preprocessorAppName')]" and pv['stage'] == "[parameters('deploymentStage')]"
          and pv['location'] == "[parameters('deploymentLocation')]"
          and pv['component'] == "[format('{0}-bus', variables('appId'))]"
          and pv['identities'] == [f"[toLower(parameters('{key}'))]" for key in IDENTITIES],
          'physical role authority from explicit context only')

    def and_all(parts):
        expression=parts[0]
        for part in parts[1:]:
            expression=f'and({expression}, {part})'
        return '['+expression+']'

    admission=["parameters('provision')", "equals(length(union(variables('identities'), variables('identities'))), length(variables('identities')))",
        "not(contains(variables('identities'), ''))", "not(empty(variables('location')))", "not(empty(variables('appId')))",
        "not(empty(parameters('hostingEnvironmentName')))", "not(empty(parameters('storageAccountName')))",
        "not(empty(parameters('serviceBusNamespaceName')))", "not(empty(parameters('edgePublisherAppName')))",
        "not(empty(parameters('edgePublisherComponentName')))",
        "not(equals(toLower(variables('appId')), toLower(parameters('edgePublisherAppName'))))",
        "not(equals(toLower(variables('component')), toLower(parameters('edgePublisherComponentName'))))"]
    CHECK(pv['admitted'] == and_all(admission)
          and len(pre['resources']) == 14
          and all(row.get('condition') == "[variables('admitted')]" for row in pre['resources']),
          'every resource refuses default or crossed owning context')
    consuming=["variables('admitted')", "parameters('enableWorker')",
        "not(empty(parameters('configurationVersion')))",
        "equals(trim(parameters('configurationVersion')), parameters('configurationVersion'))",
        "lessOrEquals(length(parameters('configurationVersion')), 128)",
        "equals(coalesce(tryGet(parameters('routeProjection'), 'environment'), ''), variables('stage'))",
        "equals(coalesce(tryGet(parameters('routeProjection'), 'role'), ''), 'Edge')",
        "equals(coalesce(tryGet(parameters('routeProjection'), 'routingRevision'), ''), parameters('configurationVersion'))",
        "coalesce(tryGet(parameters('routeProjection'), 'preprocessingEnabled'), false())",
        "greater(length(filter(coalesce(tryGet(parameters('routeProjection'), 'routes'), createArray()), lambda('route', lambdaVariables('route').queue))), 0)",
        "equals(coalesce(tryGet(parameters('profileProjection'), 'provider'), ''), 'OpenAI')",
        "not(empty(coalesce(tryGet(parameters('profileProjection'), 'endpoint'), '')))",
        "not(empty(coalesce(tryGet(parameters('profileProjection'), 'model'), '')))",
        "not(empty(coalesce(tryGet(parameters('profileProjection'), 'profiles'), createArray())))",
        "not(empty(parameters('providerKey')))"]
    CHECK(pv['consuming']==and_all(consuming), 'same owner stage, exact route/profile and explicit consuming gate')
    role_ids={'tableReader':'76199698-9eea-4c19-bc75-cec21354c6b6',
              'tableWriter':'0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3',
              'blobWriter':'ba92f5b4-2d11-453d-a403-e96b0029c9fe',
              'send':'69a216fc-b8fb-44d8-bc22-1f3c2cd27a39',
              'receive':'4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0'}
    CHECK(all(pv[key]==f"[subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '{value}')]"
              for key,value in role_ids.items()), 'unchanged exact role definitions')
    def table(name):
        return f"[resourceId('Microsoft.Storage/storageAccounts/tableServices/tables', parameters('storageAccountName'), 'default', '{name}')]"
    def queue(name):
        return f"[resourceId('Microsoft.ServiceBus/namespaces/queues', parameters('serviceBusNamespaceName'), '{name}')]"
    blob="[resourceId('Microsoft.Storage/storageAccounts/blobServices/containers', parameters('storageAccountName'), 'default', 'intelliman-media')]"
    def grant(scope, identity, role):
        return (scope, f"[reference(resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', parameters('{identity}')), '2024-11-30').principalId]",
                f"[variables('{role}')]")
    expected={grant(table('PreprocessInputs'),'edgeStorageIdentityName','tableWriter'),
              grant(queue(QUEUE),'edgePublisherIdentityName','send'),
              grant(table('PreprocessInputs'),'preprocessorIdentityName','tableWriter'),
              grant(table('RewriteResults'),'preprocessorIdentityName','tableWriter'),
              grant(table('PublicationIntents'),'preprocessorIdentityName','tableWriter'),
              grant(blob,'preprocessorIdentityName','blobWriter'),
              grant(queue(QUEUE),'preprocessorIdentityName','receive'),
              grant(queue(DISPATCH),'preprocessorIdentityName','send'),
              grant(table('PreprocessInputs'),'dispatcherIdentityName','tableReader'),
              grant(table('RewriteResults'),'dispatcherIdentityName','tableReader')}
    roles=[row for row in pre['resources'] if row['type']=='Microsoft.Authorization/roleAssignments']
    # The provisioning gate belongs on the resource. The assignments themselves
    # must remain unconditional and bind the named principals directly.
    fields = {'principalType', 'principalId', 'roleDefinitionId'}
    CHECK(len(roles)==len(expected)
          and all(set(row['properties']) == fields and row['properties']['principalType']=='ServicePrincipal'
                  for row in roles)
          and {(row['scope'],row['properties']['principalId'],row['properties']['roleDefinitionId']) for row in roles}==expected,
          'only the ten exact existing resource-scoped role grants')
    tables=[row for row in pre['resources'] if row['type']=='Microsoft.Storage/storageAccounts/tableServices/tables']
    CHECK(len(tables)==2 and {row['name'] for row in tables}=={
        f"[format('{{0}}/{{1}}/{{2}}', parameters('storageAccountName'), 'default', '{name}')]"
        for name in ('PreprocessInputs','RewriteResults')}, 'only existing owning storage workflow tables')
    app=next(row for row in pre['resources'] if row['type']=='Microsoft.App/containerApps')
    CHECK(app['name']=="[variables('appId')]" and app['location']=="[variables('location')]"
          and app['identity']=={'type':'UserAssigned','userAssignedIdentities':{
              "[format('{0}', resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', parameters('preprocessorIdentityName')))]":{}}}
          and app['properties']['environmentId']=="[resourceId('Microsoft.App/managedEnvironments', parameters('hostingEnvironmentName'))]",
          'exact app and independent managed identity in owning environment')
    component=next(row for row in pre['resources'] if row['type']=='Microsoft.App/managedEnvironments/daprComponents')
    properties=component['properties']
    metadata={item['name']:item['value'] for item in properties['metadata']}
    CHECK(component['name']=="[format('{0}/{1}', parameters('hostingEnvironmentName'), variables('component'))]"
          and properties['componentType']=='pubsub.azure.servicebus.queues' and properties['version']=='v1'
          and properties['ignoreErrors'] is False and properties['scopes']==["[variables('appId')]"]
          and len(properties['metadata'])==len(metadata)==10 and metadata=={
            'namespaceName':"[format('{0}.servicebus.windows.net', parameters('serviceBusNamespaceName'))]",
            'azureClientId':"[reference(resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', parameters('preprocessorIdentityName')), '2024-11-30').clientId]",
            'disableEntityManagement':'true','allowedTopics':QUEUE+','+DISPATCH,
            'publishingScopes':"[format('{0}=dispatchpostcommand', variables('appId'))]",
            'subscriptionScopes':"[format('{0}=preprocesspostcommand', variables('appId'))]",
            'maxActiveMessages':'1','maxConcurrentHandlers':'1','lockRenewalInSec':'30','handlerTimeoutInSec':'115'
          }, 'same exact private directional component and role-local native identity')
    config, template = app['properties']['configuration'], app['properties']['template']
    CHECK(config=={'activeRevisionsMode':'Single','ingress':None,
          'dapr':{'enabled':"[variables('consuming')]",'appId':"[variables('appId')]",'appPort':8080,'appProtocol':'http'},
          'secrets':"[if(variables('consuming'), createArray(createObject('name', 'preprocess-provider-key', 'value', parameters('providerKey'))), createArray())]"}
          and len(template['containers'])==1 and not template.get('volumes')
          and template['containers'][0]['image']=="[parameters('serverImage')]",
          'no ingress, extra host or credential outside admitted consuming role')
    scale=template['scale']
    CHECK(scale['minReplicas']==0 and scale['maxReplicas']==1
          and scale['rules'].startswith("[if(variables('consuming'),")
          and scale['rules'].endswith("createArray())]")
          and "resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', parameters('preprocessorIdentityName'))" in scale['rules']
          and "parameters('serviceBusNamespaceName'), 'queueName', 'preprocesspostcommand'" in scale['rules']
          and "'preprocess-recovery'" in scale['rules'], 'only consuming owner can scale private worker')


def check_common_compiled_refusals(pre):
    # Exercise bounded negative checks against the actual compiled model,
    # not a manually constructed lookalike; ordinary CI invokes this after
    # compiling the shared source with the existing pinned tool.
    def app(model):
        return next(r for r in model['resources'] if r['type']=='Microsoft.App/containerApps')

    def template(model):
        return app(model)['properties']['template']

    def container(model):
        return template(model)['containers'][0]

    for mutate in (
        lambda x:x['parameters']['provision'].update(defaultValue=True),
        lambda x:x['variables'].update(admitted="[parameters('provision')]"),
        lambda x:x['variables'].update(consuming="[parameters('enableWorker')]"),
        lambda x:x['resources'][0].pop('condition'),
        lambda x:next(r for r in x['resources'] if r['type']=='Microsoft.Authorization/roleAssignments').update(scope="[resourceGroup().id]"),
        lambda x:next(r for r in x['resources'] if r['type']=='Microsoft.Authorization/roleAssignments')['properties'].update(principalId='foreign'),
        lambda x:x['variables'].update(tableReader=x['variables']['tableWriter']),
        lambda x:x['variables'].update(consuming=x['variables']['consuming'].replace(
            "not(empty(parameters('configurationVersion')))", 'true()')),
        lambda x:x['variables'].update(consuming=x['variables']['consuming'].replace(
            "equals(trim(parameters('configurationVersion')), parameters('configurationVersion'))", 'true()')),
        lambda x:x['variables'].update(routeEnv=x['variables']['routeEnv']+' '),
        lambda x:x['variables'].update(profileEnv=x['variables']['profileEnv']+' '),
        lambda x:container(x).update(env="[createArray()]"),
        lambda x:container(x).update(name='other'),
        lambda x:container(x)['resources'].update(cpu=2),
        lambda x:app(x)['properties'].update(workloadProfileName='other'),
        lambda x:app(x)['properties']['configuration'].update(secrets='[createArray()]'),
        lambda x:template(x)['scale'].update(maxReplicas=True),
        lambda x:template(x)['scale'].update(rules=template(x)['scale']['rules']+' '),
        lambda x:x.update(outputs={'unexpected': {'type':'string', 'value':'fictional'}}),
        lambda x:x.update(functions=[]),
        lambda x:x.update(contentVersion='2.0.0.0'),
        lambda x:x['metadata'].update(unexpected='fictional'),
    ):
        candidate=deepcopy(pre)
        mutate(candidate)
        CHECK(canonical(candidate) != canonical(pre), 'compiled mutation must actually change the model')
        try:
            check_common_preprocessor_model(candidate)
        except ValueError:
            continue
        raise ValueError('Inexact common compiled Preprocessor model accepted.')


