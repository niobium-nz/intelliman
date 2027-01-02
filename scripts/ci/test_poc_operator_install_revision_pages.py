"""Invented ordinary TEST operator page-chain/containment regression only."""
from copy import deepcopy
from dataclasses import replace
import os
import ssl
import unittest
from unittest.mock import patch

import poc_operator_install_revision_pages as reader
import poc_operator_native_inventory as wire
from hosted_operator_install import Native, Controller, ReplicaObserved, RELEASE_TAG
from onboarding_release_schema import COMMON, LEGACY
from test_poc_operator_native_inventory import fixture, TOKEN
from test_independent_sender_native_producer import Connection, Response, body
from test_hosted_operator_install import Fake, RECEIPT
from test_hosted_operator_policy import BOOTSTRAP, expect


class OrdinaryRevisionPages(unittest.TestCase):
    def setUp(self):
        self.scope, self.app, self.auth, self.tags, self.active, self.older, self.link = fixture()
        self.queued, self.calls, self.connections, self.partial, self.phases = [], [], [], [], []
        self.serial = 0

        def connect(host, *, timeout, context):
            self.assertEqual(host, "management.azure.com")
            self.assertTrue(0 < timeout <= 30 and context.check_hostname)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
            self.assertIsNone(context.keylog_filename)
            self.assertTrue(self.queued, "unexpected native GET")
            conn = Connection(self.queued.pop(0), self.calls)
            self.connections.append(conn)
            return conn

        for p in (patch.object(wire.http.client, "HTTPSConnection", side_effect=connect),
                  patch.object(wire.os, "environ", {})):
            p.start()
            self.addCleanup(p.stop)

    def add(self, value, **kwargs):
        self.serial += 1
        self.queued.append(Response(value, kwargs.pop("provider", f"fixture-native-{self.serial}"), **kwargs))

    def read(self):
        return reader._revision_pages(self.scope, TOKEN, self.partial.append, self.phases.append)

    def failed(self, positive, calls):
        before = len(self.calls)
        with self.assertRaisesRegex(ValueError, "^Exact ordinary TEST operator revision inventory is unconfirmed[.]$") as e:
            self.read()
        self.assertTrue(e.exception.__suppress_context__)
        self.assertEqual(self.partial, [positive])
        self.assertEqual(len(self.calls)-before, calls)
        self.assertTrue(all(c.closed for c in self.connections))
        self.partial.clear()
        self.queued.clear()

    def test_exact_full_prefix_terminal_empty_retains_transitional_replica(self):
        live = deepcopy(self.active)
        live["properties"]["replicas"] = 2
        self.add({"value": [self.older], "nextLink": self.link})
        self.add({"value": [live], "nextLink": self.link+"2"})
        self.add({"value": []})
        self.assertEqual(self.read(), [self.older, live])
        self.assertEqual(self.phases, ["terminal-empty-after-full"])
        self.assertEqual(self.partial, [])
        self.assertEqual([x[0] for x in self.calls], ["GET"]*3)
        self.assertEqual(self.calls[1][1], self.link[len(wire._ORIGIN):])
        self.assertEqual(self.calls[2][1], (self.link+"2")[len(wire._ORIGIN):])
        self.assertTrue(all(c.closed for c in self.connections))

    def test_nonempty_final_and_empty_first_short_partial_refusals(self):
        for page in ({"value": [self.active]}, {"value": [self.active],"nextLink": None}):
            self.add(page)
            self.assertEqual(self.read(), [self.active])
        self.add({"value": []}); self.failed([],1)
        for last in ({"value": [], "nextLink": self.link+"x"},
                     {"value": [], "nextLink": None}, {"value": [], "nextLink": ""},
                     {"value": [], "error": {}}, {"value": [], "truncated": True}):
            self.add({"value": [self.active], "nextLink": self.link})
            self.add(last)
            self.failed([self.active],2)
        self.add({"value": [self.active], "nextLink": self.link.replace("pageSize=1", "pageSize=2")})
        self.add({"value": []})
        self.failed([self.active],2)

    def test_preserve_valid_replica_after_malformed_sibling_and_mixed_error(self):
        live = deepcopy(self.active)
        live["properties"]["replicas"] = 3
        for page in ({"value": [None, live]},
                     {"value": [live], "error":{"code":"fixture incomplete"}},
                     {"value": [None, live], "nextLink": self.link}):
            self.add(page)
            self.failed([live],1)
        # Active flag malformed is not grounds to discard the independently
        # scoped positive actual replica count from a partial observation.
        active_bad = deepcopy(live)
        active_bad["properties"]["active"] = "invalid"
        self.add({"value": [active_bad]})
        self.failed([active_bad],1)
        # A case-shadowed field itself is not an independently canonical
        # row; another valid sibling still survives the malformed response.
        shadow = deepcopy(self.older)
        shadow["properties"]["Replicas"] = 9
        self.add({"value": [shadow, live]})
        self.failed([live],1)
        self.add({"value": [live], "Value": []})
        self.failed([],1)

    def test_later_wrong_chain_never_promotes_prefix(self):
        for link in (self.link.replace("-test/revisions","-prod/revisions"),
                     self.link.replace("management.azure.com","foreign.invalid"),
                     self.link+"&$filter=active"):
            self.add({"value":[self.active],"nextLink":link})
            self.failed([self.active],1)
        self.add({"value":[self.older],"nextLink":self.link})
        self.add({"value":[self.active],"nextLink":self.link.replace("%2B","%2b")})
        self.failed([self.older,self.active],2)
        self.add({"value":[self.active],"nextLink":self.link})
        self.add({"value":[self.active]})
        self.failed([self.active,self.active],2)
        self.add({"value":[self.active],"nextLink":self.link},provider="duplicate")
        self.add({"value":[self.older]},provider="duplicate")
        self.failed([self.active],2)
        self.add({"value":[self.active],"nextLink":self.link})
        self.add({"value":[self.older]},short=True)
        self.failed([self.active],2)
        self.add({"value":[self.active],"nextLink":self.link})
        self.add(None,raw=b'{"value":[],"value":[]}')
        self.failed([self.active],2)

    def test_scope_and_existing_caller_boundary(self):
        model = self.scope.expected
        env={"GITHUB_REPOSITORY":reader._REPO,"GITHUB_REF":"refs/heads/main","GITHUB_REF_PROTECTED":"true",
             "GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_RUN_ATTEMPT":"1","GITHUB_JOB":"install",
             "GITHUB_WORKFLOW_REF":reader._REPO+"/"+reader._WORKFLOW+"@refs/heads/main","STAGE":"TEST",
             "SELECTED_ENVIRONMENT":"test","OPERATION":"preview","RECONCILE_FAILED_INSTALL_RUN":"",
             "GITHUB_SHA":"a"*40,"GITHUB_WORKFLOW_SHA":"a"*40,"GITHUB_RUN_ID":"1234",
             "EXPECTED_TENANT":"fictional-tenant","EXPECTED_SUBSCRIPTION":"fictional-subscription","EXPECTED_CLIENT":"fictional-client"}
        with patch.dict(os.environ,env,clear=True),                 patch.object(reader,"require_scope",return_value=model.scope) as scope,                 patch.object(reader.azure,"az",return_value=TOKEN) as az:
            self.assertIsNone(reader.ordinary_reader(model,"reconcile-stopped",b"fictional"))
            self.assertIsNone(reader.ordinary_reader(replace(model,schema=LEGACY),"preview",b"fictional"))
            self.assertIsNone(reader.ordinary_reader(replace(expect("PROD"),schema=COMMON,configured_stable_host="intelliman.niobium.co.nz"),"install",b"fictional"))
            fn=reader.ordinary_reader(model,"preview",b"fictional")
            self.add({"value":[self.active]})
            self.assertEqual(fn(self.partial.append,self.phases.append),[self.active])
            scope.assert_called_once_with("TEST")
            az.assert_called_once_with("account","get-access-token","--resource",wire._ORIGIN+"/",
                                       "--subscription","fictional-subscription","--query","accessToken")
            os.environ["GITHUB_RUN_ATTEMPT"]="2"
            with self.assertRaises(ValueError): fn(self.partial.append,self.phases.append)
            self.assertEqual(az.call_count,1)
            os.environ["GITHUB_RUN_ATTEMPT"]="1"
            os.environ["SSL_CERT_FILE"]=""
            with self.assertRaises(ValueError): fn(self.partial.append,self.phases.append)
            self.assertEqual(az.call_count,1)
        self.assertEqual(self.partial,[])

    def test_native_integration_only_uses_reader_and_reports_full_once(self):
        model=self.scope.expected
        self.add({"value":[self.active],"nextLink":self.link})
        self.add({"value":[]})
        native=Native(model,revision_reader=lambda cb, phase:reader._revision_pages(self.scope,TOKEN,cb,phase))
        env={"id":model.environment_id,"location":"westus2"}
        with patch("hosted_operator_install.azure.read_resource",side_effect=[self.tags,self.app,env]),                 patch("hosted_operator_install.optional_auth",return_value=self.auth),                 patch("hosted_operator_install.azure.get_list") as old:
            got=native.inspect(observe_revisions=lambda app,rows:self.partial.append((app,rows)))
            old.assert_not_called()
        self.assertEqual(got.revisions,[self.active])
        self.assertEqual(self.partial,[(self.app,[self.active])])

    def test_unchanged_controller_latches_partial_positive_and_stops_once(self):
        fake=Fake(installed=True,wakes=True)
        target=replace(fake.model,schema=COMMON,configured_stable_host=wire._STABLE_HOST,
                       server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        scope=replace(self.scope,expected=target)
        native=Native(target,revision_reader=lambda cb, phase:reader._revision_pages(scope,TOKEN,cb,phase))
        phases=[]
        def resource(path,_):
            if path==native.tag_path:return {"properties":{"tags":dict(fake.tag_values)}}
            if path==target.app_id:return deepcopy(fake.app)
            self.assertEqual(path,target.environment_id);return deepcopy(fake.environment)
        seen_partial=False
        calls=0
        def native_read(s,req,token,client,deadline,maximum):
            nonlocal calls,seen_partial
            calls+=1
            rows=deepcopy(fake.revisions)
            if "patch" in fake.actions and not seen_partial:
                seen_partial=True
                rows[0]["properties"]["replicas"]=1
                return body({"value":[None,*rows]}),f"fixture-id-{calls}"
            return body({"value":rows}),f"fixture-id-{calls}"
        ctl=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,current_model=fake.model,report_phase=phases.append,
                       inspect_with_observations=native.inspect,read_tags=native.read_tags)
        with patch("hosted_operator_install.azure.read_resource",side_effect=resource),                 patch("hosted_operator_install.optional_auth",return_value=fake.auth),                 patch("hosted_operator_install.azure.get_list") as old,                 patch.object(wire,"_https_read",side_effect=native_read),                 self.assertRaises(ReplicaObserved):
            ctl.run("install", RECEIPT)
        old.assert_not_called()
        self.assertTrue(seen_partial)
        self.assertEqual(fake.actions,["patch","stop"])
        self.assertNotIn(RELEASE_TAG,fake.tag_values)


if __name__ == "__main__":
    unittest.main()
