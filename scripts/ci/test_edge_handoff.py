import copy
import json
import unittest

from edge_handoff import aggregate_receipt, compact, profile_digest, project, reopen
from prepared_routing import reopen as prepared
from test_prepared_routing import Fixture

IMAGE = "docker.io/niobiumnz/intelliman@sha256:" + "a" * 64


class EdgeHandoffTests(unittest.TestCase):
    def init(self, stage="TEST"):
        fixture = Fixture(stage)
        value = prepared(fixture.read, stage, fixture.rev)
        profiles = project(value, IMAGE)
        return fixture, value, profiles

    def read(self, fixture, record, **overrides):
        values = {"stage": fixture.stage, "revision": fixture.rev, "image": IMAGE,
                  "profile_id": record["id"], "expected_digest": record["sha256"]}
        return reopen(record["payload"], **(values | overrides))

    def test_per_profile_private_projection_and_redacted_public_receipt(self):
        f, value, profiles = self.init()
        self.assertEqual(2, len(profiles))
        self.assertNotEqual(profiles[0]["id"], profiles[1]["id"])
        self.assertEqual(profiles, project(value, IMAGE))
        pages, reader = [self.read(f, profile) for profile in profiles]
        self.assertEqual("pages", pages["kind"])
        self.assertIsNone(pages["readerBinding"])
        self.assertEqual("reader", reader["kind"])
        self.assertEqual("north", reader["readerBinding"]["accountAlias"])
        self.assertEqual("200@g.us", reader["settings"]["Intelliman"]["Watchers"]["WhatsApp"]["Sources"]["inbox"]["GroupId"])
        self.assertEqual("Stopped", pages["initialPower"])
        self.assertEqual("Stopped", reader["initialPower"])
        self.assertEqual({"routingRevision": f.rev, "destinationAliases": ["same"], "senderAccountAlias": "north"},
                         reader["routingReferences"])
        self.assertEqual(pages["routingReferences"], reader["routingReferences"])
        self.assertEqual("Queue", reader["settings"]["Intelliman"]["Routes"]["WhatsApp"]["inbox-relay"]["NextHop"]["Kind"])
        for profile in profiles:
            raw = profile["payload"]
            self.assertNotIn(b"100@g.us", raw)
            self.assertNotIn(b"senderGroups", raw)
            self.assertNotIn(b"fixture-reader@c.us", raw)
            self.assertNotIn(b"fixture-sender@c.us", raw)
            self.assertNotIn(b"guardKey", raw)
            self.assertNotIn(b"operatorKey", raw)
        receipt = aggregate_receipt(value, IMAGE, profiles)
        rendered = json.dumps(receipt)
        self.assertFalse(receipt["activated"])
        self.assertFalse(receipt["nativeStagingVerified"])
        for hidden in ("north", "200@g.us", "100@g.us", "fixture-reader", profiles[0]["id"], profiles[1]["id"]):
            self.assertNotIn(hidden, rendered)

    def test_other_stage_revision_image_or_profile_never_accepted(self):
        f, _, profiles = self.init("PROD")
        record = profiles[1]
        for replacement in ({"stage": "TEST"}, {"revision": "r-"+"c"*64},
                            {"image": IMAGE[:-1]+"b"}, {"profile_id": profiles[0]["id"]},
                            {"expected_digest": "f"*64}):
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                self.read(f, record, **replacement)

    def test_tamper_noncanonical_or_extra_setting_rejected(self):
        f, _, profiles = self.init()
        record = profiles[1]
        for path in ("source", "power", "destination", "environment", "credential"):
            value = json.loads(record["payload"])
            if path == "source":
                value["settings"]["Intelliman"]["Watchers"]["WhatsApp"]["Sources"]["inbox"]["GroupId"] = "999@g.us"
            elif path == "power":
                value["initialPower"] = "Running"
            elif path == "destination":
                value["settings"]["Intelliman"]["Destinations"] = {"private": "100@g.us"}
            elif path == "environment":
                value["settings"]["Intelliman"]["Storage"]["Media"] = "https://intellimanstdprod.blob.core.windows.net"
            else:
                value["apiKey"] = "synthetic"
            altered = {**record, "payload": compact(value)}
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.read(f, altered)
            # A producer cannot smuggle extra/foreign runtime controls into
            # the host admission even if its body was otherwise recanonicalized.
            if path != "source":
                with self.assertRaises(ValueError):
                    self.read(f, altered, expected_digest=profile_digest(value))
        with self.assertRaises(ValueError):
            self.read(f, {**record, "payload": record["payload"] + b" "})


if __name__ == "__main__":
    unittest.main()
