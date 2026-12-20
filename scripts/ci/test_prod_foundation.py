"""IM-111. Run the single-write path against synthetic packages and management responses."""
from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import prod_foundation as foundation
import prod_package as pack
import prod_preview as preview
import standby_candidate as standby
from test_prod_preview import PreviewFixture


class FoundationFixture(PreviewFixture):
    def setUp(self):
        super().setUp()
        self.env.update(OPERATION=preview.INSTALL, RELEASE_REVISION=self.env["GITHUB_SHA"])
        self.arm = {"$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json#",
                    "contentVersion": "1.0.0.0", "resources": []}
        for name, paths in preview.PLANS.items():
            resources = [{"type": path.split("/")[0], "name": path.split("/")[-1]} for path in sorted(paths)]
            self.files[name] = json.dumps(dict(self.arm, resources=resources, outputs={"ignored": {}})).encode()
            self.arm["resources"].extend(resources)
            path, = [p for p in pack.PREREQUISITES if p.endswith("/" + name)]
            self.models[path] = standby.sha(self.files[name])
            (self.output_dir / name).write_bytes(self.files[name])
        del self.files["manifest.json"]
        self.files["manifest.json"] = pack.manifest_bytes(self.files, self.env, self.release, pack.inspection(
            self.env["GITHUB_SHA"], int(self.env["INSPECTION_RUN"])))
        (self.output_dir / "manifest.json").write_bytes(self.files["manifest.json"])
        self.repack(self.files)
        self.enterContext(patch.object(foundation, "PIN", standby.sha(standby.canonical(self.arm).encode())))
        self.name = self.scope + foundation.DEPLOYMENTS + "/" + foundation.NAME
        self.resources = {}
        self.lists = {self.group["id"] + "/resources": [], self.scope + foundation.DEPLOYMENTS: []}
        self.plan = {"status": "Succeeded", "changes": [c for p in self.plans.values() for c in p["changes"]]}
        self.export = deepcopy(self.arm)
        self.once = self.enterContext(patch.object(foundation, "write_once", side_effect=self.submit))
        self.sleep = self.enterContext(patch.object(foundation.time, "sleep"))
        self.azure.side_effect = self.cloud

    def installed(self):
        outputs = [{"id": self.scope + p} for p in sorted(foundation.TARGETS)]
        self.lists[self.scope + foundation.DEPLOYMENTS] = [{"id": self.name, "name": foundation.NAME}]
        self.lists[self.group["id"] + "/resources"] = outputs
        self.resources[self.name] = dict(mode="Incremental", provisioningState="Succeeded", outputResources=outputs)
        self.resources[self.scope + preview.ACCOUNT] = dict(
            provisioningState="Succeeded", allowBlobPublicAccess=False, allowSharedKeyAccess=False,
            minimumTlsVersion="TLS1_2", supportsHttpsTrafficOnly=True, creationTime="2026-12-01T00:00:00.1234567Z")
        self.resources[self.scope + preview.BLOB] = {}
        self.resources[self.scope + preview.BLOB + "/containers/intelliman-media"] = {"publicAccess": "None"}
        bus = self.scope + preview.BUS
        self.resources[bus] = dict(provisioningState="Succeeded", disableLocalAuth=True,
                                   createdAt="2026-12-01T00:00:01Z")
        self.queue = bus + "/queues/dispatchpostcommand"
        self.resources[self.queue] = dict(
            status="Active", messageCount=0, createdAt="2026-12-01T00:00:02.123Z",
            lockDuration="PT1M", maxDeliveryCount=10,
            countDetails=dict(activeMessageCount=0, scheduledMessageCount=0, deadLetterMessageCount=0))
        self.lists[bus + "/queues"] = [{"id": self.queue}]
        self.identities = sorted(self.scope + p for p in foundation.TARGETS if p.startswith(preview.IDENTITY))
        for i, path in enumerate(self.identities):
            self.resources[path] = dict(clientId=str(UUID(int=10+i)), principalId=str(UUID(int=20+i)),
                                        tenantId=self.account["tenantId"])
            self.lists[path + "/federatedIdentityCredentials"] = []

    def submit(self, method, path, version, properties):
        self.assertEqual((method, path, version), ("PUT", self.name, "2025-04-01"))
        self.assertEqual(properties, {"mode": "Incremental", "template": self.arm, "parameters": {}})
        self.installed()
        return 201

    def cloud(self, *args):
        if args[0] in ("account", "group"):
            return super().provider(*args)
        if args[:3] == ("deployment", "group", "what-if"):
            path = Path(args[args.index("--template-file") + 1])
            self.assertEqual(json.loads(path.read_bytes()), self.arm)
            self.assertIn("Incremental", args)
            self.assertIn("Provider", args)
            return self.plan
        if args[:3] == ("deployment", "group", "export"):
            self.assertEqual(args[-1], foundation.NAME)
            return self.export
        self.assertEqual(args[:4], ("rest", "--method", "get", "--url"))
        path = args[4].split("?")[0].removeprefix("https://management.azure.com")
        if path in self.lists:
            return {"value": self.lists[path]}
        item = {"id": path, "properties": self.resources[path], "location": "West US 2"}
        if path == self.scope + preview.ACCOUNT:
            item.update(kind="StorageV2", sku={"name": "Standard_LRS"})
        elif path == self.scope + preview.BUS:
            item["sku"] = {"name": "Basic"}
        else:
            item["tags"] = {"purpose": path.split("/")[-1].removesuffix("-identity")}
        return deepcopy(item)

    def rejected(self, action):
        self.assertEqual(foundation.main([action]), 2)
        self.assertNotIn("private-marker", self.error.getvalue() + self.output.getvalue())


class FoundationTests(FoundationFixture):
    def test_first_install_and_read_only_reconciliation(self):
        self.assertEqual(preview.main(["verify", self.output_dir]), 0)
        self.assertEqual(foundation.main(["preflight"]), 0)
        self.azure.assert_not_called()
        self.assertEqual(foundation.main(["install"]), 0)
        self.env.update(OPERATION=preview.INSPECT, RELEASE_REVISION="")
        self.assertEqual(foundation.main(["inspect"]), 0)
        self.rejected("install")
        self.once.assert_called_once()
        self.assertEqual(sum(c.args[:3] == ("deployment", "group", "what-if")
                             for c in self.azure.call_args_list), 1)

    def test_inspection_never_installs_missing_foundation(self):
        self.env["OPERATION"] = preview.INSPECT
        self.rejected("inspect")
        self.once.assert_not_called()
        self.assertFalse(any(c.args[0] == "deployment" for c in self.azure.call_args_list))

    def test_stale_source_unreviewed_install_and_other_modes_cannot_request_login(self):
        for target, changes in ((self.env, dict(RELEASE_REVISION="0"*40)),
                                (self.env, dict(GITHUB_RUN_ATTEMPT="2")), (self.branch, dict(protected=False)),
                                (self.review, dict(prevent_self_review=False)), (self.target, dict(can_admins_bypass=True)),
                                (self.archive, dict(expired=True))):
            with patch.dict(target, changes):
                self.failed("verify", self.output_dir)
                self.rejected("preflight")
                self.rejected("install")
        for mode in ("prepare", preview.PREVIEW, "other"):
            with patch.dict(self.env, OPERATION=mode):
                self.rejected("preflight")
                self.rejected("install")
        self.azure.assert_not_called()
        self.once.assert_not_called()

    def test_prior_attempt_or_existing_resource_prevents_submission(self):
        for result in ("Failed", "Succeeded", "Running"):
            self.lists[self.scope + foundation.DEPLOYMENTS] = [
                {"name": foundation.NAME.upper(), "state": result}]
            self.rejected("install")
        self.lists[self.scope + foundation.DEPLOYMENTS] = []
        self.lists[self.group["id"] + "/resources"] = [{"id": "foreign"}]
        self.rejected("install")
        self.once.assert_not_called()

    def test_combined_template_cannot_introduce_a_parameter_or_changed_resource(self):
        for change in (dict(parameters={}), dict(variables={}), dict(resources=[{}]), dict(extra=True)):
            name = next(iter(preview.PLANS))
            changed = dict(json.loads(self.files[name]), **change)
            with self.assertRaises(RuntimeError):
                foundation.template(dict(self.files, **{name: json.dumps(changed).encode()}))

    def test_incomplete_preview_and_final_drift(self):
        rows = self.plan["changes"]
        for drift in (dict(changes=rows[:-1]), dict(changes=rows + rows[:1]), dict(diagnostics=["private-marker"])):
            with patch.dict(self.plan, drift):
                self.rejected("install")
        for mutate in (lambda: self.branch.update(protected=False),
                       lambda: self.lists[self.scope + foundation.DEPLOYMENTS].append({"name": foundation.NAME}),
                       lambda: self.target.update(updated_at="changed")):
            with patch.dict(self.branch), patch.dict(self.target), patch.dict(self.lists, deepcopy(self.lists)), \
                    patch.object(foundation, "plan", side_effect=lambda *_: mutate()):
                self.rejected("install")
        self.once.assert_not_called()

    def test_lost_response_is_not_replayed(self):
        def timeout(*args):
            self.submit(*args)
            raise TimeoutError("private-marker")

        self.once.side_effect = timeout
        self.rejected("install")
        self.rejected("install")
        self.env["OPERATION"] = preview.INSPECT
        self.assertEqual(foundation.main(["inspect"]), 0)
        self.once.assert_called_once()

    def test_ambiguous_response_or_pending_deployment_never_resubmits(self):
        for status in (200, 202, 409, 500, 201):
            self.once.reset_mock()
            self.once.side_effect = None
            self.once.return_value = status
            self.resources[self.name] = {"provisioningState": "Running"}
            self.rejected("install")
            self.once.assert_called_once()
        self.assertEqual(self.sleep.call_count, 60)

    def test_readback_requires_the_exact_template_and_real_resource_settings(self):
        self.installed()
        self.env["OPERATION"] = preview.INSPECT
        a, b = self.identities
        for target, changes in (
            (self.export, dict(resources=[])),
            (self.resources[self.name], dict(outputResources=[], mode="Complete")),
            (self.resources[self.name], dict(provisioningState="Running")),
            (self.resources[self.queue], dict(messageCount=1)), (self.resources[self.queue], dict(forwardTo="other")),
            (self.resources[self.scope + preview.BUS], dict(disableLocalAuth=False)),
            (self.resources[self.scope + preview.ACCOUNT], dict(allowSharedKeyAccess=True)),
            (self.resources[self.scope + preview.BLOB + "/containers/intelliman-media"], dict(publicAccess="Blob")),
            (self.resources[a], dict(principalId=self.resources[b]["clientId"])),
            (self.resources[b], dict(tenantId="other")),
            (self.lists, {a + "/federatedIdentityCredentials": [{}]}),
            (self.lists, {self.scope + preview.BUS + "/queues": []})
        ):
            with patch.dict(target, changes):
                self.rejected("inspect")
        self.once.assert_not_called()

    def test_install_rechecks_the_signed_in_target_after_the_plan(self):
        for target, changes in ((self.account, dict(id=str(UUID(int=89)))),
                                (self.account, dict(tenantId=str(UUID(int=90)))),
                                (self.account, dict(user={"name": "other", "type": "servicePrincipal"})),
                                (self.group, dict(location="other")), (self.group, dict(id="other"))):
            with patch.dict(target), patch.object(foundation, "plan", side_effect=lambda *_: target.update(changes)):
                self.rejected("install")
        self.once.assert_not_called()

    def test_root_inventory_and_deployment_stability(self):
        self.installed()
        self.env["OPERATION"] = preview.INSPECT
        key = self.group["id"] + "/resources"
        roots = [r for r in self.lists[key] if r["id"].removeprefix(self.scope).count("/") == 2]
        self.assertEqual(len(roots), 4)
        self.lists[key] = roots
        self.assertEqual(foundation.main(["inspect"]), 0)
        for rows in (roots[:-1], roots + roots[:1], roots + [{"id": "other"}]):
            with patch.dict(self.lists, {key: rows}):
                self.rejected("inspect")
        with patch.object(foundation, "verify_resources", side_effect=lambda *_:
                          self.resources[self.name].update(correlationId="changed")):
            self.rejected("inspect")
        self.once.assert_not_called()

    def test_queue_readback_requires_complete_integer_zeros_and_reviewed_limits(self):
        self.installed()
        self.env["OPERATION"] = preview.INSPECT
        queue = self.resources[self.queue]
        counts = queue["countDetails"]
        for changes in (dict(lockDuration="PT2M"), dict(maxDeliveryCount=11), dict(status="Disabled"),
                        dict(messageCount=False), dict(countDetails=None), dict(countDetails={})):
            with patch.dict(queue, changes):
                self.rejected("inspect")
        for key in list(counts):
            with patch.dict(counts):
                del counts[key]
                self.rejected("inspect")
            for value in (1, False, "0"):
                with patch.dict(counts, {key: value}):
                    self.rejected("inspect")
        with patch.dict(counts, transferMessageCount=1):
            self.rejected("inspect")
        self.once.assert_not_called()
