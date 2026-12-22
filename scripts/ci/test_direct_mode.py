"""IM-111. In-memory Container Apps mode transitions. No Azure or account connection."""
from copy import deepcopy
import hashlib
import json
import os
from unittest.mock import patch

import azure_direct_mode as modes
from azure_page_trial import parse as parse_page_trial
from azure_direct_mode import access, host, preview, sender
from test_direct_standby import StandbyFixture

OPEN = "open-operator-mode"
CLOSE = "close-operator-mode"
ENABLE = "enable-worker-mode"
DISABLE = "disable-worker-mode"


class ModeTests(StandbyFixture):
    def setUp(self):
        super().setUp()
        self.records.append(dict(name=modes.standby.NAME, state="Succeeded"))
        self.live["etag"] = '"original"'
        self.status = 202
        self.accept = True
        self.drift = None
        self.replicas = []
        self.extra = []
        self.requests = []
        self.force_standby_replica = False
        self.identities = self.enterContext(patch.object(access, "identities", return_value=({}, {"trust": True})))
        self.roles = self.enterContext(patch.object(access, "assignments", return_value={"role": True}))

    def select(self, operation, **overrides):
        values = dict(self.settings, OPERATION=operation, GH_TOKEN="", EDGE_FEDERATION="")
        if operation != modes.INSPECT:
            values["GH_TOKEN"] = self.private["GH_TOKEN"]
        if operation in (OPEN, ENABLE):
            values["EDGE_FEDERATION"] = self.private["EDGE_FEDERATION"]
        with patch.dict(os.environ, {**values, **overrides}):
            modes.run(self.root)
        self.check_private(self.log.getvalue())

    def read(self, path, version):
        return deepcopy(super().read(path, version))

    def inventory(self, path):
        if path == self.app:
            return [self.revision, *self.extra]
        self.assertEqual(path, self.revision["id"] + "/replicas")
        return self.replicas

    def submit(self, wire):
        # Simulate a merge patch at the fixed app URL. Never read a real key or session.
        headers, body = wire.split(b"\r\n\r\n", 1)
        path = self.scope + preview.APP
        self.assertEqual(headers.splitlines()[0], f"PATCH {path}?api-version={host.APP_VERSION} HTTP/1.1".encode())
        self.assertIn(b"Authorization: Bearer synthetic-arm-token", headers.splitlines())
        if self.live.get("etag"):
            self.assertIn(b'If-Match: ' + self.live["etag"].encode(), headers.splitlines())
        else:
            self.assertNotIn(b"If-Match:", headers)
        for marker in [*self.private.values(), "@g.us", "synthetic-arm-token"]:
            self.assertNotIn(marker.encode(), body)
        payload = json.loads(body)
        self.assertEqual(payload.keys(), {"location", "properties"})
        self.assertEqual(payload["location"], host.REGION)
        delta = payload["properties"]
        self.requests.append(delta)
        self.assertLessEqual(delta.keys(), {"template", "configuration"})
        inherited = self.props["template"].get("revisionSuffix")
        self.assertEqual(delta["template"].keys(), {"containers", "scale", "revisionSuffix"} if inherited
                         else {"containers", "scale"})
        if inherited:
            self.assertIsNone(delta["template"]["revisionSuffix"])
        self.assertEqual(delta["template"]["scale"].keys(), {"minReplicas", "rules"})
        if "configuration" in delta:
            self.assertEqual(delta["configuration"].keys(), {"dapr"})
        if not self.accept:
            return
        # A nested Dapr object is merged recursively. A null removes it.
        if "configuration" in delta:
            dapr = delta["configuration"]["dapr"]
            if dapr is None:
                self.config.pop("dapr", None)
            else:
                self.config["dapr"] = {**(self.config.get("dapr") or {}), **dapr}
        target = self.props["template"]
        target["scale"].update(delta["template"]["scale"])
        target["containers"] = delta["template"]["containers"]
        if "revisionSuffix" in delta["template"]:
            target.pop("revisionSuffix", None)
        name = sender.APP + "--mode-" + str(len(self.requests))
        count = target["scale"]["minReplicas"]
        self.props.update(latestRevisionName=name, latestReadyRevisionName=name)
        self.revision.update(id=self.app + "/" + name, name=name)
        if self.props["runningStatus"] == "Stopped":
            self.replica_inventory(0, active=False)
        else:
            sticky = self.force_standby_replica and count == 0 and not target["scale"]["rules"]
            self.replica_inventory(int(sticky) or count)
        self.active["template"] = deepcopy(target)
        self.resources[self.revision["id"]] = dict(properties=self.active)
        if self.drift:
            self.drift()

    def replica_inventory(self, count, *, active=True):
        self.revision["properties"].update(active=active, replicas=count)
        self.active.update(active=active, replicas=count)
        self.replicas = []
        if count:
            name = self.revision["name"]
            self.replicas.append(dict(name=name+"-abc-123", id=self.revision["id"]+"/replicas/"+name+"-abc-123",
                properties=dict(containers=[dict(name=c, ready=True) for c in ("dispatcher", "supervisor")])))

    def power(self, wire):
        if b"/stop?" in wire:
            return super().power(wire)
        self.assertIn(b"/start?", wire)
        self.calls.append("start")
        if self.power_status in (200, 202):
            self.props["runningStatus"] = "Running"
            self.replica_inventory(self.props["template"]["scale"]["minReplicas"])

    def test_single_photo_worker_round_trip_restores_original_guard_and_stopped_power(self):
        now = 1900000000
        trial = json.dumps({"selection": "a"*64, "caption": "d"*64, "photo": "e"*64,
                            "expires": now + 600})
        self.props["runningStatus"] = "Stopped"
        self.replica_inventory(0, active=False)
        # The regular fixture's script is a small stand-in for the app-host export.
        self.settings["DIRECT_DESTINATION_ALIASES"] = '["north"]'
        self.config["secrets"] = [item for item in self.config["secrets"] if item["name"] != "destination-1"]
        def supervisor(template):
            return next(c for c in template["containers"] if c["name"] == "supervisor")

        baseline = supervisor(self.props["template"])["args"][1]
        script = baseline + "\n" + modes.page_trial.ANCHOR
        model = self.root / "intelliman-direct.json"
        model_value = json.loads(model.read_text())
        self.assertEqual(model_value["variables"]["script"], baseline)
        model_value["variables"]["script"] = script
        model.write_text(json.dumps(model_value))
        for template in (self.props["template"], self.active["template"]):
            supervisor(template)["args"][1] = script
            dispatcher = next(c for c in template["containers"] if c["name"] == "dispatcher")
            dispatcher["env"] = [item for item in dispatcher["env"] if item.get("secretRef") != "destination-1"]
        before = deepcopy(self.props["template"])
        digest = hashlib.sha256(model.read_bytes()).hexdigest()
        with (patch.object(preview, "TEMPLATE", (preview.TEMPLATE[0], digest)),
              patch.object(modes.page_trial, "parse", wraps=lambda raw, op, aliases:
                           parse_page_trial(raw, op, aliases, now=lambda: now))):
            self.select(ENABLE, TEST_PAGE_TRIAL=trial)
            self.assertEqual(self.props["runningStatus"], "Running")
            self.assertIn(".page-trial-" + "a"*64, supervisor(self.props["template"])["args"][1])
            with self.assertRaises(RuntimeError):
                self.select(DISABLE)
            self.assertEqual(len(self.requests), 1)
            self.select(DISABLE, TEST_PAGE_TRIAL=trial)
        self.assertEqual(self.props["template"], before)
        self.assertEqual(self.props["runningStatus"], "Stopped")
        self.assertEqual(self.calls.count("start"), 1)
        self.assertEqual(self.calls.count("stop"), 1)

    def test_existing_refresh_suffix_is_cleared_for_an_ordinary_mode_update(self):
        suffix = "r-" + self.settings["CHECKED_IMAGE"].rsplit(":", 1)[1][:16]
        old_path = self.revision["id"]
        name = sender.APP + "--" + suffix
        self.props.update(latestRevisionName=name, latestReadyRevisionName=name)
        self.revision.update(id=self.app + "/" + name, name=name)
        self.resources[self.revision["id"]] = self.resources.pop(old_path)
        self.props["template"]["revisionSuffix"] = suffix
        self.active["template"]["revisionSuffix"] = suffix
        self.props["runningStatus"] = "Stopped"
        self.replica_inventory(0, active=False)
        self.select(OPEN)
        self.assertEqual(len(self.requests), 1)
        self.assertIsNone(self.requests[0]["template"]["revisionSuffix"])
        self.assertNotIn("revisionSuffix", self.props["template"])

    def test_resume_stopped_standby_only_after_authorized_new_mode(self):
        self.props["runningStatus"] = "Stopped"
        self.replica_inventory(0, active=False)
        self.select(OPEN)
        self.assertEqual(len(self.wires), 2)
        self.assertTrue(self.wires[0].startswith(b"PATCH "))
        self.assertIn(b"/start?", self.wires[1])
        self.assertEqual(self.calls.count("start"), 1)
        self.assertEqual(self.gate.call_count, 3)
        self.assertIn("private TEST operator mode verified", self.log.getvalue())

    def test_stopped_revision_drift_does_not_start_any_mode(self):
        self.props["runningStatus"] = "Stopped"
        self.replica_inventory(0, active=False)
        self.drift = lambda: self.active["template"]["containers"][1].update(image="unapproved")
        with self.assertRaises(RuntimeError):
            self.select(ENABLE)
        self.assertEqual(len(self.wires), 1)
        self.assertNotIn("start", self.calls)

    def test_return_to_standby_stops_only_verified_inert_replica(self):
        self.select(OPEN)
        self.force_standby_replica = True
        self.select(CLOSE)
        self.assertEqual(self.calls.count("stop"), 1)
        self.assertEqual(self.props["runningStatus"], "Stopped")
        self.select(modes.INSPECT)
        self.assertIn("standby mode. Replicas 0.", self.log.getvalue())

    def test_operator_round_trip_preserves_all_secret_references(self):
        before = deepcopy(self.props["template"])
        self.select(OPEN)
        self.assertNotIn("configuration", self.requests[0])
        self.assertEqual(self.requests[0]["template"]["scale"], {"minReplicas": 1, "rules": []})
        self.select(modes.INSPECT)
        self.assertIn("operator mode. Replicas 1.", self.log.getvalue())
        self.select(CLOSE)
        self.assertEqual(before, self.props["template"])
        self.select(modes.INSPECT)
        self.assertEqual(len(self.wires), 2)
        self.assertEqual(self.gate.call_count, 4)

    def test_worker_round_trip_at_zero_and_no_etag(self):
        del self.live["etag"]
        self.status = 200
        before = deepcopy(self.props)
        self.select(ENABLE)
        self.select(modes.INSPECT)
        self.assertIn("worker mode. Replicas 0.", self.log.getvalue())
        self.assertTrue(self.config["dapr"]["enabled"])
        rule, = self.props["template"]["scale"]["rules"]
        self.assertEqual(rule["custom"]["metadata"]["queueName"], "dispatchpostcommand")
        self.assertEqual(rule["custom"]["identity"], self.scope + sender.IDENTITY)
        self.assertEqual(self.replicas, [])
        self.roles.return_value = {"role": False}
        self.select(DISABLE)
        self.assertEqual(before["template"], self.props["template"])
        self.assertIsNone(before["configuration"].pop("dapr"))
        self.assertEqual(before["configuration"], self.config)
        self.assertEqual(len(self.wires), 2)

    def test_worker_waits_past_nominal_cooldown_and_lagging_replica_inventory(self):
        prev = self.props["latestRevisionName"]

        def idle_slowly():
            poll = sleeper.call_count
            if poll == 1:
                self.replica_inventory(1)
            if poll == 61:
                self.revision["properties"]["replicas"] = 0  # List replicas not updated yet.
            if poll == 63:
                self.replica_inventory(0)

        with patch.object(modes.time, "sleep", side_effect=lambda _: idle_slowly()) as sleeper:
            self.select(ENABLE)
        self.assertEqual(sleeper.call_count, 63)
        self.assertNotEqual(prev, self.props["latestRevisionName"])
        self.assertIn("private TEST worker mode verified", self.log.getvalue())
        self.assertEqual(len(self.wires), 1)

    def test_worker_with_an_undrained_replica_never_passes_or_replays_write(self):
        with patch.object(modes.time, "sleep", side_effect=lambda _: self.replica_inventory(1)) as sleeper:
            with self.assertRaisesRegex(RuntimeError, "did not settle; inspect only"):
                self.select(ENABLE)
        self.assertEqual(sleeper.call_count, 84)
        self.assertNotIn("mode verified", self.log.getvalue())
        self.assertEqual(len(self.wires), 1)

    def test_operator_waits_for_replica_list_and_both_containers(self):
        def boot_step():
            poll = sleeper.call_count
            if poll == 1:
                self.replicas.clear()  # Revision already counted one.
            if poll == 2:
                self.replica_inventory(1)
                self.replicas[0]["properties"]["containers"][1]["ready"] = False
            if poll == 4:
                self.replicas[0]["properties"]["containers"][1]["ready"] = True

        with patch.object(modes.time, "sleep", side_effect=lambda _: boot_step()) as sleeper:
            self.select(OPEN)
        self.assertEqual(sleeper.call_count, 4)
        self.assertIn("private TEST operator mode verified", self.log.getvalue())
        self.assertEqual(len(self.wires), 1)

    def test_inspection_before_install_needs_no_mode_inputs_or_write(self):
        self.records.clear()
        self.select(modes.INSPECT, DIRECT_DESTINATION_ALIASES="", DIRECT_CONFIGURATION_VERSION="")
        self.assertIn("NOT INSTALLED", self.log.getvalue())
        self.observe.assert_called_once()
        self.gate.assert_not_called()
        self.roles.assert_not_called()
        self.assertFalse(self.wires)

    def test_no_transition_from_missing_failed_or_pending_installation(self):
        for state in [None, "Running", "Canceled", "Failed"]:
            self.records[:] = [dict(name=modes.standby.NAME, state=state)] if state else []
            with self.subTest(state=state), self.assertRaises(RuntimeError):
                self.select(OPEN)
        self.assertFalse(self.wires)

    def test_no_trial_retry_unknown_operation_or_installation_secret(self):
        for op, settings in [(OPEN, {"QUEUE_RUN": "old"}), (ENABLE, {"ATTEMPT": "2"}), ("other-mode", {}),
                (OPEN, {"DIRECT_OPERATOR_KEY": "unexpected"}), (ENABLE, {"GH_TOKEN": ""}),
                (OPEN, {"EDGE_FEDERATION": ""}), (OPEN, {"CHECKED_IMAGE": ""}),
                (modes.INSPECT, {"GH_TOKEN": "unexpected"}), (modes.INSPECT, {"EDGE_FEDERATION": "unexpected"})]:
            with self.subTest(op=op, keys=list(settings)), self.assertRaises(RuntimeError):
                self.select(op, **settings)
        self.assertFalse(self.wires)

    def test_no_cross_mode_or_repeated_transition(self):
        for selected, rejected in [(OPEN, [ENABLE, OPEN, DISABLE]), (CLOSE, [CLOSE, DISABLE]),
                                    (ENABLE, [OPEN, ENABLE, CLOSE])]:
            self.select(selected)
            count = len(self.wires)
            for op in rejected:
                with self.subTest(op=op), self.assertRaises(RuntimeError):
                    self.select(op)
            self.assertEqual(count, len(self.wires))

    def test_role_or_federation_change_blocks_activation(self):
        for op in [OPEN, ENABLE]:
            for probe, first, lost in [(self.roles, {"grants": True}, {"grants": False}),
                    (self.identities, ({}, {"trust": True}), ({}, {"trust": False}))]:
                with self.subTest(op=op), self.assertRaises(RuntimeError):
                    probe.side_effect = [first, lost]
                    self.select(op)
                probe.side_effect = None
        self.assertFalse(self.wires)

    def test_recheck_source_release_configuration_and_queues_before_submission(self):
        for mock, results in [(self.gate, [None, RuntimeError()]), (self.component, [True, False])]:
            with self.assertRaises(RuntimeError):
                mock.side_effect = results
                self.select(ENABLE)
            mock.side_effect = None
        for subject, values in [(self.live, {"etag": '"other"'}), (self.config, {"ingress": {"external": True}}),
                                (self.queue["properties"], {"messageCount": 1}),
                                (self.active["template"]["scale"], {"minReplicas": 1})]:
            with patch.dict(subject), self.assertRaises(RuntimeError):
                self.roles.side_effect = lambda *args: (subject.update(values) or {"role": True})
                self.select(OPEN)
            self.roles.side_effect = None
        self.assertFalse(self.wires)

    def test_final_release_check_cannot_hide_late_change_without_etag(self):
        del self.live["etag"]
        self.gate.side_effect = lambda *_: self.props.update(runningStatus="Stopped") if self.gate.call_count == 2 else None
        with self.assertRaises(RuntimeError):
            self.select(ENABLE)
        self.assertEqual(self.gate.call_count, 2)
        self.assertFalse(self.wires)

    def test_broker_lock_and_delivery_limit_are_part_of_activation(self):
        for change in (dict(lockDuration="PT5M"), dict(maxDeliveryCount=1), dict(maxDeliveryCount=10.0)):
            with patch.dict(self.queue["properties"], change), self.assertRaises(RuntimeError):
                self.select(ENABLE)
        self.assertFalse(self.wires)

    def test_access_lost_after_change_requires_inspection_without_retry(self):
        self.roles.side_effect = [{"grants": True}, {"grants": True}, {"grants": False}]
        with self.assertRaises(RuntimeError):
            self.select(ENABLE)
        self.assertNotIn("mode verified", self.log.getvalue())
        self.select(modes.INSPECT)
        self.assertIn("worker mode. Replicas 0.", self.log.getvalue())
        self.assertEqual(len(self.wires), 1)

    def test_termination_and_mount_drift_in_either_template_blocks_activation(self):
        self.accept = False
        for label, template in (("desired", self.props["template"]), ("active", self.active["template"])):
            for grace in (0, 15, 60, True, 30.0, "30"):
                with self.subTest(source=label, grace=grace), patch.dict(template, terminationGracePeriodSeconds=grace):
                    with self.assertRaisesRegex(RuntimeError, "shutdown"):
                        self.select(ENABLE)
            for option in ("ro", "dir_mode=0777", False):
                with self.subTest(source=label, option=option), patch.dict(template["volumes"][0], mountOptions=option):
                    with self.assertRaisesRegex(RuntimeError, "mount"):
                        self.select(OPEN)
        self.assertFalse(self.wires)

    def test_explicit_and_default_grace_allow_the_reviewed_sender_volume(self):
        for grace in (None, 30):
            self.props["template"]["terminationGracePeriodSeconds"] = grace
            self.active["template"]["terminationGracePeriodSeconds"] = grace
            self.select(OPEN)
            self.select(CLOSE)
        self.assertEqual(len(self.wires), 4)

    def test_dapr_health_override_cannot_survive_worker_activation(self):
        self.accept = False
        for extra in [dict(appHealth=dict(enabled=True, path="/missing")), dict(enableApiLogging=True),
                      dict(appHealth=dict(enabled=0)), dict(appHealth=dict(path="/missing"))]:
            with self.subTest(extra=extra), patch.dict(self.config, dapr=dict(enabled=False, **extra)):
                with self.assertRaisesRegex(RuntimeError, "Dapr"):
                    self.select(ENABLE)
        self.assertFalse(self.wires)

    def test_nested_dapr_merge_and_readback(self):
        health = dict(enabled=False)
        self.config["dapr"] = dict(enabled=False, appHealth=health)
        self.select(ENABLE)
        self.assertNotIn("appHealth", self.requests[0]["configuration"]["dapr"])
        self.assertEqual(self.config["dapr"]["appHealth"], health)
        with patch.dict(health, enabled=True, path="/missing"), self.assertRaisesRegex(RuntimeError, "Dapr"):
            self.select(modes.INSPECT)
        self.select(DISABLE)
        self.assertNotIn("dapr", self.config)
        self.assertEqual(len(self.wires), 2)

    def test_unreviewed_container_settings_in_either_template_block_writes(self):
        for template in (self.props["template"], self.active["template"]):
            server, supervisor = sender.check_sender_volume(template)
            destination = next(e for e in server["env"] if e.get("secretRef") == "destination-0")
            for item, change in [(server, dict(probes=[{"type": "Startup"}])),
                    (supervisor, dict(args=["--eval", "other"])), (server["resources"], dict(memory="2Gi")),
                    (supervisor["resources"], dict(cpu=True)), (template, dict(serviceBinds=[{}])),
                    (destination, dict(secretRef="destination-1")), (destination, dict(extra="unexpected"))]:
                with patch.dict(item, change), self.assertRaises(RuntimeError):
                    self.select(ENABLE)
        self.assertFalse(self.wires)

    def test_work_or_draining_revision_prevents_change(self):
        self.extra.append(dict(name="old", properties=dict(active=False, replicas=1)))
        with self.assertRaises(RuntimeError):
            self.select(ENABLE)
        self.extra.clear()
        self.select(ENABLE)
        with patch.dict(self.revision["properties"], replicas=1), self.assertRaises(RuntimeError):
            self.select(DISABLE)
        with patch.dict(self.queue["properties"]["countDetails"], scheduledMessageCount=1), self.assertRaises(RuntimeError):
            self.select(DISABLE)
        self.assertEqual(len(self.wires), 1)

    def test_operator_replica_must_exist_match_the_revision_and_be_ready(self):
        self.select(OPEN)
        replica, = self.replicas
        for item, change in [(replica, dict(id="other")), (replica["properties"], dict(containers=[])),
                (replica["properties"]["containers"][0], dict(ready=False))]:
            with patch.dict(item, change), self.assertRaises(RuntimeError):
                self.select(modes.INSPECT)
        self.replicas.clear()
        with self.assertRaises(RuntimeError):
            self.select(modes.INSPECT)
        self.assertEqual(len(self.wires), 1)

    def test_lost_response_after_update_allows_only_inspection(self):
        self.create_result = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.select(OPEN)
        self.select(modes.INSPECT)
        self.assertIn("operator mode. Replicas 1.", self.log.getvalue())
        with self.assertRaises(RuntimeError):
            self.select(OPEN)
        self.assertEqual(len(self.wires), 1)

    def test_redirect_throttle_failure_or_unchanged_revision_no_retry(self):
        self.accept = False
        for index, status in enumerate([201, 307, 412, 429, 503, 202], start=1):
            self.status = status
            with self.subTest(status=status), self.assertRaises(RuntimeError):
                self.select(ENABLE)
            self.assertEqual(len(self.wires), index)

    def test_failed_readback_never_submits_a_second_patch(self):
        self.drift = lambda: self.active["template"]["scale"].update(maxReplicas=2)
        with self.assertRaises(RuntimeError):
            self.select(ENABLE)
        self.assertNotIn("mode verified", self.log.getvalue())
        self.assertEqual(len(self.wires), 1)
