"""Invented sender-only ARM metadata, never cloud/secret/runtime access."""
from copy import deepcopy
import json
import unittest

import independent_sender_native as native
from prepared_sender_standby import native_template, active_sender_app
from test_prepared_sender_standby import fake, point, CLIENT, IMAGE, WORKER, ROUTE


def synthetic(stage="TEST", retained=False):
    scope, app, revisions, _ = fake(stage)
    binding = {"environment": stage, **deepcopy(ROUTE["binding"])}
    policy = {"revision": "independent-policy-1", "routes": [
        {"provider": "FacebookPage", "sourceId": "Page-A", "destinations": ["west", "east"]},
        {"provider": "WhatsApp", "sourceId": "Reader-A", "destinations": ["east"]}], "retainedLegacy": None}
    env = app["properties"]["template"]["containers"][0]["env"]
    env[:] = [row for row in env if row["name"] != "Intelliman__RoutingRevision"]
    env.extend([{"name": "Intelliman__Relay__QueueContract", "value": "SourcePublicationV3"},
                {"name": "Intelliman__SenderRoutingRevision", "value": "independent-policy-1"},
                {"name": "Intelliman__SenderRoutes__FacebookPage__Page-A__Destinations__0", "value": "west"},
                {"name": "Intelliman__SenderRoutes__FacebookPage__Page-A__Destinations__1", "value": "east"},
                {"name": "Intelliman__SenderRoutes__WhatsApp__Reader-A__Destinations__0", "value": "east"}])
    if retained:
        policy["retainedLegacy"] = {"routingRevision": "historic-42",
            "accountAlias": binding["accountAlias"], "destinationGroups": {"old-west":"777@g.us","old-east":"888@g.us"}}
        env.extend([{"name":"Intelliman__LegacyDispatch__RoutingRevision","value":"historic-42"},
                    {"name":"Intelliman__LegacyDispatch__AccountAlias","value":binding["accountAlias"]},
                    {"name":"Intelliman__LegacyDispatch__Destinations__old-east__GroupId","secretRef":"legacy-destination-0"},
                    {"name":"Intelliman__LegacyDispatch__Destinations__old-west__GroupId","secretRef":"legacy-destination-1"}])
        app["properties"]["configuration"]["secrets"].extend([{"name":"legacy-destination-0"},{"name":"legacy-destination-1"}])
    return scope, app, revisions, point(app,revisions), binding, policy


class IndependentSenderNativeTests(unittest.TestCase):
    def check(self, fixture, *, image=IMAGE, worker=WORKER):
        scope, app, revisions, observed, binding, policy = fixture
        return native.verify_supplied_stopped(scope,binding["environment"],app,revisions,observed,CLIENT,binding,policy,image,worker)

    def test_both_stages_and_explicit_retained_policy_modes_are_supplied_shape_only(self):
        for stage in ("TEST","PROD"):
            for retained in (False,True):
                with self.subTest(stage=stage,retained=retained):
                    fixture = synthetic(stage,retained)
                    result = self.check(fixture)
                    self.assertEqual(result,{"suppliedSelectedSenderStoppedModelMatches":True,"suppliedReadyRevisionMatches":True,
                        "suppliedRevisionReplicaCountsZero":True,"suppliedActiveListTemplateObserved":False,
                        "suppliedInactiveStoppedStateCount":0,"selectedSecretReferenceNamesMatch":True,"completeNativeInventoryVerified":False,
                        "currentNativeStateVerified":False,"actualSecretValuesVerified":False,"actualSenderAuthorityVerified":False,
                        "policyContinuityVerified":False,"installationAuthorized":False,"activationAuthorized":False})
                    self.assertNotIn("Page-A",json.dumps(result));self.assertNotIn("owner-alias",json.dumps(result))

    def test_existing_legacy_shape_remains_separate_and_native_new_mode_not_inferred(self):
        scope,app,rows,_=fake()
        observed=point(app,rows)
        self.assertEqual("Stopped",active_sender_app(scope,"TEST",app,rows,CLIENT,observed,WORKER,stopped=True)[0])
        with self.assertRaises(ValueError):native_template(app["properties"]["template"],"TEST",independent=True)
        fixture=synthetic()
        with self.assertRaises((ValueError,KeyError)):native_template(fixture[1]["properties"]["template"],"TEST")
        fixture=list(fixture);fixture[1]=app;fixture[2]=rows;fixture[3]=observed
        with self.assertRaises(ValueError):self.check(tuple(fixture))

    def test_same_wrong_desired_and_active_model_is_not_selected_policy(self):
        changes=[
            ("contract",lambda e:next(x for x in e if x["name"]=="Intelliman__Relay__QueueContract").update(value="legacy")),
            ("revision",lambda e:next(x for x in e if x["name"]=="Intelliman__SenderRoutingRevision").update(value="other")),
            ("destination order",lambda e:next(x for x in e if x["name"].endswith("Page-A__Destinations__0")).update(value="east")),
            ("source id casing",lambda e:next(x for x in e if "Page-A__Destinations__0" in x["name"]).update(name="Intelliman__SenderRoutes__FacebookPage__page-a__Destinations__0")),
            ("missing route",lambda e:e.pop(next(i for i,x in enumerate(e) if "Reader-A" in x["name"]))),
            ("extra monitor setting",lambda e:e.append({"name":"Intelliman__Watchers__WhatsApp__Enabled","value":"true"})),
            ("old combined revision",lambda e:e.append({"name":"Intelliman__RoutingRevision","value":ROUTE["revision"]})),
            ("runtime on",lambda e:next(x for x in e if x["name"]=="Intelliman__WhatsApp__Runtime__Enabled").update(value="true")),
            ("dispatch on",lambda e:next(x for x in e if x["name"]=="Intelliman__Dispatch__Enabled").update(value="true")),
            ("wrong secret ref",lambda e:next(x for x in e if x["name"]=="Intelliman__Destinations__east__GroupId").update(secretRef="destination-1")),
            ("known environment alias",lambda e:next(x for x in e if x["name"]=="Intelliman__SenderRoutingRevision").update(name="intelliman__SenderRoutingRevision")),
            ("legacy metadata without retained map",lambda e:e.append({"name":"Intelliman__LegacyDispatch__RoutingRevision","value":"historic"})),
        ]
        for label,change in changes:
            with self.subTest(label=label):
                fixture=list(synthetic())
                app=fixture[1];change(app["properties"]["template"]["containers"][0]["env"]);fixture[3]=point(app,fixture[2])
                with self.assertRaises(ValueError):self.check(tuple(fixture))

    def test_retained_old_exact_references_not_reconstructed_from_new_policy(self):
        for change in ("missing","wrong old account","wrong old ref","extra old ref"):
            with self.subTest(change=change):
                fixture=list(synthetic(retained=True))
                env=fixture[1]["properties"]["template"]["containers"][0]["env"]
                if change=="missing":env[:]=[row for row in env if "LegacyDispatch__RoutingRevision" not in row["name"]]
                elif change=="wrong old account":next(row for row in env if "LegacyDispatch__AccountAlias" in row["name"])["value"]="other"
                elif change=="wrong old ref":next(row for row in env if "LegacyDispatch__Destinations__old-east" in row["name"])["secretRef"]="legacy-destination-1"
                else:env.append({"name":"Intelliman__LegacyDispatch__Destinations__east__GroupId","secretRef":"destination-0"})
                fixture[3]=point(fixture[1],fixture[2])
                with self.assertRaises(ValueError):self.check(tuple(fixture))

    def test_native_shape_requires_same_active_point_and_selected_scope(self):
        for change in ("active point policy drift","active point image drift","not latest ready","revision running",
                       "point replicas","list replicas","second active","inactive running","wrong scope","invalid group scope","wrong identity","worker drift","point missing"):
            with self.subTest(change=change):
                fixture=list(synthetic());app,rows,observed=fixture[1:4]
                if change=="active point policy drift":next(row for row in observed["properties"]["template"]["containers"][0]["env"] if "Reader-A" in row["name"])["value"]="west"
                elif change=="active point image drift":observed["properties"]["template"]["containers"][0]["image"]=IMAGE[:-1]+"a"
                elif change=="not latest ready":app["properties"]["latestReadyRevisionName"]="other"
                elif change=="revision running":rows[0]["properties"]["runningState"]="Running"
                elif change=="point replicas":observed["properties"]["replicas"]=1
                elif change=="list replicas":rows[0]["properties"]["replicas"]=1
                elif change=="second active":
                    row=deepcopy(rows[0]);row["name"]+="2";row["id"]+="2";rows.append(row)
                elif change=="inactive running":
                    row=deepcopy(rows[0]);row["name"]+="2";row["id"]+="2";row["properties"].update(active=False,runningState="Running");rows.append(row)
                elif change=="wrong scope":app["id"]+="other"
                elif change=="invalid group scope":fixture[0]=fixture[0].replace("rg-intelliman-test","rg-unrelated")
                elif change=="wrong identity":next(iter(app["identity"]["userAssignedIdentities"].values()))["clientId"]="abcdef01-1111-2222-3333-444444444444"
                elif change=="worker drift":observed["properties"]["template"]["containers"][1]["args"][1]="other"
                elif change=="point missing":del observed["properties"]["template"]
                with self.assertRaises(ValueError):self.check(tuple(fixture))

    def test_case_ambiguous_interpreted_fields_fail_closed(self):
        for target,alias,wrong in (
                ("app","Error",{}),("properties","RunningStatus","Running"),("properties","LatestReadyRevisionName","other"),
                ("configuration","ActiveRevisionsMode","Multiple"),("template","Containers",[]),
                ("scale","MaxReplicas",10),("container","Image","other"),("resource","Memory","2Gi"),
                ("point","Properties",{}),("point-properties","Replicas",100)):
            with self.subTest(target=target,alias=alias):
                fixture=synthetic();app,rows,observed=fixture[1:4]
                locations={"app":app,"properties":app["properties"],"configuration":app["properties"]["configuration"],
                           "template":app["properties"]["template"],"scale":app["properties"]["template"]["scale"],
                           "container":app["properties"]["template"]["containers"][0],
                           "resource":app["properties"]["template"]["containers"][0]["resources"],
                           "point":observed,"point-properties":observed["properties"]}
                locations[target][alias]=wrong
                with self.assertRaises(ValueError):self.check(fixture)

    def test_selected_reference_names_only_no_secret_value_or_inventory_authority(self):
        fixture=synthetic(retained=True)
        cfg=fixture[1]["properties"]["configuration"]
        for row in cfg["secrets"]:
            row["value"]="fictional-opaque-not-verified"
        result=self.check(fixture)
        self.assertTrue(result["selectedSecretReferenceNamesMatch"])
        self.assertFalse(result["actualSecretValuesVerified"])
        self.assertFalse(result["completeNativeInventoryVerified"])
        self.assertNotIn("fictional",json.dumps(result))
        cfg["secrets"].append({"name":"foreign-secret"})
        with self.assertRaises(ValueError):self.check(fixture)

    def test_active_list_template_genuine_omission_or_exact_third_view_only(self):
        for stage in ("TEST","PROD"):
            fixture=synthetic(stage,retained=True)
            app,rows,observed=fixture[1:4]
            self.assertFalse(self.check(fixture)["suppliedActiveListTemplateObserved"])
            rows[0]["properties"]["template"]=deepcopy(observed["properties"]["template"])
            self.assertTrue(self.check(fixture)["suppliedActiveListTemplateObserved"])
            original=deepcopy(rows[0]["properties"]["template"])
            for label,mutator in (
                ("null",lambda _:None),("malformed",lambda _:[]),("partial",lambda _:{"scale":original["scale"]}),
                ("replica limit",lambda t:(t["scale"].update(maxReplicas=2) or t)),
                ("wrong mapping",lambda t:(next(e for e in t["containers"][0]["env"] if "Page-A__Destinations__0" in e["name"]).update(value="east") or t))):
                with self.subTest(stage=stage,label=label):
                    rows[0]["properties"]["template"]=mutator(deepcopy(original))
                    with self.assertRaises(ValueError):self.check(fixture)

    def test_three_supplied_storage_views_compare_all_explicit_quantities(self):
        fixture=synthetic();app,rows,observed=fixture[1:4]
        rows[0]["properties"]["template"]=deepcopy(observed["properties"]["template"])
        a=app["properties"]["template"]["containers"][0]["resources"]
        b=observed["properties"]["template"]["containers"][0]["resources"]
        c=rows[0]["properties"]["template"]["containers"][0]["resources"]
        b["ephemeralStorage"]="1Gi";c["ephemeralStorage"]="1Gi"
        self.assertTrue(self.check(fixture)["suppliedActiveListTemplateObserved"])
        c["ephemeralStorage"]="2Gi"
        with self.assertRaises(ValueError):self.check(fixture)
        del c["ephemeralStorage"];a["ephemeralStorage"]="2Gi"
        with self.assertRaises(ValueError):self.check(fixture)

    def test_inactive_state_omission_is_unobserved_and_only_explicit_stopped_counts(self):
        fixture=synthetic();rows=fixture[2]
        inactive=deepcopy(rows[0]);inactive["name"]+="2";inactive["id"]+="2"
        inactive["properties"]["active"]=False;del inactive["properties"]["runningState"]
        rows.append(inactive)
        result=self.check(fixture)
        self.assertEqual(0,result["suppliedInactiveStoppedStateCount"])
        self.assertFalse(result["completeNativeInventoryVerified"])
        inactive["properties"]["runningState"]="Stopped"
        self.assertEqual(1,self.check(fixture)["suppliedInactiveStoppedStateCount"])
        for state in (None,False,1,{},"running","stopped","Running","Processing","Degraded","Failed","Unknown","new-value"):
            with self.subTest(state=state):
                inactive["properties"]["runningState"]=state
                with self.assertRaises(ValueError):self.check(fixture)

    def test_legacy_point_allowed_omissions_and_known_ephemeral_storage_only(self):
        fixture=synthetic()
        point_props=fixture[3]["properties"]
        del point_props["healthState"];del point_props["provisioningState"]
        self.assertTrue(self.check(fixture)["suppliedReadyRevisionMatches"])
        a=fixture[1]["properties"]["template"]["containers"][0]["resources"]
        b=point_props["template"]["containers"][0]["resources"]
        a["ephemeralStorage"]="1Gi"
        self.assertTrue(self.check(fixture)["suppliedReadyRevisionMatches"])
        b["ephemeralStorage"]="2Gi"
        with self.assertRaises(ValueError):self.check(fixture)


if __name__=="__main__":
    unittest.main()
