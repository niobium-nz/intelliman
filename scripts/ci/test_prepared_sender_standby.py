"""Fictional ARM model/metadata tests; no credentials or native writes."""
from copy import deepcopy
from contextlib import redirect_stdout
from io import StringIO
import json
import os
import subprocess
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from hosted_operator_policy import VENDOR_IMAGE
from prepared_sender_standby import changed_sender, existing_keys, scoped_app, template, verify_model
from azure_prepared_sender import AdmissionRefused, Native, QUEUE_API, APP_API, main as preview_main
from test_prepared_routing import Fixture
from prepared_routing import reopen

CLIENT = "11111111-2222-3333-4444-555555555555"
SUBSCRIPTION = "12345678-abcd-1234-abcd-123456789abc"
IMAGE = "docker.io/niobiumnz/intelliman@sha256:" + "c" * 64
WORKER = "fictional verified bundle"
KEYS = {"guardKey": "a" * 64, "operatorKey": "b" * 64}
ROUTE = {"revision": "r-" + "d" * 64,
         "binding": {"accountAlias": "owner-alias", "slot": "im-" + "1" * 32,
                     "accountFingerprint": "2" * 64, "destinationGroups": {"east": "123@g.us", "west": "456@g.us"}}}


def fake(stage="TEST", role="sender"):
    short = stage.lower()
    name = f"intelliman-{role}-{short}"
    scope = f"/subscriptions/{SUBSCRIPTION}/resourceGroups/rg-intelliman-{short}/providers/"
    app_id = scope + "Microsoft.App/containerApps/" + name
    identity = scope + "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-" + short + "-identity"
    binding = ROUTE["binding"]
    def values(mapping):
        return [{"name": name, "value": value} for name, value in mapping.items()]
    def secret(mapping):
        return [{"name": name, "secretRef": value} for name, value in mapping.items()]
    app = {"id": app_id, "name": name, "location": "West US 2",
           "identity": {"type": "UserAssigned", "userAssignedIdentities": {identity: {"clientId": CLIENT}}},
           "properties": {"environmentId": scope + "Microsoft.App/managedEnvironments/intelliman-aca-" + short,
                          "workloadProfileName": "Consumption", "provisioningState": "Succeeded", "runningStatus": "Stopped",
                          "configuration": {"activeRevisionsMode": "Single", "ingress": None, "dapr": {"enabled": False}},
                          "template": {"scale": {"minReplicas": 0, "maxReplicas": 1, "rules": []},
                                       "volumes": [{"name": "sender", "storageType": "AzureFile", "storageName": "onboarding-sender-" + short}],
                                       "containers": [
                                           {"name": "dispatcher", "image": IMAGE,
                                            "env": values({
                                                "Intelliman__Environment": stage, "Intelliman__Role": "Dispatcher",
                                                "Intelliman__RoutingRevision": ROUTE["revision"], "Intelliman__WhatsApp__AccountAlias": binding["accountAlias"],
                                                "Intelliman__WhatsApp__Catalog__Enabled": "true", "Intelliman__WhatsApp__Runtime__Enabled": "false",
                                                "Intelliman__Dispatch__Enabled": "false"}) + secret({
                                                "WHATSAPP_SENDER_GUARD_KEY": "guard-key", "WHATSAPP_SENDER_OPERATOR_KEY": "operator-key",
                                                "Intelliman__Destinations__east__GroupId": "destination-0",
                                                "Intelliman__Destinations__west__GroupId": "destination-1"})},
                                           {"name": "supervisor", "image": VENDOR_IMAGE, "command": ["/usr/local/bin/node"], "args": ["--eval", WORKER],
                                            "volumeMounts": [{"volumeName": "sender", "mountPath": "/mnt/sender"}],
                                            "env": values({"INTELLIMAN_SENDER_MODE": "standby"}) + secret({
                                                "WHATSAPP_SENDER_GUARD_KEY": "guard-key", "INTELLIMAN_CATALOG_SLOT": "catalog-slot",
                                                "INTELLIMAN_CATALOG_ACCOUNT_FINGERPRINT": "catalog-account-fingerprint"})}]}}}
    revisions = [{"name": name + "--fake", "id": app_id + "/revisions/" + name + "--fake",
                  "properties": {"active": True, "replicas": 0}}]
    secrets = {"guard-key": KEYS["guardKey"], "operator-key": KEYS["operatorKey"], "catalog-slot": binding["slot"],
               "catalog-account-fingerprint": binding["accountFingerprint"], "destination-0": "123@g.us", "destination-1": "456@g.us"}
    return scope, app, revisions, secrets


class StandbyTests(unittest.TestCase):
    def check(self, stage, app, revisions, secrets, *, stopped=True):
        scope = fake(stage)[0]
        return verify_model(scope, stage, app, revisions, CLIENT, ROUTE, IMAGE, WORKER, KEYS,
                            lambda names: {name: secrets[name] for name in names}, stopped=stopped)

    def test_exact_sender_both_stages_and_keys(self):
        for stage in ("TEST", "PROD"):
            _, app, rev, values = fake(stage)
            self.assertEqual("Stopped", self.check(stage, app, rev, values))
            self.assertEqual(KEYS, existing_keys(lambda names: {name: values[name] for name in names}))

    def test_cross_stage_identity_recipient_runtime_and_replica_rejected(self):
        for item in ("identity", "runtime", "mount", "dapr", "alias", "replica", "binding"):
            _, app, rev, values = fake()
            p = app["properties"]
            if item == "identity":
                app["identity"]["userAssignedIdentities"] = fake("PROD")[1]["identity"]["userAssignedIdentities"]
            elif item == "runtime":
                next(e for e in p["template"]["containers"][0]["env"] if e["name"] == "Intelliman__Dispatch__Enabled")["value"] = "true"
            elif item == "mount":
                p["template"]["volumes"][0]["storageName"] = "onboarding-sender-prod"
            elif item == "dapr":
                p["configuration"]["dapr"]["enabled"] = True
            elif item == "alias":
                p["template"]["containers"][0]["env"].append({"name": "Intelliman__Destinations__extra__GroupId", "secretRef": "destination-2"})
            elif item == "replica":
                rev[0]["properties"]["replicas"] = 1
            else:
                values["destination-0"] = "999@g.us"
            with self.subTest(item=item), self.assertRaises(ValueError):
                self.check("TEST", app, rev, values)

    def test_stopped_postcondition_and_stable_keys(self):
        _, app, rev, values = fake()
        app["properties"]["runningStatus"] = "Running"
        self.assertEqual("Running", self.check("TEST", app, rev, values, stopped=False))
        with self.assertRaises(ValueError):
            self.check("TEST", app, rev, values)
        values["operator-key"] = "x" * 64
        with self.assertRaises(ValueError):
            self.check("TEST", app, rev, values, stopped=False)

    def test_what_if_exact_sender_only(self):
        aid = fake()[1]["id"]
        preview = {"status": "Succeeded", "changes": [{"resourceId": aid, "changeType": "Modify"}]}
        self.assertEqual("Modify", changed_sender(preview, aid))
        for change in ({"resourceId": aid + "-other", "changeType": "Modify"}, {"resourceId": aid, "changeType": "Create"},
                       {"resourceId": aid, "changeType": "Modify"}):
            altered = deepcopy(preview)
            altered["changes"].append(change)
            with self.assertRaises(ValueError):
                changed_sender(altered, aid)

    def test_same_environment_templates_and_only_standby(self):
        source = (Path(__file__).resolve().parents[2] / "src/Intelliman.AppHost/CatalogWorkerProd.bicep").read_text()
        for stage in ("TEST", "PROD"):
            model = template(source, stage)
            self.assertIn("@allowed(['standby'])", model)
            self.assertIn("var consuming = false", model)
            self.assertIn("var stage = '" + stage + "'", model)
            self.assertIn("name: 'onboarding-sender-" + stage.lower() + "'", model)
            self.assertNotIn("intelliman-catalog-smoke-test", model)

    def test_native_boundary_checks_real_replica_inventory_and_both_queues(self):
        scope = fake()[0]
        native = Native(scope, "TEST", CLIENT)
        from operations_health import COUNT_FIELDS
        queue = {"properties": {"status": "Active", "messageCount": 0, "countDetails": {key: 0 for key in COUNT_FIELDS}}}
        optional = dict(queue, id=scope + "Microsoft.ServiceBus/namespaces/intelliman-sb-test/queues/preprocesspostcommand")
        with patch.object(native, "read_app", side_effect=lambda role: fake(role=role)[1:3]), \
             patch("azure_prepared_sender.azure.get_list", return_value=[]), \
             patch("azure_prepared_sender.azure.read_resource", return_value=queue) as read, \
             patch("azure_prepared_sender.azure.az", return_value=optional) as point:
            self.assertEqual("PresentEmpty", native.boundary(0))
            self.assertEqual(1, read.call_count)
            point.assert_called_once_with("rest", "--method", "get", "--url", "https://management.azure.com" + optional["id"] + "?api-version=" + QUEUE_API)
            queue["properties"]["countDetails"]["deadLetterMessageCount"] = 1
            with self.assertRaisesRegex(AdmissionRefused, "dispatch-queue-unconfirmed"):
                native.boundary(0)
        with patch.object(native, "read_app", side_effect=lambda role: fake(role=role)[1:3]), \
             patch("azure_prepared_sender.azure.get_list", return_value=[{"name": "live"}]):
            with self.assertRaises(ValueError):
                native.boundary(0)


    def test_optional_absence_proven_from_two_complete_scoped_lists_in_both_environments(self):
        from operations_health import COUNT_FIELDS
        queue = {"properties": {"status": "Active", "messageCount": 0, "countDetails": {key: 0 for key in COUNT_FIELDS}}}
        for stage in ("TEST", "PROD"):
            short = stage.lower()
            scope = fake(stage)[0]
            native = Native(scope, stage, CLIENT)
            collection = scope + f"Microsoft.ServiceBus/namespaces/intelliman-sb-{short}/queues"
            app_collection = scope + "Microsoft.App/containerApps"
            queues = [{"name": "dispatchpostcommand", "id": collection + "/dispatchpostcommand"}]
            apps = [{"name": "intelliman-" + role + "-" + short, "id": app_collection + "/intelliman-" + role + "-" + short}
                    for role in ("sender", "onboarding")]

            for case in ("absent", "denied", "unknown-list", "duplicate", "foreign", "optional-present", "missing-dispatch",
                         "preprocessor-present", "missing-app", "foreign-app", "paged", "queue-route", "drift"):
                def read(path, version):
                    self.assertEqual(QUEUE_API, version)
                    self.assertEqual(collection + "/dispatchpostcommand", path)
                    return deepcopy(queue)

                def optional_point(*args):
                    self.assertEqual(("rest", "--method", "get", "--url",
                        "https://management.azure.com" + collection + "/preprocesspostcommand?api-version=" + QUEUE_API), args)
                    raise RuntimeError("fictional redacted unavailable point read")

                def listing(path, api):
                    if path.endswith("/replicas"):
                        self.assertEqual(APP_API, api)
                        return []
                    if path == collection:
                        self.assertEqual(QUEUE_API, api)
                        if case in ("denied", "paged"):
                            raise RuntimeError("fictional incomplete or unauthorized listing")
                        if case == "unknown-list":
                            return None
                        if case == "duplicate":
                            return [*queues, deepcopy(queues[0])]
                        if case == "foreign":
                            return [{"name": "dispatchpostcommand", "id": collection + "/foreign"}]
                        if case == "optional-present":
                            return [*queues, {"name": "preprocesspostcommand", "id": collection + "/preprocesspostcommand"}]
                        if case == "missing-dispatch":
                            return []
                        return queues
                    self.assertEqual(app_collection, path)
                    self.assertEqual(APP_API, api)
                    if case == "preprocessor-present":
                        name = "intelliman-preprocessor-" + short
                        return [*apps, {"name": name, "id": app_collection + "/" + name}]
                    if case == "missing-app":
                        return apps[:1]
                    if case == "foreign-app":
                        return [apps[0], dict(apps[1], id=apps[1]["id"] + "-foreign")]
                    return apps

                with self.subTest(stage=stage, case=case), \
                        patch.object(native, "read_app", side_effect=lambda role: fake(stage, role)[1:3]), \
                        patch("azure_prepared_sender.azure.read_resource", side_effect=read) as mandatory, \
                        patch("azure_prepared_sender.azure.az", side_effect=optional_point) as point, \
                        patch("azure_prepared_sender.azure.get_list", side_effect=listing) as listings:
                    if case == "absent":
                        self.assertEqual("VerifiedAbsent", native.boundary(0))
                        self.assertEqual(1, point.call_count)
                        self.assertEqual(1, mandatory.call_count)
                        self.assertEqual(4, listings.call_count)  # two replica inventories + two scope listings
                    elif case == "queue-route":
                        for value in (1, True, None, "0"):
                            with self.assertRaisesRegex(AdmissionRefused, "direct-revision-unconfirmed"):
                                native.boundary(value)
                        self.assertEqual(0, point.call_count)
                        self.assertEqual(0, mandatory.call_count)
                        self.assertEqual(0, listings.call_count)
                    elif case == "drift":
                        with self.assertRaisesRegex(AdmissionRefused, "optional-queue-changed"):
                            native.same_boundary({"queueRoutes": 0}, "PresentEmpty")
                    else:
                        with self.assertRaisesRegex(AdmissionRefused, "optional-queue-state-unconfirmed"):
                            native.boundary(0)

    def test_existing_optional_queue_never_treated_as_absent_when_nonempty_or_malformed(self):
        from operations_health import COUNT_FIELDS
        empty = {"properties": {"status": "Active", "messageCount": 0, "countDetails": {key: 0 for key in COUNT_FIELDS}}}
        for stage in ("TEST", "PROD"):
            native = Native(fake(stage)[0], stage, CLIENT)
            for case in ("inactive", "pending", "dead", "unknown", "bool", "foreign-id", "missing-id"):
                optional = deepcopy(empty)
                optional["id"] = native.scope + "Microsoft.ServiceBus/namespaces/intelliman-sb-" + stage.lower() + "/queues/preprocesspostcommand"
                properties = optional["properties"]
                if case == "inactive": properties["status"] = "Disabled"
                elif case == "pending": properties["messageCount"] = 1
                elif case == "dead": properties["countDetails"]["deadLetterMessageCount"] = 2
                elif case == "unknown": del properties["countDetails"]["scheduledMessageCount"]
                elif case == "bool": properties["messageCount"] = False
                elif case == "foreign-id": optional["id"] += "-foreign"
                else: del optional["id"]
                with self.subTest(stage=stage, case=case), \
                        patch.object(native, "read_app", side_effect=lambda role: fake(stage, role)[1:3]), \
                        patch("azure_prepared_sender.azure.read_resource", return_value=deepcopy(empty)), \
                        patch("azure_prepared_sender.azure.az", return_value=optional), \
                        patch("azure_prepared_sender.azure.get_list", return_value=[]) as listing:
                    with self.assertRaisesRegex(AdmissionRefused, "optional-queue-state-unconfirmed"):
                        native.boundary(0)
                    self.assertEqual(2, listing.call_count)  # only replica lists, no absence fallback

    def test_actual_direct_page_preview_opens_saved_fixture_and_preserves_absence_across_what_if(self):
        from operations_health import COUNT_FIELDS
        queue = {"properties": {"status": "Active", "messageCount": 0, "countDetails": {key: 0 for key in COUNT_FIELDS}}}
        for stage in ("TEST", "PROD"):
            short = stage.lower()
            fixture = Fixture(stage)
            fixture.draft["sources"].pop()
            fixture.draft["routes"].pop()
            fixture.payload["readers"] = []
            fixture.payload["workerSettings"] = {key: value for key, value in fixture.settings.items() if ":WhatsApp:" not in key}
            fixture.save()
            scope = fake(stage)[0]
            collection = scope + f"Microsoft.ServiceBus/namespaces/intelliman-sb-{short}/queues"
            app_collection = scope + "Microsoft.App/containerApps"
            app_id = app_collection + "/intelliman-sender-" + short
            optional_id = collection + "/preprocesspostcommand"
            for changed in (False, True):
                point_reads = []
                whatifs = []
                key_reads = []
                def read(path, version):
                    if path.endswith("-identity"):
                        return {"properties": {"clientId": CLIENT}}
                    self.assertEqual(collection + "/dispatchpostcommand", path)
                    return deepcopy(queue)

                def listing(path, version):
                    if path.endswith("/replicas"):return []
                    if path == collection:return [{"name":"dispatchpostcommand","id":collection+"/dispatchpostcommand"}]
                    self.assertEqual(app_collection,path)
                    return [{"name": f"intelliman-{role}-{short}", "id": app_collection + f"/intelliman-{role}-{short}"}
                            for role in ("sender", "onboarding")]

                def cli(*args):
                    if args[:3] == ("rest", "--method", "get"):
                        self.assertEqual(("rest", "--method", "get", "--url",
                            "https://management.azure.com" + optional_id + "?api-version=" + QUEUE_API), args)
                        point_reads.append(args)
                        if changed and len(point_reads) > 1:
                            return dict(deepcopy(queue),id=optional_id)
                        raise RuntimeError("fictional unavailable optional queue point")
                    if args[:3] == ("rest", "--method", "post"):
                        self.assertIn("/listSecrets?", args[4]);key_reads.append(args)
                        return [{"name":"guard-key","value":KEYS["guardKey"]},{"name":"operator-key","value":KEYS["operatorKey"]}]
                    self.assertEqual(("deployment","group","what-if"), args[:3])
                    self.assertIn("Incremental",args);self.assertIn("ResourceIdOnly",args)
                    model = Path(args[args.index("--template-file")+1])
                    private = Path(args[args.index("--parameters")+1][1:])
                    self.assertTrue(model.is_file());self.assertEqual(0o600, private.stat().st_mode & 0o777)
                    params = json.loads(private.read_text())["parameters"]
                    self.assertEqual("standby",params["mode"]["value"])
                    self.assertEqual({"same":"100@g.us"},params["binding"]["value"]["destinationGroups"])
                    self.assertEqual(fixture.rev,params["configurationVersion"]["value"])
                    whatifs.append(args[:3])
                    return {"status":"Succeeded","changes":[{"resourceId":app_id,"changeType":"Modify"}]}

                def compiler(args, **_):
                    self.assertEqual(["fixture-pinned-compiler","build"],args[:2]);self.assertEqual("--no-restore",args[-1])
                    model=Path(args[2]);self.assertIn("@allowed(['standby'])",model.read_text())
                    model.with_suffix(".json").write_text("{}")
                    return subprocess.CompletedProcess(args,0,b"",b"")

                with self.subTest(stage=stage,changed=changed),tempfile.TemporaryDirectory() as t:
                    summary=Path(t)/"summary";out=StringIO()
                    env={"STAGE":stage,"OPERATION":"preview","GITHUB_REPOSITORY":"niobium-nz/intelliman",
                        "GITHUB_REF":"refs/heads/main","GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_RUN_ATTEMPT":"1",
                        "PREPARED_REVISION":fixture.rev,"PINNED_BICEP":"fixture-pinned-compiler","GITHUB_STEP_SUMMARY":str(summary)}
                    with patch.dict(os.environ,env),patch("azure_prepared_sender.require_scope",return_value=scope), \
                            patch("azure_prepared_sender.read_prepared",side_effect=lambda stage,revision:reopen(fixture.read,stage,revision)), \
                            patch.object(Native,"read_app",side_effect=lambda role:fake(stage,role)[1:3]), \
                            patch("azure_prepared_sender.azure.read_resource",side_effect=read), \
                            patch("azure_prepared_sender.azure.get_list",side_effect=listing), \
                            patch("azure_prepared_sender.azure.az",side_effect=cli), \
                            patch("azure_prepared_sender.subprocess.run",side_effect=compiler), \
                            patch("azure_prepared_sender.once",side_effect=AssertionError("no native write in preview")) as mutate, redirect_stdout(out):
                        if changed:
                            with self.assertRaisesRegex(AdmissionRefused,"optional-queue-changed"):preview_main()
                            self.assertFalse(summary.exists());self.assertEqual([],whatifs)
                        else:
                            preview_main()
                            result=json.loads(out.getvalue())
                            self.assertEqual("VerifiedAbsent",result["optionalPreprocessQueue"])
                            self.assertFalse(result["activation"]);self.assertFalse(result["dispatcherStoppedVerified"])
                            self.assertEqual(1,result["destinationCount"]);self.assertEqual(1,len(whatifs))
                            self.assertNotIn("@g.us",out.getvalue());self.assertNotIn(KEYS["guardKey"],out.getvalue())
                        self.assertEqual(0,mutate.call_count);self.assertEqual(2,len(point_reads));self.assertEqual(1,len(key_reads))

    def test_native_collection_reader_refuses_unexpected_continuation(self):
        from azure_prepared_sender import azure
        for stage in ("TEST", "PROD"):
            short = stage.lower()
            collection = fake(stage)[0] + f"Microsoft.ServiceBus/namespaces/intelliman-sb-{short}/queues"
            with patch("azure_prepared_sender.azure.az", return_value={"value": [], "nextLink": "https://invalid.example/never-follow"}) as call:
                with self.assertRaises(RuntimeError):
                    azure.get_list(collection, QUEUE_API)
                self.assertEqual(1, call.call_count)


if __name__ == "__main__":
    unittest.main()
