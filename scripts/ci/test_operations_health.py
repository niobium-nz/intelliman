"""Aggregate read-only operations inventory; all Azure responses are fictional."""
import json
import unittest

from operations_health import APP_API, COUNT_FIELDS, QUEUE_API, collect


class OperationalHealthTests(unittest.TestCase):
    def setUp(self):
        self.stage = "TEST"
        self.scope = "/subscriptions/fixture-subscription/resourceGroups/rg-intelliman-test/providers/"
        self.calls = []
        self.counts = {name: 0 for name in COUNT_FIELDS}
        self.queues = {
            "dispatchpostcommand": self.queue(),
            "preprocesspostcommand": self.queue(),
        }
        self.apps = [self.app("sender"), self.app("onboarding")]
        self.versions = {name: [self.revision(name)] for name in ("sender", "onboarding")}
        self.extra_calls = []

    def queue(self):
        return {"properties": {"status": "Active", "messageCount": 0,
                              "countDetails": dict(self.counts)}}

    def app(self, role, stage="test"):
        name = f"intelliman-{role}-{stage}"
        return {"name": name, "id": self.scope+"Microsoft.App/containerApps/"+name,
                "properties": {"runningStatus": "Stopped", "provisioningState": "Succeeded",
                    "configuration": {"activeRevisionsMode": "Single", "secret": "private-value"},
                    "template": {"scale": {"maxReplicas": 1},
                                 "containers": [{"image": "docker.io/niobiumnz/intelliman@sha256:"+"a"*64,
                                                 "env": [{"secretRef": "never-report"}]},
                                                {"image": "private.example/not-our-image"}]}}}

    def revision(self, role, stage="test", replicas=0, active=True):
        name = f"intelliman-{role}-{stage}--abc"
        path = f"Microsoft.App/containerApps/intelliman-{role}-{stage}/revisions/{name}"
        return {"name": name, "id": self.scope+path,
                "properties": {"active": active, "replicas": replicas}}

    def read(self, path, version):
        self.calls.append(("GET", path, version))
        prefix = self.scope + f"Microsoft.ServiceBus/namespaces/intelliman-sb-{self.stage.lower()}/queues/"
        self.assertTrue(path.startswith(prefix))
        self.assertEqual(QUEUE_API, version)
        value = self.queues.get(path[len(prefix):])
        if value is None:
            raise RuntimeError("Private raw failure not reported")
        return value

    def listing(self, path, version):
        self.calls.append(("LIST", path, version))
        self.assertEqual(APP_API, version)
        base = self.scope + "Microsoft.App/containerApps"
        if path == base:
            if self.apps is None:
                raise RuntimeError("Internal unreadable")
            return self.apps
        self.assertTrue(path.startswith(base + "/intelliman-") and path.endswith("-"+self.stage.lower()+"/revisions"))
        role = path.removeprefix(base+"/intelliman-").removesuffix("-"+self.stage.lower()+"/revisions")
        self.assertIn(role, self.versions)
        if self.versions[role] is None:
            raise RuntimeError("Unavailable revision list")
        return self.versions[role]

    def report(self, standby=False):
        return collect(self.scope, self.stage, standby, read=self.read, listing=self.listing)

    def test_stopped_complete_management_observation(self):
        result = self.report(True)
        self.assertEqual("observed", result["status"])
        self.assertEqual([], result["findings"])
        self.assertEqual(0, result["apps"]["sender"]["replicas"])
        self.assertEqual("not-installed", result["apps"]["preprocessor"]["state"])
        self.assertEqual(0, result["queues"]["dispatchpostcommand"]["countDetails"]["deadLetterMessageCount"])
        self.assertEqual(5, len(self.calls))
        report = json.dumps(result)
        for private in ("fixture-subscription", "private-value", "never-report", "private.example"):
            self.assertNotIn(private, report)

    def test_running_zero_replica_is_observation_unless_standby_requested(self):
        self.apps[0]["properties"]["runningStatus"] = "Running"
        self.assertEqual([], self.report()["findings"])
        self.assertIn("app.sender.standby-unconfirmed", self.report(True)["findings"])

    def test_dead_letters_pending_standby_and_unknown_are_distinct(self):
        props = self.queues["dispatchpostcommand"]["properties"]
        props["messageCount"] = 2
        props["countDetails"]["deadLetterMessageCount"] = 1
        del props["countDetails"]["transferMessageCount"]
        first = self.report()
        self.assertIn("queue.dispatchpostcommand.dead-letter", first["findings"])
        self.assertIn("queue.dispatchpostcommand.metadata-unconfirmed", first["findings"])
        self.assertNotIn("queue.dispatchpostcommand.standby-not-empty", first["findings"])
        self.assertIsNone(first["queues"]["dispatchpostcommand"]["countDetails"]["transferMessageCount"])
        self.assertIn("queue.dispatchpostcommand.standby-not-empty", self.report(True)["findings"])
        props["countDetails"]["deadLetterMessageCount"] = 9
        self.assertEqual(first["findingSignature"], self.report()["findingSignature"])

    def test_unknown_queue_and_revision_reads_not_zero(self):
        self.queues["dispatchpostcommand"] = None
        self.versions["sender"] = None
        value = self.report()
        self.assertEqual("attention", value["status"])
        self.assertIsNone(value["queues"]["dispatchpostcommand"]["messageCount"])
        self.assertIsNone(value["apps"]["sender"]["replicas"])
        self.assertIn("app.sender.metadata-unconfirmed", value["findings"])

    def test_scope_mismatch_refuses_before_external_reads(self):
        with self.assertRaises(ValueError):
            collect(self.scope, "PROD", True, read=self.read, listing=self.listing)
        self.assertEqual([], self.calls)

    def test_prod_exact_scope_and_names_same_read_only_path(self):
        self.scope = "/subscriptions/fixture-subscription/resourceGroups/rg-intelliman-prod/providers/"
        self.stage = "PROD"
        self.apps = [self.app("sender", "prod")]
        self.versions = {"sender": [self.revision("sender","prod")]}
        result = self.report(True)
        self.assertEqual("PROD", result["environment"])
        self.assertEqual([], result["findings"])
        self.assertTrue(all("rg-intelliman-prod" in path for _,path,_ in self.calls))

    def test_stopped_replicas_and_failed_provisioning_reported(self):
        self.versions["sender"] = [self.revision("sender", replicas=2)]
        self.apps[1]["properties"]["provisioningState"] = "Failed"
        result = self.report()
        self.assertIn("app.sender.stopped-with-replicas", result["findings"])
        self.assertIn("app.sender.replicas-over-limit", result["findings"])
        self.assertIn("app.onboarding.provisioning-failed", result["findings"])

    def test_other_apps_not_inspected_and_standby_cannot_be_assumed(self):
        self.apps.append(self.app("unrelated"))
        result = self.report()
        self.assertEqual(1, result["otherAppCount"])
        self.assertEqual("observed", result["status"])
        self.assertFalse(any("unrelated" in path for _, path, _ in self.calls))
        self.assertIn("app.inventory.standby-additional-apps-unverified", self.report(True)["findings"])

    def test_malformed_or_wrong_revision_resource_never_used(self):
        self.versions["sender"][0]["id"] = self.scope+"other/resource"
        result = self.report()
        self.assertIsNone(result["apps"]["sender"]["replicas"])
        self.assertIn("app.sender.metadata-unconfirmed", result["findings"])

    def test_duplicate_or_failed_listing_marks_unknown_not_missing(self):
        self.apps.append(self.apps[0])
        result = self.report()
        self.assertEqual("unknown", result["apps"]["sender"]["state"])
        self.assertIn("app.inventory.metadata-unconfirmed", result["findings"])
        self.assertNotIn("app.sender.missing", result["findings"])
