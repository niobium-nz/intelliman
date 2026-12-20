"""IM-111 (#17). Exercise the second PROD stage with synthetic deployment history and resources."""
from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import patch

import prod_foundation as foundation
import prod_package as pack
import prod_preview as preview
import standby_candidate as standby
from test_prod_foundation import FoundationFixture


class TableFixture(FoundationFixture):
    def setUp(self):
        super().setUp()
        self.installed()
        self.env["OPERATION"] = preview.TABLE_INSTALL
        self.collection = self.scope + foundation.COLLECTION
        self.lists[self.collection] = []
        self.history = self.lists[self.scope + foundation.DEPLOYMENTS]
        self.deployment = self.scope + foundation.DEPLOYMENTS + "/" + foundation.TABLE_NAME
        self.ids = sorted(self.scope + t for t in foundation.TABLES)
        self.tables = dict(self.arm, resources=[{"name": path.split("/")[-1]} for path in self.ids])
        self.table_export = deepcopy(self.tables)
        self.plan["changes"] = [{"resourceId": path, "changeType": "Create", "after": {"id": path}}
                                for path in self.ids]
        self.plan["changes"].extend({"resourceId": self.scope + path, "changeType": "Ignore"}
                                    for path in (preview.BUS, preview.ACCOUNT))
        self.enterContext(patch.object(foundation, "TABLE_PIN", standby.sha(standby.canonical(self.tables).encode())))
        name = "intelliman-state.json"
        self.files[name] = json.dumps(dict(self.tables, metadata={"compiler": "fixture"})).encode()
        self.models["direct-state/" + name] = standby.sha(self.files[name])
        (self.output_dir / name).write_bytes(self.files[name])
        del self.files["manifest.json"]
        self.files["manifest.json"] = pack.manifest_bytes(self.files, self.env, self.release, pack.inspection(
            self.env["GITHUB_SHA"], int(self.env["INSPECTION_RUN"])))
        (self.output_dir / "manifest.json").write_bytes(self.files["manifest.json"])
        self.repack(self.files)

    def added(self):
        rows = [{"id": path} for path in self.ids]
        self.lists[self.collection] = rows
        self.history.append({"id": self.deployment, "name": foundation.TABLE_NAME})
        self.resources[self.deployment] = dict(mode="Incremental", provisioningState="Succeeded",
                                               outputResources=deepcopy(rows))
        for path in self.ids:
            self.resources[path] = dict(tableName=path.split("/")[-1], signedIdentifiers=[])

    def submit(self, method, path, version, properties):
        self.assertEqual((method, path, version), ("PUT", self.deployment, "2025-04-01"))
        self.assertEqual(properties, {"mode": "Incremental", "template": self.tables, "parameters": {}})
        self.added()
        return 201

    def cloud(self, *args):
        if args[:3] == ("deployment", "group", "what-if"):
            path = Path(args[args.index("--template-file") + 1])
            self.assertEqual(json.loads(path.read_bytes()), self.tables)
            self.assertIn("Incremental", args)
            self.assertIn("Provider", args)
            return self.plan
        if args[:3] == ("deployment", "group", "export") and args[-1] == foundation.TABLE_NAME:
            return self.table_export
        item = super().cloud(*args)
        if item.get("id") in self.ids:
            item.update(name=item["id"].split("/")[-1], type="Microsoft.Storage/storageAccounts/tableServices/tables")
        return item


class TableTests(TableFixture):
    def test_preview_install_and_inspection_are_distinct(self):
        self.assertEqual(preview.main(["verify", self.output_dir]), 0)
        self.assertEqual(foundation.main(["preflight"]), 0)
        self.azure.assert_not_called()
        self.rejected("preview")
        self.rejected("inspect")
        with patch.dict(self.env, OPERATION=preview.TABLE_PREVIEW, RELEASE_REVISION=""):
            self.assertEqual(foundation.main(["preview"]), 0)
            self.rejected("install")
            self.rejected("inspect")
        self.once.assert_not_called()
        self.assertEqual(foundation.main(["install"]), 0)
        self.env.update(OPERATION=preview.TABLE_INSPECT, RELEASE_REVISION="")
        self.assertEqual(foundation.main(["inspect"]), 0)
        self.rejected("install")
        self.rejected("preview")
        self.once.assert_called_once()

    def test_review_and_release_revision_required_before_login(self):
        for target, changes in ((self.env, dict(RELEASE_REVISION="")), (self.env, dict(GITHUB_RUN_ATTEMPT="2")),
                                (self.review, dict(prevent_self_review=False)), (self.archive, dict(expired=True))):
            with patch.dict(target, changes):
                self.failed("verify", self.output_dir)
                self.rejected("preflight")
                self.rejected("install")
        with patch.object(foundation, "TABLE_PIN", "f" * 64):
            self.rejected("preflight")
        self.azure.assert_not_called()
        self.once.assert_not_called()

    def test_previous_attempt_existing_tables_and_wrong_foundation(self):
        for rows in ([{"id": self.ids[0]}], [{"id": p} for p in self.ids], [{"id": "other"}]):
            with patch.dict(self.lists, {self.collection: rows}):
                self.rejected("install")
        for rows in ([], self.history + [{"name": foundation.TABLE_NAME.upper()}]):
            with patch.dict(self.lists, {self.scope + foundation.DEPLOYMENTS: rows}):
                self.rejected("install")
        for target, changes in ((self.resources[self.name], dict(provisioningState="Running")),
                                (self.resources[self.queue], dict(messageCount=1)), (self.export, dict(resources=[]))):
            with patch.dict(target, changes):
                self.rejected("install")
        self.once.assert_not_called()

    def test_only_two_creates_and_reviewed_ignored_resources(self):
        rows = self.plan["changes"]
        for changes in (rows[:1], rows + rows[-1:], rows + [dict(rows[-1], resourceId="foreign")],
                        rows[:2] + [dict(rows[-1], changeType="Modify")],
                        [dict(rows[0], changeType="Ignore")] + rows[1:], rows + rows[:1]):
            with patch.dict(self.plan, changes=changes):
                self.rejected("install")
        self.once.assert_not_called()

    def test_changed_foundation_and_racing_table_prevent_submission(self):
        for mutate in (lambda: self.resources[self.name].update(correlationId="new"),
                       lambda: self.lists[self.collection].append({"id": self.ids[0]}),
                       lambda: self.target.update(updated_at="changed"),
                       lambda: self.env.update(OPERATION=preview.TABLE_PREVIEW)):
            with patch.dict(self.resources, deepcopy(self.resources)), patch.dict(self.target), \
                    patch.dict(self.lists, deepcopy(self.lists)), patch.object(
                        foundation, "plan", side_effect=lambda *_: mutate()):
                self.rejected("install")
        self.once.assert_not_called()

    def test_inspection_detects_partial_extra_duplicate_or_changed_table_and_policies(self):
        self.env["OPERATION"] = preview.TABLE_INSPECT
        self.rejected("inspect")
        self.added()
        rows = self.lists[self.collection]
        for changed in ([], rows[:1], rows + rows[:1], rows + [{"id": "other"}]):
            with patch.dict(self.lists, {self.collection: changed}):
                self.rejected("inspect")
        for target, changes in ((self.resources[self.ids[0]], dict(signedIdentifiers=[{"id": "private-marker"}])),
                                (self.resources[self.ids[1]], dict(tableName="other")),
                                (self.resources[self.deployment], dict(outputResources=rows[:1])),
                                (self.table_export, dict(resources=[])), (self.export, dict(resources=[]))):
            with patch.dict(target, changes):
                self.rejected("inspect")
        self.once.assert_not_called()

    def test_lost_response_requires_independent_inspection(self):
        def timeout(*args):
            self.submit(*args)
            raise TimeoutError("private-marker")

        self.once.side_effect = timeout
        self.rejected("install")
        self.rejected("install")
        self.env["OPERATION"] = preview.TABLE_INSPECT
        self.assertEqual(foundation.main(["inspect"]), 0)
        self.once.assert_called_once()

    def test_live_replacement_with_unchanged_history_prevents_submission(self):
        other = "2026-12-02T00:00:00Z"
        for resource, changes in (
            (self.scope + preview.ACCOUNT, dict(creationTime=other)),
            (self.scope + preview.BUS, dict(createdAt=other)), (self.queue, dict(createdAt=other)),
            (self.identities[0], dict(clientId="00000000-0000-0000-0000-000000000050")),
            (self.identities[1], dict(principalId="00000000-0000-0000-0000-000000000060"))
        ):
            with patch.dict(self.resources[resource]), patch.object(
                    foundation, "plan", side_effect=lambda *_: self.resources[resource].update(changes)):
                self.rejected("install")
        self.once.assert_not_called()

    def test_replacement_during_submission_cannot_report_success_or_cause_replay(self):
        def replaced(*args):
            result = self.submit(*args)
            self.resources[self.scope + preview.ACCOUNT]["creationTime"] = "2026-12-02T00:00:00Z"
            return result

        self.once.side_effect = replaced
        self.rejected("install")
        self.rejected("install")
        self.once.assert_called_once()
