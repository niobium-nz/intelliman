import copy
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_prepared_routing import Fixture
import verify_routing_storage_handoff as handoff


def rows():
    # A separate Python fixture exercises the transport and refusal path.
    # The image integration additionally passes the actual .NET SDK rows.
    f = Fixture()
    f.draft["senderAccountAlias"] = "shared"
    f.draft["sources"][0]["alias"] = "page-news"
    f.draft["sources"][1]["accountAlias"] = "shared"
    f.draft["routes"][0]["sourceAlias"] = "page-news"
    for route in f.draft["routes"]:
        route["destinations"][0]["accountAlias"] = "shared"
    for role, account, slot, addr, owner in (
        ("Sender", f.sender, handoff.SENDER_SLOT, "100@g.us", "fixture-sender@c.us"),
        ("Reader", f.reader, handoff.READER_SLOT, "200@g.us", "fixture-reader@c.us"),
    ):
        account.update(accountAlias="shared", slot=slot)
        f.put(role, "accounts", "shared", LinkState="Linked", RuntimeSlot=slot, VerifiedAccountId=owner)
        f.put(role, "groups-shared", "same", GroupAddress=addr)
    f.payload["workerSettings"] = {
        k.replace("Sources:news:", "Sources:page-news:"): "shared" if v == "north" else "page-news" if v == "news" else v
        for k, v in f.settings.items()
    }
    f.save()
    order = [
        ("Sender", "prepared-routing-revisions", f.rev),
        ("Sender", "routing-drafts", f.draft_id),
        ("Sender", "accounts", "shared"),
        ("Reader", "accounts", "shared"),
        ("Reader", "groups-shared", "same"),
        ("Sender", "groups-shared", "same"),
    ]
    return {"revision": f.rev, "rows": [
        {"role": role, "values": f.data[role, f"Test-{role}-{family}", key]} for role, family, key in order
    ]}


def consume(raw):
    out, err = io.StringIO(), io.StringIO()
    with patch.object(handoff.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(raw))), redirect_stdout(out), redirect_stderr(err):
        code = handoff.main()
    return code, out.getvalue(), err.getvalue()


class RoutingStorageHandoffTests(unittest.TestCase):
    def test_exact_fixture_prints_only_static_receipt(self):
        data = rows()
        handoff.verify(data)
        self.assertEqual((0, handoff.PASS + "\n", ""), consume(json.dumps(data).encode() + b"\n"))

    def test_inexact_or_excess_data_refused_without_any_row_output(self):
        original = rows()
        for mutation in (
            lambda v: v["rows"].pop(),
            lambda v: v["rows"].append(copy.deepcopy(v["rows"][0])),
            lambda v: v["rows"][2].update(role="Reader"),
            lambda v: v["rows"][3]["values"].update(PartitionKey="Prod-Reader-accounts"),
            lambda v: v["rows"][4]["values"].update(GroupAddress="300@g.us"),
            lambda v: v["rows"][2]["values"].update(VerifiedAccountId="unexpected@c.us"),
            lambda v: v["rows"][0]["values"].update(PayloadJson=v["rows"][0]["values"]["PayloadJson"] + " "),
            lambda v: v["rows"][1]["values"].update(DraftJson=v["rows"][1]["values"]["DraftJson"] + " "),
            lambda v: v["rows"][5]["values"].update(ExtraField="never-log-this"),
        ):
            data = copy.deepcopy(original)
            mutation(data)
            self.assertEqual((1, "", "Hosted routing wire handoff did not verify.\n"),
                             consume(json.dumps(data).encode() + b"\n"))

    def test_noncanonical_transport_rejected_without_echo(self):
        for raw in (b"", b"{}\n{}\n", b'{"revision":"never-log-this","revision":"duplicate"}\n',
                    b"x" * (handoff.LIMIT + 2), b"{}"):
            self.assertEqual((1, "", "Hosted routing wire handoff did not verify.\n"), consume(raw))


if __name__ == "__main__":
    unittest.main()
