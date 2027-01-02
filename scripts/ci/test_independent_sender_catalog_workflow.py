"""Static fixed source/workflow boundary checks only, no actual dispatch."""
from pathlib import Path
import re
import subprocess
import unittest

import independent_sender_catalog_caller as caller
import independent_sender_native_caller as native

_ROOT=Path(__file__).resolve().parents[2]
_WORKFLOW=_ROOT/native._WORKFLOW
_SOURCE=_WORKFLOW.read_text(encoding="utf-8")


class WorkflowTests(unittest.TestCase):
    def test_only_exact_four_manual_fields_and_one_protected_test_job(self):
        self.assertEqual(re.findall(r"^name: (.+)$",_SOURCE,re.M),[native._WORKFLOW_NAME])
        self.assertEqual(re.findall(r"^run-name: (.+)$",_SOURCE,re.M),["Independent TEST sender catalog readback"])
        event=_SOURCE.split("\non:\n",1)[1].split("\npermissions:",1)[0]
        self.assertEqual(re.findall(r"^  ([\w-]+):",event,re.M),["workflow_dispatch"])
        self.assertEqual(re.findall(r"^      ([\w-]+):",event,re.M),["target_environment","operation","expected_source","owner_intent_sha256"])
        self.assertEqual(re.findall(r"^        options: \[(.+)\]$",event,re.M),["test",caller._OPERATION])
        self.assertEqual(event.count("required: true"),4)
        self.assertEqual(re.findall(r"^  ([\w-]+):\n",_SOURCE.split("\njobs:\n",1)[1],re.M),[native._JOB])
        for exact in ("github.repository == 'niobium-nz/intelliman'","github.ref == 'refs/heads/main'","github.ref_protected","github.run_attempt == 1","github.event_name == 'workflow_dispatch'","inputs.target_environment == 'test'","inputs.operation == 'collect-sender-catalog'","inputs.expected_source == github.sha","    environment: test","  group: intelliman-test-services\n  cancel-in-progress: false","    runs-on: ubuntu-24.04","    timeout-minutes: 15"):
            self.assertIn(exact,_SOURCE)
        self.assertEqual(re.findall(r"^      ([a-z-]+): (read|write)$",_SOURCE,re.M),[("contents","read"),("actions","read"),("id-token","write")])

    def test_only_existing_exact_pinned_checkout_login_role_and_source_entry(self):
        self.assertEqual(re.findall(r"(?:^      - uses:|^        uses:) ([^\s]+)",_SOURCE,re.M),[
            "actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803","azure/login@a641126d1b8aa4d1fa005f4f92df94a3a4c4c906"])
        self.assertEqual(re.findall(r"^      - name: (.+)$",_SOURCE,re.M),list(caller._STEPS))
        for exact in ("          ref: ${{ github.sha }}\n          fetch-depth: 0\n          persist-credentials: false",
                      "          audience: api://AzureADTokenExchange","          client-id: ${{ secrets.AZURE_CLIENT_ID }}",
                      "          tenant-id: ${{ secrets.AZURE_TENANT_ID }}","          subscription-id: ${{ secrets.AZURE_SUBSCRIPTION_ID }}",
                      "      INTELLIMAN_SENDER_CATALOG_INTENT_SHA256: ${{ inputs.owner_intent_sha256 }}",
                      "      EXPECTED_SENDER_CATALOG_SOURCE: ${{ inputs.expected_source }}","      INTELLIMAN_SENDER_NATIVE_OPERATION: ${{ inputs.operation }}"):
            self.assertIn(exact,_SOURCE)
        self.assertEqual(set(re.findall(r"\$\{\{ secrets\.([A-Z_]+) \}\}",_SOURCE)),{"AZURE_CLIENT_ID","AZURE_TENANT_ID","AZURE_SUBSCRIPTION_ID"})
        self.assertEqual(set(re.findall(r"\$\{\{ vars\.([A-Z_]+) \}\}",_SOURCE)),{"AZURE_RESOURCE_GROUP","AZURE_LOCATION"})
        self.assertEqual(_SOURCE.count("GH_TOKEN: ${{ github.token }}"),2)
        self.assertNotIn("sparse-checkout",_SOURCE);self.assertNotIn("upload-artifact",_SOURCE)
        self.assertNotIn("continue-on-error",_SOURCE);self.assertNotIn("always()",_SOURCE)
        self.assertNotIn("GITHUB_OUTPUT",_SOURCE);self.assertNotIn("${{ inputs.owner_intent_sha256 }}\"",_SOURCE)

    def test_two_identical_fixed_original_git_entry_source_shells_only_different_phase(self):
        scripts=re.findall(r"^        run: \|\n((?:          .*\n)+)",_SOURCE,re.M)
        self.assertEqual(len(scripts),2)
        phases=[]
        for script in scripts:
            lines=[v[10:] for v in script.splitlines() if not v[10:].startswith('#')]
            body="\n".join(lines)+"\n"
            self.assertTrue(body.startswith("set -euo pipefail\numask 077\n"))
            for exact in ('test "$EXPECTED_SENDER_CATALOG_SOURCE" = "$GITHUB_SHA"',
                          'test "$INTELLIMAN_SENDER_NATIVE_OPERATION" = collect-sender-catalog',
                          'test "$(command -v az)" = /usr/bin/az','GIT_NO_LAZY_FETCH=1 GIT_ALLOW_PROTOCOL= GIT_ATTR_NOSYSTEM=1 GIT_NO_REPLACE_OBJECTS=1',
                          '/usr/bin/git --no-replace-objects --no-pager cat-file blob "$GITHUB_SHA:scripts/ci/independent_sender_catalog_entry.py"'):
                self.assertIn(exact,body)
            self.assertEqual(subprocess.run(("/bin/bash","-n"),input=body.encode(),capture_output=True,check=False).returncode,0)
            phase=body.splitlines()[-1];self.assertTrue(phase.startswith("  /usr/bin/python3 -I -S -B - "));phases.append(phase.split()[-1])
        self.assertEqual(phases,["preflight","observe"])
        self.assertEqual(re.sub(r"^          #.*\n","",scripts[0],flags=re.M).replace("- preflight\n","- observe\n"),scripts[1])
