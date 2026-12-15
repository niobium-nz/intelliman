import contextlib
import hashlib
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import azure_test as target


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
        if path == target.BUS:
            record["location"] = "West US 2"
            record["sku"] = {"name": "Basic"}
            record["properties"]["disableLocalAuth"] = True
        elif path in [target.BUS + "/queues/" + q for q in target.QUEUES]:
            record["properties"]["status"] = "Active"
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
            target.run("provision-hosting", self.folder)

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
