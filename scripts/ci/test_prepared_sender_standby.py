"""Fictional ARM model/metadata tests; no credentials or native writes."""
from copy import deepcopy
from contextlib import redirect_stdout
from io import StringIO
import http.client
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from hosted_operator_policy import VENDOR_IMAGE
from prepared_sender_standby import COMPILED_CONTRACT, LEGACY_IMAGE, RUNTIME_FALSE_FLAGS, WhatIfRefused, active_sender_app, changed_sender, checked_sender_model, existing_keys, scoped_app, template, verify_model
from azure_prepared_sender import AdmissionRefused, Native, QUEUE_API, APP_API, complete_rows, main as preview_main
from test_prepared_routing import Fixture
from prepared_routing import reopen
from prepared_route_plan import plan as route_plan
from standby_candidate import publication
from bundle_catalog_runtime import bundle

CLIENT = "11111111-2222-3333-4444-555555555555"
SUBSCRIPTION = "12345678-abcd-1234-abcd-123456789abc"
IMAGE = "docker.io/niobiumnz/intelliman@sha256:" + "c" * 64
WORKER = "fictional verified bundle"
KEYS = {"guardKey": "a" * 64, "operatorKey": "b" * 64}
ROUTE = {"revision": "r-" + "d" * 64,
         "binding": {"accountAlias": "owner-alias", "slot": "im-" + "1" * 32,
                     "accountFingerprint": "2" * 64, "destinationGroups": {"east": "123@g.us", "west": "456@g.us"}}}


def fake(stage="TEST", role="sender", worker=WORKER):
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
                          "latestRevisionName":name+"--fake","latestReadyRevisionName":name+"--fake",
                          "configuration": {"activeRevisionsMode": "Single", "ingress": None, "dapr": {"enabled": False},
                                            "secrets":[{"name":key} for key in ("guard-key","operator-key","catalog-slot","catalog-account-fingerprint","destination-0","destination-1")]},
                          "template": {"terminationGracePeriodSeconds":60,"scale": {"minReplicas": 0, "maxReplicas": 1, "rules": []},
                                       "volumes": [{"name": "sender", "storageType": "AzureFile", "storageName": "onboarding-sender-" + short}],
                                       "containers": [
                                           {"name": "dispatcher", "image": IMAGE, "resources":{"cpu":0.5,"memory":"1Gi"},
                                            "env": values({
                                                "AZURE_CLIENT_ID":CLIENT,"Intelliman__Relay__Enabled":"true",
                                                "Intelliman__Storage__Media":"https://intellimanstd"+short+".blob.core.windows.net/",
                                                "Intelliman__Dapr__PubSubName":"intelliman-sender-"+short+"-bus",
                                                "Intelliman__Dapr__PublisherAppId":"intelliman-edge-"+short,
                                                "Intelliman__Dapr__PublisherComponent":"intelliman-edge-queues",
                                                "Intelliman__Environment": stage, "Intelliman__Role": "Dispatcher",
                                                "Intelliman__RoutingRevision": ROUTE["revision"], "Intelliman__WhatsApp__AccountAlias": binding["accountAlias"],
                                                "Intelliman__WhatsApp__Catalog__Enabled": "true", "Intelliman__WhatsApp__Runtime__Enabled": "false",
                                                "Intelliman__Dispatch__Enabled": "false"}) + secret({
                                                "WHATSAPP_SENDER_GUARD_KEY": "guard-key", "WHATSAPP_SENDER_OPERATOR_KEY": "operator-key",
                                                "Intelliman__Destinations__east__GroupId": "destination-0",
                                                "Intelliman__Destinations__west__GroupId": "destination-1"})},
                                           {"name": "supervisor", "image": VENDOR_IMAGE, "resources":{"cpu":1,"memory":"2Gi"}, "command": ["/usr/local/bin/node"], "args": ["--eval", worker],
                                            "volumeMounts": [{"volumeName": "sender", "mountPath": "/mnt/sender"}],
                                            "env": values({"INTELLIMAN_SENDER_MODE": "standby"}) + secret({
                                                "WHATSAPP_SENDER_GUARD_KEY": "guard-key", "INTELLIMAN_CATALOG_SLOT": "catalog-slot",
                                                "INTELLIMAN_CATALOG_ACCOUNT_FINGERPRINT": "catalog-account-fingerprint"})}]}}}
    revisions = [{"name": name + "--fake", "id": app_id + "/revisions/" + name + "--fake",
                  "properties": {"active": True, "replicas": 0,"provisioningState":"Provisioned","runningState":"Stopped","healthState":"Healthy"}}]
    secrets = {"guard-key": KEYS["guardKey"], "operator-key": KEYS["operatorKey"], "catalog-slot": binding["slot"],
               "catalog-account-fingerprint": binding["accountFingerprint"], "destination-0": "123@g.us", "destination-1": "456@g.us"}
    return scope, app, revisions, secrets


def point(app, revisions):
    selected = deepcopy(next(row for row in revisions if row["properties"]["active"]))
    selected["properties"]["template"] = deepcopy(app["properties"]["template"])
    return selected


def compiled_fixture(stage, worker=None):
    """Full reviewed unbound contract, with a fictional compiler hash."""
    model = json.loads(COMPILED_CONTRACT.read_bytes())[stage]
    model["metadata"]["_generator"]["templateHash"]="123456"
    model["variables"]["script"]=bundle("./catalog-worker-runtime.cjs") if worker is None else worker
    return model


def parameter_fixture(stage):
    return {"parameters":{key:{"value":"standby" if key=="mode" else "fictional"} for key in compiled_fixture(stage)["parameters"]}}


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

    def test_two_arm_false_flag_representations_only(self):
        for stage in ("TEST","PROD"):
            for raw in ("false","False"):
                _,app,rev,values=fake(stage)
                for field in app["properties"]["template"]["containers"][0]["env"]:
                    if field["name"] in RUNTIME_FALSE_FLAGS:field["value"]=raw
                self.assertEqual("Stopped",self.check(stage,app,rev,values))
            for bad in ("True","true","false ","FALSE","0","",False):
                _,app,rev,values=fake(stage)
                next(e for e in app["properties"]["template"]["containers"][0]["env"] if e["name"]=="Intelliman__Dispatch__Enabled")["value"]=bad
                with self.subTest(stage=stage,bad=bad),self.assertRaises(ValueError):
                    self.check(stage,app,rev,values)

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
        for change in ("Deploy","Modify","NoChange"):
            preview = {"status":"Succeeded","changes":[{"resourceId":aid,"changeType":change},
                       {"resourceId":aid+"-other","changeType":"Ignore"}]}
            self.assertEqual(change,changed_sender(preview,aid))
        for change in ("Create","Delete","Unsupported","Ignore","Unknown"):
            with self.subTest(change=change),self.assertRaisesRegex(WhatIfRefused,"sender-what-if-change-unconfirmed"):
                changed_sender({"status":"Succeeded","changes":[{"resourceId":aid,"changeType":change}]},aid)
        for rows in (
            [],[{"resourceId":aid+"-other","changeType":"Deploy"}],
            [{"resourceId":aid,"changeType":"Deploy"},{"resourceId":aid,"changeType":"Deploy"}],
            [{"resourceId":aid,"changeType":"Deploy"},{"resourceId":aid+"-other","changeType":"Modify"}],
            [{"resourceId":aid,"changeType":"Deploy"},{"resourceId":aid+"-other","changeType":"Ignore"},
             {"resourceId":aid+"-OTHER","changeType":"NoChange"}],
            [{"resourceId":aid,"changeType":"Deploy"},{"resourceId":fake("PROD")[1]["id"],"changeType":"Ignore"}]):
            with self.subTest(rows=rows),self.assertRaisesRegex(WhatIfRefused,"sender-what-if-scope-unconfirmed"):
                changed_sender({"status":"Succeeded","changes":rows},aid)
        for field in ("error","diagnostics","potentialChanges","unsupportedReason","nextLink"):
            with self.subTest(field=field),self.assertRaisesRegex(WhatIfRefused,"sender-what-if-analysis-unconfirmed"):
                changed_sender({"status":"Succeeded","changes":[{"resourceId":aid,"changeType":"Deploy"}],field:"fictional private"},aid)
        with self.assertRaisesRegex(WhatIfRefused,"sender-what-if-analysis-unconfirmed"):
            changed_sender({"status":"Succeeded","changes":[{"resourceId":aid,"changeType":"Deploy"},
                {"resourceId":aid+"-other","changeType":"Ignore","unsupportedReason":"fictional private"}]},aid)
        for field,malformed in (("error",{}),("diagnostics",""),("potentialChanges",{}),("unsupportedReason",False),("nextLink","")):
            with self.subTest(field=field),self.assertRaisesRegex(WhatIfRefused,"sender-what-if-analysis-unconfirmed"):
                changed_sender({"status":"Succeeded","changes":[{"resourceId":aid,"changeType":"Deploy"}],field:malformed},aid)
        self.assertEqual("Deploy",changed_sender({"status":"Succeeded","error":None,"diagnostics":[],"potentialChanges":[],
            "changes":[{"resourceId":aid,"changeType":"Deploy","unsupportedReason":None}]},aid))
        did=fake()[0]+"Microsoft.Resources/deployments/fixture"
        valid={"status":"Succeeded","changes":[{"resourceId":aid,"changeType":"Deploy","before":None,"after":{},
                 "delta":[],"extension":None,"identifiers":{},"deploymentId":did,"symbolicName":"sender"}]}
        self.assertEqual("Deploy",changed_sender(valid,aid,did))
        for prop, bad in (("before",{"value":"private"}),("after","private"),("delta",[{}]),("extension",{}),
                          ("identifiers",{"anything":"private"}),("unknown",None)):
            altered=deepcopy(valid);altered["changes"][0][prop]=bad
            with self.subTest(prop=prop),self.assertRaisesRegex(WhatIfRefused,"sender-what-if-analysis-unconfirmed"):
                changed_sender(altered,aid,did)
        for prop,bad in (("resourceId",fake()[0]+"bad/" ),("deploymentId",did+"-other"),("symbolicName","other")):
            altered=deepcopy(valid);altered["changes"][0][prop]=bad
            with self.subTest(prop=prop),self.assertRaisesRegex(WhatIfRefused,"sender-what-if-scope-unconfirmed"):
                changed_sender(altered,aid,did)
        for meta in ({"properties":{"diagnostics":[{"error":"private"}]}},{"unknown":None}):
            altered=deepcopy(valid);altered.update(meta)
            with self.assertRaisesRegex(WhatIfRefused,"sender-what-if-analysis-unconfirmed"):
                changed_sender(altered,aid,did)
        for bad in (fake()[0]+"Microsoft.App/containerApps",fake()[0]+"Microsoft.App/containerApps/a?foo",
                    fake()[0]+"Microsoft.App/containerApps/../users/x",fake()[0]+"https://foo"):
            altered=deepcopy(valid);altered["changes"].append({"resourceId":bad,"changeType":"Ignore"})
            with self.assertRaisesRegex(WhatIfRefused,"sender-what-if-scope-unconfirmed"):
                changed_sender(altered,aid,did)


        for malformed in (None,{"status":"Failed","changes":[]},{"status":"Succeeded","changes":{}},
                          {"status":"Succeeded","changes":[{"resourceId":aid,"changeType":[]}]}):
            with self.assertRaisesRegex(WhatIfRefused,"sender-what-if-response-unconfirmed"):
                changed_sender(malformed,aid)

    def test_compiled_model_requires_full_exact_standby_contract(self):
        for stage in ("TEST","PROD"):
            model=compiled_fixture(stage,WORKER);params=parameter_fixture(stage)
            self.assertEqual(model,checked_sender_model(model,stage,params,WORKER))
            for case in ("extra-resource","foreign-target","consuming","mode","ingress","min","identity","resource-scope",
                         "runtime-env","sidecar-mode","image-expression","secret-ref","volume","init","extra-template","parameter",
                         "worker","metadata","bool-int","output"):
                changed=deepcopy(model);app=changed["resources"][0];t=app["properties"]["template"]
                if case=="extra-resource":changed["resources"].append(deepcopy(app))
                elif case=="foreign-target":changed["variables"]["senderName"]="unrelated"
                elif case=="consuming":changed["variables"]["consuming"]=True
                elif case=="mode":changed["parameters"]["mode"]["allowedValues"].append("worker")
                elif case=="ingress":app["properties"]["configuration"]["ingress"]={"external":True}
                elif case=="min":t["scale"]["minReplicas"]=1
                elif case=="identity":app["identity"]["userAssignedIdentities"]={"foreign":{}}
                elif case=="resource-scope":app["scope"]="foreign"
                elif case=="runtime-env":t["containers"][0]["env"]="[fakeRuntimeOn()]"
                elif case=="sidecar-mode":t["containers"][1]["env"][1]["value"]="worker"
                elif case=="image-expression":t["containers"][0]["image"]="foreign-image"
                elif case=="secret-ref":app["properties"]["configuration"]["secrets"]="[extraSecret()]"
                elif case=="volume":t["volumes"][0]["storageName"]="foreign"
                elif case=="init":t["initContainers"]=[{"name":"extra"}]
                elif case=="extra-template":t["extra"]="unexpected"
                elif case=="parameter":changed["parameters"].pop("binding")
                elif case=="worker":changed["variables"]["script"]="different"
                elif case=="metadata":changed["metadata"]["_generator"]["version"]="unknown"
                elif case=="bool-int":t["scale"]["maxReplicas"]=True
                else:changed["outputs"]={"unexpected":{"type":"string","value":"secret"}}
                with self.subTest(stage=stage,case=case),self.assertRaises(ValueError):
                    checked_sender_model(changed,stage,params,WORKER)
            wrong=deepcopy(params);wrong["parameters"]["mode"]["value"]="worker"
            with self.assertRaises(ValueError):
                checked_sender_model(model,stage,wrong,WORKER)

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
            queues = [{"name": "dispatchpostcommand", "id": collection + "/dispatchpostcommand", "type": "Microsoft.ServiceBus/namespaces/queues"}]
            apps = [{"name": "intelliman-" + role + "-" + short, "id": app_collection + "/intelliman-" + role + "-" + short,
                     "type": "Microsoft.App/containerApps"} for role in ("sender", "onboarding")]

            for case in ("absent", "absent-null-link", "denied", "unknown-list", "duplicate", "foreign", "optional-present", "missing-dispatch",
                         "preprocessor-present", "missing-app", "foreign-app", "paged", "queue-route", "drift", "queue-extra", "queue-error",
                         "queue-row-type", "queue-row-error", "app-extra", "app-error", "app-paged", "app-row-type", "app-row-error",
                         "list-positive-properties", "queue-list-status", "queue-list-messages", "queue-list-counts", "queue-list-malformed",
                         "queue-list-null-counts", "queue-list-bool", "app-list-running", "app-list-provisioning", "app-list-malformed", "app-list-min"):
                def read(path, version):
                    self.assertEqual(QUEUE_API, version)
                    self.assertEqual(collection + "/dispatchpostcommand", path)
                    return deepcopy(queue)

                def cli(*args):
                    self.assertEqual(("rest", "--method", "get", "--url"),args[:4])
                    point_url="https://management.azure.com"+collection+"/preprocesspostcommand?api-version="+QUEUE_API
                    queue_url="https://management.azure.com"+collection+"?api-version="+QUEUE_API
                    app_url="https://management.azure.com"+app_collection+"?api-version="+APP_API
                    if args[4]==point_url:
                        raise RuntimeError("fictional redacted unavailable point read")
                    if args[4]==queue_url:
                        if case=="denied":raise RuntimeError("fictional unauthorized listing")
                        if case=="unknown-list":return None
                        if case=="paged":return {"value":queues,"nextLink":"https://invalid.example/never-follow"}
                        if case=="queue-extra":return {"value":queues,"unexpected":"metadata"}
                        if case=="queue-error":return {"value":queues,"error":{}}
                        if case=="queue-row-type":return {"value":[dict(queues[0],type="Microsoft.App/containerApps")]}
                        if case=="queue-row-error":return {"value":[dict(queues[0],error={})]}
                        listed={"list-positive-properties":{"status":"Active","messageCount":0,"countDetails":{"deadLetterMessageCount":0}},
                                "queue-list-status":{"status":"Disabled"},"queue-list-messages":{"messageCount":1},
                                "queue-list-counts":{"countDetails":{"scheduledMessageCount":1}},"queue-list-malformed":None,
                                "queue-list-null-counts":{"countDetails":None},"queue-list-bool":{"messageCount":False}}
                        if case in listed:return {"value":[dict(queues[0],properties=listed[case])]}
                        if case=="duplicate":return {"value":[*queues,deepcopy(queues[0])]}
                        if case=="foreign":return {"value":[dict(queues[0],id=collection+"/foreign")]}
                        if case=="optional-present":return {"value":[*queues,{"name":"preprocesspostcommand","id":collection+"/preprocesspostcommand"}]}
                        if case=="missing-dispatch":return {"value":[]}
                        return {"value":queues,"nextLink":None} if case=="absent-null-link" else {"value":queues}
                    self.assertEqual(app_url,args[4])
                    if case=="app-extra":return {"value":apps,"unexpected":"metadata"}
                    if case=="app-error":return {"value":apps,"error":{}}
                    if case=="app-paged":return {"value":apps,"nextLink":""}
                    if case=="app-row-type":return {"value":[apps[0],dict(apps[1],type="Microsoft.ServiceBus/namespaces/queues")]}
                    if case=="app-row-error":return {"value":[apps[0],dict(apps[1],error={})]}
                    listed={"list-positive-properties":{"runningStatus":"Stopped","provisioningState":"Succeeded","template":{"scale":{"minReplicas":0}}},
                            "app-list-running":{"runningStatus":"Running"},"app-list-provisioning":{"provisioningState":"Failed"},
                            "app-list-malformed":None,"app-list-min":{"template":{"scale":{"minReplicas":1}}}}
                    if case in listed:return {"value":[apps[0],dict(apps[1],properties=listed[case])]}
                    if case=="preprocessor-present":
                        name="intelliman-preprocessor-"+short
                        return {"value":[*apps,{"name":name,"id":app_collection+"/"+name}]}
                    if case=="missing-app":return {"value":apps[:1]}
                    if case=="foreign-app":return {"value":[apps[0],dict(apps[1],id=apps[1]["id"]+"-foreign")]}
                    return {"value":apps,"nextLink":None} if case=="absent-null-link" else {"value":apps}

                with self.subTest(stage=stage, case=case), \
                        patch.object(native, "read_app", side_effect=lambda role: fake(stage, role)[1:3]), \
                        patch("azure_prepared_sender.azure.read_resource", side_effect=read) as mandatory, \
                        patch("azure_prepared_sender.azure.az", side_effect=cli) as management, \
                        patch("azure_prepared_sender.azure.get_list", return_value=[]) as listings:
                    if case in ("absent","absent-null-link","list-positive-properties"):
                        self.assertEqual("VerifiedAbsent", native.boundary(0))
                        self.assertEqual(3, management.call_count)  # optional fixed point + two complete lists
                        self.assertEqual(1, mandatory.call_count)
                        self.assertEqual(2, listings.call_count)  # independent replica inventories
                    elif case == "queue-route":
                        for value in (1, True, None, "0"):
                            with self.assertRaisesRegex(AdmissionRefused, "direct-revision-unconfirmed"):
                                native.boundary(value)
                        self.assertEqual(0, management.call_count)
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
            for case in ("inactive", "pending", "dead", "unknown", "bool", "foreign-id", "missing-id", "foreign-name", "foreign-type", "error"):
                optional = deepcopy(empty)
                optional["id"] = native.scope + "Microsoft.ServiceBus/namespaces/intelliman-sb-" + stage.lower() + "/queues/preprocesspostcommand"
                properties = optional["properties"]
                if case == "inactive": properties["status"] = "Disabled"
                elif case == "pending": properties["messageCount"] = 1
                elif case == "dead": properties["countDetails"]["deadLetterMessageCount"] = 2
                elif case == "unknown": del properties["countDetails"]["scheduledMessageCount"]
                elif case == "bool": properties["messageCount"] = False
                elif case == "foreign-id": optional["id"] += "-foreign"
                elif case == "foreign-name": optional["name"] = "foreign"
                elif case == "foreign-type": optional["type"] = "Microsoft.App/containerApps"
                elif case == "error": optional["error"] = {"code":"fictional contradiction"}
                else: del optional["id"]
                with self.subTest(stage=stage, case=case), \
                        patch.object(native, "read_app", side_effect=lambda role: fake(stage, role)[1:3]), \
                        patch("azure_prepared_sender.azure.read_resource", return_value=deepcopy(empty)), \
                        patch("azure_prepared_sender.azure.az", return_value=optional) as management, \
                        patch("azure_prepared_sender.azure.get_list", return_value=[]) as listing:
                    with self.assertRaisesRegex(AdmissionRefused, "optional-queue-state-unconfirmed"):
                        native.boundary(0)
                    self.assertEqual(2, listing.call_count)  # only replica lists, no absence fallback
                    self.assertEqual(1, management.call_count)  # point only; never reinterpret malformed success as absence

    def test_actual_direct_page_preview_opens_saved_fixture_and_preserves_absence_across_what_if(self):
        from operations_health import COUNT_FIELDS
        queue = {"properties": {"status": "Active", "messageCount": 0, "countDetails": {key: 0 for key in COUNT_FIELDS}}}
        for stage in ("TEST", "PROD"):
            short = stage.lower()
            worker = bundle("./catalog-worker-runtime.cjs")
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
            for case in ("preview-absent","preview-drift","install-expected-present-actual-absent",
                         "install-expected-absent-actual-present","standalone-install-absent"):
                install=case.startswith("install-") or case.startswith("standalone-")
                expected={"install-expected-present-actual-absent":"PresentEmpty",
                          "install-expected-absent-actual-present":"VerifiedAbsent"}.get(case,"")
                point_reads = []
                whatifs = []
                key_reads = []
                def read(path, version):
                    if path.endswith("-identity"):
                        return {"properties": {"clientId": CLIENT}}
                    if "/revisions/" in path:
                        _,app,rev,_=fake(stage,worker=worker);self.assertEqual(rev[0]["id"],path);return point(app,rev)
                    self.assertEqual(collection + "/dispatchpostcommand", path)
                    return deepcopy(queue)

                def listing(path, version):
                    self.assertTrue(path.endswith("/replicas"));self.assertEqual(APP_API,version)
                    return []

                def cli(*args):
                    if args[:3] == ("rest", "--method", "get"):
                        point_url="https://management.azure.com"+optional_id+"?api-version="+QUEUE_API
                        queue_url="https://management.azure.com"+collection+"?api-version="+QUEUE_API
                        app_url="https://management.azure.com"+app_collection+"?api-version="+APP_API
                        if args[4]==queue_url:return {"value":[{"name":"dispatchpostcommand","id":collection+"/dispatchpostcommand"}]}
                        if args[4]==app_url:return {"value":[{"name":f"intelliman-{role}-{short}","id":app_collection+f"/intelliman-{role}-{short}"} for role in ("sender","onboarding")]}
                        self.assertEqual(point_url,args[4]);point_reads.append(args)
                        if case=="install-expected-absent-actual-present" or case=="preview-drift" and len(point_reads)>1:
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
                    model.with_suffix(".json").write_text(json.dumps(compiled_fixture(stage)))
                    return subprocess.CompletedProcess(args,0,b"",b"")

                with self.subTest(stage=stage,case=case),tempfile.TemporaryDirectory() as t:
                    summary=Path(t)/"summary";out=StringIO()
                    env={"STAGE":stage,"OPERATION":"install" if install else "preview","APPROVED_OPTIONAL_PREPROCESS_QUEUE":expected,"APPROVED_SENDER_WHAT_IF_CHANGE":"Modify" if install else "","GITHUB_REPOSITORY":"niobium-nz/intelliman",
                        "GITHUB_REF":"refs/heads/main","GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_RUN_ATTEMPT":"1","GITHUB_RUN_ID":"123",
                        "PREPARED_REVISION":fixture.rev,"PINNED_BICEP":"fixture-pinned-compiler","GITHUB_STEP_SUMMARY":str(summary)}
                    with patch.dict(os.environ,env),patch("azure_prepared_sender.require_scope",return_value=scope), \
                            patch("azure_prepared_sender.read_prepared",side_effect=lambda stage,revision:reopen(fixture.read,stage,revision)), \
                            patch.object(Native,"read_app",side_effect=lambda role:fake(stage,role,worker)[1:3]), \
                            patch("azure_prepared_sender.azure.read_resource",side_effect=read), \
                            patch("azure_prepared_sender.azure.get_list",side_effect=listing), \
                            patch("azure_prepared_sender.azure.az",side_effect=cli), \
                            patch("azure_prepared_sender.subprocess.run",side_effect=compiler), \
                            patch("azure_prepared_sender.once",side_effect=AssertionError("no native write in preview")) as mutate, redirect_stdout(out):
                        if case!="preview-absent":
                            with self.assertRaisesRegex(AdmissionRefused,"optional-queue-changed"):preview_main()
                            self.assertFalse(summary.exists());self.assertEqual([],whatifs)
                        else:
                            preview_main()
                            result=json.loads(out.getvalue())
                            self.assertEqual("VerifiedAbsent",result["optionalPreprocessQueue"])
                            self.assertFalse(result["activation"]);self.assertFalse(result["dispatcherStoppedVerified"])
                            self.assertEqual(1,result["destinationCount"]);self.assertEqual(1,len(whatifs))
                            self.assertNotIn("@g.us",out.getvalue());self.assertNotIn(KEYS["guardKey"],out.getvalue())
                        self.assertEqual(0,mutate.call_count)
                        self.assertEqual(1 if install else 2,len(point_reads))
                        self.assertEqual(0 if install else 2 if case=="preview-drift" else 3,len(key_reads))

    def test_actual_child_verified_absence_and_classifier_both_stages(self):
        from operations_health import COUNT_FIELDS
        queue={"properties":{"status":"Active","messageCount":0,"countDetails":{field:0 for field in COUNT_FIELDS}}}
        cases=(
            ("deploy-different","Deploy","Deploy",1,None), ("modify-different","Modify","Modify",1,None),
            ("legacy-foundation-different","Deploy","Deploy",1,None),
            ("legacy-lowercase-false","Deploy","Deploy",1,None),
            ("mixed-arm-false-presentation","Deploy","Deploy",1,None),
            ("omitted-revision-health","Deploy","Deploy",1,None),
            ("contradictory-revision-health","Deploy","Deploy",0,"sender-what-if-current-model-unconfirmed"),
            ("contradictory-provisioning","Deploy","Deploy",0,"sender-what-if-current-model-unconfirmed"),
            ("malformed-explicit-health","Deploy","Deploy",0,"sender-what-if-current-model-unconfirmed"),
            ("bad-false-flag","Deploy","Deploy",0,"sender-what-if-current-model-unconfirmed"),
            ("legacy-not-unbound","Deploy","Deploy",0,"sender-what-if-current-model-unconfirmed"),
            ("old-foreign-env","Deploy","Deploy",0,"sender-what-if-current-model-unconfirmed"),
            ("old-reference-foreign","Deploy","Deploy",0,"sender-what-if-current-model-unconfirmed"),
            ("legacy-unrecognized-worker","Deploy","Deploy",0,"sender-what-if-current-model-unconfirmed"),
            ("old-secret-identity","Deploy","Deploy",0,"sender-what-if-current-model-unconfirmed"),
            ("old-unrecognized-worker","Deploy","Deploy",0,"sender-what-if-current-model-unconfirmed"),
            ("old-inventory-unexpected","Deploy","Deploy",0,"sender-what-if-current-model-unconfirmed"),
            ("explicit-resource-disagreement","Deploy","Deploy",0,"sender-what-if-current-model-unconfirmed"),
            ("missing-ephemeral","Deploy","Deploy",1,None),
            ("same-revision-changed","Deploy","Deploy",1,"stopped-revision-unchanged"),
            ("deploy-to-modify","Deploy","Modify",0,"sender-what-if-changed"),
            ("modify-to-deploy","Modify","Deploy",0,"sender-what-if-changed"),
            ("nochange-different","NoChange","NoChange",0,"sender-what-if-current-model-unconfirmed"),
            ("deploy-match","Deploy","Deploy",0,None), ("nochange-match","NoChange","NoChange",0,None),
            ("unknown-point","Deploy","Deploy",0,"sender-what-if-current-model-unconfirmed"),
            ("active-drift","Deploy","Deploy",0,"sender-what-if-current-model-unconfirmed"),
            ("selected-secret-unavailable","Deploy","Deploy",0,"sender-what-if-current-model-unconfirmed"),
            ("model-drift-after-preview","Deploy","Deploy",0,"sender-current-model-changed"),
            ("model-bytes-mutated","Deploy","Deploy",0,"prepared-template-unconfirmed"),
            ("legacy-standalone","", "Deploy",0,"sender-what-if-changed"))
        for stage, (case, reviewed_change, observed_change, writes, refusal) in (
                (stage,case) for stage in ("TEST","PROD") for case in cases):
            short=stage.lower();fixture=Fixture(stage)
            fixture.draft["sources"].pop();fixture.draft["routes"].pop();fixture.payload["readers"]=[]
            fixture.payload["workerSettings"]={key:value for key,value in fixture.settings.items() if ":WhatsApp:" not in key};fixture.save()
            route=route_plan(reopen(fixture.read,stage,fixture.rev))
            release=publication(Path(__file__).with_name("catalog-release.json").read_bytes())
            image=release["image"];worker=bundle("./catalog-worker-runtime.cjs")
            scope,initial,initial_rev,_=fake(stage,worker=worker)
            collection=scope+f"Microsoft.ServiceBus/namespaces/intelliman-sb-{short}/queues"
            app_collection=scope+"Microsoft.App/containerApps";app_id=app_collection+"/intelliman-sender-"+short
            optional_id=collection+"/preprocesspostcommand"
            deployment_id=scope+"Microsoft.Resources/deployments/intelliman-"+short+"-prepared-sender-"+fixture.rev[2:14]+"-123"
            mutations=[];point_reads=[];key_reads=[];whatifs=[];deployment_reads=[]
            matched=case in ("deploy-match","nochange-match","selected-secret-unavailable")
            standalone=case=="legacy-standalone"

            def selected_app():
                _,app,rev,_=fake(stage,worker=worker)
                if mutations and case!="same-revision-changed":
                    old=rev[0]["name"];new=old.replace("--fake","--new")
                    rev[0]["name"]=new;rev[0]["id"]=rev[0]["id"].replace(old,new)
                    app["properties"]["latestRevisionName"]=new;app["properties"]["latestReadyRevisionName"]=new
                binding=route["binding"];dispatcher,supervisor=app["properties"]["template"]["containers"]
                dispatcher["image"]=image
                for item in dispatcher["env"]:
                    if item["name"]=="Intelliman__RoutingRevision":item["value"]=fixture.rev
                    if item["name"]=="Intelliman__WhatsApp__AccountAlias":item["value"]=binding["accountAlias"]
                    if item["name"] in RUNTIME_FALSE_FLAGS:item["value"]="False"
                dispatcher["env"]=[item for item in dispatcher["env"] if not item["name"].startswith("Intelliman__Destinations__")]
                dispatcher["env"] += [{"name":f"Intelliman__Destinations__{alias}__GroupId","secretRef":f"destination-{index}"}
                                      for index,alias in enumerate(sorted(binding["destinationGroups"]))]
                supervisor["args"]=["--eval",worker]
                app["properties"]["configuration"]["secrets"]=[{"name":name} for name in
                    ["guard-key","operator-key","catalog-slot","catalog-account-fingerprint"]+
                    [f"destination-{i}" for i in range(len(binding["destinationGroups"]))]]
                return app,rev

            if matched:initial,initial_rev=selected_app()
            if case in ("legacy-foundation-different","legacy-lowercase-false","legacy-not-unbound","legacy-unrecognized-worker"):
                t=initial["properties"]["template"];t["terminationGracePeriodSeconds"]=30
                revision,storage=("prod-standby-unbound-v1","direct-sender-prod") if stage=="PROD" else ("synthetic-check","im102-sender")
                t["volumes"][0]["storageName"]=storage
                dispatcher,supervisor=t["containers"];dispatcher["image"]=LEGACY_IMAGE
                dispatcher["env"]=[item for item in dispatcher["env"] if item["name"] not in
                    ("Intelliman__RoutingRevision","Intelliman__WhatsApp__Catalog__Enabled","Intelliman__Relay__Enabled")
                    and not item["name"].startswith("Intelliman__Destinations__")]
                dispatcher["env"].extend([{"name":"Intelliman__ConfigurationVersion","value":revision},
                    {"name":"Intelliman__Direct__Enabled","value":"false" if stage=="PROD" else "true"}])
                next(item for item in dispatcher["env"] if item["name"]=="Intelliman__WhatsApp__AccountAlias")["value"]="sender"
                for item in dispatcher["env"]:
                    if item["name"] in RUNTIME_FALSE_FLAGS:item["value"]="false" if case=="legacy-lowercase-false" else "False"
                supervisor["env"]=[item for item in supervisor["env"] if item["name"] not in
                    ("INTELLIMAN_CATALOG_SLOT","INTELLIMAN_CATALOG_ACCOUNT_FINGERPRINT")]
                next(item for item in supervisor["env"] if item["name"]=="INTELLIMAN_SENDER_MODE")["value"]="operator"
                supervisor["args"]=["--eval",WORKER]
                initial["properties"]["configuration"]["secrets"]=[{"name":"guard-key"},{"name":"operator-key"}]
            if case in ("explicit-resource-disagreement","missing-ephemeral"):
                initial["properties"]["template"]["containers"][0]["resources"]["ephemeralStorage"]="4Gi"
            with patch("prepared_sender_standby.LEGACY_GUARD_SHA256",hashlib.sha256(WORKER.encode()).hexdigest()):
                _,_,fingerprint,_=active_sender_app(scope,stage,initial,initial_rev,CLIENT,point(initial,initial_rev),worker,stopped=True)
            model_state="VerifiedMatched" if matched else "VerifiedDifferent"

            def current_model(role):
                if role!="sender":return fake(stage,role,worker)[1:3]
                if mutations:
                    app,rev=selected_app()
                    if case=="omitted-revision-health":
                        rev[0]["properties"].pop("healthState",None);rev[0]["properties"].pop("provisioningState",None)
                    return app,rev
                app,rev=deepcopy(initial),deepcopy(initial_rev)
                if case=="bad-false-flag":
                    next(item for item in app["properties"]["template"]["containers"][0]["env"]
                         if item["name"]=="Intelliman__Dispatch__Enabled")["value"]="False "
                if case=="old-foreign-env":
                    app["properties"]["template"]["containers"][0]["env"].append({"name":"FOREIGN_CONFIG","value":"fixture"})
                if case in ("old-unrecognized-worker","legacy-unrecognized-worker"):
                    app["properties"]["template"]["containers"][1]["args"]=["--eval","arbitrary unknown fixture"]
                if case=="old-inventory-unexpected":
                    app["properties"]["configuration"]["secrets"].append({"name":"foreign"})
                if case=="old-secret-identity":
                    app["properties"]["configuration"]["secrets"][0]["identity"]="foreign"
                if case=="old-reference-foreign":
                    next(item for item in app["properties"]["template"]["containers"][0]["env"]
                         if item["name"]=="Intelliman__Destinations__east__GroupId")["secretRef"]="foreign"
                if case=="legacy-not-unbound":
                    next(item for item in app["properties"]["template"]["containers"][0]["env"]
                         if item["name"]=="Intelliman__WhatsApp__AccountAlias")["value"]="unexpected"
                if case=="omitted-revision-health":
                    rev[0]["properties"].pop("healthState",None);rev[0]["properties"].pop("provisioningState",None)
                if case=="contradictory-provisioning":rev[0]["properties"]["provisioningState"]="Failed"
                if case=="model-drift-after-preview" and whatifs:
                    app["properties"]["template"]["containers"][0]["image"]="docker.io/niobiumnz/intelliman@sha256:"+"e"*64
                return app,rev

            def read(path, version):
                if path.endswith("-identity"):return {"properties":{"clientId":CLIENT}}
                if path==deployment_id:
                    self.assertEqual("2025-04-01",version);self.assertEqual(1,len(mutations));deployment_reads.append(path)
                    return {"properties":{"provisioningState":"Succeeded"}}
                if "/revisions/" in path:
                    self.assertEqual(APP_API,version)
                    if case=="unknown-point":raise RuntimeError("fictional unavailable active point")
                    app,rev=current_model("sender");self.assertEqual(rev[0]["id"],path)
                    observed=point(app,rev)
                    if case=="active-drift":observed["properties"]["template"]["containers"][0]["image"]="docker.io/niobiumnz/intelliman@sha256:"+"e"*64
                    if case=="contradictory-revision-health":observed["properties"]["healthState"]="Unhealthy"
                    if case=="malformed-explicit-health":observed["properties"]["healthState"]=None
                    if case=="mixed-arm-false-presentation":
                        for entry in observed["properties"]["template"]["containers"][0]["env"]:
                            if entry["name"] in RUNTIME_FALSE_FLAGS:entry["value"]="false" if entry["value"]=="False" else "False"
                    if not mutations and case=="explicit-resource-disagreement":
                        observed["properties"]["template"]["containers"][0]["resources"]["ephemeralStorage"]="8Gi"
                    if not mutations and case=="missing-ephemeral":
                        observed["properties"]["template"]["containers"][0]["resources"].pop("ephemeralStorage",None)
                    return observed
                self.assertEqual(collection+"/dispatchpostcommand",path);return deepcopy(queue)

            def cli(*args):
                if args[:3]==("rest","--method","get"):
                    url=args[4]
                    if url=="https://management.azure.com"+collection+"?api-version="+QUEUE_API:
                        return {"value":[{"name":"dispatchpostcommand","id":collection+"/dispatchpostcommand","properties":deepcopy(queue["properties"])}]}
                    if url=="https://management.azure.com"+app_collection+"?api-version="+APP_API:
                        return {"value":[{"name":f"intelliman-{role}-{short}","id":app_collection+f"/intelliman-{role}-{short}",
                            "properties":{"runningStatus":"Stopped","provisioningState":"Succeeded"}} for role in ("sender","onboarding")]}
                    self.assertEqual("https://management.azure.com"+optional_id+"?api-version="+QUEUE_API,url)
                    point_reads.append(url)
                    if standalone:return dict(deepcopy(queue),id=optional_id)
                    raise RuntimeError("fictional unavailable optional queue point")
                if args[:3]==("rest","--method","post"):
                    self.assertEqual("https://management.azure.com"+app_id+"/listSecrets?api-version="+APP_API,args[4])
                    names=re.findall(r"name=='([^']+)'",args[6]);key_reads.append(names)
                    values={"guard-key":KEYS["guardKey"],"operator-key":KEYS["operatorKey"]}
                    if mutations or matched:
                        if case=="selected-secret-unavailable" and "catalog-slot" in names:
                            raise RuntimeError("fictional unavailable selected secrets")
                        binding=route["binding"]
                        values.update({"catalog-slot":binding["slot"],"catalog-account-fingerprint":binding["accountFingerprint"]})
                        values.update({f"destination-{i}":binding["destinationGroups"][alias] for i,alias in enumerate(sorted(binding["destinationGroups"]))})
                    self.assertTrue(set(names)<=values.keys())
                    return [{"name":name,"value":values[name]} for name in names]
                self.assertEqual(("deployment","group","what-if"),args[:3]);self.assertIn("Incremental",args)
                self.assertEqual(deployment_id.rsplit("/",1)[1],args[args.index("--name")+1])
                self.assertIn("ResourceIdOnly",args);whatifs.append(args[:3])
                if case=="model-bytes-mutated":
                    Path(args[args.index("--template-file")+1]).write_text("{}")
                return {"status":"Succeeded","changes":[{"resourceId":app_id,"changeType":observed_change,"deploymentId":deployment_id}]}

            def compiler(args, **_):
                self.assertEqual("--no-restore",args[-1]);model=Path(args[2]);self.assertIn("@allowed(['standby'])",model.read_text())
                model.with_suffix(".json").write_text(json.dumps(compiled_fixture(stage)))
                return subprocess.CompletedProcess(args,0,b"",b"")

            def once(method,path,version,body=None):
                self.assertEqual(("PUT",deployment_id,"2025-04-01"),(method,path,version));self.assertEqual([],mutations)
                properties=body["properties"];self.assertEqual("Incremental",properties["mode"])
                params=properties["parameters"];self.assertEqual("standby",params["mode"]["value"])
                self.assertEqual(fixture.rev,params["configurationVersion"]["value"])
                self.assertEqual({"same":"100@g.us"},params["binding"]["value"]["destinationGroups"])
                self.assertEqual(compiled_fixture(stage),properties["template"])
                mutations.append(deepcopy(body));return 201

            with self.subTest(stage=stage,case=case),tempfile.TemporaryDirectory() as t:
                summary=Path(t)/"summary";out=StringIO()
                env={"STAGE":stage,"OPERATION":"install","GITHUB_REPOSITORY":"niobium-nz/intelliman",
                    "GITHUB_REF":"refs/heads/main","GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_RUN_ATTEMPT":"1","GITHUB_RUN_ID":"123",
                    "PREPARED_REVISION":fixture.rev,"PINNED_BICEP":"fixture-pinned-compiler","GITHUB_STEP_SUMMARY":str(summary),
                    "APPROVED_OPTIONAL_PREPROCESS_QUEUE":"" if standalone else "VerifiedAbsent",
                    "APPROVED_SENDER_WHAT_IF_CHANGE":reviewed_change,
                    "APPROVED_SENDER_CURRENT_MODEL":"" if standalone else model_state,
                    "APPROVED_SENDER_CURRENT_FINGERPRINT":"" if standalone else fingerprint}
                with patch.dict(os.environ,env),patch("azure_prepared_sender.require_scope",return_value=scope), \
                        patch("azure_prepared_sender.read_prepared",side_effect=lambda stage,revision:reopen(fixture.read,stage,revision)), \
                        patch.object(Native,"read_app",side_effect=current_model),patch("azure_prepared_sender.azure.read_resource",side_effect=read), \
                        patch("azure_prepared_sender.azure.get_list",return_value=[]),patch("azure_prepared_sender.azure.az",side_effect=cli), \
                        patch("azure_prepared_sender.subprocess.run",side_effect=compiler),patch("azure_prepared_sender.once",side_effect=once) as mutate, \
                        patch("azure_prepared_sender.time.sleep") as sleep, \
                        patch("prepared_sender_standby.LEGACY_GUARD_SHA256",hashlib.sha256(WORKER.encode()).hexdigest()),redirect_stdout(out):
                    if refusal:
                        with self.assertRaisesRegex(AdmissionRefused,refusal):preview_main()
                        self.assertEqual(writes,mutate.call_count);self.assertEqual(writes,len(mutations))
                        self.assertEqual(0 if case in ("unknown-point","active-drift","selected-secret-unavailable","legacy-not-unbound",
                                "bad-false-flag","contradictory-revision-health","contradictory-provisioning","malformed-explicit-health",
                                "old-foreign-env","old-unrecognized-worker","legacy-unrecognized-worker","old-reference-foreign",
                                "old-secret-identity","old-inventory-unexpected","explicit-resource-disagreement") else 1,len(whatifs))
                        self.assertFalse(summary.exists());self.assertEqual("",out.getvalue());continue
                    preview_main();result=json.loads(out.getvalue())
                    self.assertEqual(observed_change,result["change"]);self.assertEqual(model_state,result["currentModel"])
                    self.assertEqual(fingerprint,result["currentFingerprint"])
                    self.assertEqual("VerifiedAbsent",result["optionalPreprocessQueue"]);self.assertTrue(result["dispatcherStoppedVerified"])
                    self.assertFalse(result["activation"]);self.assertIs(result["deploymentAlreadyMatched"],matched);self.assertFalse(result["edgeStaged"])
                    self.assertEqual(1,result["destinationCount"]);self.assertEqual(1,len(whatifs))
                    self.assertEqual(writes,len(deployment_reads));self.assertEqual(writes,mutate.call_count)
                    self.assertNotIn("@g.us",out.getvalue());self.assertNotIn(KEYS["guardKey"],out.getvalue());sleep.assert_not_called()

    def test_native_collection_reader_refuses_unexpected_continuation(self):
        for stage in ("TEST", "PROD"):
            short = stage.lower()
            collection = fake(stage)[0] + f"Microsoft.ServiceBus/namespaces/intelliman-sb-{short}/queues"
            with patch("azure_prepared_sender.azure.az", return_value={"value": [], "nextLink": "https://invalid.example/never-follow"}) as call:
                with self.assertRaises(ValueError):
                    complete_rows(collection, QUEUE_API, r"[a-z-]+", "Microsoft.ServiceBus/namespaces/queues")
                self.assertEqual(1, call.call_count)

    def test_terminal_observed_disagreement_is_not_retried(self):
        for stage in ("TEST","PROD"):
            native=Native(fake(stage)[0],stage,CLIENT)
            with self.subTest(stage=stage),patch.object(native,"verify",return_value="Stopped") as verify, \
                    patch.object(native,"same_boundary",side_effect=[AdmissionRefused("optional-queue-changed"),None]) as boundary, \
                    patch("azure_prepared_sender.time.sleep") as sleep,patch("azure_prepared_sender.once") as mutate:
                with self.assertRaisesRegex(AdmissionRefused,"optional-queue-changed"):
                    native.wait_stopped({"queueRoutes":0},IMAGE,WORKER,KEYS,"PresentEmpty","previous-revision")
                self.assertEqual(1,verify.call_count);self.assertEqual(1,boundary.call_count)
                sleep.assert_not_called();mutate.assert_not_called()

    def test_private_catalog_transport_exception_is_redacted_before_any_boundary_or_write(self):
        for stage in ("TEST","PROD"):
            scope=fake(stage)[0]
            env={"STAGE":stage,"OPERATION":"preview","GITHUB_REPOSITORY":"niobium-nz/intelliman",
                "GITHUB_REF":"refs/heads/main","GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_RUN_ATTEMPT":"1",
                "PREPARED_REVISION":"r-"+"a"*64}
            with self.subTest(stage=stage),patch.dict(os.environ,env),patch("azure_prepared_sender.require_scope",return_value=scope), \
                    patch("azure_prepared_sender.azure.read_resource",return_value={"properties":{"clientId":CLIENT}}), \
                    patch("azure_prepared_sender.read_prepared",side_effect=http.client.HTTPException("fictional private exception")), \
                    patch.object(Native,"boundary") as boundary,patch("azure_prepared_sender.once") as mutate:
                with self.assertRaisesRegex(AdmissionRefused,"^direct-revision-unconfirmed$") as exc:preview_main()
                self.assertIsNone(exc.exception.__cause__);boundary.assert_not_called();mutate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
