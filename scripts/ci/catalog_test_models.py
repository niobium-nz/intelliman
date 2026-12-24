"""Derive the no-message TEST handoff from the actual PROD operator/worker models."""
from pathlib import Path
import sys
import bundle_catalog_runtime as bundler

ROOT = Path(__file__).resolve().parents[2] / 'src' / 'Intelliman.AppHost'
APP = 'intelliman-catalog-smoke-test'


def replace_one(source, old, new):
    if source.count(old) != 1:
        raise ValueError('Catalog model changed; update this TEST projection.')
    return source.replace(old,new)


def operator(source):
    # Reuse the already isolated TEST table and saved auth mount; do not create another share or grant.
    begin = source.index('// The media account never provides an SMB key.')
    end = source.index("resource onboardingApp '",begin)
    source = source[:begin]+'''resource mount 'Microsoft.App/managedEnvironments/storages@2025-07-01' existing = {
  parent: environment
  name: 'onboarding-sender-test'
}

'''+source[end:]
    replacements = {
        "name: 'intelliman-aca-prod'":"name: 'intelliman-aca-test'",
        "name: 'intelliman-dispatcher-prod-identity'":"name: 'intelliman-dispatcher-test-identity'",
        "name: 'intellimanstdprod'":"name: 'intellimanstdtest'",
        "name: 'intelliman-onboarding-prod'":f"name: '{APP}'",
        "value: 'PROD'":"value: 'TEST'",
    }
    for old,new in replacements.items(): source=replace_one(source,old,new)
    source=source.replace('__WhatsAppOnboarding__Prod__','__WhatsAppOnboarding__Test__')
    # Only the private TEST projection enables the fixed phase classifier.
    env="            { name: 'WAHA_PRINT_QR', value: 'False' }"
    source=replace_one(source,env,env+"\n            { name: 'INTELLIMAN_CATALOG_PAUSE_TRACE', value: 'TEST-PAUSE' }")
    if '__WhatsAppOnboarding__Prod__' in source or 'intellimanstdprod' in source:
        raise ValueError('Unexpected cross-environment reference.')
    return source


def selected_sender(source):
    source=replace_one(source,"@allowed(['standby', 'operator', 'worker'])","@allowed(['standby', 'operator'])")
    source=replace_one(source,"var stage = 'PROD'","var stage = 'TEST'")
    source=replace_one(source,"var senderName = 'intelliman-sender-${suffix}'",f"var senderName = '{APP}'")
    source=replace_one(source,"var consuming = mode == 'worker'","var consuming = false")
    source=replace_one(source,"name: 'onboarding-sender-prod'","name: 'onboarding-sender-test'")
    source=replace_one(source,"name: '${senderName}-bus'","name: 'intelliman-sender-test-bus'")
    # The exact PROD runtime bundle, not a mock: only deployment scope, mode and host names differ.
    return source


def materialize(out):
    path=Path(out)
    path.mkdir(mode=0o700,parents=True,exist_ok=False)
    bundler.main(path)
    (path/'CatalogSmokeOperatorTest.bicep').write_text(operator((ROOT/'OnboardingHostProd.bicep').read_text()))
    (path/'CatalogSmokeSenderTest.bicep').write_text(selected_sender((ROOT/'CatalogWorkerProd.bicep').read_text()))

if __name__=='__main__': materialize(sys.argv[1])
