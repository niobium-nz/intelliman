import copy
import json
import unittest

from prepared_routing import reopen
from prepared_route_plan import nested, plan, sender_parameters, summary
from test_prepared_routing import Fixture


class RoutePlanTests(unittest.TestCase):
    def test_private_sender_and_separate_page_reader_projections_share_only_revision_and_logical_destinations(self):
        f = Fixture()
        value = plan(reopen(f.read, "TEST", f.rev))
        self.assertEqual(["pages", "reader"], [item["profile"] for item in value["edge"]])
        self.assertEqual(f.rev, value["routingReferences"]["routingRevision"])
        self.assertEqual(["same"], value["routingReferences"]["destinationAliases"])
        page, reader = (item["settings"]["Intelliman"] for item in value["edge"])
        self.assertEqual(720, page["Watchers"]["FacebookPage"]["Sources"]["news"]["IntervalSeconds"])
        self.assertEqual({"FacebookPage"}, set(page["Routes"]))
        self.assertEqual({"WhatsApp"}, set(reader["Routes"]))
        self.assertEqual("200@g.us", reader["Watchers"]["WhatsApp"]["Sources"]["inbox"]["GroupId"])
        self.assertEqual("north", reader["Watchers"]["WhatsApp"]["Runtime"]["AccountAlias"])
        self.assertEqual("Queue", reader["Routes"]["WhatsApp"]["inbox-relay"]["NextHop"]["Kind"])
        self.assertEqual([{"AccountAlias": "north", "GroupAlias": "same"}],
                         reader["Routes"]["WhatsApp"]["inbox-relay"]["Preprocess"]["Destinations"])
        params = sender_parameters(value, "c" * 64, {"guardKey": "a" * 64, "operatorKey": "b" * 64})
        self.assertEqual("standby", params["parameters"]["mode"]["value"])
        self.assertEqual("100@g.us", params["parameters"]["binding"]["value"]["destinationGroups"]["same"])
        self.assertNotIn("200@g.us", json.dumps(params))
        self.assertNotIn("100@g.us", json.dumps(value["edge"]))
        public = summary(value)
        self.assertTrue(public["stoppedPlanPrepared"])
        self.assertTrue(public["requiresInstalledPreprocessor"])
        self.assertEqual(1, public["queueRoutes"])
        self.assertFalse(public["activated"])
        self.assertNotIn("@g.us", json.dumps(public))

    def test_two_reader_accounts_reusing_group_alias_have_separate_edge_profiles(self):
        f = Fixture("PROD")
        other = f.account("Reader", "south", "3", "fictional-other@c.us")
        f.group("Reader", "south", "same", "300@g.us")
        f.draft["sources"].append({**f.draft["sources"][1], "alias": "inbox2", "accountAlias": "south"})
        f.draft["routes"].append({**f.draft["routes"][0], "alias": "second-relay", "sourceKind": "WhatsApp", "sourceAlias": "inbox2"})
        f.payload["readers"].append(other)
        f.payload["workerSettings"].update({
            "Watchers:WhatsApp:Sources:inbox2:AccountAlias": "south",
            "Watchers:WhatsApp:Sources:inbox2:GroupId": "300@g.us",
            "Routes:WhatsApp:second-relay:SourceId": "inbox2",
            "Routes:WhatsApp:second-relay:NextHop:Kind": "Destination",
            "Routes:WhatsApp:second-relay:NextHop:Destinations:0:AccountAlias": "north",
            "Routes:WhatsApp:second-relay:NextHop:Destinations:0:GroupAlias": "same"})
        f.save()
        value = plan(reopen(f.read, "PROD", f.rev))
        self.assertEqual(3, len(value["edge"]))
        first, second = value["edge"][1:]
        self.assertEqual("north", first["reader"]["accountAlias"])
        self.assertEqual("south", second["reader"]["accountAlias"])
        self.assertEqual({"inbox"}, set(first["settings"]["Intelliman"]["Watchers"]["WhatsApp"]["Sources"]))
        self.assertEqual({"inbox2"}, set(second["settings"]["Intelliman"]["Watchers"]["WhatsApp"]["Sources"]))
        self.assertNotIn("300@g.us", json.dumps(first))
        self.assertNotIn("200@g.us", json.dumps(second))

    def test_numeric_alias_is_not_an_array_and_nonconsecutive_destination_is_invalid(self):
        self.assertEqual({"Sources": {"123": {"PageId": "42"}}}, nested({"Sources:123:PageId": "42"}))
        with self.assertRaises(ValueError):
            nested({"Route:NextHop:Destinations:1:GroupAlias": "same"})
        with self.assertRaises(ValueError):
            nested({"A": "v", "A:B": "different"})


if __name__ == "__main__":
    unittest.main()
