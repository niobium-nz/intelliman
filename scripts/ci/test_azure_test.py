import contextlib
import hashlib
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import azure_activation
import azure_test as target


class TestRevisionInventory(unittest.TestCase):
    app = "intelliman-sender-test"
    path = "/subscriptions/test/resourceGroups/rg-intelliman-test/providers/Microsoft.App/containerApps/" + app + "/revisions"
    base = "https://management.azure.com" + path + "?api-version=" + target.APP_VERSION
    more = base + "&pageSize=20&skipToken=fixture%2Btoken/one=="

    def row(self, index):
        name = self.app + "--rev" + str(index)
        return {"name": name, "id": self.path + "/" + name}

    def test_full_first_page_and_two_continuations_preserve_order(self):
        rows = [self.row(i) for i in range(41)]
        final = self.base + "&pageSize=20&skipToken=fixture-two"
        pages = [{"value": rows[:20], "nextLink": self.more}, {"value": rows[20:40], "nextLink": final},
                 {"value": rows[40:], "nextLink": None}]
        with patch.object(target, "az", side_effect=pages) as az:
            self.assertEqual(target.get_list(self.path), rows)
        self.assertEqual([c.args for c in az.call_args_list],
                         [("rest", "--method", "get", "--url", u) for u in [self.base, self.more, final]])

    def test_untrusted_or_malformed_continuation_stops_before_another_read(self):
        for bad in [self.more.replace("management.azure.com", "other.invalid"),
                    self.more.replace(self.app, "intelliman-dispatcher-test"),
                    self.more.replace("/subscriptions/test/", "/subscriptions/other/"),
                    self.more.replace(target.APP_VERSION, "other"),
                    self.more + "&pageSize=2", self.more + "#extra", self.more + "\n",
                    self.more.replace("pageSize=20", "pageSize=0"), self.more + "%0A", True, {}]:
            with self.subTest(link=bad), patch.object(target, "az", return_value={
                    "value": [self.row(0)], "nextLink": bad}) as az:
                with self.assertRaisesRegex(RuntimeError, "^Invalid TEST revision continuation[.]$"):
                    target.get_list(self.path)
                self.assertEqual(az.call_count, 1)

    def test_no_partial_inventory_on_duplicate_malformed_or_unrelated_rows(self):
        for page in [None, {}, {"value": []}, {"value": "bad"}, {"value": [None]},
                     {"value": [self.row(0)]}, {"value": [dict(self.row(1), id=self.row(0)["id"])]},
                     {"value": [dict(self.row(1), name="another-app--rev1")]},
                     {"value": [self.row(i+1) for i in range(21)]}]:
            with self.subTest(page=page), patch.object(target, "az", side_effect=[
                    {"value": [self.row(0)], "nextLink": self.more}, page]) as az:
                with self.assertRaises(RuntimeError):
                    target.get_list(self.path)
                self.assertEqual(az.call_count, 2)

    def test_repeated_cursor_and_changed_page_size_stop_before_another_read(self):
        for link in [self.more, self.more.replace("20&", "30&") + "a"]:
            with patch.object(target, "az", side_effect=[
                    {"value": [self.row(0)], "nextLink": self.more},
                    {"value": [self.row(1)], "nextLink": link}]) as az:
                with self.assertRaises(RuntimeError):
                    target.get_list(self.path)
                self.assertEqual(az.call_count, 2)

    def test_equivalent_encoded_cursor_stops_before_a_third_request(self):
        prefix = self.base + "&pageSize=20&skipToken="
        first = prefix + "same%2Fabc%2Bdef%3D"
        for equivalent in ["same%2fabc%2bdef%3d", "same/abc+def="]:
            with self.subTest(cursor=equivalent), patch.object(target, "az", side_effect=[
                    {"value": [self.row(0)], "nextLink": first},
                    {"value": [self.row(1)], "nextLink": prefix + equivalent}]) as az:
                with self.assertRaisesRegex(RuntimeError, "Invalid TEST revision continuation"):
                    target.get_list(self.path)
                self.assertEqual([c.args[-1] for c in az.call_args_list], [self.base, first])

    def test_page_limit_stops_without_reading_or_returning_a_partial_result(self):
        with patch.object(target, "MAX_REVISION_PAGES", 2), patch.object(target, "az", side_effect=[
                {"value": [self.row(i)], "nextLink": self.more + str(i)} for i in range(2)]) as az:
            with self.assertRaisesRegex(RuntimeError, "Too many TEST revision pages"):
                target.get_list(self.path)
            self.assertEqual(az.call_count, 2)

    def test_other_resource_types_do_not_accept_revision_continuations(self):
        for path in [self.path + "/revision/replicas", self.path.replace("rg-intelliman-test", "other"),
                     self.path.replace(self.app, "other"), "/providers/Microsoft.Authorization/roleAssignments"]:
            with patch.object(target, "az", return_value={
                    "value": [self.row(0)], "nextLink": self.more.replace(self.path, path)}) as az:
                with self.assertRaisesRegex(RuntimeError, "Unexpected paged inventory"):
                    target.get_list(path)
                self.assertEqual(az.call_count, 1)


class AzureTestServices(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(contextlib.ExitStack())
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        stack.enter_context(patch.dict(os.environ, {
            "EXPECTED_TENANT": "tenant", "EXPECTED_SUBSCRIPTION": "sub",
            "RESOURCE_GROUP": "rg-intelliman-test", "LOCATION": "westus2",
            "AZURE_RESOURCE_PREFIX": "intelliman",
        }))
        self.folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        templates = {}
        for service, (name, _) in target.TEMPLATES.items():
            data = name.encode()
            (self.folder / f"intelliman-{name}.json").write_bytes(data)
            templates[service] = (name, hashlib.sha256(data).hexdigest())
        stack.enter_context(patch.dict(target.TEMPLATES, templates))
        self.hosting = self.folder / "intelliman-hosting.json"
        self.hosting.write_bytes(b"hosting")
        stack.enter_context(patch.object(target, "HOSTING", ("hosting", hashlib.sha256(b"hosting").hexdigest())))
        self.group = "/subscriptions/sub/resourceGroups/rg-intelliman-test"
        self.root = self.group + "/providers/"
        self.present = []
        self.events = []
        self.operations = []
        self.host_resources = {}
        self.cli = stack.enter_context(patch.object(target, "az", side_effect=self.response))

    def response(self, *args):
        self.operations.append(args)
        if args == ("account", "show"):
            return {"id": "sub", "tenantId": "tenant", "environmentName": "AzureCloud"}
        if args == ("group", "show", "--name", target.GROUP):
            return {"id": self.group, "location": target.REGION}
        if args == ("resource", "list", "--resource-group", target.GROUP):
            return [{"id": self.root + service} for service in self.present]
        if args[:2] == ("deployment", "group"):
            service = args[args.index("--name") + 1].split("-")[-1]
            self.events.append((args[2], service))
            self.assertEqual(args[args.index("--mode") + 1], "Incremental")
            self.assertEqual(args[args.index("--validation-level") + 1], "Provider")
            self.assertEqual(args[args.index("--resource-group") + 1], target.GROUP)
            return {"properties": {"provisioningState": "Succeeded"}}
        self.assertEqual(args[:4], ("rest", "--method", "get", "--url"))
        prefix = "https://management.azure.com" + self.root
        self.assertTrue(args[4].startswith(prefix))
        path = args[4][len(prefix):].split("?")[0]
        self.events.append(("get", path))
        record = {"id": self.root + path, "location": target.REGION,
                  "properties": {"provisioningState": "Succeeded"}}
        if path in self.host_resources:
            record.update(self.host_resources[path])
            return record
        if path == target.BUS:
            record["location"] = "West US 2"
            record["sku"] = {"name": "Basic"}
            record["properties"]["disableLocalAuth"] = True
        elif path in [target.BUS + "/queues/" + q for q in target.QUEUES]:
            record["properties"].update(status="Active", messageCount=0, countDetails={"deadLetterMessageCount": 0})
        elif path == target.STORAGE:
            record.update(kind="StorageV2", sku={"name": "Standard_LRS"})
            record["properties"].update(allowBlobPublicAccess=False, allowSharedKeyAccess=False,
                                        minimumTlsVersion="TLS1_2", supportsHttpsTrafficOnly=True)
        else:
            self.assertEqual(path, target.STORAGE + "/blobServices/default/containers/intelliman-media")
            record["properties"]["publicAccess"] = "None"
        return record

    def test_validate_never_creates(self):
        target.run("validate", self.folder)
        self.assertEqual(self.events, [("validate", "servicebus"), ("validate", "storage")])

    def test_hosting_checks_existing_dependencies_then_only_validates(self):
        target.run("validate-hosting", self.folder)
        self.assertEqual([op for op, _ in self.events], ["get"] * 5 + ["validate"])
        self.assertEqual(self.events[-1], ("validate", "hosting"))
        self.assertEqual(self.operations[-1][-2:], ("--template-file", str(self.hosting)))

    def test_hosting_requires_reviewed_artifact_before_azure(self):
        self.hosting.write_bytes(b"other")
        with self.assertRaisesRegex(RuntimeError, "hosting template"):
            target.run("validate-hosting", self.folder)
        self.hosting.unlink()
        with self.assertRaises(FileNotFoundError):
            target.run("validate-hosting", self.folder)
        self.cli.assert_not_called()

    def test_hosting_does_not_recreate_missing_dependencies(self):
        def missing(*args):
            if args[0] == "rest":
                raise RuntimeError("ResourceNotFound")
            return self.response(*args)
        self.cli.side_effect = missing
        with self.assertRaisesRegex(RuntimeError, "ResourceNotFound"):
            target.run("validate-hosting", self.folder)
        self.assertEqual(self.events, [])

    def test_unsuccessful_or_empty_hosting_validation_cannot_pass(self):
        for result in (None, {}, {"properties": {"provisioningState": "Failed"}}, {"properties": {"error": "Denied"}},
                       {"properties": {"provisioningState": "Running"}}, {"error": {"code": "Denied"}}):
            def invalid(*args):
                response = self.response(*args)
                return result if args[0] == "deployment" else response
            self.cli.side_effect = invalid
            with self.subTest(result=result), self.assertRaisesRegex(RuntimeError, "Validation failed"):
                target.run("validate-hosting", self.folder)
        self.assertFalse(any(op == "create" for op, _ in self.events))

    def test_provision_never_processes_hosting(self):
        self.hosting.write_bytes(b"other")
        target.run("provision", self.folder)
        self.assertFalse(any("hosting" in str(args) for args in self.operations))
        with self.assertRaisesRegex(RuntimeError, "Unknown TEST operation"):
            target.run("replace-hosting", self.folder)

    def hosting_responses(self):
        self.host_resources[target.ENVIRONMENT] = {"properties": {
            "provisioningState": "Succeeded", "workloadProfiles": [{"workloadProfileType": "Consumption"}]}}
        parents = [target.ENVIRONMENT]
        for role, queue in [("Dispatcher", "dispatchpostcommand"), ("Preprocessor", "preprocesspostcommand")]:
            name = "intelliman-" + role.lower() + "-test"
            app = "Microsoft.App/containerApps/" + name
            identity = "Microsoft.ManagedIdentity/userAssignedIdentities/" + name + "-identity"
            parents.extend((app, identity))
            self.host_resources[identity] = {"properties": {
                "clientId": "client" + name, "principalId": "principal" + name, "tenantId": "tenant"}}
            metadata = {"azureClientId": "client" + name, "namespaceName": "intelliman-sb-test.servicebus.windows.net",
                        "disableEntityManagement": "true", "maxActiveMessages": "1", "maxConcurrentHandlers": "1",
                        "lockRenewalInSec": "20", "handlerTimeoutInSec": "60"}
            self.host_resources[target.ENVIRONMENT + "/daprComponents/" + name + "-bus"] = {"properties": {
                "componentType": "pubsub.azure.servicebus.queues", "version": "v1", "scopes": [name],
                "metadata": [{"name": k, "value": v} for k, v in metadata.items()]}}
            env = {"Environment": "TEST", "Role": role, "PipelineMode": "Direct", "TransportProbeRunId": target.PROBE,
                   "Watchers__WhatsApp__Enabled": "false", "Watchers__FacebookPage__Enabled": "false"}
            container = {"name": "server", "image": target.IMAGE,
                         "env": [{"name": "Intelliman__" + k, "value": v} for k, v in env.items()]}
            rule = {"custom": {"type": "azure-servicebus", "identity": self.root + identity,
                               "metadata": {"queueName": queue, "namespace": "intelliman-sb-test", "messageCount": "1"}}}
            self.host_resources[app] = {
                "identity": {"type": "UserAssigned", "userAssignedIdentities": {self.root + identity: {}}},
                "properties": {"environmentId": self.root + target.ENVIRONMENT, "provisioningState": "Succeeded",
                               "workloadProfileName": "Consumption",
                               "configuration": {"activeRevisionsMode": "Single", "dapr": {
                                   "enabled": True, "appId": name, "appPort": 8080, "appProtocol": "http"}},
                               "template": {"containers": [container], "scale": {
                                   "minReplicas": 0, "maxReplicas": 1, "rules": [rule]}}}}
        return parents

    def test_only_explicit_hosting_provision_creates_and_verifies_hosts_once(self):
        parents = self.hosting_responses()
        target.run("provision-hosting", self.folder)
        self.assertEqual([event for event in self.events if event[0] != "get"],
                         [("validate", "hosting"), ("create", "hosting")])
        self.assertEqual({name for _, name in self.events[-7:]}, set(self.host_resources))
        self.present.extend(parents)
        for operation in ["provision-hosting", "check-hosting"]:
            self.events.clear()
            target.run(operation, self.folder)
            self.assertTrue(all(op == "get" for op, _ in self.events))
            self.assertEqual({name for _, name in self.events[-7:]}, set(self.host_resources))

    def test_only_print_valid_managed_dapr_versions(self):
        self.present = self.hosting_responses()
        props = self.host_resources[target.ENVIRONMENT]["properties"]
        for version in ("1.15.4", "v1.16.3-msft.7", None, "private\n::warning::", {"key": "private"}):
            props["daprConfiguration"] = {"version": version}
            with contextlib.redirect_stdout(io.StringIO()) as out:
                target.check_hosting(self.root)
            valid = version in ("1.15.4", "v1.16.3-msft.7")
            self.assertIn(f"reports Dapr {version}." if valid else "Dapr version unconfirmed.", out.getvalue())
            self.assertNotIn("private", out.getvalue())

    def test_hosting_drift_does_not_redeploy(self):
        for label in ("image", "ingress", "scale", "identity", "bus", "probe"):
            self.present = self.hosting_responses()
            app = self.host_resources["Microsoft.App/containerApps/intelliman-dispatcher-test"]
            spec = app["properties"]["template"]
            if label == "image":
                spec["containers"][0]["image"] = "other"
            elif label == "ingress":
                app["properties"]["configuration"]["ingress"] = {"external": True}
            elif label == "scale":
                spec["scale"]["rules"][0]["custom"]["metadata"]["queueName"] = "wrong"
            elif label == "identity":
                app["identity"]["userAssignedIdentities"] = {"other": {}}
            elif label == "bus":
                bus = self.host_resources[target.ENVIRONMENT + "/daprComponents/intelliman-dispatcher-test-bus"]
                bus["properties"]["scopes"] = []
            else:
                spec["containers"][0]["env"][3]["value"] = "other"
            with self.subTest(label=label), self.assertRaises(RuntimeError):
                target.run("provision-hosting", self.folder)
        self.assertTrue(all(op == "get" for op, _ in self.events))

    def test_resume_rejects_modified_stopped_app_before_either_start(self):
        for label in ("command", "args", "name", "initContainers", "extra", "volumes", "mount", "duplicate", "secret"):
            self.present = self.hosting_responses()
            for role in target.ROLES:
                self.host_resources[target.hosting_ids(role)[1]]["properties"]["runningStatus"] = "Stopped"
            spec = self.host_resources[target.hosting_ids("Preprocessor")[1]]["properties"]["template"]
            server = spec["containers"][0]
            if label in ("command", "args"):
                server[label] = ["changed"]
            elif label == "name":
                server["name"] = "changed"
            elif label in ("initContainers", "volumes"):
                spec[label] = [{"name": "unexpected"}]
            elif label == "extra":
                spec["containers"].append(server)
            elif label == "mount":
                server["volumeMounts"] = [{"mountPath": "/app"}]
            elif label == "duplicate":
                server["env"].append(server["env"][0])
            else:
                server["env"][0]["secretRef"] = "changed"
            with self.subTest(label=label), patch.object(azure_activation, "grants", return_value=True), \
                    patch.object(azure_activation, "change_power") as change:
                with self.assertRaisesRegex(RuntimeError, "Unexpected Preprocessor"):
                    azure_activation.run("resume", target.PROBE, None)
                change.assert_not_called()

    def test_hosting_rejects_partial_set_and_races(self):
        self.present = [target.ENVIRONMENT]
        with self.assertRaisesRegex(RuntimeError, "partial deployment"):
            target.run("provision-hosting", self.folder)
        with patch.object(target, "inventory", side_effect=[set(), {(self.root + target.ENVIRONMENT).lower()}]):
            with self.assertRaisesRegex(RuntimeError, "appeared"):
                target.run("provision-hosting", self.folder)
        self.assertFalse(any(op == "create" for op, _ in self.events))

    def test_hosting_requires_empty_queues_and_unchanged_digest(self):
        queue = target.BUS + "/queues/preprocesspostcommand"
        for values in ({}, {"messageCount": 1}, {"messageCount": 0, "countDetails": {"deadLetterMessageCount": 1}}):
            self.host_resources[queue] = {"properties": {"status": "Active", **values}}
            with self.subTest(values=values), self.assertRaisesRegex(RuntimeError, "empty"):
                target.run("provision-hosting", self.folder)
        self.host_resources.clear()

        def tampered(*args):
            if args[:3] == ("deployment", "group", "validate"):
                self.hosting.write_bytes(b"changed")
            return self.response(*args)
        self.cli.side_effect = tampered
        with self.assertRaisesRegex(RuntimeError, "template"):
            target.run("provision-hosting", self.folder)
        self.assertFalse(any(op == "create" for op, _ in self.events))

    def test_provision_validates_both_before_either_write_and_checks_children(self):
        target.run("provision", self.folder)
        self.assertEqual(self.events, [
            ("validate", "servicebus"), ("validate", "storage"), ("create", "servicebus"),
            ("get", target.BUS), ("get", target.BUS + "/queues/dispatchpostcommand"),
            ("get", target.BUS + "/queues/preprocesspostcommand"), ("create", "storage"),
            ("get", target.STORAGE), ("get", target.STORAGE + "/blobServices/default/containers/intelliman-media"),
        ])

    def test_changed_template_or_unknown_operation_never_contacts_azure(self):
        with self.assertRaises(RuntimeError):
            target.run("delete", self.folder)
        (self.folder / "intelliman-storage.json").write_bytes(b"new")
        with self.assertRaisesRegex(RuntimeError, "template"):
            target.run("provision", self.folder)
        self.cli.assert_not_called()

    def test_wrong_target_stops_before_any_deployment(self):
        for key in ("RESOURCE_GROUP", "LOCATION", "AZURE_RESOURCE_PREFIX", "EXPECTED_TENANT", "EXPECTED_SUBSCRIPTION"):
            with self.subTest(key=key), patch.dict(os.environ, {key: "other"}), self.assertRaises(RuntimeError):
                target.run("provision", self.folder)
        self.group += "-prod"
        with self.assertRaisesRegex(RuntimeError, "group"):
            target.run("provision", self.folder)
        self.assertEqual(self.events, [])

    def test_second_validation_failure_blocks_both_writes(self):
        def fail_storage(*args):
            response = self.response(*args)
            if self.events and self.events[-1] == ("validate", "storage"):
                return {"error": {"code": "InvalidTemplateDeployment"}}
            return response
        self.cli.side_effect = fail_storage
        with self.assertRaisesRegex(RuntimeError, "Validation failed"):
            target.run("provision", self.folder)
        self.assertEqual(self.events, [("validate", "servicebus"), ("validate", "storage")])

    def test_existing_services_are_checked_without_redeployment(self):
        self.present = [target.BUS, target.STORAGE]
        target.run("provision", self.folder)
        self.assertEqual([op for op, _ in self.events], ["get"] * 5)

    def test_partial_deployment_provisions_only_missing_service(self):
        self.present = [target.BUS]
        target.run("provision", self.folder)
        self.assertEqual([key for op, key in self.events if op == "create"], ["storage"])

    def test_resource_appearing_after_validation_is_not_overwritten(self):
        with patch.object(target, "inventory", side_effect=[set(), {(self.root + target.BUS).lower()}]):
            with self.assertRaisesRegex(RuntimeError, "appeared"):
                target.run("provision", self.folder)
        self.assertFalse(any(op == "create" for op, _ in self.events))

    def test_unsafe_existing_service_halts_without_writing(self):
        self.present = [target.BUS, target.STORAGE]
        for prop, value in (("disableLocalAuth", False), ("requiresSession", True),
                            ("allowSharedKeyAccess", True), ("publicAccess", "Blob")):
            def unsafe(*args):
                item = self.response(*args)
                if args[0] == "rest":
                    item["properties"][prop] = value
                return item
            self.cli.side_effect = unsafe
            with self.subTest(prop=prop), self.assertRaises(RuntimeError):
                target.run("provision", self.folder)
        self.assertFalse(any(op == "create" for op, _ in self.events))


class AzureCliErrors(unittest.TestCase):
    def test_validation_mentions_only_known_fields_and_error_code(self):
        error = ("ERROR: (InvalidRequestParameterWithDetails) AppLogsConfiguration.Destination is invalid. "
                 "Private details /subscriptions/hidden. Field properties.template.containers[0].image.")
        result = subprocess.CompletedProcess([], 1, stdout="", stderr=error)
        with patch.object(subprocess, "run", return_value=result), self.assertRaises(RuntimeError) as caught:
            target.az("deployment", "group", "validate")
        self.assertEqual(str(caught.exception), "Azure CLI failed during deployment (InvalidRequestParameterWithDetails. "
                         "Azure mentioned appLogsConfiguration, containers).")

    def test_only_code_is_reported(self):
        error = subprocess.CompletedProcess([], 1, stdout="", stderr="ERROR: (AuthorizationFailed) private value")
        with patch.object(subprocess, "run", return_value=error):
            with self.assertRaisesRegex(RuntimeError, r"^Azure CLI failed during deployment \(AuthorizationFailed\)\.$"):
                target.az("deployment", "group", "validate")
