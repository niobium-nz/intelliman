"""Aggregate read-only operations inventory; all Azure responses are fictional."""
from copy import deepcopy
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
        self.queue_collection_override = None
        self.app_collection_override = None
        self.collection_failed = False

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
        name = path[len(prefix):]
        value = self.queues.get(name)
        if value is None:
            raise RuntimeError("Private raw failure not reported")
        return {"id":path,"name":name,"type":"Microsoft.ServiceBus/namespaces/queues",**value}

    def raw_collection(self,path,version):
        self.calls.append(("RAW",path,version))
        if self.collection_failed:
            raise RuntimeError("Fictional raw collection denial")
        queue_path=self.scope+f"Microsoft.ServiceBus/namespaces/intelliman-sb-{self.stage.lower()}/queues"
        if path==queue_path:
            self.assertEqual(QUEUE_API,version)
            if self.queue_collection_override is not None:return self.queue_collection_override
            return {"value":[{"id":path+"/"+name,"name":name,"type":"Microsoft.ServiceBus/namespaces/queues",**value}
                             for name,value in self.queues.items() if value is not None]}
        self.assertEqual(self.scope+"Microsoft.App/containerApps",path)
        self.assertEqual(APP_API,version)
        if self.app_collection_override is not None:return self.app_collection_override
        return {"value":self.apps}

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
        return collect(self.scope, self.stage, standby, read=self.read, listing=self.listing,raw_collection=self.raw_collection)

    def ready_sender(self, stage="TEST"):
        self.stage = stage
        suffix = stage.lower()
        self.scope = f"/subscriptions/fixture-subscription/resourceGroups/rg-intelliman-{suffix}/providers/"
        self.apps = [self.app("sender", suffix)]
        self.versions = {"sender": [self.revision("sender", suffix)]}
        revision = self.versions["sender"][0]
        props = self.apps[0]["properties"]
        props.update(latestRevisionName=revision["name"], latestReadyRevisionName=revision["name"])
        server, sidecar = props["template"]["containers"]
        server["name"], sidecar["name"] = "server", "private-sidecar"
        actual = deepcopy(props["template"])
        actual["containers"].reverse()
        revision["properties"]["template"] = actual
        return props, actual["containers"][1]

    def test_active_revision_drift_is_visible_without_additional_requests_or_private_values(self):
        for stage in ("TEST", "PROD"):
            with self.subTest(stage=stage):
                self.setUp()
                props, active = self.ready_sender(stage)
                matched = self.report()
                self.assertEqual("sha256:" + "a"*64, matched["apps"]["sender"]["activeRevisionImageDigest"])
                self.assertEqual([], matched["findings"])
                self.assertEqual(4, len(self.calls))
                active["image"] = "docker.io/niobiumnz/intelliman@sha256:" + "b"*64
                props["runningStatus"] = "Running"
                drift = self.report()
                self.assertEqual(8, len(self.calls))
                self.assertEqual(["app.sender.revision-image-drift"], drift["findings"])
                self.assertEqual("attention", drift["status"])
                self.assertEqual(["sha256:" + "a"*64], drift["apps"]["sender"]["observedPublicImageDigests"])
                self.assertEqual("sha256:" + "b"*64, drift["apps"]["sender"]["activeRevisionImageDigest"])
                for private in ("private", "never-report", "fixture-subscription", "--abc", "intelliman-sender-"):
                    self.assertNotIn(private, json.dumps(drift))
                gate = collect(self.scope, stage, False, read=self.read, listing=self.listing)
                self.assertNotIn("activeRevisionImageDigest", gate["apps"]["sender"])
                self.assertEqual([], gate["findings"])

    def test_ambiguous_image_or_revision_is_unconfirmed(self):
        for case in ("unready", "newer", "progressing", "updating", "multiple-mode", "none-active",
                     "active-pair", "inactive-replicas", "malformed-count", "wrong-type", "error",
                     "missing-template", "private-image", "different-name", "unnamed", "duplicate",
                     "two-public", "desired-pair", "malformed-sidecar", "unavailable"):
            with self.subTest(case=case):
                props, active = self.ready_sender()
                versions = self.versions["sender"]
                revision = versions[0]["properties"]
                containers = revision["template"]["containers"]
                active["image"] = "docker.io/niobiumnz/intelliman@sha256:" + "b"*64
                if case == "unready":
                    props.pop("latestReadyRevisionName")
                elif case == "newer":
                    props["latestRevisionName"] += "-other"
                elif case == "progressing":
                    props["runningStatus"] = "Progressing"
                elif case == "updating":
                    props["provisioningState"] = "Updating"
                elif case == "multiple-mode":
                    props["configuration"]["activeRevisionsMode"] = "Multiple"
                elif case == "none-active":
                    revision["active"] = False
                elif case in ("active-pair", "inactive-replicas"):
                    other = self.revision("sender", active=case == "active-pair", replicas=1)
                    other["name"] += "-other"
                    other["id"] += "-other"
                    versions.append(other)
                elif case == "malformed-count":
                    revision["replicas"] = False
                elif case == "wrong-type":
                    versions[0]["type"] = "other"
                elif case == "error":
                    versions[0]["error"] = "never-report"
                elif case == "missing-template":
                    revision.pop("template")
                elif case == "private-image":
                    active["image"] = "private.example/image@sha256:" + "c"*64
                elif case == "different-name":
                    active["name"] = "other"
                elif case == "unnamed":
                    active.pop("name")
                elif case == "duplicate":
                    containers[0]["name"] = active["name"]
                elif case == "two-public":
                    containers[0]["image"] = active["image"]
                elif case == "desired-pair":
                    props["template"]["containers"][1]["image"] = active["image"]
                elif case == "malformed-sidecar":
                    containers.append(None)
                elif case == "unavailable":
                    self.versions["sender"] = None
                result = self.report()
                self.assertIsNone(result["apps"]["sender"]["activeRevisionImageDigest"])
                self.assertNotIn("app.sender.revision-image-drift", result["findings"])
                self.assertNotIn("private", json.dumps(result))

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

    def test_installed_app_needs_revision_evidence_before_reporting_zero_or_scanning_storage(self):
        from retention_readiness import collect as readiness

        def unexpected(*_):
            self.fail("Storage read without a verified stopped fleet")

        for stage in ("TEST", "PROD"):
            self.ready_sender(stage)
            row, = self.versions["sender"]
            for case, rows in (("empty", []), ("wrong type", [dict(row, type="Microsoft.App/containerApps")]),
                               ("mixed error", [dict(row, error={})]),
                               ("type alias", [dict(row, Type="Microsoft.App/containerApps")]),
                               ("error alias", [dict(row, Error={"code": "private-alias"})]),
                               ("id alias", [dict(row, Id="private-alias")]),
                               ("name alias", [dict(row, Name="private-alias")]),
                               ("properties alias", [dict(row, Properties={"replicas": 9})]),
                               ("active field alias", [dict(row, properties=dict(row["properties"], Active=False))]),
                               ("replica field alias", [dict(row, properties=dict(row["properties"], Replicas=9))])):
                with self.subTest(stage=stage, case=case):
                    self.versions["sender"] = rows
                    report = self.report(True)
                    self.assertEqual("attention", report["status"])
                    self.assertEqual(["app.sender.metadata-unconfirmed"], report["findings"])
                    sender = report["apps"]["sender"]
                    self.assertEqual("Stopped", sender["power"])
                    for field in ("activeRevisions", "replicas", "activeRevisionImageDigest"):
                        self.assertIsNone(sender[field])

                    gate = collect(self.scope, stage, True, read=self.read, listing=self.listing)
                    result = readiness(gate, list(self.queues), unexpected, unexpected)
                    self.assertFalse(result["cloudStopped"])
                    self.assertFalse(result["completeBlobMetadata"])
                    self.assertEqual({}, result["tablePresence"])

    def test_app_power_and_provisioning_aliases_cannot_establish_stopped_retention(self):
        from retention_readiness import collect as readiness

        def unexpected(*_):
            self.fail("Storage read with unconfirmed app state")

        for stage in ("TEST", "PROD"):
            for canonical, alias, alternate, field, unaffected, value in (
                ("runningStatus", "RunningStatus", "Running", "power", "provisioning", "Succeeded"),
                ("provisioningState", "ProvisioningState", "Failed", "provisioning", "power", "Stopped"),
            ):
                for competing in (False, True):
                    with self.subTest(stage=stage, field=field, competing=competing):
                        self.setUp()
                        props, _ = self.ready_sender(stage)
                        if not competing:
                            del props[canonical]
                        props[alias] = alternate
                        reported = self.report(True)
                        gate = collect(self.scope, stage, True, read=self.read, listing=self.listing)
                        for report in (reported, gate):
                            self.assertIn("app.sender.metadata-unconfirmed", report["findings"])
                            sender = report["apps"]["sender"]
                            self.assertIsNone(sender[field])
                            self.assertEqual(value, sender[unaffected])
                            self.assertEqual(0, sender["replicas"])
                            self.assertEqual(1, sender["maximumReplicas"])
                        self.assertIsNone(reported["apps"]["sender"]["activeRevisionImageDigest"])
                        result = readiness(gate, list(self.queues), unexpected, unexpected)
                        self.assertFalse(result["cloudStopped"])
                        self.assertFalse(result["completeBlobMetadata"])
                        self.assertEqual({}, result["tablePresence"])

    def test_app_nested_interpreted_aliases_leave_only_affected_evidence_unknown(self):
        cases = (
            ("app", ("template",), "maximum-and-images", True),
            ("app", ("template", "scale"), "maximum", True),
            ("app", ("template", "scale", "maxReplicas"), "maximum", True),
            ("app", ("template", "containers"), "images", True),
            ("app", ("template", "containers", 0, "image"), "images", True),
            ("app", ("template", "containers", 0, "name"), "active-image", False),
            ("app", ("configuration",), "mode", True),
            ("app", ("configuration", "activeRevisionsMode"), "mode", True),
            ("app", ("latestRevisionName",), "active-image", False),
            ("app", ("latestReadyRevisionName",), "active-image", False),
            ("revision", ("template",), "active-image", False),
            ("revision", ("template", "containers"), "active-image", False),
            ("revision", ("template", "containers", 1, "image"), "active-image", False),
            ("revision", ("template", "containers", 1, "name"), "active-image", False),
        )
        digest = "sha256:" + "a"*64
        for stage in ("TEST", "PROD"):
            for owner, path, affected, legacy_finding in cases:
                for competing in (False, True):
                    with self.subTest(stage=stage, owner=owner, path=path, competing=competing):
                        self.setUp()
                        props, _ = self.ready_sender(stage)
                        revision = self.versions["sender"][0]["properties"]
                        target = props if owner == "app" else revision
                        for segment in path[:-1]:
                            target = target[segment]
                        key = path[-1]
                        if not competing:
                            del target[key]
                        target[key[0].upper() + key[1:]] = "private-alias"
                        report = self.report(True)
                        sender = report["apps"]["sender"]
                        self.assertIn("app.sender.metadata-unconfirmed", report["findings"])
                        self.assertEqual("Stopped", sender["power"])
                        self.assertEqual("Succeeded", sender["provisioning"])
                        self.assertEqual(1, sender["activeRevisions"])
                        self.assertEqual(0, sender["replicas"])
                        self.assertEqual(None if affected in ("maximum", "maximum-and-images") else 1,
                                         sender["maximumReplicas"])
                        self.assertEqual([] if affected in ("images", "maximum-and-images") else [digest],
                                         sender["observedPublicImageDigests"])
                        self.assertEqual(digest if affected == "maximum" else None,
                                         sender["activeRevisionImageDigest"])
                        self.assertNotIn("app.sender.revision-image-drift", report["findings"])
                        self.assertNotIn("private-alias", json.dumps(report))
                        gate = collect(self.scope, stage, True, read=self.read, listing=self.listing)
                        self.assertEqual(legacy_finding, "app.sender.metadata-unconfirmed" in gate["findings"])
                        self.assertNotIn("activeRevisionImageDigest", gate["apps"]["sender"])
                        from retention_readiness import cloud_stopped
                        self.assertTrue(cloud_stopped(gate))
                        self.assertFalse(any(call[0] == "RAW" for call in self.calls))

    def test_app_aliases_keep_independent_positive_findings_and_legacy_omission(self):
        for stage in ("TEST", "PROD"):
            with self.subTest(stage=stage):
                self.setUp()
                props, active = self.ready_sender(stage)
                props["ExtraMetadata"] = "private-alias"
                props["template"]["ExtraMetadata"] = "private-alias"
                active["ExtraMetadata"] = "private-alias"
                self.assertEqual([], self.report(True)["findings"])
                # An independently known positive provisioning failure remains
                # visible even when the power value is ambiguous.
                props["RunningStatus"] = "private-alias"
                props["provisioningState"] = "Failed"
                report = self.report(True)
                self.assertEqual("Failed", report["apps"]["sender"]["provisioning"])
                self.assertIn("app.sender.provisioning-failed", report["findings"])
                self.assertIn("app.sender.metadata-unconfirmed", report["findings"])
                del props["RunningStatus"]
                props["provisioningState"] = "Succeeded"
                self.versions["sender"][0]["properties"]["replicas"] = 2
                props["configuration"]["ActiveRevisionsMode"] = "Multiple"
                report = self.report(True)
                self.assertIn("app.sender.stopped-with-replicas", report["findings"])
                self.assertIn("app.sender.standby-unconfirmed", report["findings"])
                self.assertNotIn("app.sender.replicas-over-limit", report["findings"])
                self.assertEqual(1, report["apps"]["sender"]["maximumReplicas"])
                self.assertEqual(2, report["apps"]["sender"]["replicas"])
                del props["configuration"]["ActiveRevisionsMode"]
                props.pop("latestRevisionName")
                props.pop("latestReadyRevisionName")
                self.assertIn("app.sender.replicas-over-limit", self.report(True)["findings"])
                # Historically omitted comparison-only fields never implied
                # drift or a structural alias warning.
                self.assertNotIn("app.sender.metadata-unconfirmed", self.report(True)["findings"])

    def test_queue_point_structure_cannot_prove_empty_broker_from_ambiguous_fields(self):
        from retention_readiness import broker_empty, cloud_stopped

        cases = (
            {"Type": "Microsoft.App/containerApps"}, {"Error": {"code": "private-alias"}},
            {"Properties": {"messageCount": 9}}, {"Id": "private-alias"}, {"Name": "private-alias"},
            {"type": "Microsoft.App/containerApps"}, {"error": {"code": "private-alias"}},
            {"id": "private-alias"}, {"name": "private-alias"},
        )
        for stage in ("TEST", "PROD"):
            for extra in cases:
                with self.subTest(stage=stage, key=tuple(extra)):
                    self.setUp()
                    self.ready_sender(stage)
                    self.queues["dispatchpostcommand"].update(extra)
                    report = self.report(True)
                    gate = collect(self.scope, stage, True, read=self.read, listing=self.listing)
                    for value in (report, gate):
                        self.assertIn("queue.dispatchpostcommand.metadata-unconfirmed", value["findings"])
                        queue = value["queues"]["dispatchpostcommand"]
                        self.assertIsNone(queue["status"])
                        self.assertIsNone(queue["messageCount"])
                        self.assertTrue(all(count is None for count in queue["countDetails"].values()))
                        self.assertNotIn("private-alias", json.dumps(value))
                    self.assertEqual("Unknown", report["queues"]["dispatchpostcommand"]["presence"])
                    self.assertFalse(broker_empty(gate, list(self.queues)))
                    # Queue metadata does not erase independent stopped-app evidence.
                    self.assertTrue(cloud_stopped(gate))
                    self.assertFalse(any(call[0] == "RAW" for call in self.calls))

    def test_queue_counter_alias_is_unknown_without_erasing_unaffected_positive_evidence(self):
        from retention_readiness import broker_empty, cloud_stopped

        cases = (
            ("Status", "Disabled", "status"),
            ("MessageCount", 9, "messageCount"),
            ("CountDetails", {"deadLetterMessageCount": 9}, "countDetails"),
            *((name[0].upper() + name[1:], 9, name) for name in COUNT_FIELDS),
        )
        for stage in ("TEST", "PROD"):
            for alias, value, affected in cases:
                with self.subTest(stage=stage, alias=alias):
                    self.setUp()
                    self.ready_sender(stage)
                    props = self.queues["dispatchpostcommand"]["properties"]
                    target = props["countDetails"] if affected in COUNT_FIELDS else props
                    target[alias] = value
                    reported = self.report(True)
                    gate = collect(self.scope, stage, True, read=self.read, listing=self.listing)
                    for report in (reported, gate):
                        queue = report["queues"]["dispatchpostcommand"]
                        self.assertIn("queue.dispatchpostcommand.metadata-unconfirmed", report["findings"])
                        self.assertEqual(None if affected == "status" else "Active", queue["status"])
                        self.assertEqual(None if affected == "messageCount" else 0, queue["messageCount"])
                        for field, count in queue["countDetails"].items():
                            self.assertEqual(None if affected in ("countDetails", field) else 0, count)
                    self.assertEqual("Present", reported["queues"]["dispatchpostcommand"]["presence"])
                    self.assertTrue(cloud_stopped(gate))
                    self.assertFalse(broker_empty(gate, list(self.queues)))
                    # A separate unambiguous positive count is still reported.
                    if affected == "messageCount":
                        props["countDetails"]["deadLetterMessageCount"] = 3
                        expected = "queue.dispatchpostcommand.dead-letter"
                    else:
                        props["messageCount"] = 3
                        expected = "queue.dispatchpostcommand.standby-not-empty"
                    self.assertIn(expected, self.report(True)["findings"])

    def test_legacy_point_projection_keeps_valid_omitted_identity_and_type_value_casing(self):
        from retention_readiness import broker_empty

        for stage in ("TEST", "PROD"):
            self.setUp()
            self.ready_sender(stage)
            self.queues["dispatchpostcommand"].update(type="microsoft.servicebus/NAMESPACES/QUEUES",
                                                     ExtraMetadata="private-alias")
            reported = self.report(True)
            self.assertEqual("observed", reported["status"])

            def projection(path, version):
                # This legacy adapter already scoped the point; no ID or type
                # is necessary in the projected local fixture.
                return {"properties": self.read(path, version)["properties"]}

            gate = collect(self.scope, stage, True, read=projection, listing=self.listing)
            self.assertEqual("observed", gate["status"])
            self.assertTrue(broker_empty(gate, list(self.queues)))
            self.assertNotIn("private-alias", json.dumps(reported))
            self.assertNotIn("presence", gate["queues"]["dispatchpostcommand"])
            # The ordinary raw point reader still requires actual exact ID.
            strict = collect(self.scope, stage, True, read=projection, listing=self.listing,
                             raw_collection=self.raw_collection)
            self.assertEqual("Unknown", strict["queues"]["dispatchpostcommand"]["presence"])
            self.assertIn("queue.dispatchpostcommand.metadata-unconfirmed", strict["findings"])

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

    def test_conflicting_app_identity_cannot_admit_retention_or_clear_fleet_state(self):
        from retention_readiness import collect as readiness

        def unexpected(*_):
            self.fail("Storage read with an unconfirmed app inventory")

        for stage in ("TEST", "PROD"):
            self.ready_sender(stage)
            sender, = self.apps
            for invalid in ({"type": "Microsoft.App/managedEnvironments"}, {"type": None},
                            {"error": {"code": "private-value"}}):
                with self.subTest(stage=stage, invalid=invalid):
                    self.apps = [dict(sender, **invalid)]
                    self.calls.clear()
                    reported = self.report(True)
                    gate = collect(self.scope, stage, True, read=self.read, listing=self.listing)
                    for report in (reported, gate):
                        self.assertEqual(["app.inventory.metadata-unconfirmed"], report["findings"])
                        self.assertEqual({"state": "unknown"}, report["apps"]["sender"])
                        self.assertIsNone(report["otherAppCount"])
                        self.assertNotIn("private-value", json.dumps(report))
                    self.assertFalse(any(path.endswith("/revisions") for _, path, _ in self.calls))
                    self.assertFalse(readiness(gate, list(self.queues), unexpected, unexpected)["cloudStopped"])

            self.apps = [dict(sender, type="microsoft.app/CONTAINERAPPS")]
            self.assertEqual("observed", self.report(True)["status"])


    def test_noncanonical_app_structural_keys_are_unconfirmed_before_revision_or_retention_reads(self):
        from retention_readiness import collect as readiness

        def unexpected(*_):
            self.fail("Storage read with unconfirmed app inventory")

        for stage in ("TEST", "PROD"):
            self.setUp()
            self.ready_sender(stage)
            sender, = self.apps
            suffix = stage.lower()
            sibling = self.app("onboarding", suffix)
            self.versions["onboarding"] = [self.revision("onboarding", suffix)]
            cases = (
                {"Type": "Microsoft.App/managedEnvironments"},
                {"type": "Microsoft.App/containerApps", "tYpE": "Microsoft.App/containerApps"},
                {"ERROR": {"code": "private-alias"}},
                {"Id": "private-alias"},
                {"Name": "private-alias"},
                {"Properties": {"runningStatus": "Running", "private": "private-alias"}},
            )
            for alias in cases:
                with self.subTest(stage=stage, alias=tuple(alias)):
                    # A valid preceding row must not be used as a partial inventory.
                    self.apps = [sibling, dict(sender, **alias)]
                    self.calls.clear()
                    reported = self.report(True)
                    gate = collect(self.scope, stage, True, read=self.read, listing=self.listing)
                    for report in (reported, gate):
                        self.assertEqual(["app.inventory.metadata-unconfirmed"], report["findings"])
                        self.assertTrue(all(app == {"state": "unknown"} for app in report["apps"].values()))
                        self.assertIsNone(report["otherAppCount"])
                        self.assertNotIn("private-alias", json.dumps(report))
                    self.assertFalse(any(path.endswith("/revisions") for _, path, _ in self.calls))
                    self.assertFalse(readiness(gate, list(self.queues), unexpected, unexpected)["cloudStopped"])

            # Genuine absence of canonical type and case-insensitive type
            # values remain compatible; unrelated metadata is not interpreted.
            for values in ({}, {"type": "microsoft.app/CONTAINERAPPS"}):
                self.apps = [dict(sender, ExtraMetadata="private-alias", **values)]
                result = self.report(True)
                self.assertEqual("observed", result["status"])
                self.assertNotIn("private-alias", json.dumps(result))

    def test_optional_absent_exact_complete_list_not_zero_or_fault(self):
        for stage in ("TEST","PROD"):
            self.setUp()
            self.stage=stage
            if stage=="PROD":
                self.scope="/subscriptions/fixture-subscription/resourceGroups/rg-intelliman-prod/providers/"
                self.apps=[self.app("sender","prod"),self.app("onboarding","prod")]
                self.versions={role:[self.revision(role,"prod")] for role in ("sender","onboarding")}
            self.queues["preprocesspostcommand"]=None
            result=self.report(True)
            optional=result["queues"]["preprocesspostcommand"]
            self.assertEqual("VerifiedAbsent",optional["presence"])
            self.assertIsNone(optional["status"])
            self.assertIsNone(optional["messageCount"])
            self.assertTrue(all(v is None for v in optional["countDetails"].values()))
            self.assertNotIn("queue.preprocesspostcommand.metadata-unconfirmed",result["findings"])
            self.assertEqual("observed",result["status"])
            self.assertEqual(2,len([c for c in self.calls if c[0]=="RAW"]))

    def test_optional_absent_with_installed_preprocessor_is_actionable(self):
        self.queues["preprocesspostcommand"]=None
        self.apps.append(self.app("preprocessor"))
        self.versions["preprocessor"]=[self.revision("preprocessor")]
        result=self.report(True)
        self.assertEqual("VerifiedAbsent",result["queues"]["preprocesspostcommand"]["presence"])
        self.assertEqual(["queue.preprocesspostcommand.missing-for-installed-preprocessor"],result["findings"])

    def test_absence_unconfirmed_for_bad_or_contradictory_inventory(self):
        for case in ("denied","paged","extra","foreign","duplicate","dispatch-missing","queue-present","conflicting-count",
                     "app-disagreement","app-paged","bad-dispatch-point"):
            with self.subTest(case=case):
                self.setUp()
                self.queues["preprocesspostcommand"]=None
                path=self.scope+"Microsoft.ServiceBus/namespaces/intelliman-sb-test/queues"
                self.queue_collection_override=self.raw_collection(path,QUEUE_API)
                self.calls=[]
                if case=="denied":self.collection_failed=True
                elif case=="paged":self.queue_collection_override["nextLink"]="opaque"
                elif case=="extra":self.queue_collection_override["error"]={}
                elif case=="foreign":self.queue_collection_override["value"][0]["id"]="/wrong"
                elif case=="duplicate":self.queue_collection_override["value"].append(deepcopy(self.queue_collection_override["value"][0]))
                elif case=="dispatch-missing":self.queue_collection_override["value"]=[]
                elif case=="queue-present":self.queue_collection_override["value"].append(
                    {"id":path+"/preprocesspostcommand","name":"preprocesspostcommand","properties":{}})
                elif case=="conflicting-count":self.queue_collection_override["value"][0]=deepcopy(self.queue_collection_override["value"][0]);self.queue_collection_override["value"][0]["properties"]["messageCount"]=7
                elif case=="app-disagreement":self.app_collection_override={"value":self.apps[:-1]}
                elif case=="app-paged":self.app_collection_override={"value":self.apps,"nextLink":"opaque"}
                else:del self.queues["dispatchpostcommand"]["properties"]["countDetails"]["activeMessageCount"]
                result=self.report(True)
                self.assertEqual("Unknown",result["queues"]["preprocesspostcommand"]["presence"])
                self.assertIn("queue.preprocesspostcommand.metadata-unconfirmed",result["findings"])

    def test_optional_absence_rejects_ambiguous_collection_child_structure(self):
        for stage in ("TEST", "PROD"):
            for extra in ({"Type": "Microsoft.App/containerApps"}, {"Error": {"code": "private-alias"}},
                          {"Id": "private-alias"}, {"Name": "private-alias"},
                          {"Properties": {"messageCount": 9}}):
                with self.subTest(stage=stage, key=tuple(extra)):
                    self.setUp()
                    self.ready_sender(stage)
                    self.queues["preprocesspostcommand"] = None
                    path = self.scope + f"Microsoft.ServiceBus/namespaces/intelliman-sb-{stage.lower()}/queues"
                    raw = self.raw_collection(path, QUEUE_API)
                    raw["value"][0].update(extra)
                    self.queue_collection_override = raw
                    self.calls.clear()
                    result = self.report(True)
                    self.assertEqual("Unknown", result["queues"]["preprocesspostcommand"]["presence"])
                    self.assertIn("queue.preprocesspostcommand.metadata-unconfirmed", result["findings"])
                    self.assertNotIn("private-alias", json.dumps(result))

    def test_optional_absence_cannot_use_alias_of_interpreted_dispatch_counter(self):
        for stage in ("TEST", "PROD"):
            for alias, value in (("Status", "Disabled"), ("MessageCount", 9),
                                 ("CountDetails", {"deadLetterMessageCount": 9}),
                                 ("DeadLetterMessageCount", 9)):
                with self.subTest(stage=stage, alias=alias):
                    self.setUp()
                    self.ready_sender(stage)
                    self.queues["preprocesspostcommand"] = None
                    path = self.scope + f"Microsoft.ServiceBus/namespaces/intelliman-sb-{stage.lower()}/queues"
                    raw = deepcopy(self.raw_collection(path, QUEUE_API))
                    props = raw["value"][0]["properties"]
                    target = props["countDetails"] if alias == "DeadLetterMessageCount" else props
                    target[alias] = value
                    self.queue_collection_override = raw
                    result = self.report(True)
                    self.assertEqual("Unknown", result["queues"]["preprocesspostcommand"]["presence"])
                    self.assertIn("queue.preprocesspostcommand.metadata-unconfirmed", result["findings"])

    def test_foreign_successful_optional_point_never_uses_absence_fallback(self):
        self.queues["preprocesspostcommand"]["id"]="/wrong"
        result=self.report()
        self.assertEqual("Unknown",result["queues"]["preprocesspostcommand"]["presence"])
        self.assertIn("queue.preprocesspostcommand.metadata-unconfirmed",result["findings"])
        self.assertFalse(any(c[0]=="RAW" for c in self.calls))

    def test_legacy_strict_gate_callers_keep_receipt_and_mandatory_optional_queue(self):
        self.queues["preprocesspostcommand"]=None
        result=collect(self.scope,self.stage,True,read=self.read,listing=self.listing)
        self.assertEqual({"status","messageCount","countDetails"},set(result["queues"]["dispatchpostcommand"]))
        self.assertEqual({"status","messageCount","countDetails"},set(result["queues"]["preprocesspostcommand"]))
        self.assertIn("queue.preprocesspostcommand.metadata-unconfirmed",result["findings"])
        self.assertFalse(any(c[0]=="RAW" for c in self.calls))

    def test_wrong_successful_optional_point_properties_are_unknown_without_fallback(self):
        for properties in (None,[],42,"bad"):
            with self.subTest(properties=properties):
                self.setUp()
                self.queues["preprocesspostcommand"]["properties"]=properties
                result=self.report()
                self.assertEqual("Unknown",result["queues"]["preprocesspostcommand"]["presence"])
                self.assertIn("queue.preprocesspostcommand.metadata-unconfirmed",result["findings"])
                self.assertFalse(any(c[0]=="RAW" for c in self.calls))
