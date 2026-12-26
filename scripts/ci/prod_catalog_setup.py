"""Install only the stopped PROD onboarding operator, after the existing native review."""
import json
import os
from pathlib import Path
import re
import secrets
import sys
from tempfile import TemporaryDirectory
import time

import azure_test as host
from azure_test import require
from azure_direct_standby import write_once
import prod_hosting as hosting
import prod_preview as preview
import standby_candidate as standby
from hosted_release import legacy_bootstrap_image

TABLE = 'Microsoft.Storage/storageAccounts/intellimanstdprod/tableServices/default/tables/WhatsAppSenderOnboarding'
ROLE = '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3'
APP = 'Microsoft.App/containerApps/intelliman-onboarding-prod'
SHARE = hosting.SHARES + '/onboarding-sender-prod'
MOUNT = hosting.MOUNTS + '/onboarding-sender-prod'
VENDOR = 'docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf'


def creates(result, scope, targets, *, catalog=False):
    """Read resource IDs only: no provider secret placeholders or private payloads."""
    require(result.get('status') == 'Succeeded' and not any(result.get(k) for k in ('error','diagnostics','potentialChanges'))
            and isinstance(result.get('changes'), list), 'Incomplete PROD catalog preview.')
    wanted = {(scope + path).lower() for path in targets}
    role = None
    role_prefix = (scope + TABLE + '/providers/Microsoft.Authorization/roleAssignments/').lower()
    for row in result['changes']:
        resource = row['resourceId'].lower()
        kind = row['changeType']
        require(not row.get('unsupportedReason'), 'Incomplete catalog resource preview.')
        if kind == 'Ignore' and resource.startswith(scope.lower()):
            continue
        require(kind == 'Create', 'PROD catalog preview would change an existing resource.')
        if resource in wanted:
            wanted.remove(resource)
        elif catalog and role is None and resource.startswith(role_prefix) and re.fullmatch(
                r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', resource[len(role_prefix):]):
            role = row['resourceId']
        else:
            raise RuntimeError('Unexpected PROD catalog resource.')
    require(not wanted and (not catalog or role is not None), 'Missing exact PROD catalog creates.')
    return role


def plan(scope, model, params, targets, *, catalog=False):
    with TemporaryDirectory() as root:
        f = Path(root) / 'parameters.json'
        f.write_text(json.dumps({'$schema':'https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#',
                                 'contentVersion':'1.0.0.0','parameters':params}))
        f.chmod(0o600)
        result = host.az('deployment','group','what-if','--subscription',os.environ['EXPECTED_SUBSCRIPTION'],
            '--resource-group',preview.GROUP,'--template-file',str(model),'--parameters','@'+str(f),
            '--mode','Incremental','--validation-level','Provider','--no-pretty-print','--no-prompt','--result-format','ResourceIdOnly')
    return creates(result, scope, targets, catalog=catalog)


def submit(scope, name, model, parameters):
    path = scope + 'Microsoft.Resources/deployments/' + name
    version = '2025-04-01'
    # One exact create, as for the existing stopped PROD deployment workflow.
    result = write_once('PUT', path, version, {'mode':'Incremental','template':json.loads(model.read_bytes()),'parameters':parameters})
    require(result == 201, 'Unconfirmed first PROD catalog deployment; inspect only.')
    for _ in range(60):
        status = host.read_resource(path, version)['properties']['provisioningState']
        if status == 'Succeeded':
            return
        require(status in ('Accepted','Creating','Running'), 'PROD catalog deployment not confirmed; inspect only.')
        time.sleep(5)
    raise RuntimeError('PROD catalog deployment still pending; inspect only.')


def zero(scope, app):
    path = scope + app
    current = host.read_resource(path, host.APP_VERSION)
    props = current['properties']
    require(props['provisioningState'] == 'Succeeded' and props['runningStatus'] == 'Stopped', 'Expected stopped application.')
    rows = host.get_list(path + '/revisions')
    require(rows and all(row['properties']['replicas'] == 0 and type(row['properties']['replicas']) is int
                and row['id'].lower().startswith((path+'/revisions/').lower())
                and host.get_list(row['id']+'/replicas') == [] for row in rows), 'Expected zero physical replicas.')
    return props['template'], props['configuration'], props['latestRevisionName']


def check_shape(app, scope, image):
    props = app['properties']
    config, template = props['configuration'], props['template']
    require(props['environmentId'].lower() == (scope+hosting.ENVIRONMENT).lower()
        and props['workloadProfileName'] == 'Consumption' and not config.get('ingress') and not config.get('dapr')
        and {x.lower() for x in app['identity']['userAssignedIdentities']} == {(scope+hosting.IDENTITY).lower()}
        and template['scale']['minReplicas'] == 0 and template['scale']['maxReplicas'] == 1
        and not template['scale'].get('rules') and {x['name']:x['image'] for x in template['containers']} == {
            'operator':image,'onboarding-waha':VENDOR}, 'Unexpected catalog operator app shape.')
    require(len(template['volumes'])==1 and all(x.get('name')=='onboarding-auth' and x.get('storageType')=='AzureFile'
        and x.get('storageName')=='onboarding-sender-prod' for x in template['volumes']), 'Unexpected operator volume.')


def stopped_operator(scope, image):
    path = scope+APP
    app = host.read_resource(path,host.APP_VERSION)
    check_shape(app,scope,image)
    status = app['properties']['runningStatus']
    if status == 'Running':
        require(write_once('POST',path+'/stop',host.APP_VERSION,None,app.get('etag')) in (200,202), 'Operator stop unconfirmed.')
    else:
        require(status=='Stopped','Unexpected operator state.')
    for _ in range(36):
        try:
            zero(scope,APP)
        except RuntimeError:
            time.sleep(5)
        else:
            check_shape(host.read_resource(path,host.APP_VERSION),scope,image)
            return
    raise RuntimeError('Operator stop did not settle; inspect only.')


def empty_queue(scope):
    props = host.read_resource(scope+preview.BUS+'/queues/dispatchpostcommand','2024-01-01')['properties']
    require(props.get('status')=='Active' and props.get('messageCount')==0 and not any(props.get('countDetails',{}).values()), 'Expected active empty dispatch queue.')


def run(root):
    # GitHub native environment approval happens before Azure sign-in. Neither account nor route is an input.
    require(os.environ['RELEASE_REVISION']==os.environ['GITHUB_SHA'], 'Unexpected release revision.')
    preview.policy(install=True)
    scope = preview.checked_group(os.environ)
    image = legacy_bootstrap_image(standby.publication(Path(__file__).with_name('catalog-release.json').read_bytes()))
    original = zero(scope,hosting.APP)
    empty_queue(scope)
    # Generate once, never log or publish values. Existing app secrets are untouched.
    p1 = {'workload':{'value':'sender'}}
    p2 = {k:{'value':v} for k,v in {'serverDigest':image.rsplit(':',1)[1], 'operatorKey':secrets.token_hex(32),
                                 'runtimeKey':secrets.token_hex(32), 'openOperator':False}.items()}
    catalog, operator = root/'OnboardingCatalogProd.json',root/'OnboardingHostProd.json'
    role = plan(scope,catalog,p1,{TABLE},catalog=True)
    plan(scope,operator,p2,{APP,SHARE,MOUNT})
    print('PASS - exactly one table, its scoped grant, one share, mount and stopped operator previewed.',flush=True)
    require(zero(scope,hosting.APP)==original,'Existing sender changed during catalog preparation.')
    submit(scope,'intelliman-prod-sender-catalog',catalog,p1)
    item = host.read_resource(role,'2022-04-01')['properties']
    principal = host.read_resource(scope+hosting.IDENTITY,hosting.IDENTITY_API)['properties']['principalId']
    require(item['principalId']==principal and item['scope'].lower()==(scope+TABLE).lower()
        and item['roleDefinitionId'].lower().endswith('/roledefinitions/'+ROLE), 'Unexpected catalog role readback.')
    host.read_resource(scope+TABLE,hosting.STORAGE_API)
    submit(scope,'intelliman-prod-onboarding-operator',operator,p2)
    stopped_operator(scope,image)
    share = host.read_resource(scope+SHARE,hosting.STORAGE_API)['properties']
    mount = host.read_resource(scope+MOUNT,hosting.APP_API)['properties']['azureFile']
    require(share['shareQuota']==1 and share['enabledProtocols']=='SMB' and mount['shareName']=='onboarding-sender-prod'
        and mount['accountName']==hosting.ACCOUNT and mount['accessMode']=='ReadWrite', 'Unexpected catalog share/mount.')
    require(zero(scope,hosting.APP)==original, 'Existing sender changed.')
    empty_queue(scope)
    print('PASS - PROD operator stopped, zero replicas; table and exact grant, share and mount verified. Existing sender unchanged and stopped; queue empty. No account, recipient, route or message configured.')


if __name__=='__main__':
    try:
        run(Path(sys.argv[1]))
    except (RuntimeError,ValueError,KeyError,TypeError,OSError) as error:
        # Never dump provider payloads or parameters.
        print('STOP - PROD catalog setup unconfirmed. Inspect the exact deployment before another attempt.',file=sys.stderr)
        if isinstance(error,RuntimeError): print(str(error),file=sys.stderr)
        sys.exit(2)
