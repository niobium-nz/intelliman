from pathlib import Path
import tempfile
import unittest
import catalog_test_models as models

class CatalogTestModels(unittest.TestCase):
    def test_actual_operator_reuses_existing_test_share_and_cannot_dispatch(self):
        model=models.operator((models.ROOT/'OnboardingHostProd.bicep').read_text())
        self.assertIn("name: 'intelliman-catalog-smoke-test'",model)
        self.assertIn("name: 'onboarding-sender-test'",model)
        self.assertIn("name: 'intellimanstdtest'",model)
        self.assertNotIn('listKeys()',model)
        self.assertNotIn("resource auth '",model)
        self.assertNotIn("value: 'PROD'",model)
        self.assertIn('ingress: null',model)
        self.assertIn('dapr: null',model)
        self.assertIn("loadTextContent('catalog-operator-bundle.cjs')",model)
        self.assertEqual(model.count("name: 'INTELLIMAN_CATALOG_PAUSE_TRACE'"),1)
        self.assertNotIn("INTELLIMAN_CATALOG_PAUSE_TRACE",(models.ROOT/'OnboardingHostProd.bicep').read_text())

    def test_same_selected_runtime_has_no_worker_mode_or_queue_in_test_projection(self):
        model=models.selected_sender((models.ROOT/'CatalogWorkerProd.bicep').read_text())
        self.assertIn("var stage = 'TEST'",model)
        self.assertIn("var senderName = 'intelliman-catalog-smoke-test'",model)
        self.assertIn("name: 'intelliman-sender-test-bus'",model)
        self.assertIn("name: 'onboarding-sender-test'",model)
        self.assertIn('var consuming = false',model)
        self.assertNotIn("'worker'",model)
        self.assertIn("loadTextContent('catalog-worker-bundle.cjs')",model)
        with self.assertRaises(ValueError): models.selected_sender(model)

    def test_materialize_in_new_output_only(self):
        with tempfile.TemporaryDirectory() as root:
            out=Path(root)/'new'
            models.materialize(out)
            self.assertEqual({p.name for p in out.iterdir()}, {'CatalogSmokeOperatorTest.bicep','CatalogSmokeSenderTest.bicep',
                'catalog-worker-bundle.cjs','catalog-operator-bundle.cjs'})
            with self.assertRaises(FileExistsError): models.materialize(out)

if __name__=='__main__': unittest.main()
