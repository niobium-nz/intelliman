import copy
import hashlib
import json
from types import SimpleNamespace
import unittest

from prepared_routing import reopen, public_summary, revision_id
from azure_prepared_routing import Catalog


def compact(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True)


def hash_text(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Fixture:
    def __init__(self, stage="TEST"):
        self.stage = stage
        self.env = stage.title()
        self.data = {}
        self.reads = []
        self.now = "2026-12-25T00:00:00.0000000+00:00"
        self.sender = self.account("Sender", "north", "1", "fixture-sender@c.us")
        self.reader = self.account("Reader", "north", "2", "fixture-reader@c.us")
        self.group("Sender", "north", "same", "100@g.us")
        self.group("Reader", "north", "same", "200@g.us")
        self.draft = {
            "senderAccountAlias": "north",
            "pageSettings": {"backend": "LurkApiPublic", "intervalSeconds": 1800, "timeoutSeconds": 90, "batchLimit": 4},
            "sources": [
                {"kind": "FacebookPage", "alias": "news", "pageId": "123", "pageUrl": None,
                 "watchStartUtc": "2026-12-25T00:00:00Z", "intervalSeconds": 720, "accountAlias": None, "groupAlias": None},
                {"kind": "WhatsApp", "alias": "inbox", "pageId": None, "pageUrl": None, "watchStartUtc": None,
                 "intervalSeconds": None, "accountAlias": "north", "groupAlias": "same"}],
            "routes": [
                {"alias": "news-relay", "sourceKind": "FacebookPage", "sourceAlias": "news", "nextHop": "Destination",
                 "destinations": [{"accountAlias": "north", "groupAlias": "same"}], "rewriteProfileId": None, "rewriteProfileVersion": None},
                {"alias": "inbox-relay", "sourceKind": "WhatsApp", "sourceAlias": "inbox", "nextHop": "Queue",
                 "destinations": [{"accountAlias": "north", "groupAlias": "same"}],
                 "rewriteProfileId": "brief", "rewriteProfileVersion": "v1"}]
        }
        self.settings = {
            "Watchers:FacebookPage:Sources:news:PageId": "123", "Watchers:FacebookPage:Sources:news:WatchStartUtc": "2026-12-25T00:00:00Z",
            "Watchers:FacebookPage:Sources:news:IntervalSeconds": "720", "Watchers:FacebookPage:Backend": "LurkApiPublic",
            "Watchers:FacebookPage:Polling:IntervalSeconds": "1800", "Watchers:FacebookPage:Polling:TimeoutSeconds": "90",
            "Watchers:FacebookPage:Polling:BatchLimit": "4", "Watchers:WhatsApp:Sources:inbox:AccountAlias": "north",
            "Watchers:WhatsApp:Sources:inbox:GroupId": "200@g.us", "Routes:FacebookPage:news-relay:SourceId": "news",
            "Routes:FacebookPage:news-relay:NextHop:Kind": "Destination", "Routes:FacebookPage:news-relay:NextHop:Destinations:0:AccountAlias": "north",
            "Routes:FacebookPage:news-relay:NextHop:Destinations:0:GroupAlias": "same",
            "Routes:WhatsApp:inbox-relay:SourceId": "inbox", "Routes:WhatsApp:inbox-relay:NextHop:Kind": "Queue",
            "Routes:WhatsApp:inbox-relay:NextHop:Queue": "preprocesspostcommand", "Routes:WhatsApp:inbox-relay:Preprocess:ProfileId": "brief",
            "Routes:WhatsApp:inbox-relay:Preprocess:ProfileVersion": "v1",
            "Routes:WhatsApp:inbox-relay:Preprocess:Destinations:0:AccountAlias": "north",
            "Routes:WhatsApp:inbox-relay:Preprocess:Destinations:0:GroupAlias": "same",
        }
        self.payload = {"sender": self.sender, "readers": [self.reader], "senderGroups": {"same": "100@g.us"},
                        "workerSettings": dict(sorted(self.settings.items()))}
        self.save()

    def put(self, role, family, key, **value):
        partition = self.env + "-" + role + "-" + family
        self.data[role, partition, key] = {"PartitionKey": partition, "RowKey": key, **value}

    def read(self, role, partition, key):
        self.reads.append((role, partition, key))
        return self.data.get((role, partition, key))

    def account(self, role, alias, slot_digit, identity):
        slot = "im-" + slot_digit * 32
        self.put(role, "accounts", alias, LinkState="Linked", VerifiedAccountId=identity, RuntimeSlot=slot)
        return {"accountAlias": alias, "slot": slot, "accountFingerprint": hash_text(identity)}

    def group(self, role, account, alias, address):
        self.put(role, "groups-" + account, alias, GroupAddress=address, GroupLabel="fixture only")

    def save(self):
        raw_draft = compact(self.draft)
        self.draft_id = "draft-" + hash_text('{"schema":1,"environment":"' + self.env + '","draft":' + raw_draft + '}')
        self.put("Sender", "routing-drafts", self.draft_id, State="Draft", Environment=self.env, CreatedUtc=self.now, DraftJson=raw_draft)
        raw_payload = compact(self.payload)
        self.rev = "r-" + hash_text("intelliman/prepared-routing/v1\n" + self.env + "\n" + self.draft_id + "\n" + raw_payload)
        self.put("Sender", "prepared-routing-revisions", self.rev, State="Prepared", Environment=self.env, DraftId=self.draft_id,
                 CreatedUtc=self.now, PayloadJson=raw_payload)


class PreparedRoutingTests(unittest.TestCase):
    def test_exact_cross_language_dotnet_wire_vector(self):
        payload = {"sender": {"accountAlias": "north", "slot": "im-" + "0" * 31 + "a", "accountFingerprint": "b" * 64},
                   "readers": [], "senderGroups": {"sales": "987@g.us"},
                   "workerSettings": {"Routes:FacebookPage:news-relay:SourceId": "news"}}
        self.assertEqual("r-988cd1147900c172a2606012286da7220ce39ac09f904599892ea74fe4452d3c",
                         revision_id("TEST", "draft-" + "a" * 64, compact(payload)))

    def test_selected_exact_bindings_in_each_role_and_redacted_summary(self):
        for stage in ("TEST", "PROD"):
            f = Fixture(stage)
            value = reopen(f.read, stage, f.rev)
            self.assertEqual(f.settings, value["workerSettings"])
            self.assertEqual(f.payload["senderGroups"], value["senderGroups"])
            self.assertEqual([f.reader], value["readers"])
            self.assertEqual(len(f.reads), 6)
            self.assertEqual([entry[0] for entry in f.reads], ["Sender", "Sender", "Sender", "Reader", "Reader", "Sender"])
            self.assertEqual(public_summary(value), {"environment": stage, "revision": f.rev, "state": "PreparedBindingsVerified",
                "sourceCount": 2, "routeCount": 2, "readerCount": 1, "destinationCount": 1, "runtimeStarted": False, "activated": False})
            self.assertNotIn("@g.us", compact(public_summary(value)))

    def test_changed_link_group_scope_or_private_payload_is_not_silently_repaired(self):
        for mutation in ("reader", "sender", "address", "scope", "digest", "draft", "mixed-role"):
            f = Fixture()
            if mutation == "reader":
                f.account("Reader", "north", "2", "other-fixture@c.us")
            elif mutation == "sender":
                f.account("Sender", "north", "3", "fixture-sender@c.us")
            elif mutation == "address":
                f.group("Sender", "north", "same", "101@g.us")
            elif mutation == "scope":
                f.data["Sender", "Test-Sender-prepared-routing-revisions", f.rev]["Environment"] = "Prod"
            elif mutation == "digest":
                old = f.data["Sender", "Test-Sender-prepared-routing-revisions", f.rev]
                old["PayloadJson"] += " "
            elif mutation == "draft":
                f.data["Sender", "Test-Sender-routing-drafts", f.draft_id]["DraftJson"] += " "
            else:
                f.payload["readers"] = [f.sender]
                f.save()
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                reopen(f.read, "TEST", f.rev)
        f = Fixture()
        with self.assertRaises(ValueError):
            reopen(f.read, "PROD", f.rev)

    def test_reject_extra_worker_value_even_with_new_digest(self):
        f = Fixture()
        f.payload["workerSettings"]["Relay:Enabled"] = "true"
        f.save()
        with self.assertRaises(ValueError):
            reopen(f.read, "TEST", f.rev)

    def test_page_only_needs_no_reader_catalog_and_reads_only_selected_groups(self):
        f = Fixture()
        f.draft["sources"].pop()
        f.draft["routes"].pop()
        f.payload["readers"] = []
        f.payload["workerSettings"] = {key: value for key, value in f.settings.items() if ":WhatsApp:" not in key}
        f.save()
        result = reopen(f.read, "TEST", f.rev)
        self.assertEqual(0, public_summary(result)["readerCount"])
        self.assertTrue(all(row[0] == "Sender" for row in f.reads))

    def test_http_reader_uses_fixed_host_and_single_entity_no_redirect(self):
        calls = []
        class Response:
            def __init__(self, status):
                self.status = status
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def getheader(self, *_): return None
            def read(self, _): return b'{"PartitionKey":"Test-Sender-accounts","RowKey":"north"}'
        class Connection:
            def __init__(self, host, timeout):
                calls.append(("connect", host, timeout))
            def request(self, method, path, headers):
                calls.append((method, path, headers["Authorization"], headers["x-ms-version"]))
            def getresponse(self): return Response(200 if len(calls) == 2 else 302)
            def close(self): calls.append(("close",))
        client = Catalog("TEST", "synthetic-token", Connection)
        self.assertEqual("north", client.read("Sender", "Test-Sender-accounts", "north")["RowKey"])
        self.assertEqual(("GET", "/WhatsAppSenderOnboarding(PartitionKey='Test-Sender-accounts',RowKey='north')",
                          "Bearer synthetic-token", "2019-02-02"), calls[1])
        self.assertEqual("intellimanstdtest.table.core.windows.net", calls[0][1])
        with self.assertRaises(ValueError):
            client.read("Sender", "Prod-Sender-accounts", "north")
        with self.assertRaises(ValueError):
            client.read("Sender", "Test-Sender-accounts", "north")
        self.assertEqual(2, len([x for x in calls if x[0] == "GET"]))


if __name__ == "__main__":
    unittest.main()
