"""Protected host-only installation after the approved catalog RBAC administrator pre-stage."""
import os
from pathlib import Path
import re
import secrets
import sys

import azure_test as host
from azure_test import require
import prod_hosting as hosting
import prod_preview as preview
import standby_candidate as standby
from hosted_release import legacy_bootstrap_image
from prod_catalog_setup import APP, SHARE, MOUNT, TABLE, ROLE, empty_queue, plan, stopped_operator, submit, zero

def verify_prepared_catalog(scope):
    # The approved administrator has already created just this table and its
    # exact direct grant. The ordinary OIDC Contributor does NOT need RBAC write.
    table_path=scope+TABLE
    table=host.read_resource(table_path,hosting.STORAGE_API)
    require(table.get('id','').lower()==table_path.lower(),'Expected prepared PROD catalog table.')
    principal=host.read_resource(scope+hosting.IDENTITY,hosting.IDENTITY_API)['properties']['principalId']
    role_prefix=table_path+'/providers/Microsoft.Authorization/roleAssignments/'
    url='https://management.azure.com'+table_path+'/providers/Microsoft.Authorization/roleAssignments?api-version=2022-04-01&%24filter=atScope%28%29'
    listed=host.az('rest','--method','get','--url',url)
    require(isinstance(listed,dict) and isinstance(listed.get('value'),list) and not listed.get('nextLink'),
        'Incomplete prepared catalog scoped-role readback.')
    # Existing inherited administrator permissions are not in this new table's
    # direct role set. Do not change or demand removal of those grants.
    direct=[row for row in listed['value'] if row.get('properties',{}).get('scope','').lower()==table_path.lower()]
    require(len(direct)==1,'Expected exactly one prepared direct sender catalog grant.')
    role=direct[0];rid=role.get('id','')
    require(rid.lower().startswith(role_prefix.lower()) and re.fullmatch(
        r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',rid[len(role_prefix):].lower()),
        'Unexpected prepared catalog role path.')
    p=host.read_resource(rid,'2022-04-01')['properties']
    role_definition=scope.split('/resourceGroups/',1)[0]+'/providers/Microsoft.Authorization/roleDefinitions/'+ROLE
    require(p['principalId']==principal and p['scope'].lower()==table_path.lower()
        and p['roleDefinitionId'].lower()==role_definition.lower() and p['principalType']=='ServicePrincipal',
        'Unexpected prepared catalog grant: expected Dispatcher table-only contributor.')
    return rid


def run(root):
    # GitHub native environment approval happens before Azure sign-in. Neither account nor route is an input.
    require(os.environ['RELEASE_REVISION']==os.environ['GITHUB_SHA'], 'Unexpected release revision.')
    preview.policy(install=True)
    scope = preview.checked_group(os.environ)
    image = legacy_bootstrap_image(standby.publication(Path(__file__).with_name('catalog-release.json').read_bytes()))
    original = zero(scope,hosting.APP)
    empty_queue(scope)
    # Read-only check of the already owner-approved administrative pre-stage.
    # Nothing in this workflow creates or changes an RBAC assignment or table.
    role=verify_prepared_catalog(scope)
    print('PASS - previously prepared sender catalog table and exact Dispatcher table-scoped role verified; no OIDC RBAC write.',flush=True)
    p2 = {k:{'value':v} for k,v in {'serverDigest':image.rsplit(':',1)[1], 'operatorKey':secrets.token_hex(32),
                                 'runtimeKey':secrets.token_hex(32), 'openOperator':False}.items()}
    operator=root/'OnboardingHostProd.json'
    print('Checking exact stopped PROD operator, share and mount preview.',flush=True)
    plan(scope,operator,p2,{APP,SHARE,MOUNT})
    print('PASS - only one new share, mount and stopped operator previewed.',flush=True)
    require(zero(scope,hosting.APP)==original,'Existing sender changed during catalog preparation.')
    require(verify_prepared_catalog(scope)==role,'Prepared catalog grant changed before host provisioning.')
    submit(scope,'intelliman-prod-onboarding-operator',operator,p2)
    stopped_operator(scope,image)
    share = host.read_resource(scope+SHARE,hosting.STORAGE_API)['properties']
    mount = host.read_resource(scope+MOUNT,hosting.APP_API)['properties']['azureFile']
    require(share['shareQuota']==1 and share['enabledProtocols']=='SMB' and mount['shareName']=='onboarding-sender-prod'
        and mount['accountName']==hosting.ACCOUNT and mount['accessMode']=='ReadWrite', 'Unexpected catalog share/mount.')
    require(verify_prepared_catalog(scope)==role,'Prepared catalog grant changed.')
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
