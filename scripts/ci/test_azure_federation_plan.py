"""IM-111 (#17). Administrator TEST preview with simulated ARM responses."""
from contextlib import redirect_stderr
from io import BytesIO, StringIO
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import azure_direct_access as access
import azure_federation_plan as plan
from azure_direct_access import edge, host
from test_azure_direct_access import DirectAccessFixture


class FederationPlanFixture(DirectAccessFixture):
    def setUp(self):
        super().setUp()
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.source = self.directory / "intelliman-edge-federation.json"
        self.reviewed = b'{"test": "reviewed"}'
        self.source.write_bytes(self.reviewed)
        spec = ("edge-federation", hashlib.sha256(self.reviewed).hexdigest())
        self.enterContext(patch.object(plan.model, "TEST", spec))
        self.cli.side_effect = self.azure
        self.actor = "user"
        self.requests = []
        self.files = []
        self.creates = []
        for purpose, parent in zip(access.PURPOSES, self.paths[:2], strict=True):
            name = parent.split("/")[-1].removesuffix("-identity")
            path = parent + "/federatedIdentityCredentials/" + name
            props = dict(audiences=[access.AUDIENCE], issuer=f"[parameters('bindings').{purpose}.issuer]",
                         subject=f"[parameters('bindings').{purpose}.subject]")
            after = dict(id=path, name=name, type=plan.model.TYPE, apiVersion=edge.VERSION,
                         resourceGroup=host.GROUP, properties=props)
            self.creates.append(dict(resourceId=path, changeType="Create", before=None, after=after))
            self.federation[parent] = []

    def azure(self, *args):
        if args == ("account", "show"):
            return {"user": {"type": self.actor}}
        if args[:3] == ("role", "assignment", "list"):
            return self.inherited
        self.assertEqual(args[:3], ("deployment", "group", "what-if"))
        for key, value in [("--subscription", self.sub), ("--resource-group", host.GROUP),
                           ("--mode", "Incremental"), ("--validation-level", "Provider"),
                           ("--result-format", "FullResourcePayloads")]:
            self.assertEqual(args[args.index(key) + 1], value)
        template = Path(args[args.index("--template-file") + 1])
        self.assertNotEqual(template, self.source)
        self.assertEqual(template.parent.stat().st_mode & 0o077, 0)
        self.assertEqual(template.read_bytes(), self.reviewed)
        self.requests.append(args)
        changes = [dict(changeType="Ignore", resourceId=self.paths[0])]
        if "--parameters" in args:
            filename = args[args.index("--parameters") + 1]
            self.assertTrue(filename.startswith("@"))
            file = Path(filename[1:])
            self.files.append(file)
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            self.assertEqual(file.parent.stat().st_mode & 0o077, 0)
            self.assertEqual(json.loads(file.read_bytes()),
                             {"provision": {"value": True}, "bindings": {"value": self.trust}})
            changes.extend(self.creates)
        return dict(status="Succeeded", changes=changes)


class FederationPlanTests(FederationPlanFixture):
    def test_default_then_pair_preserves_other_queue_warning_and_private_inputs(self):
        self.inherited.append(self.role(0, self.group, access.activation.SENDER)["properties"])
        self.inherited[0]["principalId"] = str(uuid4())
        self.assertEqual(plan.main([str(self.directory)], BytesIO(json.dumps(self.trust).encode())), 0)
        self.assertNotIn("EDGE_FEDERATION", os.environ)
        self.assertEqual(len(self.requests), 2)
        self.assertNotIn("--parameters", self.requests[0])
        self.assertIn("--parameters", self.requests[1])
        self.assertEqual(len(self.files), 1)
        self.assertFalse(self.files[0].parent.exists())
        self.assertIn("unexpected queue data access", self.log.getvalue())
        for private in ("private-storage", "private-publisher", "issuer.invalid"):
            self.assertNotIn(private, self.log.getvalue() + str(self.requests))

    def test_cli_reads_verified_copy_even_if_original_is_replaced(self):
        def replace_source():
            self.source.write_bytes(b"replaced")
            return self.scope

        self.scope_check.side_effect = replace_source
        plan.preview(self.directory, self.trust)
        self.assertEqual(len(self.requests), 2)
        for args in self.requests:
            self.assertFalse(Path(args[args.index("--template-file") + 1]).exists())

    def test_reject_bad_input_before_management_reads(self):
        data = json.dumps(self.trust).encode()
        tty = BytesIO(data)
        tty.isatty = lambda: True
        for args, stream in [(["test", "apply"], BytesIO(data)), (["test"], tty), (["test"], BytesIO()),
                             (["test"], BytesIO(data.replace(b"private-storage", b"private-publisher")))]:
            with redirect_stderr(StringIO()) as err:
                self.assertEqual(plan.main(args, stream), 2)
                self.assertNotIn("private-", err.getvalue())
        self.cli.assert_not_called()

    def test_refuse_any_existing_binding_including_partial_or_dispatcher(self):
        for path in self.paths:
            with patch.dict(self.federation, {path: [dict(properties={})]}), self.assertRaises(RuntimeError):
                plan.preview(self.directory, self.trust)
        self.assertEqual(self.requests, [])

    def test_reject_workflow_identity_incomplete_or_excess_grants_and_unpinned_model(self):
        self.actor = "servicePrincipal"
        with self.assertRaises(RuntimeError):
            plan.preview(self.directory, self.trust)
        self.actor = "user"
        grant = self.roles.pop()
        with self.assertRaises(RuntimeError):
            plan.preview(self.directory, self.trust)
        self.roles.extend([grant, self.role(0, self.group, access.activation.SENDER)])
        with self.assertRaises(RuntimeError):
            plan.preview(self.directory, self.trust)
        self.roles.pop()
        self.source.write_bytes(b"replaced")
        with self.assertRaises(RuntimeError):
            plan.preview(self.directory, self.trust)
        self.assertEqual(self.requests, [])

    def test_check_scope_and_identity_again_after_preview(self):
        self.scope_check.side_effect = [self.scope, "other"]
        with self.assertRaises(RuntimeError):
            plan.preview(self.directory, self.trust)
        self.scope_check.side_effect = None
        prior = access.identity_records(self.scope)
        self.items[self.paths[0]]["properties"]["clientId"] = str(uuid4())
        changed = access.identity_records(self.scope)
        with patch.object(access, "identity_records", side_effect=[prior, changed]), self.assertRaises(RuntimeError):
            plan.preview(self.directory, self.trust)
        self.assertNotIn("PROPOSED", self.log.getvalue())

    def test_no_provider_details_or_files_on_failure(self):
        def fail(*args):
            response = self.azure(*args)
            if "--parameters" in args:
                raise RuntimeError("private-provider-error")
            return response

        self.cli.side_effect = fail
        with redirect_stderr(StringIO()) as err:
            self.assertEqual(plan.main([str(self.directory)], BytesIO(json.dumps(self.trust).encode())), 2)
            self.assertNotIn("private-", err.getvalue() + self.log.getvalue())
        self.assertFalse(self.files[0].parent.exists())

    def check(self, **changes):
        result = dict(status="Succeeded", changes=self.creates)
        result.update(changes)
        plan.check_changes(result, self.scope, self.trust)

    def test_accept_only_exact_resolved_literals_or_matching_references(self):
        props = self.creates[0]["after"]["properties"]
        self.check()
        with patch.dict(props, self.trust["storage"]):
            self.check()
        for change in [dict(audiences=[access.AUDIENCE, "extra"]), dict(issuer="wrong"), dict(subject="wrong"),
                       dict(subject="[parameters('bindings').publisher.subject]"), dict(claimsMatchingExpression={})]:
            with self.subTest(change=change), patch.dict(props, change), self.assertRaises(RuntimeError):
                self.check()

    def test_ignored_credential_conflicts_with_empty_inventory_in_either_preview(self):
        for parent in self.paths:
            path = parent + "/federatedIdentityCredentials/other"
            ignored = dict(changeType="Ignore", resourceId=path.upper())
            with self.assertRaises(RuntimeError):
                plan.check_changes(dict(status="Succeeded", changes=[ignored]), self.scope, {})
            with self.assertRaises(RuntimeError):
                self.check(changes=[*self.creates, ignored])
        duplicate = dict(changeType="Ignore", resourceId=self.creates[0]["resourceId"])
        with self.assertRaises(RuntimeError):
            self.check(changes=[*self.creates, duplicate])

    def test_reject_incomplete_extra_uncertain_or_repeated_operations(self):
        row = self.creates[0]
        with self.assertRaises(RuntimeError):
            plan.check_changes(dict(status="Succeeded", changes=self.creates), self.scope, {})
        for change in [dict(status="Failed"), dict(error="error"), dict(potentialChanges=self.creates),
                       dict(diagnostics=["unknown"]), dict(changes=self.creates[1:]),
                       dict(changes=[*self.creates, row]),
                       dict(changes=[*self.creates, dict(changeType="Ignore", unsupportedReason="unknown")])]:
            with self.assertRaises(RuntimeError):
                self.check(**change)
        for change in [dict(changeType="Modify"), dict(changeType="NoChange"), dict(before={}),
                       dict(resourceId=self.paths[2]), dict(unsupportedReason="unknown")]:
            with patch.dict(row, change), self.assertRaises(RuntimeError):
                self.check()
        for change in [dict(id=self.paths[2]), dict(name="other"), dict(resourceGroup="other"),
                       dict(type=edge.TYPE), dict(apiVersion="other")]:
            with patch.dict(row["after"], change), self.assertRaises(RuntimeError):
                self.check()
