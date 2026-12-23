"""IM-111 (#17). Only synthetic management responses and disposable local package bytes."""
from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import prod_foundation as foundation
import prod_hosting as hosting
import prod_package as pack
import prod_preview as preview
import standby_candidate as standby
from test_prod_tables import TableFixture


class HostingFixture(TableFixture):
    def setUp(self):
        super().setUp()
        self.added()
        self.env["OPERATION"] = preview.HOSTING_INSTALL
        self.path = self.scope + foundation.DEPLOYMENTS + "/" + hosting.NAME
        self.host_ids = sorted(self.scope + p for p in hosting.TARGETS)
        self.host_arm = dict(self.arm, resources=[{"name": p.split("/")[-1]} for p in self.host_ids],
                             parameters={"provision": {"type": "bool", "defaultValue": False}})
        self.host_export = deepcopy(self.host_arm)
        self.plan["changes"] = [{"resourceId": p, "changeType": "Create", "after": {"id": p}}
                                for p in self.host_ids]
        self.plan["changes"].extend({"resourceId": self.scope + p, "changeType": "Ignore"}
                                    for p in foundation.TARGETS | foundation.TABLES)
        self.enterContext(patch.object(hosting, "PIN", standby.sha(standby.canonical(self.host_arm).encode())))
        name = "intelliman-prod-hosting.json"
        self.files[name] = json.dumps(dict(self.host_arm, metadata={"compiler": "fixture"})).encode()
        self.models["hosting/" + name] = standby.sha(self.files[name])
        (self.output_dir / name).write_bytes(self.files[name])
        del self.files["manifest.json"]
        self.files["manifest.json"] = pack.manifest_bytes(self.files, self.env, self.release, pack.inspection(
            self.env["GITHUB_SHA"], int(self.env["INSPECTION_RUN"])))
        (self.output_dir / "manifest.json").write_bytes(self.files["manifest.json"])
        self.repack(self.files)
        self.inventory = self.group["id"] + "/resources"

    def hosted(self):
        rows = [{"id": p} for p in self.host_ids]
        self.lists[self.inventory] = self.lists[self.inventory] + deepcopy(rows)
        self.history.append({"id": self.path, "name": hosting.NAME})
        self.resources[self.path] = dict(mode="Incremental", provisioningState="Succeeded",
                                         parameters={"provision": {"value": True}}, outputResources=rows)
        self.lists[self.scope + hosting.ENVIRONMENT + "/daprComponents"] = []
        self.lists[self.scope + hosting.IDENTITY + "/federatedIdentityCredentials"] = []
        self.lists[self.scope + hosting.MOUNTS] = [{"id": self.scope + hosting.MOUNT}]
        self.lists[self.scope + hosting.SHARES] = [{"id": self.scope + hosting.SHARE}]
        self.resources[self.scope + hosting.ENVIRONMENT] = dict(
            provisioningState="Succeeded", workloadProfiles=[dict(name="Consumption", workloadProfileType="Consumption")])
        self.resources[self.scope + hosting.IDENTITY] = dict(
            tenantId=self.account["tenantId"], clientId=str(UUID(int=30)), principalId=str(UUID(int=31)))
        self.resources[self.scope + hosting.FILES] = dict(
            provisioningState="Succeeded", allowSharedKeyAccess=True, allowBlobPublicAccess=False,
            allowCrossTenantReplication=False, minimumTlsVersion="TLS1_2", supportsHttpsTrafficOnly=True,
            creationTime="2026-12-01T00:01:00Z")
        self.resources[self.scope + hosting.SHARE] = dict(
            enabledProtocols="SMB", shareQuota=1, accessTier="TransactionOptimized", signedIdentifiers=[],
            lastModifiedTime="2026-12-01T00:02:00Z")
        self.resources[self.scope + hosting.MOUNT] = dict(
            azureFile=dict(accountName=hosting.ACCOUNT, shareName="sender", accessMode="ReadWrite"))

    def submit(self, method, path, version, properties):
        self.assertEqual((method, path, version), ("PUT", self.path, "2025-04-01"))
        self.assertEqual(properties, dict(mode="Incremental", template=self.host_arm,
                                          parameters={"provision": {"value": True}}))
        self.hosted()
        return 201

    def cloud(self, *args):
        if args[:3] == ("deployment", "group", "what-if"):
            self.assertEqual(json.loads(Path(args[args.index("--template-file") + 1]).read_bytes()), self.host_arm)
            self.assertEqual(args[args.index("--parameters") + 1], "provision=true")
            self.assertIn("Incremental", args)
            self.assertIn("Provider", args)
            return self.plan
        if args[:3] == ("deployment", "group", "export") and args[-1] == hosting.NAME:
            return self.host_export
        item = super().cloud(*args)
        if item.get("id") == self.scope + hosting.ENVIRONMENT:
            item.update(systemData={"createdAt": "2026-12-01T00:00:00.1234567",
                                    "lastModifiedAt": "2026-12-01T00:00:01.1234567"})
        if item.get("id") == self.scope + hosting.SHARE:
            item["etag"] = '"0x123AB"'
        if item.get("id") == self.scope + hosting.FILES:
            item.update(kind="StorageV2", sku={"name": "Standard_LRS"}, tags={"purpose": "intelliman-direct-sender"})
        return item


class HostingTests(HostingFixture):
    def test_separate_preview_install_and_inspect(self):
        self.assertEqual(preview.main(["verify", self.output_dir]), 0)
        self.assertEqual(foundation.main(["preflight"]), 0)
        self.azure.assert_not_called()
        self.rejected("preview")
        self.rejected("inspect")
        with patch.dict(self.env, OPERATION=preview.HOSTING_PREVIEW, RELEASE_REVISION=""):
            self.assertEqual(foundation.main(["preview"]), 0)
            self.rejected("inspect")
            self.rejected("install")
        self.once.assert_not_called()
        self.assertEqual(foundation.main(["install"]), 0)
        self.env.update(OPERATION=preview.HOSTING_INSPECT, RELEASE_REVISION="")
        self.assertEqual(foundation.main(["inspect"]), 0)
        self.rejected("install")
        self.rejected("preview")
        self.once.assert_called_once()
        self.assertNotIn("listKeys", str(self.azure.call_args_list))

    def test_arm_hosting_bool_export_round_trips_without_relaxing_template_check(self):
        self.host_export["parameters"]["provision"]["type"] = "Bool"
        self.assertEqual(foundation.main(["install"]), 0)
        self.env.update(OPERATION=preview.HOSTING_INSPECT, RELEASE_REVISION="")
        self.assertEqual(foundation.main(["inspect"]), 0)
        self.assertEqual(self.host_export["parameters"]["provision"]["type"], "Bool")
        self.assertEqual(self.host_arm["parameters"]["provision"]["type"], "bool")

        for drift in ({"type": "BOOL"}, {"type": "string"}, {"defaultValue": True},
                      {"defaultValue": 0}, {"allowedValues": [True]}):
            with self.subTest(drift=drift), patch.dict(self.host_export["parameters"]["provision"], drift):
                self.rejected("inspect")
        with patch.dict(self.host_export["resources"][0], {"name": "unexpected-host"}):
            self.rejected("inspect")
        with patch.dict(self.export, {"parameters": {"provision": {"type": "Bool", "defaultValue": False}}}):
            self.rejected("inspect")
        self.once.assert_called_once()

    def test_authorization_and_both_pins_are_required_before_login(self):
        for target, changes in ((self.env, dict(RELEASE_REVISION="")), (self.env, dict(GITHUB_RUN_ATTEMPT="2")),
                                (self.review, dict(prevent_self_review=False)), (self.archive, dict(expired=True))):
            with patch.dict(target, changes):
                self.failed("verify", self.output_dir)
                self.rejected("preflight")
                self.rejected("install")
        for module, key in [(hosting, "PIN"), (foundation, "PIN"), (foundation, "TABLE_PIN")]:
            with patch.object(module, key, "a" * 64):
                self.rejected("preflight")
        self.azure.assert_not_called()
        self.once.assert_not_called()

    def test_requires_both_deployments_current_tables_and_unoccupied_target(self):
        for item, changes in [(self.table_export, {"resources": []}), (self.export, {"resources": []}),
                              (self.resources[self.ids[1]], {"signedIdentifiers": ["private-marker"]}),
                              (self.resources[self.queue], {"messageCount": 1}),
                              (self.lists, {self.collection: []}),
                              (self.lists, {self.inventory: self.lists[self.inventory] + [{"id": self.host_ids[0]}]}),
                              (self.lists, {self.scope + foundation.DEPLOYMENTS: self.history + [{"name": hosting.NAME}]})]:
            with patch.dict(item, changes):
                self.rejected("install")
        self.once.assert_not_called()

    def test_rejects_unplanned_changes_incomplete_results_and_ignored_worker(self):
        changes = self.plan["changes"]
        for altered in [changes[1:], changes + [changes[1]], [dict(changes[0], changeType="Modify"), *changes[1:]],
                        changes + [dict(resourceId=self.scope + "Microsoft.App/containerApps/x", changeType="Ignore")]]:
            with patch.dict(self.plan, changes=altered):
                self.rejected("install")
        self.once.assert_not_called()

    def test_ambiguous_put_stops_and_inspection_does_not_repeat_the_write(self):
        def lost(*args):
            self.submit(*args)
            raise TimeoutError("private-marker")
        self.once.side_effect = lost
        self.rejected("install")
        self.rejected("install")
        self.env.update(OPERATION=preview.HOSTING_INSPECT, RELEASE_REVISION="")
        self.assertEqual(foundation.main(["inspect"]), 0)
        self.once.assert_called_once()

    def test_changed_history_account_mount_share_or_identity_is_rejected(self):
        self.hosted()
        self.env.update(OPERATION=preview.HOSTING_INSPECT, RELEASE_REVISION="")
        for key, drift in [(hosting.FILES, {"allowBlobPublicAccess": True}),
                           (hosting.FILES, {"allowCrossTenantReplication": True}),
                           (hosting.FILES, {"allowSharedKeyAccess": False}),
                           (hosting.IDENTITY, {"clientId": self.resources[self.identities[0]]["clientId"]}),
                           (hosting.IDENTITY, {"tenantId": str(UUID(int=42))}),
                           (hosting.ENVIRONMENT, {"daprAIConnectionString": "private-marker"}),
                           (hosting.ENVIRONMENT, {"workloadProfiles": []}),
                           (hosting.SHARE, {"shareQuota": True}),
                           (hosting.SHARE, {"lastModifiedTime": "2026-02-31T00:00:00Z"}),
                           (hosting.FILES, {"creationTime": "private-marker"}),
                           (hosting.SHARE, {"shareQuota": 10}), (hosting.SHARE, {"enabledProtocols": "NFS"}),
                           (hosting.SHARE, {"signedIdentifiers": [{"id": "private-marker"}]})]:
            with patch.dict(self.resources[self.scope + key], drift):
                self.rejected("inspect")
        for key in ("shareName", "accountName", "accessMode", "accountKey"):
            with patch.dict(self.resources[self.scope + hosting.MOUNT]["azureFile"], {key: "private-marker"}):
                self.rejected("inspect")
        for row, change in [(self.resources[self.path], {"parameters": {"provision": {"value": False}}}),
                            (self.resources[self.path], {"outputResources": []}), (self.host_export, {"resources": []})]:
            with patch.dict(row, change):
                self.rejected("inspect")
        self.once.assert_not_called()

    def test_unexpected_child_resources_and_any_worker_rejected(self):
        self.hosted()
        self.env.update(OPERATION=preview.HOSTING_INSPECT, RELEASE_REVISION="")
        for path in (hosting.MOUNTS, hosting.SHARES, hosting.IDENTITY + "/federatedIdentityCredentials",
                     hosting.ENVIRONMENT + "/daprComponents", None):
            key = self.scope + path if path else self.inventory
            with patch.dict(self.lists, {key: self.lists[key] + [{"id": "private-marker"}]}):
                self.rejected("inspect")
        self.once.assert_not_called()

    def test_prerequisite_replacement_after_preview_prevents_submission(self):
        def race(*args):
            item = self.cloud(*args)
            if args[:3] == ("deployment", "group", "what-if"):
                self.resources[self.deployment]["timestamp"] = "private-marker"
            return item
        self.azure.side_effect = race
        self.rejected("install")
        self.once.assert_not_called()

    def test_same_name_replacement_with_changed_version_fails_readback(self):
        self.hosted()
        self.env.update(OPERATION=preview.HOSTING_INSPECT, RELEASE_REVISION="")
        for path, change in [(hosting.SHARE, {"etag": '"0xACE"'}),
                             (hosting.MOUNT, {"etag": '"new"'}),
                             (hosting.MOUNT, {"systemData": {"lastModifiedAt": "2026-12-01T00:01:01Z"}}),
                             (hosting.ENVIRONMENT, {"systemData": {"createdAt": "2026-12-01T00:00:00.1234567",
                                                                   "lastModifiedAt": "2026-12-01T00:10:00"}})]:
            with self.subTest(target=path):
                seen = 0

                def replace(*args):
                    nonlocal seen
                    item = self.cloud(*args)
                    if item.get("id") == self.scope + path:
                        seen += 1
                        if seen == 2:
                            item.update(change)
                    return item

                self.azure.side_effect = replace
                self.rejected("inspect")
                self.assertEqual(seen, 2)
        self.once.assert_not_called()
