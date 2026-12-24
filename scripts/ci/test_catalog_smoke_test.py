from pathlib import Path
import json
import os
import unittest
from unittest.mock import patch
import catalog_smoke_test as smoke

SCOPE='/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/rg-intelliman-test/providers/'
SUB='00000000-0000-0000-0000-000000000001'
IMAGE='docker.io/niobiumnz/intelliman@sha256:'+'a'*64
BINDING={'environment':'TEST','accountAlias':'test-account','slot':'im-'+'b'*32,'accountFingerprint':'c'*64,'destinationGroups':{'test-group':'123@g.us'}}

class CatalogSmokeTest(unittest.TestCase):
    def test_preview_one_app_only(self):
        row={'resourceId':SCOPE+smoke.APP_PATH,'changeType':'Create'}
        self.assertIsNone(smoke.check_plan({'status':'Succeeded','changes':[row]},SCOPE,'Create'))
        for rows in ([{**row,'changeType':'Delete'}],[row,{'resourceId':SCOPE+smoke.ORIGINALS[0],'changeType':'Modify'}],[],[row,row]):
            with self.assertRaises(RuntimeError): smoke.check_plan({'status':'Succeeded','changes':rows},SCOPE,'Create')

    def test_private_export_only_selected_alias_and_no_other_operation(self):
        with patch.object(smoke.proxy,'Console') as constructor:
            connection=constructor.return_value
            connection.request.return_value=(200,'application/json',json.dumps(BINDING).encode())
            result=smoke.selected_binding(SUB,'fictional','test-account','test-group')
            self.assertEqual(BINDING,result)
            self.assertEqual(connection.request.call_count,1)
            frame=connection.request.call_args.args[0]
            self.assertEqual(frame['method'],'POST')
            self.assertEqual(frame['path'],smoke.proxy.BASE+'/api/accounts/test-account/groups/export')
            self.assertEqual(json.loads(frame['body']),{'aliases':'test-group'})
            connection.close.assert_called_once()
    def test_run_always_stops_after_selected_status_failure_and_never_retries_blocked(self):
        with (patch.dict(os.environ,{}),patch.object(smoke,'scope_for',return_value=SCOPE),patch.object(smoke,'snapshot',return_value=('old','old')),
            patch.object(smoke,'own_apps',side_effect=[{}, {smoke.APP:{}}]),patch.object(Path,'read_bytes',return_value=b'fictional'),
            patch.object(smoke.standby,'publication',return_value={'image':IMAGE}),patch.object(smoke,'plan') as plan,
            patch.object(smoke.shared,'submit') as deploy,patch.object(smoke,'ready'),patch.object(smoke,'selected_binding',return_value=BINDING),
            patch.object(smoke,'stop') as stop,patch.object(smoke,'probe',return_value='blocked') as probe):
            with self.assertRaisesRegex(RuntimeError,'did not reach Working'):
                smoke.run(Path('/fictional'),SUB,'test-account','test-group')
            self.assertEqual(plan.call_count,2)
            self.assertEqual(deploy.call_count,2)
            self.assertEqual(stop.call_count,2)
            probe.assert_called_once_with(SUB)

if __name__=='__main__': unittest.main()
