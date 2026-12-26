"""Consume only the network-none, synthetic hosted routing SDK test handoff.

The test host supplies six bounded point-read rows from its fresh TLS
Azurite catalogs. Exercise the same pure deployment readers, sender
parameter projection and Edge bundle verifier as the owning protected
jobs. Never reach a real catalog, upload a bundle or emit its contents.
"""
import json
import sys

import edge_handoff_store as edge
from prepared_routing import draft_identity, fields, identity, reopen, require, sha, unique
from prepared_route_plan import plan, sender_parameters, summary
from stopped_routing_preparation import context, preview


LIMIT = 16384
STAGE = "TEST"
SENDER_SLOT = "im-" + "0" * 31 + "1"
READER_SLOT = "im-" + "0" * 31 + "2"
IMAGE = "docker.io/niobiumnz/intelliman@sha256:" + "c" * 64
PASS = "PASS hosted routing wire handoff: exact SDK rows, protected planner, stopped sender and two Edge profiles, no activation."


def verify(value):
    fields(value, "revision rows")
    revision = identity(value["revision"])
    rows = value["rows"]
    require(isinstance(rows, list) and len(rows) == 6)
    # Require six exact role-bound rows, not an unbounded table export.
    draft = draft_identity(rows[0]["values"]["DraftId"])
    shapes = [
        ("Sender", "prepared-routing-revisions", revision, "Environment State CreatedUtc DraftId PayloadJson"),
        ("Sender", "routing-drafts", draft, "Environment State CreatedUtc DraftJson"),
        ("Sender", "accounts", "shared", "LinkState RuntimeSlot VerifiedAccountId"),
        ("Reader", "accounts", "shared", "LinkState RuntimeSlot VerifiedAccountId"),
        ("Reader", "groups-shared", "same", "GroupAddress"),
        ("Sender", "groups-shared", "same", "GroupAddress"),
    ]
    selected = {}
    for item, (role, family, key, columns) in zip(rows, shapes):
        fields(item, "role values")
        row = fields(item["values"], "PartitionKey RowKey " + columns)
        partition = "Test-" + role + "-" + family
        require(item["role"] == role and row["PartitionKey"] == partition and row["RowKey"] == key
                and all(isinstance(v, str) for v in row.values()))
        selected[role, partition, key] = row
    require(rows[2]["values"]["VerifiedAccountId"] == "fixture-sender@c.us"
            and rows[3]["values"]["VerifiedAccountId"] == "fixture-reader@c.us"
            and rows[2]["values"]["RuntimeSlot"] == SENDER_SLOT
            and rows[3]["values"]["RuntimeSlot"] == READER_SLOT
            and rows[4]["values"]["GroupAddress"] == "200@g.us"
            and rows[5]["values"]["GroupAddress"] == "100@g.us")
    read_order = []

    def read(role, partition, key):
        read_order.append((role, partition, key))
        return selected.get((role, partition, key))

    verified = reopen(read, STAGE, revision)
    require(read_order == list(selected))
    require(verified["sender"] == {"accountAlias": "shared", "slot": SENDER_SLOT,
                                   "accountFingerprint": sha("fixture-sender@c.us")}
            and verified["readers"] == [{"accountAlias": "shared", "slot": READER_SLOT,
                                         "accountFingerprint": sha("fixture-reader@c.us")}])
    stopped = plan(verified)
    require(stopped["routingReferences"] == {"routingRevision": revision, "destinationAliases": ["same"],
                                             "senderAccountAlias": "shared"})
    require([item["profile"] for item in stopped["edge"]] == ["pages", "reader"])
    page, reader = (item["settings"]["Intelliman"] for item in stopped["edge"])
    require(set(page["Watchers"]) == set(page["Routes"]) == {"FacebookPage"}
            and set(reader["Watchers"]) == set(reader["Routes"]) == {"WhatsApp"})
    require(page["Watchers"]["FacebookPage"]["Sources"]["page-news"] == {
        "PageId": "123", "WatchStartUtc": "2026-12-25T00:00:00Z", "IntervalSeconds": 720})
    require(page["Watchers"]["FacebookPage"]["Backend"] == "LurkApiPublic")
    require(reader["Watchers"]["WhatsApp"]["Sources"]["inbox"] == {"AccountAlias": "shared", "GroupId": "200@g.us"})
    require(page["Routes"]["FacebookPage"]["news-relay"]["NextHop"] == {
        "Kind": "Destination", "Destinations": [{"AccountAlias": "shared", "GroupAlias": "same"}]})
    require(reader["Routes"]["WhatsApp"]["inbox-relay"]["NextHop"] == {"Kind": "Queue", "Queue": "preprocesspostcommand"})
    require(reader["Routes"]["WhatsApp"]["inbox-relay"]["Preprocess"] == {
        "ProfileId": "brief", "ProfileVersion": "v1", "Destinations": [{"AccountAlias": "shared", "GroupAlias": "same"}]})
    # Standby only, with fixed fictional keys. No actual runtime configuration
    # or selected owner binding leaves this process.
    parameters = sender_parameters(stopped, "c" * 64, {"guardKey": "a" * 64, "operatorKey": "b" * 64})["parameters"]
    require(parameters["mode"]["value"] == "standby"
            and parameters["configurationVersion"]["value"] == revision
            and parameters["binding"]["value"]["destinationGroups"] == {"same": "100@g.us"})
    require("200@g.us" not in json.dumps(parameters) and "100@g.us" not in json.dumps(stopped["edge"]))
    report = summary(stopped)
    require(report == {"environment": STAGE, "revision": revision, "state": "PreparedBindingsVerified",
                       "sourceCount": 2, "routeCount": 2, "readerCount": 1, "destinationCount": 1,
                       "runtimeStarted": False, "activated": False, "edgeProfiles": 2, "pageProfiles": 1,
                       "queueRoutes": 1, "requiresInstalledPreprocessor": True, "stoppedPlanPrepared": True})
    # The actual protected combined preparation accepts Direct-only
    # revisions. This real SDK-derived mixed route must stop before even
    # the sender or Edge preview operation, not just before activation.
    visits = []

    def read_only_verify(operation):
        visits.append(operation)
        require(operation == "verify")
        return report

    try:
        preview(context(STAGE, revision, "a" * 40, IMAGE, 1), read_only_verify)
    except ValueError:
        require(visits == ["verify"])
    else:
        raise ValueError("Mixed fixture route unexpectedly passed Direct-only admission.")
    bundle = edge.create(verified, IMAGE)
    profiles = edge.verify(bundle, stage=STAGE, revision=revision, image=IMAGE, expected_digest=edge.checksum(bundle))
    require(len(profiles) == 2 and all(json.loads(p["payload"])["initialPower"] == "Stopped" for p in profiles)
            and b"100@g.us" not in bundle and b"fixture-sender@c.us" not in bundle and b"fixture-reader@c.us" not in bundle)


def main():
    try:
        raw = sys.stdin.buffer.read(LIMIT + 2)
        require(1 < len(raw) <= LIMIT + 1 and raw.endswith(b"\n") and b"\n" not in raw[:-1])
        verify(json.loads(raw, object_pairs_hook=unique))
    except Exception:
        # Even unexpected malformed input must not print the raw fixture
        # rows or private-plan-shaped payload to CI logs.
        print("Hosted routing wire handoff did not verify.", file=sys.stderr)
        return 1
    print(PASS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
