"""IM-111 (#17). Simulate a protected installation with no credentials or network."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import prod_foundation as foundation
import prod_hosting as hosting
import prod_preview as preview
import prod_standby as app
import standby_candidate as standby
from test_direct_preview import PreviewFixture
from test_prod_hosting import HostingFixture


class StandbyTests(HostingFixture):
    def setUp(self):
        super().setUp()
        self.hosted()
        self.env.update(OPERATION=preview.STANDBY_INSTALL)
        self.private = dict(zip(app.PRIVATE, ["c" * 64, "synthetic-operator-" * 2]))
        self.enterContext(patch.object(app, "PIN", standby.sha(self.files[standby.WORKER])))
        self.worker_path = self.scope + foundation.DEPLOYMENTS + "/" + app.NAME
        self.apps = self.scope + "Microsoft.App/containerApps"
        self.lists[self.apps] = []
        self.components = self.scope + hosting.ENVIRONMENT + "/daprComponents"
        self.app = self.scope + hosting.APP
        self.component = self.scope + hosting.COMPONENT
        self.rev_name = "intelliman-sender-prod--0000001"
        self.revision = self.app + "/revisions/" + self.rev_name
        self.blob = "https://intellimanstdprod.blob.core.windows.net/"
        self.resources[self.scope + preview.ACCOUNT]["primaryEndpoints"] = {"blob": self.blob}
        fixture = SimpleNamespace(scope=self.scope, changes=[{}, {}])
        PreviewFixture.proposed(fixture, "standby")
        raw = json.dumps(fixture.changes).replace("im102-sender", "direct-sender-prod")
        raw = raw.replace("intellimanstdtest", "intellimanstdprod").replace("-test", "-prod").replace("TEST", "PROD")
        self.changes = json.loads(raw)
        props = self.changes[0]["after"]["properties"]
        props["configuration"]["secrets"] = [s for s in props["configuration"]["secrets"] if s["name"] != "destination-0"]
        sender = props["template"]["containers"][1]
        sender["env"] = [entry for entry in sender["env"] if entry.get("secretRef") != "destination-0"]
        for entry in sender["env"]:
            if entry["name"] == "Intelliman__Direct__Enabled":
                entry["value"] = "false"
            if entry["name"] == "Intelliman__ConfigurationVersion":
                entry["value"] = app.VERSION
        for change, path in zip(self.changes, [self.app, self.component]):
            change.update(changeType="Create", resourceId=path)
            change["after"].update(id=path, location="westus2")
        self.plan["changes"] = self.changes + [{"resourceId": self.scope + p, "changeType": "Ignore"}
                                               for p in foundation.TARGETS | foundation.TABLES | hosting.TARGETS]
        self.model_export = deepcopy(self.model)
        self.temp = None
        self.power = self.enterContext(patch.object(app, "write_once", side_effect=self.stop))

    def stopped(self):
        self.resources[self.app]["runningStatus"] = "Stopped"
        for state in (self.lists[self.app + "/revisions"][0]["properties"], self.resources[self.revision]):
            state.update(replicas=0, runningState="Stopped")
        self.lists[self.revision + "/replicas"] = []

    def stop(self, method, path, version, properties, etag):
        self.assertEqual((method, path, version, properties, etag),
                         ("POST", self.app + "/stop", "2025-07-01", None, None))
        self.stopped()
        return 202

    def test_valid_test_candidate_does_not_replace_the_approved_prod_pin(self):
        data = self.files[standby.WORKER]
        with patch.object(app, "PIN", "f" * 64):
            candidate, image = app.candidate_template(data)
            self.assertEqual(candidate.arm["parameters"]["mode"]["allowedValues"], ["standby"])
            self.assertTrue(image.startswith(standby.IMAGE))
            with self.assertRaisesRegex(RuntimeError, "Unreviewed standby model"):
                app.template(data)

    def cloud(self, *args):
        self.assertFalse(set(app.PRIVATE) & self.env.keys())
        if args[:3] == ("deployment", "group", "what-if"):
            path = Path(args[args.index("--template-file") + 1])
            self.assertEqual(json.loads(path.read_bytes()), self.model)
            self.assertIn("Incremental", args)
            self.assertIn("Provider", args)
            ref = args[args.index("--parameters") + 1]
            self.assertTrue(ref.startswith("@"))
            self.temp = Path(ref[1:])
            self.assertEqual(self.temp.parent.stat().st_mode & 0o077, 0)
            self.params = json.loads(self.temp.read_bytes())
            return self.plan
        if args[:3] == ("deployment", "group", "export") and args[-1] == app.NAME:
            return self.model_export
        item = super().cloud(*args)
        if item.get("id") == self.app:
            item["identity"] = self.identity
        return item

    def submit(self, method, path, version, properties):
        self.assertEqual((method, path, version), ("PUT", self.worker_path, "2025-04-01"))
        self.assertEqual(properties, dict(mode="Incremental", template=self.model, parameters=self.params))
        self.assertFalse(self.temp.exists())
        self.history.append(dict(name=app.NAME, id=path))
        self.lists[self.components] = [{"id": self.component}]
        self.lists[self.apps] = [{"id": self.app}]
        self.lists[self.inventory] += self.lists[self.apps]
        params = {k: v for k, v in self.params.items() if k not in ("operatorKey", "guardKey", "destinationGroups")}
        self.resources[path] = dict(mode="Incremental", provisioningState="Succeeded", parameters=params,
                                    outputResources=[{"id": self.app}, {"id": self.component}])
        a, b = (deepcopy(c["after"]) for c in self.changes)
        self.identity = a["identity"]
        props = self.resources[self.app] = a["properties"]
        props["configuration"]["ingress"] = None
        props.update(provisioningState="Succeeded", runningStatus="Running", latestRevisionName=self.rev_name,
                     latestReadyRevisionName=self.rev_name)
        bus = self.resources[self.component] = b["properties"]
        identity = self.resources[self.scope + hosting.IDENTITY]
        client = identity["clientId"]
        self.identity["userAssignedIdentities"][self.scope + hosting.IDENTITY].update(
            clientId=client, principalId=identity["principalId"])
        for entry in bus["metadata"] + props["template"]["containers"][1]["env"]:
            if entry["name"] in ("azureClientId", "AZURE_CLIENT_ID"):
                entry["value"] = client
            if entry["name"] == "Intelliman__Storage__Media":
                entry["value"] = self.blob
        state = dict(active=True, replicas=1, provisioningState="Provisioned", healthState="Healthy",
                     runningState="RunningAtMaxScale")
        self.lists[self.app + "/revisions"] = [dict(name=self.rev_name, id=self.revision, properties=state)]
        self.resources[self.revision] = dict(state, template=deepcopy(props["template"]))
        self.lists[self.revision + "/replicas"] = [{"id": self.revision + "/replicas/fixture"}]
        return 201

    def request(self, action, expected=0, **private):
        if action == "install":
            self.env.update(self.private)
        self.env.update(private)
        self.assertEqual(app.main([action]), expected)
        self.assertFalse(set(app.PRIVATE) & self.env.keys())
        for text in (*self.private.values(), "998@g.us"):
            self.assertNotIn(text, self.output.getvalue() + self.error.getvalue() + str(self.azure.call_args_list))

    def test_first_install_and_independent_inspection(self):
        self.assertEqual(preview.main(["verify", self.output_dir]), 0)
        self.assertEqual(app.main(["check", self.output_dir]), 0)
        self.request("preflight")
        self.azure.assert_not_called()
        self.request("install")
        self.assertEqual(self.params["destinationGroups"]["value"], {})
        self.assertEqual(self.params["destinationAliases"]["value"], [])
        self.env.update(OPERATION=preview.STANDBY_INSPECT, RELEASE_REVISION="")
        self.request("inspect")
        self.once.assert_called_once()
        self.power.assert_called_once()

    def test_standby_export_matches_observed_arm_format_without_accepting_drift(self):
        observed = {"configurationVersion": "String", "destinationAliases": "Array",
                    "destinationGroups": "SecureObject", "guardKey": "SecureString", "mode": "String",
                    "operatorKey": "SecureString", "serverDigest": "String"}
        del self.model_export["metadata"]
        for name, exported_type in observed.items():
            self.model_export["parameters"][name]["type"] = exported_type
        self.model_export["parameters"]["destinationAliases"]["items"]["type"] = "String"
        self.request("install")
        self.env.update(OPERATION=preview.STANDBY_INSPECT, RELEASE_REVISION="")
        self.request("inspect")

        for name, drift in (("destinationGroups", {"type": "Object"}), ("guardKey", {"type": "String"}),
                            ("operatorKey", {"defaultValue": "unexpected"}),
                            ("configurationVersion", {"type": "STRING"}),
                            ("destinationAliases", {"allowedValues": [["unexpected"]]}),
                            ("mode", {"defaultValue": "worker"})):
            with self.subTest(name=name, drift=drift), patch.dict(self.model_export["parameters"][name], drift):
                self.request("inspect", 1)
        for item_type in ("Number", "STRING"):
            with patch.dict(self.model_export["parameters"]["destinationAliases"]["items"], {"type": item_type}):
                self.request("inspect", 1)
        with patch.dict(self.model_export, {"metadata": {"unexpected": True}}):
            self.request("inspect", 1)
        with patch.dict(self.model_export, {"resources": {}}):
            self.request("inspect", 1)
        self.assertIn("_generator", self.model["metadata"])
        self.assertEqual(self.model["parameters"]["guardKey"]["type"], "securestring")
        self.assertEqual(self.model_export["parameters"]["guardKey"]["type"], "SecureString")
        self.once.assert_called_once()

    def test_exact_azure_what_if_masks_are_bound_to_source_and_never_used_in_post_write_readback(self):
        source = deepcopy(self.model)
        source["resources"]["sender"]["properties"]["configuration"] = {"secrets": "reviewed expressions"}
        source["variables"]["copy"] = [{"name": "destinations", "count": "reviewed empty loop"}]
        release = SimpleNamespace(worker=SimpleNamespace(arm=source))
        masked = deepcopy(self.changes[0]["after"])
        props = masked["properties"]
        guard_refs = []
        for c in props["template"]["containers"]:
            for e in c["env"]:
                if e.get("secretRef"):
                    guard_refs.append(e)
                    e["secretRef"] = "*******"
        config = props["configuration"]
        config["secrets"] = [{"name": "*******", "value": "*******"} for _ in range(2)]
        with patch.object(app, "PREVIEW_BINDINGS", app.preview_bindings(source)):
            compared = app.preview_application(release, masked)
            self.assertIsNot(compared, masked)
            self.assertEqual([e["secretRef"] for e in guard_refs], ["*******"] * 3)
            self.assertEqual([e["name"] for e in compared["properties"]["configuration"]["secrets"]],
                             ["guard-key", "operator-key"])
            self.assertEqual({(c["name"], e["name"]): e["secretRef"]
                              for c in compared["properties"]["template"]["containers"]
                              for e in c["env"] if e.get("secretRef")}, app.REFERENCES)
            for change in (config["secrets"][:1], config["secrets"] + config["secrets"][:1],
                           [dict(config["secrets"][0], keyVaultUrl="unexpected"), config["secrets"][1]],
                           [dict(config["secrets"][0], value="unexpected"), config["secrets"][1]]):
                with patch.dict(config, {"secrets": change}), self.assertRaises(RuntimeError):
                    app.preview_application(release, masked)
            for change in ({"secretRef": "unexpected"}, {"value": "unexpected"}, {"name": "unapproved-variable"}):
                with patch.dict(guard_refs[0], change), self.assertRaises(RuntimeError):
                    app.preview_application(release, masked)
            with patch.dict(source["variables"], {"copy": []}), self.assertRaises(RuntimeError):
                app.preview_application(release, masked)
        self.request("install")
        self.env.update(OPERATION=preview.STANDBY_INSPECT, RELEASE_REVISION="")
        with patch.dict(self.resources[self.app]["configuration"], {"secrets": config["secrets"]}):
            self.request("inspect", 1)
        self.once.assert_called_once()

    def test_synthetic_preview_without_private_inputs_or_routes(self):
        self.env.update(OPERATION=preview.STANDBY_PREVIEW, RELEASE_REVISION="")
        self.request("preview")
        self.assertFalse(self.temp.exists())
        self.assertEqual(self.params["destinationGroups"]["value"], {})
        self.assertEqual(self.params["destinationAliases"]["value"], [])
        self.request("preview", 1, **self.private)
        self.request("install", 1)
        self.once.assert_not_called()

    def test_refuse_unreviewed_or_unprotected_request_before_login(self):
        for key in ("RELEASE_REVISION", "APPROVAL_POLICY", "PACKAGE_DIGEST"):
            with self.subTest(key=key), patch.dict(self.env, {key: ""}):
                self.request("preflight", 1)
        with patch.object(app, "PIN", "0" * 64):
            self.request("preflight", 1)
        with patch.dict(self.review, prevent_self_review=False):
            self.request("preflight", 1)
        self.azure.assert_not_called()
        self.once.assert_not_called()

    def test_worker_requires_secure_fields_prod_scope_and_only_standby(self):
        for key, field, value in (("mode", "allowedValues", ["standby", "operator"]),
                                  ("serverDigest", "defaultValue", "a" * 64),
                                  ("destinationGroups", "type", "object"), ("guardKey", "type", "string"),
                                  ("operatorKey", "defaultValue", "unexpected")):
            model = deepcopy(self.model)
            model["parameters"][key][field] = value
            data = json.dumps(model).encode()
            with patch.object(app, "PIN", standby.sha(data)), self.assertRaises(RuntimeError):
                app.template(data)

    def test_private_input_rejections_before_provider_plan(self):
        for key, raw in (("DIRECT_DESTINATION_GROUPS", '{"other":"1@g.us"}'),
                         ("DIRECT_DESTINATION_ALIASES", '["other"]')):
            with patch.dict(self.env):
                self.request("install", 1, **{key: raw})
        self.request("install", 1, DIRECT_OPERATOR_KEY="c" * 64)
        self.assertIsNone(self.temp)
        self.once.assert_not_called()

    def test_never_overwrite_prior_deployment_app_or_component(self):
        for rows in (self.history, self.lists[self.components], self.lists[self.apps]):
            rows.append(dict(name=app.NAME, id=self.worker_path))
            self.request("install", 1)
            rows.pop()
        self.assertIsNone(self.temp)
        self.once.assert_not_called()

    def test_reject_provider_drift_and_activation(self):
        a, b = self.changes
        props = a["after"]["properties"]
        for obj, key, value in ((a, "changeType", "Modify"), (b, "changeType", "Delete"),
                                (props["template"]["scale"], "minReplicas", 1),
                                (props["template"]["volumes"][0], "storageName", "im102-sender"),
                                (props["configuration"], "dapr", {"enabled": True}),
                                (b["after"]["properties"], "scopes", ["intelliman-sender-test"]),
                                (props["template"]["containers"][1], "image", "other"),
                                (props, "environmentId", self.scope + "other")):
            with self.subTest(key=key), patch.dict(obj, {key: value}):
                self.request("install", 1)
        self.assertFalse(self.temp.exists())
        self.once.assert_not_called()

    def test_check_prerequisites_again_after_plan(self):
        def drift(*args):
            result = self.cloud(*args)
            if args[:3] == ("deployment", "group", "what-if"):
                self.resources[self.scope + hosting.SHARE]["lastModifiedTime"] = "2026-12-01T00:20:00Z"
            return result

        self.azure.side_effect = drift
        self.request("install", 1)
        self.assertFalse(self.temp.exists())
        self.once.assert_not_called()

    def test_changed_temporary_input_does_not_reach_submission(self):
        def changed(*args):
            result = self.cloud(*args)
            if args[:3] == ("deployment", "group", "what-if"):
                self.temp.write_text("{}")
            return result

        self.azure.side_effect = changed
        self.request("install", 1)
        self.assertFalse(self.temp.exists())
        self.once.assert_not_called()

    def test_lost_response_is_reconciled_without_replay(self):
        def lost(*args):
            self.submit(*args)
            raise TimeoutError("998@g.us")

        self.once.side_effect = lost
        self.request("install", 1)
        self.request("install", 1)
        self.env["OPERATION"] = preview.STANDBY_INSPECT
        self.request("inspect", 1)  # Read-only inspection must not stop the leftover replica.
        self.power.assert_not_called()
        self.stopped()  # Independently authorized operator recovery.
        self.request("inspect")
        self.once.assert_called_once()
        self.power.assert_not_called()

    def test_power_down_waits_for_replica_drain_without_retry(self):
        def stop_with_drain(*args):
            self.assertEqual(args[:4], ("POST", self.app + "/stop", "2025-07-01", None))
            self.resources[self.app]["runningStatus"] = "Stopped"
            return 202

        self.power.side_effect = stop_with_drain
        with patch.object(app.time, "sleep", side_effect=lambda _: self.stopped()) as wait:
            self.request("install")
        wait.assert_called_once_with(5)
        self.power.assert_called_once()
        self.once.assert_called_once()

    def test_lost_stop_response_does_not_repeat_stop_or_deploy(self):
        def lost(*args):
            self.stop(*args)
            raise TimeoutError("synthetic")

        self.power.side_effect = lost
        self.request("install", 1)
        self.request("install", 1)
        self.env["OPERATION"] = preview.STANDBY_INSPECT
        self.request("inspect")
        self.power.assert_called_once()
        self.once.assert_called_once()

    def test_readback_requires_exact_history_desired_and_active_templates(self):
        self.request("install")
        self.env["OPERATION"] = preview.STANDBY_INSPECT
        props = self.resources[self.app]
        active = self.resources[self.revision]
        for obj, key, value in ((props["configuration"], "ingress", {"external": False}),
                                (props, "latestReadyRevisionName", "old"),
                                (active, "replicas", False), (active["template"]["scale"], "rules", [{}]),
                                (active["template"]["containers"][0], "args", ["other"]),
                                (self.resources[self.component], "ignoreErrors", True),
                                (self.resources[self.worker_path]["parameters"], "mode", {"value": "worker"}),
                                (self.model_export, "outputs", {"unexpected": {}})):
            with self.subTest(key=key), patch.dict(obj, {key: value}):
                self.request("inspect", 1)
        self.lists[self.revision + "/replicas"].append({"id": "unexpected"})
        self.request("inspect", 1)
        self.once.assert_called_once()

    def test_zero_replicas_are_not_sufficient_for_readiness(self):
        self.request("install")
        self.env["OPERATION"] = preview.STANDBY_INSPECT
        for state in (self.lists[self.app + "/revisions"][0]["properties"], self.resources[self.revision]):
            for key, value in (("provisioningState", "Failed"), ("provisioningError", "synthetic"),
                               ("runningState", "Failed"), ("runningState", "Activating"),
                               ("runningState", "ScaledToZero"),
                               ("healthState", "Unhealthy"), ("healthState", None)):
                with self.subTest(key=key, value=value), patch.dict(state, {key: value}):
                    self.request("inspect", 1)
            state["healthState"] = "None"
        self.request("inspect")
        self.once.assert_called_once()

    def test_live_identity_requires_both_verified_ids(self):
        self.request("install")
        self.env["OPERATION"] = preview.STANDBY_INSPECT
        actual, = self.identity["userAssignedIdentities"].values()
        for key in ("clientId", "principalId"):
            with self.subTest(key=key), patch.dict(actual, {key: self.account["tenantId"]}):
                self.request("inspect", 1)
            with patch.dict(actual):
                del actual[key]
                self.request("inspect", 1)
        self.once.assert_called_once()

    def test_second_snapshot_must_still_be_idle(self):
        calls = []

        def running(*args):
            result = self.cloud(*args)
            if result.get("id") == self.revision:
                calls.append(True)
                if len(calls) == 2:
                    result["properties"]["replicas"] = 1
            return result

        self.azure.side_effect = running
        self.request("install", 1)
        self.assertEqual(len(calls), 2)
        self.once.assert_called_once()
