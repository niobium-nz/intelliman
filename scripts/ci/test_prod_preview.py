"""IM-111 (#17). Exercise promotion readback and ARM planning without a cloud login."""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import stat
from unittest.mock import patch
from uuid import UUID
import zipfile

import prod_package as pack
import prod_preview as preview
import standby_candidate as standby
from test_prod_package import PackageFixture


class PreviewFixture(PackageFixture):
    def setUp(self):
        super().setUp()
        self.assertEqual(pack.main([self.root, self.output_dir]), 0)
        self.review = {"id": 2, "type": "required_reviewers", "prevent_self_review": True,
                       "reviewers": [{"type": "User", "reviewer": {"id": 3}}]}
        self.target = {"id": 1, "name": "prod", "updated_at": "v1", "can_admins_bypass": False,
                       "deployment_branch_policy": {"custom_branch_policies": True, "protected_branches": False},
                       "protection_rules": [self.review]}
        self.policy = {"id": 4, "type": "branch", "name": "main"}
        self.policies = {"total_count": 1, "branch_policies": [self.policy]}
        self.origin = dict(self.item["workflow_run"], id=8)
        self.archive = {"id": 10, "name": "prod-standby-" + self.env["GITHUB_SHA"] + "-8",
                        "workflow_run": self.origin, "expired": False}
        self.remote.update({"actions/artifacts/10": self.archive, "environments/prod": self.target,
                            "environments/prod/deployment-branch-policies": self.policies})
        self.files = {p.name: p.read_bytes() for p in self.output_dir.iterdir()}
        self.repack(self.files)
        self.output_path = self.root / "outputs"
        tenant, subscription, client = [str(UUID(int=n)) for n in range(1, 4)]
        self.env.update(OPERATION=preview.PREVIEW, EXPECTED_TENANT=tenant, EXPECTED_SUBSCRIPTION=subscription,
                        EXPECTED_CLIENT=client, RESOURCE_GROUP=preview.GROUP, LOCATION="westus2",
                        GITHUB_REPOSITORY_ID="99", PACKAGE_ID="10", GITHUB_OUTPUT=str(self.output_path),
                        APPROVAL_POLICY=preview.policy())
        self.account = {"environmentName": "AzureCloud", "tenantId": tenant, "id": subscription,
                        "state": "Enabled", "user": {"name": client, "type": "servicePrincipal"}}
        group = f"/subscriptions/{subscription}/resourceGroups/rg-intelliman-prod"
        self.group = {"id": group, "location": "westus2", "properties": {"provisioningState": "Succeeded"}}
        self.scope = group + "/providers/"
        self.inventory = {"value": []}
        self.plans = {}
        for name, targets in preview.PLANS.items():
            self.plans[name] = {"status": "Succeeded", "changes": [
                {"resourceId": self.scope + path, "changeType": "Create", "after": {"id": self.scope + path}}
                for path in sorted(targets)]}
        self.azure = self.enterContext(patch.object(preview.host, "az", side_effect=self.provider))
        self.requests.reset_mock()

    def github(self, path):
        if path == "actions/artifacts/10/zip":
            return self.zip_data
        return super().github(path)

    def repack(self, files):
        data = BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            for name, content in files.items():
                entry = zipfile.ZipInfo(name)
                entry.external_attr = (stat.S_IFREG | 0o600) << 16
                archive.writestr(entry, content)
        self.zip_data = data.getvalue()
        self.env["PACKAGE_DIGEST"] = standby.sha(self.zip_data)
        self.archive.update(size_in_bytes=len(self.zip_data), digest="sha256:" + self.env["PACKAGE_DIGEST"])

    def provider(self, *args):
        if args == ("account", "show"):
            return self.account
        if args[:2] == ("group", "show"):
            self.assertEqual(args[2:], ("--name", preview.GROUP, "--subscription", self.account["id"]))
            return self.group
        if args[0] == "rest":
            url = "https://management.azure.com" + self.group["id"] + "/resources?api-version=2021-04-01"
            self.assertEqual(args[1:], ("--method", "get", "--url", url))
            return self.inventory
        self.assertEqual(args[:3], ("deployment", "group", "what-if"))
        path = Path(args[args.index("--template-file") + 1])
        self.assertEqual(args[3:9], ("--subscription", self.account["id"], "--resource-group", preview.GROUP,
                                    "--template-file", str(path)))
        self.assertEqual(path.read_bytes(), self.files[path.name])
        return self.plans[path.name]

    def failed(self, *args):
        self.assertEqual(preview.main(list(args)), 2)
        self.assertNotIn("private-marker", self.output.getvalue() + self.error.getvalue())


class ProductionPreviewTests(PreviewFixture):
    def test_default_readback_never_references_environment(self):
        self.env["OPERATION"] = "prepare"
        self.assertEqual(preview.main(["verify", self.output_dir]), 0)
        self.assertFalse(self.output_path.exists())
        self.assertFalse(any(c.args[0].startswith("environments/") for c in self.requests.call_args_list))
        self.failed("preview")
        self.azure.assert_not_called()

    def test_exact_approved_package_and_only_seven_proposed_creates(self):
        self.assertEqual(preview.main(["verify", self.output_dir]), 0)
        self.assertEqual(self.output_path.read_text(), "policy=" + self.env["APPROVAL_POLICY"] + "\n")
        self.assertEqual(preview.main(["preflight"]), 0)
        self.azure.assert_not_called()
        self.assertEqual(preview.main(["preview"]), 0)
        calls = [c.args for c in self.azure.call_args_list]
        self.assertEqual([c[0] for c in calls], ["account", "group", "rest"] + ["deployment"] * 3
                         + ["account", "group", "rest"])
        paths = [Path(c[8]) for c in calls[3:6]]
        self.assertEqual({p.name for p in paths}, {"intelliman-servicebus.json", "intelliman-storage.json",
                                                  "intelliman-edge-identities.json"})
        self.assertTrue(all(not p.exists() for p in paths))
        self.assertEqual(sum(len(p["changes"]) for p in self.plans.values()), 7)

    def test_absent_or_relaxed_environment_never_produces_admission(self):
        for target, changes in (
            (self.target, dict(can_admins_bypass=True)), (self.target, dict(name="test")),
            (self.target, dict(deployment_branch_policy=None)), (self.target, dict(protection_rules=[])),
            (self.review, dict(reviewers=[])), (self.policy, dict(type="tag")), (self.policy, dict(name="*")),
            (self.policies, dict(total_count=2)), (self.policies, dict(branch_policies=[self.policy] * 2))
        ):
            with patch.dict(target, changes):
                self.failed("verify", self.output_dir)
        del self.remote["environments/prod"]
        self.failed("verify", self.output_dir)
        self.assertFalse(self.output_path.exists())
        self.azure.assert_not_called()

    def test_preview_receipt_allows_preparation_and_readback_but_never_installation(self):
        self.archive_step["name"] = "Archive standby after TEST inspection (preview)"
        receipt = standby.receipt(self.files[standby.WORKER], self.release, self.env["GITHUB_SHA"], 7, "preview")
        self.upload([("candidate.json", receipt), self.members[1]])
        root = self.root.parent / "preview"
        self.assertEqual(pack.main([self.root, root]), 0)
        files = {p.name: p.read_bytes() for p in root.iterdir()}
        self.repack(files)
        for op in ("prepare", preview.INSPECT, preview.TABLE_INSPECT, preview.HOSTING_INSPECT):
            with patch.dict(self.env, OPERATION=op):
                self.assertEqual(preview.package(self.env), files)
        self.env["RELEASE_REVISION"] = self.env["GITHUB_SHA"]
        for op in preview.INSTALLATIONS:
            with patch.dict(self.env, OPERATION=op):
                self.assertEqual(preview.main(["verify", root]), 2)
                with self.assertRaisesRegex(RuntimeError, "installed TEST release"):
                    preview.package(self.env)
        self.assertFalse(self.output_path.exists())
        self.azure.assert_not_called()

    def test_protection_and_source_rechecked_after_waiting(self):
        for obj, changes in (
            (self.target, dict(id=3)), (self.target, dict(updated_at="v2")), (self.review, dict(id=5)),
            (self.review, dict(reviewers=[{"type": "Team", "reviewer": {"id": 3}}])),
            (self.branch, dict(protected=False)), (self.branch["commit"], dict(sha="0" * 40)),
            (self.item, dict(expired=True)), (self.env, dict(GITHUB_RUN_ATTEMPT="2")),
            (self.env, dict(OPERATION="private-marker")), (self.env, dict(RESOURCE_GROUP=preview.host.GROUP)),
            (self.env, dict(LOCATION="other")), (self.env, dict(EXPECTED_CLIENT="private-marker"))
        ):
            with patch.dict(obj, changes):
                self.failed("preflight")
                self.failed("preview")
        self.azure.assert_not_called()

    def test_refuse_unbound_artifacts_even_with_valid_zip(self):
        for target, changes in (
            (self.env, dict(PACKAGE_ID="../private-marker")), (self.env, dict(PACKAGE_DIGEST="0" * 64)),
            (self.archive, dict(id=11)), (self.archive, dict(expired=True)), (self.archive, dict(name="other")),
            (self.origin, dict(head_branch="feature/foo")), (self.origin, dict(id=7)),
            (self.origin, dict(head_repository_id=1)), (self.origin, dict(head_sha="0" * 40))
        ):
            with patch.dict(target, changes):
                self.failed("preflight")
        self.zip_data += b"x"
        self.failed("preflight")
        self.azure.assert_not_called()

    def test_reject_changed_manifest_files_or_unapproved_member(self):
        for name in [*self.files, "../private-marker"]:
            self.repack({**self.files, name: b"private-marker"})
            self.failed("preflight")
        changed = deepcopy(self.files)
        changed["intelliman-storage.json"] = b"private-marker"
        manifest = json.loads(changed["manifest.json"])
        manifest["files"]["intelliman-storage.json"] = standby.sha(b"private-marker")
        changed["manifest.json"] = (standby.canonical(manifest) + "\n").encode()
        self.repack(changed)
        self.failed("preflight")
        self.azure.assert_not_called()

    def test_check_actual_identity_scope_and_empty_unpaged_inventory(self):
        for target, changes in (
            (self.account, dict(tenantId="other")), (self.account, dict(id="other")),
            (self.account["user"], dict(type="user")), (self.account["user"], dict(name="other")),
            (self.group, dict(location="other")), (self.group, dict(id="other")),
            (self.inventory, dict(value=[{}])), (self.inventory, dict(nextLink="private-marker"))
        ):
            with patch.dict(target, changes):
                self.failed("preview")
        self.assertFalse(any(c.args[0] == "deployment" for c in self.azure.call_args_list))

    def test_no_partial_duplicate_out_of_scope_ignored_or_inconclusive_changes(self):
        plan = self.plans["intelliman-servicebus.json"]
        rows = plan["changes"]
        row = rows[0]
        for target, changes in (
            (plan, dict(status="Failed")), (plan, dict(error="private-marker")), (plan, dict(diagnostics=[{}])),
            (plan, dict(potentialChanges=[{}])), (plan, dict(changes=rows[:1])), (plan, dict(changes=rows * 2)),
            (row, dict(before={})), (row, dict(unsupportedReason="private-marker")),
            (row, dict(resourceId="other")), (row["after"], dict(id="other")),
            *((row, dict(changeType=kind)) for kind in ("Ignore", "Modify", "Delete", "NoChange"))
        ):
            with patch.dict(target, changes):
                self.failed("preview")

    def test_final_inventory_drift_or_provider_failure_cannot_report_success(self):
        with patch.object(preview.host, "get_list", side_effect=[[], [{}]]):
            self.failed("preview")
        self.azure.side_effect = RuntimeError("private-marker")
        self.failed("preview")
        self.assertNotIn("seven proposed", self.output.getvalue())
