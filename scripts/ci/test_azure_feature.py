"""IM-111. CI-triggered verification reads management metadata only."""
from contextlib import redirect_stdout
from io import StringIO
import os
import unittest
from unittest.mock import patch

import azure_feature as feature
from azure_feature import direct, host, sender, state
from test_azure_direct import bus, SCOPE


class FeatureTests(unittest.TestCase):
    def setUp(self):
        self.log = self.enterContext(redirect_stdout(StringIO()))
        self.tenant = "11111111-1111-1111-1111-111111111111"
        self.client = "22222222-2222-2222-2222-222222222222"
        self.enterContext(patch.dict(os.environ, GITHUB_REPOSITORY="niobium-nz/intelliman",
            GITHUB_EVENT_NAME="workflow_run", GITHUB_SHA="a"*40, VERIFIED_SHA="b"*40, VERIFIED_LANE="feature",
            GITHUB_REF="refs/heads/main", GITHUB_REF_PROTECTED="true", EXPECTED_TENANT=self.tenant,
            EXPECTED_SUBSCRIPTION="test", RESOURCE_GROUP=host.GROUP, LOCATION=host.REGION,
            AZURE_RESOURCE_PREFIX="intelliman"))
        self.cli = self.enterContext(patch.object(host, "az", side_effect=self.read))
        self.enterContext(patch.object(sender, "get", side_effect=AssertionError("Unexpected sender request")))
        self.enterContext(patch("subprocess.run", side_effect=AssertionError("Unexpected subprocess")))
        self.tables = host.STORAGE + "/tableServices/default/tables"
        self.dispatch = host.BUS + "/queues/dispatchpostcommand"
        self.blob = host.STORAGE + "/blobServices/default/containers/intelliman-media"
        self.component = bus()
        self.component["metadata"][0]["value"] = self.client
        storage = dict(provisioningState="Succeeded", allowBlobPublicAccess=False,
                       supportsHttpsTrafficOnly=True, minimumTlsVersion="TLS1_2")
        self.items = {
            host.BUS: dict(provisioningState="Succeeded", disableLocalAuth=True),
            self.dispatch: dict(status="Active", lockDuration="PT1M", maxDeliveryCount=10),
            host.BUS + "/queues/preprocesspostcommand": dict(status="Active"),
            host.STORAGE: dict(storage, allowSharedKeyAccess=False),
            self.blob: dict(publicAccess="None"),
            host.ENVIRONMENT: dict(provisioningState="Succeeded", defaultDomain="test.westus2.azurecontainerapps.io",
                                   workloadProfiles=[dict(workloadProfileType="Consumption")]),
            sender.IDENTITY: dict(clientId=self.client, tenantId=self.tenant),
            sender.FILES: dict(storage, allowSharedKeyAccess=True),
            sender.SHARE: dict(shareQuota=1, enabledProtocols="SMB"),
            sender.MOUNT: dict(azureFile=dict(accountName=sender.ACCOUNT, shareName="sender", accessMode="ReadWrite")),
            direct.COMPONENT: self.component,
        }
        self.collections = {
            self.tables: [self.tables + "/" + table for table in state.TABLES],
            direct.COMPONENTS: [direct.COMPONENT, *[direct.COMPONENTS + "/" + host.hosting_ids(role)[0] + "-bus"
                                                   for role in host.ROLES]],
        }
        self.visited = set()

    def read(self, *args):
        if args == ("account", "show"):
            return dict(environmentName="AzureCloud", id="test", tenantId=self.tenant)
        if args == ("group", "show", "--name", host.GROUP):
            return dict(id=SCOPE.removesuffix("/providers/"), location=host.REGION)
        self.assertEqual(args[:4], ("rest", "--method", "get", "--url"))
        self.assertEqual(len(args), 5)
        prefix = "https://management.azure.com" + SCOPE
        self.assertTrue(args[4].startswith(prefix))
        key = args[4][len(prefix):].split("?", 1)[0]
        self.visited.add(key)
        if key in self.collections:
            return dict(value=[dict(id=SCOPE + path, name=path.split("/")[-1]) for path in self.collections[key]])
        return dict(id=SCOPE + key, location=host.REGION, properties=self.items[key], kind="StorageV2",
                    tags=dict(purpose=sender.PURPOSE), sku=dict(name="Basic" if key == host.BUS else "Standard_LRS"))

    def test_inventory_uses_only_management_reads(self):
        feature.run()
        self.assertEqual(self.visited, self.items.keys() | self.collections.keys())
        output = self.log.getvalue()
        for value in ("a"*40, "b"*40, "PASS - existing TEST queues"):
            self.assertIn(value, output)
        for value in (self.tenant, self.client, "test.westus2", SCOPE):
            self.assertNotIn(value, output)

    def test_current_main_inventory_uses_the_same_read_only_path(self):
        with patch.dict(os.environ, VERIFIED_SHA="a"*40, VERIFIED_LANE="main"):
            feature.run()
        self.assertEqual(self.visited, self.items.keys() | self.collections.keys())
        self.assertIn("Verified main commit", self.log.getvalue())

    def test_checked_pin_inventory_is_direct_exact_main_read_only(self):
        with patch.dict(os.environ, GITHUB_EVENT_NAME="repository_dispatch", GITHUB_RUN_ATTEMPT="1",
                        VERIFIED_SHA="a"*40, VERIFIED_LANE="main"):
            feature.run()
        self.assertEqual(self.visited, self.items.keys() | self.collections.keys())

    def test_checked_pin_rejects_feature_stale_or_replayed_before_cli(self):
        for changes in ({"VERIFIED_LANE":"feature"},{"VERIFIED_SHA":"b"*40},{"GITHUB_RUN_ATTEMPT":"2"}):
            context=dict(GITHUB_EVENT_NAME="repository_dispatch",GITHUB_RUN_ATTEMPT="1",VERIFIED_SHA="a"*40,VERIFIED_LANE="main")
            context.update(changes)
            with self.subTest(changes=changes),patch.dict(os.environ,context),self.assertRaises(RuntimeError):
                feature.run()
        self.cli.assert_not_called()

    def test_reject_wrong_context_before_cli(self):
        for key, value in [("GITHUB_REF", "refs/heads/feature/test"), ("GITHUB_REF_PROTECTED", "false"),
                ("GITHUB_REPOSITORY", "fork/intelliman"), ("GITHUB_EVENT_NAME", "pull_request"),
                ("GITHUB_SHA", "short"), ("VERIFIED_SHA", "b"*40+"\n"), ("VERIFIED_LANE", "pull_request"),
                ("VERIFIED_LANE", "main")]:
            with self.subTest(key=key), patch.dict(os.environ, {key: value}), self.assertRaises(RuntimeError):
                feature.run()
        self.cli.assert_not_called()

    def test_no_partial_baseline_pass(self):
        for target, change in [(self.items[self.dispatch], dict(lockDuration="PT5M")),
                (self.items[self.blob], dict(publicAccess="Blob")), (self.items[sender.SHARE], dict(shareQuota=2)),
                (self.component, dict(scopes=["other"])), (self.collections, {self.tables: []}),
                (self.collections, {direct.COMPONENTS: self.collections[direct.COMPONENTS][1:]})]:
            with patch.dict(target, change), self.assertRaises(RuntimeError):
                feature.run()
        self.assertNotIn("PASS - existing TEST queues", self.log.getvalue())
