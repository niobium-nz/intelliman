"""IM-111 (#17). The TEST deployment history determines what a promotion can claim."""
from copy import deepcopy
import os
from unittest.mock import patch

import azure_release_inspection as release
from test_direct_preview import PreviewFixture
from test_direct_standby import StandbyFixture, standby


class ReleaseInspectionTests(StandbyFixture):
    def setUp(self):
        super().setUp()
        self.settings["OPERATION"] = "inspect-release"
        self.records.append(dict(name=standby.NAME, state="Succeeded"))
        self.enterContext(patch.dict(os.environ, self.settings, clear=True))

    def cli(self, *args):
        if args[:3] == ("deployment", "group", "list"):
            return super().cli(*args)
        return PreviewFixture.cli(self, *args)

    def test_installation_matches_both_templates_and_all_three_synthetic_previews(self):
        self.assertEqual(release.inspect(self.root), "installed")
        self.assertEqual([op for op in self.calls if op != "list"],
                         [(op, mode) for mode in ("standby", "operator", "worker") for op in ("validate", "what-if")])
        self.assertEqual(self.component.call_count, 2)
        self.observe.assert_not_called()
        self.assertFalse(self.wires)
        self.check_private(self.log.getvalue())

    def test_resolver_can_only_establish_a_preview_before_first_install(self):
        self.records.clear()
        del os.environ["DIRECT_DESTINATION_ALIASES"]
        self.assertEqual(release.inspect(self.root), "preview")
        self.assertEqual(self.observe.call_count, 2)
        self.assertFalse(self.wires)
        self.after_list = lambda: self.records.append(dict(name=standby.NAME, state="Succeeded"))
        with self.assertRaises(RuntimeError):
            release.inspect(self.root)

    def test_unconfirmed_attempt_is_never_treated_as_a_preview(self):
        for state in ("Failed", "Running", "Canceled", None):
            self.records[0]["state"] = state
            with self.assertRaises(RuntimeError):
                release.inspect(self.root)
        self.records.append(dict(name=standby.NAME, state="Succeeded"))
        with self.assertRaises(RuntimeError):
            release.inspect(self.root)
        self.assertEqual(self.files, [])
        self.observe.assert_not_called()

    def test_private_settings_and_other_operations_are_refused_before_inspection(self):
        for key, value in {**self.private, "OPERATION": "detach-resolver", "ATTEMPT": "2", "QUEUE_RUN": "1"}.items():
            with patch.dict(os.environ, {key: value}), self.assertRaises(RuntimeError):
                release.inspect(self.root)
        self.assertEqual(self.calls, [])

    def test_wrong_installed_image_or_active_revision_stops_before_planning(self):
        for template in (self.props["template"], self.active["template"]):
            with patch.dict(template["containers"][1], image="different"), self.assertRaises(RuntimeError):
                release.inspect(self.root)
        self.assertFalse(self.files)
        self.observe.assert_not_called()

    def test_no_candidate_after_component_loss_or_standby_drift(self):
        self.component.side_effect = [True, False]
        with self.assertRaises(RuntimeError):
            release.inspect(self.root)
        self.component.side_effect = [True, True]
        original = release.preview.run

        def changed(*args, **kwargs):
            original(*args, **kwargs)
            self.resources[self.scope + release.preview.APP] = dict(deepcopy(self.live), etag="new")

        with patch.object(release.preview, "run", changed), self.assertRaises(RuntimeError):
            release.inspect(self.root)
        self.assertFalse(self.wires)

    def test_only_verified_installed_component_can_remain_unchanged(self):
        self.changes[1]["changeType"] = "NoChange"
        original = self.proposed

        def unchanged(mode):
            original(mode)
            self.changes[1].pop("after")

        with patch.object(self, "proposed", unchanged):
            self.assertEqual(release.inspect(self.root), "installed")
            self.records.clear()
            with self.assertRaises(RuntimeError):
                release.inspect(self.root)

    def test_modified_component_must_still_match_installed_state_before_change(self):
        bus = self.changes[1]
        bus["before"] = deepcopy(bus["after"])
        props = bus["before"]["properties"]
        identity = next(e for e in props["metadata"] if e["name"] == "azureClientId")
        identity["value"] = "client"
        self.assertEqual(release.inspect(self.root), "installed")
        for item, change in ((props, dict(scopes=[])), (identity, dict(value="different"))):
            with self.subTest(change=change), patch.dict(item, change), self.assertRaises(RuntimeError):
                release.inspect(self.root)
        self.assertFalse(self.wires)

    def test_no_change_still_checks_reported_identity_and_rejects_incomplete_plans(self):
        self.changes[1]["changeType"] = "NoChange"
        original = self.proposed

        def unchanged(mode):
            original(mode)
            props = self.changes[1]["after"]["properties"]
            next(e for e in props["metadata"] if e["name"] == "azureClientId")["value"] = "client"

        with patch.object(self, "proposed", unchanged):
            self.assertEqual(release.inspect(self.root), "installed")
            self.changes[1]["before"] = dict(properties=dict(self.changes[1]["after"]["properties"], scopes=[]))
            with self.assertRaises(RuntimeError):
                release.inspect(self.root)
            del self.changes[1]["before"]
            for key in ("diagnostics", "potentialChanges"):
                with patch.dict(self.preview, {key: [{}]}), self.assertRaises(RuntimeError):
                    release.inspect(self.root)
            with patch.dict(self.changes[0], changeType="NoChange"), self.assertRaises(RuntimeError):
                release.inspect(self.root)
        self.assertFalse(self.wires)
