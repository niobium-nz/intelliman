from pathlib import Path
from contextlib import nullcontext
import json
import hashlib
import os
import unittest
from unittest.mock import patch
import catalog_smoke_test as smoke

SCOPE='/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/rg-intelliman-test/providers/'
SUB='00000000-0000-0000-0000-000000000001'
IMAGE='docker.io/niobiumnz/intelliman@sha256:'+'a'*64
PAUSED=(200,'application/json',b'{"alias":"test-account","status":"Stopped"}')
BINDING={'environment':'TEST','accountAlias':'test-account','slot':'im-'+'b'*32,'accountFingerprint':'c'*64,'destinationGroups':{'test-group':'123@g.us'}}

class CatalogSmokeTest(unittest.TestCase):
    def test_preview_one_app_only(self):
        row={'resourceId':SCOPE+smoke.APP_PATH,'changeType':'Create'}
        self.assertIsNone(smoke.check_plan({'status':'Succeeded','changes':[row]},SCOPE,'Create'))
        for rows in ([{**row,'changeType':'Delete'}],[row,{'resourceId':SCOPE+smoke.ORIGINALS[0],'changeType':'Modify'}],[],[row,row]):
            with self.assertRaises(RuntimeError): smoke.check_plan({'status':'Succeeded','changes':rows},SCOPE,'Create')

    def test_resource_id_only_exact_existing_deploy_matches_actual_azure_preview(self):
        row={'resourceId':SCOPE+smoke.APP_PATH,'changeType':'Deploy'}
        result={'status':'Succeeded','changes':[row,{'resourceId':SCOPE+smoke.ORIGINALS[0],'changeType':'Ignore'}]}
        self.assertIsNone(smoke.check_plan(result,SCOPE,smoke.EXISTING_PREVIEW))
        for rows in ([{**row,'changeType':'Delete'}], [row,{'resourceId':SCOPE+smoke.ORIGINALS[0],'changeType':'Deploy'}], [row,row]):
            with self.assertRaises(RuntimeError): smoke.check_plan({'status':'Succeeded','changes':rows},SCOPE,smoke.EXISTING_PREVIEW)

    def test_private_export_only_selected_alias_and_no_other_operation(self):
        with patch.object(smoke.proxy,'Console') as constructor:
            connection=constructor.return_value
            connection.request.side_effect=[(200,'application/json',b'[{"alias":"test-group","selectable":false}]'),
                (200,'application/json',b'{"alias":"test-account","status":"Stopped"}'),
                (200,'application/json',json.dumps(BINDING).encode()),PAUSED]
            result=smoke.selected_binding(SUB,'fictional','test-account','test-group')
            self.assertEqual(BINDING,result)
            self.assertEqual(connection.request.call_count,4)
            frames=[c.args[0] for c in connection.request.call_args_list]
            self.assertEqual(frames[0]['method'],'GET')
            self.assertTrue(frames[0]['path'].endswith('/groups'))
            self.assertTrue(frames[1]['path'].endswith('/status'))
            self.assertEqual(frames[2]['method'],'POST')
            self.assertEqual(frames[2]['path'],smoke.proxy.BASE+'/api/accounts/test-account/groups/export')
            self.assertEqual(json.loads(frames[2]['body']),{'aliases':'test-group'})
            self.assertEqual(frames[3]['path'],smoke.proxy.BASE+'/api/accounts/test-account/pause')
            connection.close.assert_called_once()

    def test_starting_is_polled_and_export_retried_only_after_linked(self):
        with patch.object(smoke.proxy,'Console') as constructor,patch.object(smoke.time,'sleep'):
            connection=constructor.return_value
            connection.request.side_effect=[(200,'application/json',b'[{"alias":"test-group"}]'),
                (200,'application/json',b'{"alias":"test-account","status":"Stopped"}'),
                (503,'application/json',b'{"code":"account-starting"}'),
                (200,'application/json',b'{"alias":"test-account","status":"Starting"}'),
                (200,'application/json',b'{"alias":"test-account","status":"Linked"}'),
                (200,'application/json',json.dumps(BINDING).encode()),PAUSED]
            self.assertEqual(smoke.selected_binding(SUB,'fictional','test-account','test-group'),BINDING)
            self.assertEqual([c.args[0]['path'].split('/')[-1] for c in connection.request.call_args_list],
                             ['groups','status','export','status','status','export','pause'])
            connection.close.assert_called_once()

    def test_export_http_error_and_unlinked_state_not_retried_or_repaired(self):
        for first,later in [((401,None,b'private'),[]),((503,None,b''),[
                (200,'application/json',b'{"alias":"test-account","status":"ScanQrCode"}')])]:
            with self.subTest(first=first[0]),patch.object(smoke.proxy,'Console') as constructor:
                connection=constructor.return_value
                connection.request.side_effect=[(200,'application/json',b'[{"alias":"test-group"}]'),
                    (200,'application/json',b'{"alias":"test-account","status":"Stopped"}'),first,*later]
                with self.assertRaises(RuntimeError): smoke.selected_binding(SUB,'fictional','test-account','test-group')
                self.assertEqual(connection.request.call_count,3+len(later))
                self.assertFalse(any('/qr' in c.args[0]['path'] or '/refresh' in c.args[0]['path'] for c in connection.request.call_args_list))
                connection.close.assert_called_once()

    def test_provider_503_then_exact_stopped_is_readable_before_first_and_single_retry(self):
        stopped=(200,'application/json',b'{"alias":"test-account","status":"Stopped"}')
        with patch.object(smoke.proxy,'Console') as constructor,patch.object(smoke.time,'sleep'):
            connection=constructor.return_value
            connection.request.side_effect=[(200,'application/json',b'[{"alias":"test-group"}]'),
                (503,None,b''),stopped,(503,None,b''),stopped,(200,'application/json',json.dumps(BINDING).encode()),PAUSED]
            self.assertEqual(smoke.selected_binding(SUB,'fictional','test-account','test-group'),BINDING)
            self.assertEqual([c.args[0]['path'].split('/')[-1] for c in connection.request.call_args_list],
                             ['groups','status','status','export','status','export','pause'])

    def test_reuse_and_power_resume_only_exact_zero_smoke_profile(self):
        item={'identity':{'userAssignedIdentities':{SCOPE+'Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-test-identity':{}}},
            'properties':{'environmentId':SCOPE+'Microsoft.App/managedEnvironments/intelliman-aca-test','workloadProfileName':'Consumption',
            'configuration':{},'provisioningState':'Succeeded','runningStatus':'Stopped','latestRevisionName':'one','latestReadyRevisionName':'one',
            'template':{'scale':{'minReplicas':1,'maxReplicas':1,'rules':[]},'volumes':[{'storageName':smoke.MOUNT}],
                'containers':[{'name':'operator','image':IMAGE,'env':[{'name':'Intelliman__Environment','value':'TEST'}]},
                              {'name':'onboarding-waha','image':smoke.shared.VENDOR}]}}}
        with patch.object(smoke.shared,'zero') as zero,patch.object(smoke.host,'read_resource',return_value=item):
            smoke.verified_reuse(SCOPE,IMAGE)
            zero.assert_called_once_with(SCOPE,smoke.APP_PATH)
        running=json.loads(json.dumps(item));running['properties']['runningStatus']='Running'
        revision={'id':SCOPE+smoke.APP_PATH+'/revisions/one','name':'one','properties':{'active':True,'replicas':1}}
        with patch.object(smoke.host,'read_resource',side_effect=[item,running]),patch.object(smoke.host,'get_list',side_effect=[[revision],[{'name':'replica'}]]),patch.object(smoke,'write_once',return_value=202) as start,patch.object(smoke.time,'sleep'):
            smoke.ready(SCOPE,IMAGE,'catalog')
            start.assert_called_once_with('POST',SCOPE+smoke.APP_PATH+'/start',smoke.host.APP_VERSION,None,None)
        changed=json.loads(json.dumps(item));changed['properties']['configuration']['dapr']={'enabled':True}
        with patch.object(smoke.shared,'zero'),patch.object(smoke.host,'read_resource',return_value=changed),patch.object(smoke,'write_once') as start:
            with self.assertRaises(RuntimeError): smoke.verified_reuse(SCOPE,IMAGE)
            start.assert_not_called()

    def test_selected_working_waits_through_pending_and_diagnoses_only_guard_status(self):
        with patch.object(smoke,'probe',side_effect=['pending','pending','working']) as probe,patch.object(smoke,'guard_probe',return_value={'state':'STARTING','http':200}) as guard,patch.object(smoke.time,'sleep'):
            smoke.selected_working(SUB)
            self.assertEqual(probe.call_count,3)
            guard.assert_called_once_with(SUB)
        with patch.object(smoke,'probe',return_value='pending'),patch.object(smoke,'guard_probe',return_value={'state':'SCAN_QR_CODE','http':200}) as guard,patch.object(smoke.time,'sleep'):
            with self.assertRaises(RuntimeError): smoke.selected_working(SUB)
            guard.assert_called_once_with(SUB)

    def test_resume_selected_exact_revision_and_alias_never_exports_or_deploys(self):
        revision='intelliman-catalog-smoke-test--0000001'
        prop={'latestRevisionName':revision,'template':{'containers':[{'name':'dispatcher','env':[
            {'name':'Intelliman__WhatsApp__AccountAlias','value':'test-account'},
            {'name':'Intelliman__WhatsApp__Catalog__Enabled','value':'true'},
            {'name':'Intelliman__Destinations__test-group__GroupId','secretRef':'dest'}]},
            {'name':'supervisor','env':[{'name':'INTELLIMAN_SENDER_MODE','value':'operator'},
                 {'name':'INTELLIMAN_CATALOG_SLOT','secretRef':'slot'},{'name':'INTELLIMAN_CATALOG_ACCOUNT_FINGERPRINT','secretRef':'fingerprint'}]}]}}
        with (patch.object(smoke.shared,'zero'),patch.object(smoke.host,'read_resource',return_value={}),patch.object(smoke,'verify_profile',return_value=prop),
            patch.object(smoke,'snapshot',return_value=('old','old')),patch.object(smoke,'ready') as ready,
            patch.object(smoke,'selected_working') as working,patch.object(smoke,'stop') as stop,patch.object(smoke,'selected_binding') as export,patch.object(smoke.shared,'submit') as deploy):
            smoke.resume_selected(SCOPE,SUB,IMAGE,'test-account','test-group',revision,('old','old'))
            ready.assert_called_once_with(SCOPE,IMAGE,'sender');working.assert_called_once_with(SUB);stop.assert_called_once_with(SCOPE)
            export.assert_not_called();deploy.assert_not_called()
            with self.assertRaisesRegex(RuntimeError,'revision changed'):
                smoke.resume_selected(SCOPE,SUB,IMAGE,'test-account','test-group','other',('old','old'))

    def test_diagnostic_template_changes_checked_supervisor_only(self):
        old='fictional old public code'; new='IM-CATALOG-FAULT stage=fixture'
        template={'revisionSuffix':None,'scale':{'minReplicas':1,'maxReplicas':1,'rules':[]},
            'volumes':[{'storageName':'fictional'}],
            'containers':[{'name':'dispatcher','image':IMAGE,'env':[{'name':'alias','secretRef':'dest'}],
                           'imageType':'ContainerImage'},
                          {'name':'supervisor','command':['/usr/local/bin/node'],'args':['--eval',old],
                           'env':[{'name':'slot','secretRef':'catalog-slot'}],'imageType':'ContainerImage'}]}
        with patch.object(smoke,'PRE_DIAGNOSTIC_BUNDLE',hashlib.sha256(old.encode()).hexdigest()):
            changed=smoke.diagnostic_template(template,new)
            self.assertEqual(changed['containers'][1]['args'],['--eval',new])
            self.assertEqual(changed['containers'][1]['env'],template['containers'][1]['env'])
            self.assertEqual(changed['containers'][0]['env'],template['containers'][0]['env'])
            self.assertEqual(changed['scale'],template['scale'])
            self.assertEqual(changed['volumes'],template['volumes'])
            self.assertEqual(template['containers'][1]['args'],['--eval',old])
            template['containers'][1]['args'][1]='unrecognized'
            with self.assertRaises(RuntimeError):smoke.diagnostic_template(template,new)

    def test_diagnostic_only_fixed_fault_lines_are_reported(self):
        lines=[json.dumps({'Log':x}) for x in [
            'IM-CATALOG-FAULT stage=claim-acquire code=EEXIST','IM-CATALOG-FAULT stage=vendor-list code=ERR_ASSERTION',
            'IM-CATALOG-FAULT stage=secret-value code=EEXIST','IM-CATALOG-FAULT stage=claim-acquire code=secret-value',
            'IM-CATALOG-FAULT stage=claim-acquire code=EEXIST payload','private unrecognized log']]
        self.assertEqual(smoke.fault_lines('\n'.join(lines)),[('claim-acquire','EEXIST'),('vendor-list','ERR_ASSERTION')])
        with patch.object(smoke,'probe',return_value='pending') as probe,patch.object(smoke,'diagnostic_faults',return_value=[('claim-acquire','EEXIST')]),patch.object(smoke,'diagnostic_stream',return_value=nullcontext([])),patch.object(smoke,'guard_probe') as guard:
            with self.assertRaisesRegex(RuntimeError,'scoped startup fault'):smoke.selected_working(SUB,diagnostic=True)
            probe.assert_called_once_with(SUB)
            guard.assert_not_called()

    def test_export_waits_until_the_same_account_is_paused(self):
        with patch.object(smoke.proxy,'Console') as ctor,patch.object(smoke.time,'sleep'):
            c=ctor.return_value
            c.request.side_effect=[(200,'application/json',b'[{"alias":"test-group"}]'),
                (200,'application/json',b'{"alias":"test-account","status":"Linked"}'),
                (200,'application/json',json.dumps(BINDING).encode()),
                (200,'application/json',b'{"alias":"test-account","status":"Pausing"}'),PAUSED]
            self.assertEqual(smoke.selected_binding(SUB,'fictional','test-account','test-group'),BINDING)
            self.assertEqual([x.args[0]['path'].split('/')[-1] for x in c.request.call_args_list],
                ['groups','status','export','pause','status'])

    def test_ambiguous_pause_uses_status_only_and_never_resubmits(self):
        for ambiguous in [(503,'application/json',b'{}'),TimeoutError('private fixture')]:
            with self.subTest(ambiguous=type(ambiguous).__name__),patch.object(smoke.proxy,'Console') as ctor,patch.object(smoke.time,'sleep'):
                c=ctor.return_value
                c.request.side_effect=[(200,'application/json',b'[{"alias":"test-group"}]'),
                    (200,'application/json',b'{"alias":"test-account","status":"Linked"}'),
                    (200,'application/json',json.dumps(BINDING).encode()),ambiguous,
                    (503,'application/json',b'{}'),
                    (200,'application/json',b'{"alias":"test-account","status":"Linked"}'),PAUSED]
                self.assertEqual(smoke.selected_binding(SUB,'fictional','test-account','test-group'),BINDING)
                self.assertEqual([x.args[0]['path'].split('/')[-1] for x in c.request.call_args_list],
                    ['groups','status','export','pause','status','status','status'])

    def test_pause_readback_refuses_account_change(self):
        with patch.object(smoke.proxy,'Console') as ctor,patch.object(smoke.time,'sleep'):
            c=ctor.return_value
            c.request.side_effect=[(200,'application/json',b'[{"alias":"test-group"}]'),
                (200,'application/json',b'{"alias":"test-account","status":"Linked"}'),
                (200,'application/json',json.dumps(BINDING).encode()),
                (200,'application/json',b'{"alias":"test-account","status":"Pausing"}'),
                (200,'application/json',b'{"alias":"test-account","status":"AccountChanged"}')]
            with self.assertRaisesRegex(RuntimeError,'changed during pause readback'):
                smoke.selected_binding(SUB,'fictional','test-account','test-group')
            self.assertEqual([x.args[0]['path'].split('/')[-1] for x in c.request.call_args_list],
                ['groups','status','export','pause','status'])

    def test_pause_trace_collects_only_fixed_classifications(self):
        rows=[json.dumps({'Log':x}) for x in [
            'IM-CATALOG-PAUSE stage=manager-stop-enter elapsedMs=15',
            '2026-12-24 stderr F IM-CATALOG-PAUSE stage=credentials-save-return elapsedMs=95',
            'IM-CATALOG-PAUSE stage=private-source elapsedMs=100',
            'raw private provider payload',
            'IM-CATALOG-PAUSE stage=manager-stop-return elapsedMs=1000']]
        self.assertEqual(smoke.pause_stage_receipts('\n'.join(rows)),[('manager-stop-enter',15),('credentials-save-return',95),('manager-stop-return',1000)])
        with patch.object(smoke.proxy,'Console') as ctor,patch.object(smoke,'catalog_pause_trace') as trace:
            c=ctor.return_value
            c.request.side_effect=[(200,'application/json',b'[{"alias":"test-group"}]'),
                (200,'application/json',b'{"alias":"test-account","status":"Linked"}'),
                (200,'application/json',json.dumps(BINDING).encode()),PAUSED]
            self.assertEqual(smoke.selected_binding(SUB,'fictional','test-account','test-group',trace=True),BINDING)
            trace.assert_called_once_with(SUB)

    def test_extended_named_provider_readback_is_separate_from_operator_status(self):
        for direct in ('STOPPED','WORKING','Unavailable'):
            with self.subTest(direct=direct),patch.object(smoke.proxy,'Console') as ctor,patch.object(smoke.time,'sleep'),patch.object(smoke,'catalog_pause_trace'),patch.object(smoke,'provider_pause_status',return_value=direct) as read:
                c=ctor.return_value
                c.request.side_effect=[
                    (200,'application/json',b'[{"alias":"test-group"}]'),
                    (200,'application/json',b'{"alias":"test-account","status":"Linked"}'),
                    (200,'application/json',json.dumps(BINDING).encode()),
                    (200,'application/json',b'{"alias":"test-account","status":"Pausing"}'),
                    *([(503,'application/json',b'{}')]*24)]
                if direct=='STOPPED':
                    self.assertEqual(smoke.selected_binding(SUB,'fictional','test-account','test-group',trace=True),BINDING)
                else:
                    with self.assertRaisesRegex(RuntimeError,'no second stop'):
                        smoke.selected_binding(SUB,'fictional','test-account','test-group',trace=True)
                read.assert_called_once_with(SUB,BINDING['slot'])
                self.assertEqual(sum(x.args[0]['path'].endswith('/pause') for x in c.request.call_args_list),1)

    def test_recovery_template_only_known_inert_supervisor(self):
        repair='IM-CATALOG-REPAIR; module.exports.repairPid1();'
        template={'scale':{'minReplicas':1,'maxReplicas':1,'rules':[]},
            'containers':[{'name':'dispatcher','env':[{'name':'alias','secretRef':'dest'}]},
                          {'name':'supervisor','command':['/usr/local/bin/node'],'args':['--eval',smoke.INERT],
                           'env':[{'name':'slot','secretRef':'catalog-slot'}]}]}
        t=smoke.recovery_template(template,repair)
        self.assertEqual(t['containers'][1]['args'],['--eval',repair])
        self.assertEqual(t['containers'][0],template['containers'][0])
        self.assertEqual(t['containers'][1]['env'],template['containers'][1]['env'])
        template['containers'][1]['args'][1]='unrecognized'
        with self.assertRaises(RuntimeError):smoke.recovery_template(template,repair)

    def test_run_always_stops_after_selected_status_failure_and_never_retries_blocked(self):
        with (patch.dict(os.environ,{}),patch.object(smoke,'scope_for',return_value=SCOPE),patch.object(smoke,'snapshot',return_value=('old','old')),
            patch.object(smoke,'own_apps',side_effect=[{}, {smoke.APP:{}}]),patch.object(Path,'read_bytes',return_value=b'fictional'),
            patch.object(smoke.standby,'publication',return_value={'image':IMAGE}),patch.object(smoke,'legacy_bootstrap_image',return_value=IMAGE),patch.object(smoke,'plan') as plan,
            patch.object(smoke.shared,'submit') as deploy,patch.object(smoke,'ready'),patch.object(smoke,'selected_binding',return_value=BINDING),
            patch.object(smoke,'stop') as stop,patch.object(smoke,'probe',return_value='blocked') as probe):
            with self.assertRaisesRegex(RuntimeError,'refused status'):
                smoke.run(Path('/fictional'),SUB,'test-account','test-group')
            self.assertEqual(plan.call_count,2)
            self.assertEqual(deploy.call_count,2)
            self.assertEqual(stop.call_count,2)
            probe.assert_called_once_with(SUB)

if __name__=='__main__': unittest.main()
