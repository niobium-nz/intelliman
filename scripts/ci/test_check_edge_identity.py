import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

S = importlib.util.spec_from_file_location('check_edge_identity', Path(__file__).resolve().parents[1]/'direct'/'edge'/'check_edge_identity.py')
check = importlib.util.module_from_spec(S)
S.loader.exec_module(check)

class IdentityCheckTests(unittest.TestCase):
    def test_prod_publisher_uses_only_its_binding(self):
        image = 'fictional@sha256:'+'a'*64
        with patch.object(check.edge,'release',return_value=(image,'a'*64)) as release, \
             patch.object(check.edge,'check_local_image'), patch.object(check.edge,'check_identities') as identities, \
             patch.object(check.edge,'identity_dir',return_value=Path('/fictional/prod/bus')), \
             patch.object(check.edge,'podman',side_effect=['1','','','PROD publisher identity exchange verified. No data operation requested.']) as podman:
            check.check('PROD','publisher')
            release.assert_called_once_with('PROD')
            identities.assert_called_once_with('intelliman-edge-prod')
            command = podman.call_args.args
            self.assertEqual(command[-3:], ('--edge-identity','PROD','publisher'))
            self.assertIn('--secret=intelliman-edge-prod-bus-client,type=env,target=AZURE_CLIENT_ID',command)
            self.assertNotIn('intelliman-edge-prod-storage-client', ' '.join(command))
            self.assertNotIn('intelliman-edge-test', ' '.join(command))
            self.assertEqual(command.count('run'),1)

    def test_missing_new_image_label_does_not_start_unknown_command(self):
        with patch.object(check.edge,'release',return_value=('fictional','a'*64)), \
             patch.object(check.edge,'check_local_image'), patch.object(check.edge,'podman',return_value='') as podman:
            with self.assertRaises(ValueError): check.check('PROD','storage')
            self.assertEqual(podman.call_args.args[0],'image')
            self.assertEqual(podman.call_count,1)

if __name__ == '__main__': unittest.main()
