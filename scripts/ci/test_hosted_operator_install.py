import ast
import copy
import contextlib
import io
import json
import os
from dataclasses import replace
from pathlib import Path
import unittest
from unittest.mock import patch

from hosted_operator_install import Controller, Observed, RELEASE_TAG, RUN_TAG, VENDOR_TAG, ReplicaObserved, ReplicaObservationUnconfirmed, current_release_model, NativeClientSecretMissing, ContainmentStopUnconfirmed, TemplateSubmissionUnconfirmed, OwnershipConflictObserved, Native, typed_resource_coordinate, public_phase, main
from hosted_release import VerifiedOnboardingRelease
from onboarding_release_schema import COMMON, LEGACY
from test_hosted_operator_install_plan import legacy, upgrade, stable_upgrade
from hosted_operator_install_plan import plan
from hosted_operator_writable_model import merge_template_patch
from test_hosted_operator_policy import BOOTSTRAP, PRINCIPAL
from hosted_operator_policy import allowed_hosts


RECEIPT = {RELEASE_TAG: "a" * 40, RUN_TAG: "1234/1", VENDOR_TAG: "b" * 64}


class Fake:
    def __init__(self, *, secret=True, installed=False, wakes=False, replicas=0, stage="TEST"):
        self.model, self.app, self.auth, self.revisions, self.environment = upgrade(stage) if installed else legacy(stage)
        self.tag_values = {"existing-unrelated-tag": "retain"}
        self.actions = []
        self.wakes = wakes
        self.replica_count=replicas
        self.fail = None
        if not installed and secret:
            self.app["properties"]["configuration"]["secrets"].append({"name": "onboarding-entra-client"})

    def inspect(self):
        return Observed(copy.deepcopy(self.app), copy.deepcopy(self.auth), copy.deepcopy(self.revisions),
                        copy.deepcopy(self.environment), dict(self.tag_values))

    def auth_put(self, body):
        self.actions.append("auth")
        self.auth = {"id": self.model.app_id + "/authConfigs/current", **body}
        if self.fail == "auth":
            raise RuntimeError("unconfirmed fixture auth")

    def patch(self, body):
        self.actions.append("patch")
        if self.fail == "patch":
            raise RuntimeError("unconfirmed fixture patch")
        p = self.app["properties"]
        if "configuration" in body["properties"]:
            p["configuration"]["ingress"] = {**body["properties"]["configuration"]["ingress"],
                 "fqdn": self.model.name + ".fixture.westus2.azurecontainerapps.io"}
        p["template"]=merge_template_patch(p["template"],body["properties"]["template"])
        name = self.model.name + "--newfixture"
        self.revisions = [{"name": name, "id": self.model.app_id + "/revisions/" + name,
            "properties": {"active": True, "replicas": self.replica_count, "template":copy.deepcopy(p["template"])}}]
        p["latestRevisionName"]=name
        p["latestReadyRevisionName"]=name
        if self.wakes:
            p["runningStatus"] = "Running"

    def stop(self):
        self.actions.append("stop")
        self.app["properties"]["runningStatus"] = "Stopped"
        for row in self.revisions:row["properties"]["replicas"]=0

    def tags(self, receipt):
        self.actions.append("tags")
        self.tag_values.update(receipt)

    def controller(self):
        return Controller(self.model, BOOTSTRAP, True, self.inspect, self.auth_put, self.patch, self.stop,
                          self.tags, sleep=lambda _: None)


class NativeInstallTests(unittest.TestCase):
    def test_failed_preview_reports_fixed_phase_without_mutating_or_exposing_metadata(self):
        fake = Fake(installed=True)
        old=fake.model
        target=replace(old,schema=COMMON,configured_stable_host=old.stable_host,
                       server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        phases=[]
        controller=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                              sleep=lambda _:None,current_model=old,report_phase=phases.append)
        # Deliberately different actual active template; the preview must not
        # attempt to repair/recreate it or report private configuration.
        fake.revisions[0]["properties"]["template"]["containers"][0]["image"] = "fictional-private-identity"
        original = fake.inspect()
        with self.assertRaises(ValueError):
            controller.run("preview",RECEIPT)
        self.assertEqual("current-active-template-containers",phases[-1])
        self.assertEqual(original,fake.inspect())
        self.assertEqual([],fake.actions)
        output=io.StringIO()
        with contextlib.redirect_stdout(output):
            for phase in phases:public_phase(phase)
        self.assertEqual([{"installPhase":phase} for phase in phases],
                         [json.loads(line) for line in output.getvalue().splitlines()])
        self.assertNotIn("fictional-private-identity",output.getvalue())
        self.assertNotIn(PRINCIPAL,output.getvalue())

    def test_successful_common_preview_reports_projection_without_actual_writes(self):
        fake=Fake(installed=True)
        old=fake.model
        target=replace(old,schema=COMMON,configured_stable_host=old.stable_host,
                       server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        phases=[]
        controller=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                              sleep=lambda _:None,current_model=old,report_phase=phases.append)
        previous=fake.inspect()
        result=controller.run("preview",RECEIPT)
        self.assertTrue(result["operatorPatchPrepared"])
        self.assertFalse(result["activation"])
        self.assertEqual("plan-exact-release-lineage",phases[-1])
        self.assertEqual(previous,fake.inspect())
        self.assertEqual([],fake.actions)

    def test_retired_origin_modes_refuse_before_any_native_scope_read(self):
        source="a"*40
        for stage in ("TEST","PROD"):
            for operation in ("preview-origin-repair","repair-origin"):
                phases=[]
                context={"GITHUB_REPOSITORY":"niobium-nz/intelliman","GITHUB_REF":"refs/heads/main",
                         "GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_RUN_ATTEMPT":"1","GITHUB_SHA":source,
                         "GITHUB_RUN_ID":"1234","STAGE":stage,"OPERATION":operation}
                with (self.subTest(stage=stage,operation=operation),
                      patch.dict(os.environ,context,clear=True),
                      patch("hosted_operator_install.require_scope") as scope,
                      self.assertRaises(ValueError)):
                    try:
                        main(report_phase=phases.append)
                    finally:
                        scope.assert_not_called()
                        self.assertEqual(["workflow-context"],phases)

    def test_ordinary_modes_refuse_legacy_repair_inputs_before_native_scope_read(self):
        source="a"*40
        for stage in ("TEST","PROD"):
            for name in ("REPAIR_PREVIEW_RUN","REPAIR_PREVIEW_COMMITMENT","ORIGIN_REPAIR_COMMITMENT_KEY"):
                context={"GITHUB_REPOSITORY":"niobium-nz/intelliman","GITHUB_REF":"refs/heads/main",
                         "GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_RUN_ATTEMPT":"1","GITHUB_SHA":source,
                         "GITHUB_RUN_ID":"1234","STAGE":stage,"OPERATION":"preview",name:"fictional-retired-input"}
                with (self.subTest(stage=stage,name=name),
                      patch.dict(os.environ,context,clear=True),
                      patch("hosted_operator_install.require_scope") as scope,
                      self.assertRaises(ValueError)):
                    try:
                        main(report_phase=lambda _:None)
                    finally:
                        scope.assert_not_called()
                        self.assertNotIn(name,os.environ)

    def test_retired_origin_modes_and_temporary_binding_are_absent_from_workflow(self):
        workflow=(Path(__file__).resolve().parents[2]/".github/workflows/install-hosted-operator.yml").read_text()
        self.assertIn("options: [preview, install, reconcile-stopped, reconcile-historical-stopped]",workflow)
        self.assertIn("inputs.target_environment == 'test' && inputs.expected_source == github.sha && inputs.failed_install_run == ''",workflow)
        self.assertIn('/usr/bin/python3 -I -S -B - reconcile',workflow)
        self.assertIn("environment: ${{ inputs.target_environment }}",workflow)
        for retired in ("preview-origin-repair","repair-origin","repair_preview_run","repair_preview_commitment",
                        "HOSTED_ORIGIN_REPAIR_RECEIPT_KEY","ORIGIN_REPAIR_COMMITMENT_KEY"):
            self.assertNotIn(retired,workflow)

    def test_preview_and_missing_secret_leave_everything_unchanged(self):
        fake = Fake(secret=False)
        info = fake.controller().run("preview", RECEIPT)
        self.assertTrue(info["requiresClientSecretSetup"])
        self.assertEqual([], fake.actions)
        with self.assertRaises(NativeClientSecretMissing):
            fake.controller().run("install", RECEIPT)
        self.assertEqual([], fake.actions)

    def test_auth_is_verified_before_exact_patch_and_final_stopped_receipt(self):
        for wakes in (False, True):
            fake = Fake(wakes=wakes)
            result = fake.controller().run("install", RECEIPT)
            self.assertEqual(["auth", "patch", "stop", "tags"] if wakes else ["auth", "patch", "tags"], fake.actions)
            self.assertTrue(result["verifiedStopped"])
            self.assertEqual(0, result["replicas"])
            self.assertFalse(result["activation"])
            self.assertEqual("retain", fake.tag_values["existing-unrelated-tag"])
            self.assertNotIn(PRINCIPAL, repr(result))
            self.assertNotIn("args", repr(result))

    def test_noop_stable_alias_dot_certificate_is_not_a_named_resource_or_receipt(self):
        for stage in ("TEST","PROD"):
            for suffix in (".",".."):
                fake=Fake(installed=True,stage=stage)
                fake.model,fake.app,fake.auth,fake.revisions,fake.environment=stable_upgrade(stage)
                binding=fake.app["properties"]["configuration"]["ingress"]["customDomains"][0]
                binding["certificateId"]=fake.model.environment_id+"/managedCertificates/"+suffix
                ctl=Controller(fake.model,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                               sleep=lambda _:None,current_model=fake.model)
                with self.subTest(stage=stage,suffix=suffix),self.assertRaises(ValueError):
                    ctl.run("install",RECEIPT)
                self.assertEqual([],fake.actions)
                self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_existing_exact_host_and_receipt_does_not_repeat_any_write(self):
        fake = Fake(installed=True)
        fake.tag_values.update(RECEIPT)
        result = fake.controller().run("install", RECEIPT)
        self.assertTrue(result["verifiedStopped"])
        self.assertEqual([], fake.actions)

    def test_diagnostic_failure_after_native_patch_cannot_skip_exact_stop_or_custody(self):
        for replicas in (0,1):
            fake=Fake(wakes=True,replicas=replicas)
            emitted=[]
            def sink(phase):
                emitted.append(phase)
                if "patch" in fake.actions:
                    raise BrokenPipeError("fictional unavailable diagnostic stream")
            controller=Controller(fake.model,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                                  sleep=lambda _:None,report_phase=sink)
            if replicas:
                with self.assertRaises(ReplicaObserved):
                    controller.run("install",RECEIPT)
                self.assertEqual(["auth","patch","stop"],fake.actions)
                self.assertNotIn(RELEASE_TAG,fake.tag_values)
            else:
                result=controller.run("install",RECEIPT)
                self.assertTrue(result["verifiedStopped"])
                self.assertEqual(["auth","patch","stop","tags"],fake.actions)
            self.assertIn("install-template-readback",emitted)
            self.assertEqual("Stopped",fake.app["properties"]["runningStatus"])
            self.assertEqual(0,sum(row["properties"]["replicas"] for row in fake.revisions))

    def test_closed_diagnostic_stream_cannot_prevent_native_inventory_reads(self):
        fake=Fake(installed=True)
        phases=[]
        def sink(phase):
            phases.append(phase)
            raise ValueError("fictional closed diagnostic stream")
        native=Native(fake.model,report_phase=sink)
        with patch("hosted_operator_install.azure.read_resource",
                   side_effect=[{"properties":{"tags":fake.tag_values}},fake.app,fake.environment]) as read, \
             patch("hosted_operator_install.optional_auth",return_value=fake.auth) as auth, \
             patch("hosted_operator_install.azure.get_list",return_value=fake.revisions) as revisions:
            result=native.inspect()
            self.assertEqual(fake.inspect(),result)
            self.assertEqual(3,read.call_count)
            auth.assert_called_once_with(fake.model.app_id)
            revisions.assert_called_once()
            self.assertEqual(["read-native-tags","read-native-app","read-native-auth","read-native-revisions","read-native-environment"],phases)

    def test_uncertain_native_failure_does_not_retry_or_enable_ingress_without_verified_auth(self):
        fake = Fake()
        fake.fail = "auth"
        with self.assertRaises(RuntimeError):
            fake.controller().run("install", RECEIPT)
        self.assertIsNone(fake.app["properties"]["configuration"]["ingress"])
        self.assertEqual(["auth"], fake.actions)
        fake = Fake()
        fake.fail = "patch"
        with self.assertRaises(RuntimeError):
            fake.controller().run("install", RECEIPT)
        self.assertEqual(["auth", "patch"], fake.actions)
        self.assertNotIn(RELEASE_TAG, fake.tag_values)


    def test_lost_template_response_gets_one_guarded_containment_never_a_receipt_or_retry(self):
        for wakes, replicas, exception in ((True, 0, TimeoutError), (True, 1, RuntimeError),
                                            (False, 0, KeyboardInterrupt), (True, 0, SystemExit)):
            fake = Fake(wakes=wakes, replicas=replicas)
            phases = []
            def lost(body):
                fake.patch(body)
                raise exception("fictional private response lost")
            ctl = Controller(fake.model, BOOTSTRAP, True, fake.inspect, fake.auth_put, lost,
                             fake.stop, fake.tags, sleep=lambda _: None, report_phase=phases.append)
            with self.subTest(wakes=wakes, replicas=replicas, exception=exception),                  self.assertRaises(TemplateSubmissionUnconfirmed) as refused:
                ctl.run("install", RECEIPT)
            self.assertTrue(refused.exception.stopped)
            self.assertFalse(refused.exception.ownership_conflict)
            self.assertEqual(["auth", "patch", "stop"] if wakes else ["auth", "patch"], fake.actions)
            self.assertEqual("Stopped", fake.app["properties"]["runningStatus"])
            self.assertNotIn(RELEASE_TAG, fake.tag_values)
            self.assertEqual("install-template-unconfirmed-stopped", phases[-1])
            self.assertNotIn("fictional private response", str(refused.exception))

    def test_lost_template_response_does_not_stop_unrelated_or_unproven_target(self):
        for fault in ("unapplied", "lease", "other-release", "different-app", "positive-min", "changed-receipt"):
            fake = Fake(wakes=True)
            phases, reads = [], []
            def lost(body):
                if fault == "unapplied":
                    fake.actions.append("patch")
                else:
                    fake.patch(body)
                    if fault == "lease":
                        fake.tag_values["Intelliman-Operator-Unrelated"] = "fixture"
                    elif fault == "other-release":
                        fake.app["properties"]["template"]["containers"][0]["image"] = "fictional-foreign"
                    elif fault == "different-app":
                        fake.app["id"] = "/fictional/elsewhere"
                    elif fault == "positive-min":
                        fake.app["properties"]["template"]["scale"]["minReplicas"] = 1
                    elif fault == "changed-receipt":
                        fake.tag_values[RUN_TAG] = "5678/1"
                raise TimeoutError("fictional")
            def inspect():
                reads.append(True)
                return fake.inspect()
            ctl = Controller(fake.model, BOOTSTRAP, True, inspect, fake.auth_put, lost,
                             fake.stop, fake.tags, sleep=lambda _: None, report_phase=phases.append)
            with self.subTest(fault=fault), self.assertRaises(TemplateSubmissionUnconfirmed) as refused:
                ctl.run("install", RECEIPT)
            self.assertFalse(refused.exception.stopped)
            self.assertEqual(["auth", "patch"], fake.actions)
            self.assertEqual(52, len(reads))  # initial/auth readback, 2 prewrite tag points, 48 observations
            self.assertEqual("install-template-unconfirmed-containment-unconfirmed", phases[-1])

    def test_uncertain_stop_response_read_only_reconciles_no_retry_or_receipt(self):
        for patch_lost in (False, True):
            for stop_applied in (False, True):
                fake = Fake(wakes=True)
                phases = []
                def patch(body):
                    fake.patch(body)
                    if patch_lost:
                        raise TimeoutError("fictional PATCH")
                def lost_stop():
                    if stop_applied:
                        fake.stop()
                    else:
                        fake.actions.append("stop")
                    raise TimeoutError("fictional stop")
                ctl = Controller(fake.model, BOOTSTRAP, True, fake.inspect, fake.auth_put, patch,
                                 lost_stop, fake.tags, sleep=lambda _: None, report_phase=phases.append)
                error = TemplateSubmissionUnconfirmed if patch_lost else (
                    ContainmentStopUnconfirmed if stop_applied else RuntimeError)
                with self.subTest(patch_lost=patch_lost, stop_applied=stop_applied), self.assertRaises(error) as refused:
                    ctl.run("install", RECEIPT)
                if patch_lost:
                    self.assertEqual(stop_applied, refused.exception.stopped)
                self.assertEqual(["auth", "patch", "stop"], fake.actions)
                self.assertNotIn(RELEASE_TAG, fake.tag_values)
                self.assertIn("install-containment-stop-response-unconfirmed", phases)

    def test_observed_competing_lease_or_receipt_is_irreversible_even_if_later_reads_match(self):
        for lost_reply in (False, True):
            for conflict in ("lease", "changed-receipt", "missing-receipt"):
                for later_stopped in (False, True):
                    fake = Fake(installed=True, wakes=True)
                    old = fake.model
                    target = replace(old, server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
                    prior = {RELEASE_TAG:"c"*40, RUN_TAG:"5678/1", VENDOR_TAG:"d"*64}
                    fake.tag_values.update(prior)
                    sampled = 0
                    phases = []
                    def inspect():
                        nonlocal sampled
                        obs = fake.inspect()
                        if "patch" in fake.actions:
                            sampled += 1
                            if sampled == 1:
                                if conflict == "lease":
                                    obs.tags["Intelliman-Operator-Foreign"] = "fixture"
                                elif conflict == "changed-receipt":
                                    obs.tags[RUN_TAG]="4321/1"
                                else:
                                    obs.tags.pop(RUN_TAG)
                            elif later_stopped:
                                # An independent actor stopped the app; our
                                # admission still cannot claim ownership.
                                obs.app["properties"]["runningStatus"]="Stopped"
                                obs.revisions[0]["properties"]["replicas"]=0
                        return obs
                    def patch(body):
                        fake.patch(body)
                        if lost_reply:
                            raise TimeoutError("fictional")
                    ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,patch,fake.stop,fake.tags,
                                   sleep=lambda _:None,current_model=old,expected_receipt=prior,report_phase=phases.append)
                    error=TemplateSubmissionUnconfirmed if lost_reply else (OwnershipConflictObserved if later_stopped else RuntimeError)
                    with self.subTest(lost=lost_reply,conflict=conflict,later_stopped=later_stopped), self.assertRaises(error) as refused:
                        ctl.run("install",RECEIPT)
                    if lost_reply:
                        self.assertEqual(later_stopped,refused.exception.stopped)
                        self.assertTrue(refused.exception.ownership_conflict)
                    self.assertEqual(["patch"],fake.actions)
                    self.assertEqual(prior,{key:fake.tag_values[key] for key in prior})
                    self.assertEqual(1,phases.count("install-ownership-conflict-observed"))
                    self.assertEqual(2 if later_stopped else 48,sampled)

    def test_competing_lease_or_receipt_seen_during_pretag_read_refuses_without_tags(self):
        for conflict in ("lease","receipt"):
            fake=Fake(installed=True)
            old=fake.model
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            prior={RELEASE_TAG:"c"*40,RUN_TAG:"5678/1",VENDOR_TAG:"d"*64}
            fake.tag_values.update(prior)
            reads=0
            phases=[]
            def inspect():
                nonlocal reads
                obs=fake.inspect()
                if "patch" in fake.actions:
                    reads+=1
                    if reads==2:
                        if conflict=="lease":
                            obs.tags["intelliman-operator-other"]="fixture"
                        else:
                            obs.tags[RUN_TAG]="12345/1"
                return obs
            ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old,expected_receipt=prior,report_phase=phases.append)
            with self.subTest(conflict=conflict),self.assertRaises(OwnershipConflictObserved):
                ctl.run("install",RECEIPT)
            self.assertEqual(3,reads)
            self.assertEqual(["patch"],fake.actions)
            self.assertEqual(prior,{key:fake.tag_values[key] for key in prior})
            self.assertIn("install-ownership-conflict-observed",phases)
            self.assertEqual("install-pretag-state-unconfirmed",phases[-1])

    def test_case_alias_receipt_refuses_initial_second_and_reconciliation_admission(self):
        for when in ("first","second","reconcile"):
            fake=Fake(installed=True)
            old=fake.model
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            prior={RELEASE_TAG:"c"*40,RUN_TAG:"5678/1",VENDOR_TAG:"d"*64}
            fake.tag_values.update(prior)
            read_count=0
            def inspect():
                nonlocal read_count
                read_count+=1
                obs=fake.inspect()
                if (read_count==1 if when=="first" else read_count==2):
                    obs.tags["Intelliman-Hosted-Install-Run"]="5678/1"
                return obs
            if when=="reconcile":
                target=replace(old,schema=COMMON,configured_stable_host=old.stable_host,
                               server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
                prepared=plan(fake.app,fake.auth,fake.revisions,fake.environment,fake.tag_values,
                              target,BOOTSTRAP,reader_catalog=True,current_model=old)
                fake.patch(prepared.patch);fake.actions.clear();fake.model=target
            ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old,expected_receipt=prior)
            with self.subTest(when=when),self.assertRaises(ValueError):
                ctl.reconcile(RECEIPT) if when=="reconcile" else ctl.run("install",RECEIPT)
            self.assertEqual([],fake.actions)

    def test_case_alias_only_and_duplicate_latch_after_patch_in_both_receipt_modes(self):
        for with_prior in (False,True):
            for lost_reply in (False,True):
                fake=Fake(installed=True,wakes=True)
                old=fake.model
                target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
                prior={RELEASE_TAG:"c"*40,RUN_TAG:"5678/1",VENDOR_TAG:"d"*64} if with_prior else {}
                fake.tag_values.update(prior)
                seen=False
                def inspect():
                    nonlocal seen
                    obs=fake.inspect()
                    if "patch" in fake.actions and not seen:
                        seen=True
                        obs.tags["Intelliman-Hosted-Install-Run"]="5678/1"
                    return obs
                def patch(body):
                    fake.patch(body)
                    if lost_reply: raise TimeoutError("fictional")
                ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,patch,fake.stop,fake.tags,
                               sleep=lambda _:None,current_model=old,expected_receipt=prior)
                error=TemplateSubmissionUnconfirmed if lost_reply else RuntimeError
                with self.subTest(with_prior=with_prior,lost_reply=lost_reply), self.assertRaises(error):
                    ctl.run("install",RECEIPT)
                self.assertTrue(seen)
                self.assertEqual(["patch"],fake.actions)

    def test_native_early_tag_conflict_survives_later_auth_get_failure(self):
        for conflict in ("lease","alias","changed-receipt"):
            fake=Fake(installed=True,wakes=True)
            old=fake.model
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            prior={RELEASE_TAG:"c"*40,RUN_TAG:"5678/1",VENDOR_TAG:"d"*64}
            fake.tag_values.update(prior)
            native=Native(target)
            reads=0
            def resource(path,api):
                nonlocal reads
                if path==native.tag_path:
                    reads+=1
                    observed=dict(fake.tag_values)
                    if reads==2:
                        if conflict=="lease": observed["intelliman-operator-foreign"]="fixture"
                        elif conflict=="alias": observed["Intelliman-Hosted-Install-Run"]="5678/1"
                        else: observed[RUN_TAG]="12345/1"
                    return {"properties":{"tags":observed}}
                if path==target.app_id: return copy.deepcopy(fake.app)
                if path==target.environment_id: return copy.deepcopy(fake.environment)
                self.fail("unexpected resource")
            def auth(_):
                if reads==2: raise OSError("fictional later GET failure")
                return copy.deepcopy(fake.auth)
            ctl=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old,expected_receipt=prior,
                           inspect_with_observations=native.inspect,read_tags=native.read_tags)
            with self.subTest(conflict=conflict), patch("hosted_operator_install.azure.read_resource",side_effect=resource),                  patch("hosted_operator_install.optional_auth",side_effect=auth),                  patch("hosted_operator_install.azure.get_list",side_effect=lambda *_:copy.deepcopy(fake.revisions)),                  self.assertRaises(RuntimeError):
                ctl.run("install",RECEIPT)
            self.assertEqual(49,reads)
            self.assertEqual(["patch"],fake.actions)

    def test_same_scope_tag_point_recheck_detects_conflict_before_stop_or_tags(self):
        for wakes in (False,True):
            fake=Fake(installed=True,wakes=wakes)
            old=fake.model
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            point_reads=0
            def read_tags(observe):
                nonlocal point_reads
                point_reads+=1
                value=dict(fake.tag_values)
                if point_reads>1:
                    value["Intelliman-Hosted-Install-Run"]="12345/1"
                observe(value)
                return value
            ctl=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old,read_tags=read_tags)
            with self.subTest(wakes=wakes),self.assertRaises(RuntimeError):
                ctl.run("install",RECEIPT)
            self.assertEqual(2,point_reads)
            self.assertEqual(["patch"],fake.actions)

    def test_third_immutable_release_never_loses_conflict_when_target_returns(self):
        for lost_reply in (False,True):
            fake=Fake(installed=True,wakes=True)
            old=fake.model
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            seen=False
            def inspect():
                nonlocal seen
                obs=fake.inspect()
                if "patch" in fake.actions and not seen:
                    seen=True
                    for t in (obs.app["properties"]["template"],obs.revisions[0]["properties"]["template"]):
                        t["containers"][0]["image"]="docker.io/niobiumnz/intelliman@sha256:"+"9"*64
                return obs
            def patch(body):
                fake.patch(body)
                if lost_reply: raise TimeoutError("fictional")
            ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old)
            with self.subTest(lost_reply=lost_reply),self.assertRaises(TemplateSubmissionUnconfirmed if lost_reply else RuntimeError):
                ctl.run("install",RECEIPT)
            self.assertTrue(seen)
            self.assertEqual(["patch"],fake.actions)

    def test_known_predecessor_to_target_transition_and_late_pretag_wake(self):
        for late_wake in (False,True):
            fake=Fake(installed=True)
            old=fake.model
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            original=fake.inspect()
            reads=0
            def inspect():
                nonlocal reads
                if "patch" in fake.actions:
                    reads+=1
                    if reads==1:
                        # Positive old desired/active release, the ordinary
                        # admitted predecessor during propagation.
                        return copy.deepcopy(original)
                    if late_wake and reads==3:
                        fake.app["properties"]["runningStatus"]="Running"
                return fake.inspect()
            ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old)
            if late_wake:
                with self.assertRaises(ReplicaObservationUnconfirmed):
                    ctl.run("install",RECEIPT)
                self.assertEqual(["patch","stop"],fake.actions)
                self.assertEqual("Stopped",fake.app["properties"]["runningStatus"])
                self.assertNotIn(RELEASE_TAG,fake.tag_values)
            else:
                self.assertTrue(ctl.run("install",RECEIPT)["verifiedStopped"])
                self.assertEqual(["patch","tags"],fake.actions)

    def test_late_wake_after_consumed_stop_never_repeats_or_writes_receipt(self):
        fake=Fake(installed=True,wakes=True)
        old=fake.model
        target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        post_stop=0
        def inspect():
            nonlocal post_stop
            if "stop" in fake.actions:
                post_stop+=1
                if post_stop==2:fake.app["properties"]["runningStatus"]="Running"
            return fake.inspect()
        ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,current_model=old)
        with self.assertRaises(RuntimeError):ctl.run("install",RECEIPT)
        self.assertEqual(["patch","stop"],fake.actions)
        self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_new_same_image_revision_after_first_stopped_read_is_competing_custody(self):
        fake=Fake(installed=True)
        old=fake.model
        target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        reads=0
        def inspect():
            nonlocal reads
            if "patch" in fake.actions:
                reads+=1
                if reads==2:
                    props=fake.app["properties"]
                    name=target.name+"--otherfixture"
                    props["latestRevisionName"]=name
                    props["latestReadyRevisionName"]=name
                    props["runningStatus"]="Running"
                    fake.revisions[0]["name"]=name
                    fake.revisions[0]["id"]=target.app_id+"/revisions/"+name
            return fake.inspect()
        ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,current_model=old)
        with self.assertRaises(RuntimeError):ctl.run("install",RECEIPT)
        self.assertEqual(["patch"],fake.actions)
        self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_partial_model_evidence_never_yields_acceptance_even_if_target_later_exact(self):
        fake=Fake(installed=True,wakes=True)
        old=fake.model
        target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        sampled=False
        def inspect():
            nonlocal sampled
            obs=fake.inspect()
            if "patch" in fake.actions and not sampled:
                sampled=True
                obs.revisions[0]["properties"].pop("template")
            return obs
        ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,current_model=old)
        with self.assertRaises(ReplicaObservationUnconfirmed):ctl.run("install",RECEIPT)
        self.assertTrue(sampled)
        self.assertEqual(["patch","stop"],fake.actions)
        self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_posttag_final_wake_or_case_alias_refuses_success_without_repeating_mutation(self):
        for fault in ("wake","alias"):
            fake=Fake(installed=True)
            old=fake.model
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            phases=[]
            def tags(receipt):
                fake.tags(receipt)
                if fault=="wake":
                    fake.app["properties"]["runningStatus"]="Running"
                else:
                    fake.tag_values["Intelliman-Hosted-Install-Run"]="1234/1"
            ctl=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,tags,
                           sleep=lambda _:None,current_model=old,report_phase=phases.append)
            with self.subTest(fault=fault),self.assertRaises(ValueError):
                ctl.run("install",RECEIPT)
            self.assertEqual(["patch","tags"],fake.actions)
            self.assertEqual("install-final-stopped-state-unconfirmed",phases[-1])

    def test_both_actual_main_lanes_wire_early_native_tag_and_point_custody(self):
        tree=ast.parse(Path(__file__).with_name("hosted_operator_install.py").read_text())
        entry=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=="main")
        calls=[node for node in ast.walk(entry) if isinstance(node,ast.Call)
               and isinstance(node.func,ast.Name) and node.func.id=="Controller"]
        self.assertEqual(2,len(calls))
        for call in calls:
            keywords={arg.arg:ast.unparse(arg.value) for arg in call.keywords}
            self.assertEqual("native.inspect",keywords.get("inspect_with_observations"))
            self.assertEqual("native.read_tags",keywords.get("read_tags"))

    def test_native_early_scoped_model_evidence_latches_before_later_get_or_malformed_row(self):
        for fault in ("desired-before-auth","active-before-environment","active-after-malformed-row"):
            fake=Fake(installed=True,wakes=True)
            old=fake.model
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            native=Native(target)
            reads=0
            def resource(path,api):
                nonlocal reads
                if path==native.tag_path:
                    reads+=1
                    return {"properties":{"tags":dict(fake.tag_values)}}
                if path==target.app_id:
                    app=copy.deepcopy(fake.app)
                    if reads==2 and fault=="desired-before-auth":
                        app["properties"]["template"]["containers"][0]["image"]="docker.io/niobiumnz/intelliman@sha256:"+"9"*64
                    return app
                if path==target.environment_id:
                    if reads==2 and fault=="active-before-environment":
                        raise OSError("fictional later environment GET")
                    return copy.deepcopy(fake.environment)
                self.fail("unexpected resource")
            def auth(_):
                if reads==2 and fault=="desired-before-auth": raise OSError("fictional later auth GET")
                return copy.deepcopy(fake.auth)
            def revisions(*_):
                rows=copy.deepcopy(fake.revisions)
                if reads==2 and fault.startswith("active-"):
                    rows[0]["properties"]["template"]["containers"][0]["image"]="docker.io/niobiumnz/intelliman@sha256:"+"9"*64
                    if fault=="active-after-malformed-row":
                        rows.insert(0,{"name":"not-scoped"})
                return rows
            phases=[]
            ctl=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old,inspect_with_observations=native.inspect,
                           read_tags=native.read_tags,report_phase=phases.append)
            with self.subTest(fault=fault),patch("hosted_operator_install.azure.read_resource",side_effect=resource),                  patch("hosted_operator_install.optional_auth",side_effect=auth),                  patch("hosted_operator_install.azure.get_list",side_effect=revisions),                  self.assertRaises(RuntimeError):
                ctl.run("install",RECEIPT)
            self.assertEqual(49,reads)
            self.assertEqual(["patch"],fake.actions)
            self.assertIn("install-release-custody-conflict-observed",phases)

    def test_foreign_paired_vendor_or_launch_identity_is_sticky_even_with_target_server_image(self):
        for fault in ("vendor-image","vendor-bootstrap","operator-launch"):
            fake=Fake(installed=True,wakes=True)
            old=fake.model
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            seen=False
            def inspect():
                nonlocal seen
                obs=fake.inspect()
                if "patch" in fake.actions and not seen:
                    seen=True
                    for t in (obs.app["properties"]["template"],obs.revisions[0]["properties"]["template"]):
                        if fault=="vendor-image":
                            t["containers"][1]["image"]="docker.io/fixture/vendor@sha256:"+"9"*64
                        elif fault=="vendor-bootstrap":
                            t["containers"][1]["args"][1]="fictional-different-bootstrap"
                        else:
                            t["containers"][0]["args"]=["fictional-different-launch"]
                return obs
            ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old)
            with self.subTest(fault=fault),self.assertRaises(RuntimeError):
                ctl.run("install",RECEIPT)
            self.assertTrue(seen)
            self.assertEqual(["patch"],fake.actions)

    def test_known_predecessor_release_on_other_active_revision_cannot_stop_later_target(self):
        for same_pair in (False,True):
            fake=Fake(installed=True,wakes=True)
            old=fake.model
            target=old if same_pair else replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            original=fake.inspect()
            sample=False
            def inspect():
                nonlocal sample
                if "patch" in fake.actions and not sample:
                    sample=True
                    obs=copy.deepcopy(original)
                    name=old.name+"--foreignprior"
                    obs.app["properties"]["latestRevisionName"]=name
                    obs.app["properties"]["latestReadyRevisionName"]=name
                    obs.revisions[0]["name"]=name
                    obs.revisions[0]["id"]=old.app_id+"/revisions/"+name
                    return obs
                return fake.inspect()
            ctl=Controller(target,BOOTSTRAP,not same_pair,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old)
            with self.subTest(same_pair=same_pair),self.assertRaises(RuntimeError):
                ctl.run("install",RECEIPT)
            self.assertTrue(sample)
            self.assertEqual(["patch"],fake.actions)

    def test_same_paired_release_config_only_transition_accepts_exact_old_revision_then_new_target(self):
        fake=Fake(installed=True)
        old=fake.model
        original=fake.inspect()
        sample=False
        def inspect():
            nonlocal sample
            if "patch" in fake.actions and not sample:
                sample=True
                return copy.deepcopy(original)
            return fake.inspect()
        ctl=Controller(old,BOOTSTRAP,False,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,current_model=old)
        result=ctl.run("install",RECEIPT)
        self.assertTrue(sample)
        self.assertTrue(result["verifiedStopped"])
        self.assertFalse(result["readerCatalogEnabled"])
        self.assertEqual(["patch","tags"],fake.actions)

    def test_first_fully_admitted_running_revision_binds_after_stop_even_at_same_image(self):
        fake=Fake(installed=True,wakes=True)
        old=fake.model
        target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        def stop():
            fake.stop()
            name=target.name+"--replaced-after-stop"
            fake.app["properties"]["latestRevisionName"]=name
            fake.app["properties"]["latestReadyRevisionName"]=name
            fake.revisions[0]["name"]=name
            fake.revisions[0]["id"]=target.app_id+"/revisions/"+name
        ctl=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,stop,fake.tags,
                       sleep=lambda _:None,current_model=old)
        with self.assertRaises(OwnershipConflictObserved):
            ctl.run("install",RECEIPT)
        self.assertEqual(["patch","stop"],fake.actions)
        self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_fresh_tag_point_before_each_initial_write_refuses_conflict_or_unavailable_read(self):
        for stage in ("legacy-auth","legacy-patch","established-patch"):
            for fault in ("conflict","unavailable"):
                fake=Fake(installed=stage=="established-patch")
                old=fake.model
                target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64) if stage=="established-patch" else old
                expected_point=2 if stage=="legacy-patch" else 1
                points=0
                def point(observe):
                    nonlocal points
                    points+=1
                    tags=dict(fake.tag_values)
                    if points==expected_point:
                        if fault=="unavailable":raise OSError("fictional tag point unavailable")
                        tags["Intelliman-Hosted-Install-Run"]="1234/1"
                    observe(tags)
                    return tags
                ctl=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                               sleep=lambda _:None,current_model=old if stage=="established-patch" else None,read_tags=point)
                with self.subTest(stage=stage,fault=fault),self.assertRaises((ValueError,OSError)):
                    ctl.run("install",RECEIPT)
                self.assertEqual(expected_point,points)
                self.assertEqual(["auth"] if stage=="legacy-patch" else [],fake.actions)

    def test_stopped_ingress_recheck_interruption_and_late_wake_use_same_containment_budget(self):
        for exception in (KeyboardInterrupt,SystemExit):
            fake=Fake(installed=True)
            old=fake.model
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            interrupted=False
            def phase(name):
                nonlocal interrupted
                if name=="install-ingress-stopped-recheck" and not interrupted:
                    interrupted=True
                    fake.app["properties"]["runningStatus"]="Running"
                    raise exception("fictional late interruption")
            ctl=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old,report_phase=phase)
            with self.subTest(exception=exception),self.assertRaises(ReplicaObservationUnconfirmed):
                ctl.run("install",RECEIPT)
            self.assertTrue(interrupted)
            self.assertEqual("Stopped",fake.app["properties"]["runningStatus"])
            self.assertEqual(["patch","stop"],fake.actions)
            self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_positive_scoped_foreign_component_survives_unrelated_malformed_fields(self):
        for variant in ("desired-third-with-malformed-vendor","active-third-with-malformed-count","desired-third-with-unknown-power"):
            fake=Fake(installed=True,wakes=True)
            old=fake.model
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            seen=False
            def inspect():
                nonlocal seen
                obs=fake.inspect()
                if "patch" in fake.actions and not seen:
                    seen=True
                    if variant.startswith("desired"):
                        prop=obs.app["properties"]
                        t=prop["template"]
                        t["containers"][0]["image"]="docker.io/niobiumnz/intelliman@sha256:"+"9"*64
                        if variant.endswith("malformed-vendor"): t["containers"][1]["args"]=False
                        else: prop["runningStatus"]=None
                    else:
                        prop=obs.revisions[0]["properties"]
                        prop["template"]["containers"][0]["image"]="docker.io/niobiumnz/intelliman@sha256:"+"9"*64
                        prop["replicas"]=None
                return obs
            ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old)
            with self.subTest(variant=variant),self.assertRaises(RuntimeError):
                ctl.run("install",RECEIPT)
            self.assertTrue(seen)
            self.assertEqual(["patch"],fake.actions)

    def test_preview_and_initial_install_reject_unmatched_legacy_predecessor_before_auth_write(self):
        for operation in ("preview","install"):
            fake=Fake()
            fake.revisions[0]["properties"]["template"]["containers"][1]["args"]=["fictional other predecessor"]
            with self.subTest(operation=operation),self.assertRaises(ValueError):
                fake.controller().run(operation,RECEIPT)
            self.assertEqual([],fake.actions)

    @staticmethod
    def changed_checked_binding(template, model):
        operator=next(row for row in template["containers"] if row["name"]=="operator")
        key=model.prefix+"LegacyLinksJson"
        operator["env"]=[row for row in operator["env"] if row["name"]!=key]
        operator["env"].append({"name":key,"value":'{"fictional-other-link":{}}'})

    def test_same_pair_positive_third_binding_never_stops_or_accepts_later_matching_target(self):
        for location in ("desired","active","both"):
            for wakes in (False,True):
                fake=Fake(installed=True,wakes=wakes)
                old=fake.model
                target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
                sampled=False
                def inspect():
                    nonlocal sampled
                    obs=fake.inspect()
                    if "patch" in fake.actions and not sampled:
                        sampled=True
                        if location in ("desired","both"):
                            self.changed_checked_binding(obs.app["properties"]["template"],target)
                        if location in ("active","both"):
                            self.changed_checked_binding(obs.revisions[0]["properties"]["template"],target)
                    return obs
                ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                               sleep=lambda _:None,current_model=old)
                with self.subTest(location=location,wakes=wakes),self.assertRaises(RuntimeError if wakes else OwnershipConflictObserved):
                    ctl.run("install",RECEIPT)
                self.assertTrue(sampled)
                self.assertEqual(["patch"],fake.actions)
                self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_native_positive_third_binding_before_later_get_failure_stays_conflict(self):
        fake=Fake(installed=True,wakes=True)
        old=fake.model
        target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        native=Native(target)
        reads=0
        def resource(path,api):
            nonlocal reads
            if path==native.tag_path:
                reads+=1
                return {"properties":{"tags":dict(fake.tag_values)}}
            if path==target.app_id:
                app=copy.deepcopy(fake.app)
                if reads==2:
                    self.changed_checked_binding(app["properties"]["template"],target)
                return app
            if path==target.environment_id:return copy.deepcopy(fake.environment)
            self.fail("unexpected resource")
        def auth(_):
            if reads==2:raise OSError("fictional later GET")
            return copy.deepcopy(fake.auth)
        ctl=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,current_model=old,inspect_with_observations=native.inspect,read_tags=native.read_tags)
        with patch("hosted_operator_install.azure.read_resource",side_effect=resource),              patch("hosted_operator_install.optional_auth",side_effect=auth),              patch("hosted_operator_install.azure.get_list",side_effect=lambda *_:copy.deepcopy(fake.revisions)),              self.assertRaises(RuntimeError):
            ctl.run("install",RECEIPT)
        self.assertEqual(49,reads)
        self.assertEqual(["patch"],fake.actions)

    def test_noop_exact_binding_must_match_second_prewrite_and_pretag_reads(self):
        for changed_read in (2,3):
            fake=Fake(installed=True)
            model=fake.model
            reads=0
            def inspect():
                nonlocal reads
                reads+=1
                obs=fake.inspect()
                if reads>=changed_read:
                    self.changed_checked_binding(obs.app["properties"]["template"],model)
                    self.changed_checked_binding(obs.revisions[0]["properties"]["template"],model)
                return obs
            ctl=Controller(model,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=model)
            with self.subTest(changed_read=changed_read),self.assertRaises(ValueError):
                ctl.run("install",RECEIPT)
            self.assertEqual([],fake.actions)

    def test_reconcile_tag_only_refuses_changed_exact_binding_before_recovery_receipt(self):
        fake=Fake(installed=True)
        old=fake.model
        target=replace(old,schema=COMMON,configured_stable_host=old.stable_host,
                       server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        projection=plan(fake.app,fake.auth,fake.revisions,fake.environment,fake.tag_values,
                        target,BOOTSTRAP,reader_catalog=True,current_model=old)
        fake.patch(projection.patch);fake.actions.clear();fake.model=target
        prior={RELEASE_TAG:"c"*40,RUN_TAG:"5678/1",VENDOR_TAG:"d"*64}
        fake.tag_values.update(prior)
        reads=0
        def inspect():
            nonlocal reads
            reads+=1
            obs=fake.inspect()
            if reads>=2:
                self.changed_checked_binding(obs.app["properties"]["template"],target)
                self.changed_checked_binding(obs.revisions[0]["properties"]["template"],target)
            return obs
        ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,expected_receipt=prior)
        with self.assertRaises(ValueError):ctl.reconcile(RECEIPT)
        self.assertEqual([],fake.actions)

    def test_incomplete_revision_pages_preserve_conflict_and_replica_evidence(self):
        for fault in ("competing-image", "replica", "malformed-sibling", "mixed-error"):
            fake = Fake(installed=True, wakes=True)
            target = replace(fake.model, server_image="docker.io/niobiumnz/intelliman@sha256:" + "e" * 64)
            native = Native(target)
            base = "https://management.azure.com" + target.app_id + "/revisions?api-version=2025-07-01"
            more = base + "&pageSize=2&skipToken=fictional"
            phases, requests = [], []

            def read(path, _version):
                if path == native.tag_path:
                    return {"properties": {"tags": dict(fake.tag_values)}}
                if path == target.app_id:
                    return copy.deepcopy(fake.app)
                self.assertEqual(target.environment_id, path)
                return copy.deepcopy(fake.environment)

            def get(*args):
                self.assertEqual(("rest", "--method", "get", "--url"), args[:-1])
                requests.append(args[-1])
                if args[-1] == more:
                    raise RuntimeError("second page unavailable")
                self.assertEqual(base, args[-1])
                rows = copy.deepcopy(fake.revisions)
                if len(requests) > 1:
                    return {"value": rows}
                if fault == "competing-image":
                    rows[0]["properties"]["template"]["containers"][0]["image"] = (
                        "docker.io/niobiumnz/intelliman@sha256:" + "8" * 64)
                else:
                    rows[0]["properties"]["replicas"] = 1
                    if fault == "mixed-error":
                        return {"value": rows, "error": {"code": "Incomplete"}}
                    if fault == "malformed-sibling":
                        rows.insert(0, None)
                return {"value": rows, "nextLink": more}

            ctl = Controller(target, BOOTSTRAP, True, fake.inspect, fake.auth_put, fake.patch, fake.stop, fake.tags,
                             sleep=lambda _: None, current_model=fake.model, report_phase=phases.append,
                             inspect_with_observations=native.inspect, read_tags=native.read_tags)
            competing = fault == "competing-image"
            with self.subTest(fault=fault), patch("hosted_operator_install.azure.read_resource", side_effect=read), \
                    patch("hosted_operator_install.optional_auth", return_value=fake.auth), \
                    patch("hosted_operator_install.azure.az", side_effect=get), \
                    self.assertRaises(RuntimeError if competing else ReplicaObserved):
                ctl.run("install", RECEIPT)
            self.assertEqual(0 if fault in ("malformed-sibling", "mixed-error") else 1, requests.count(more))
            self.assertGreater(requests.count(base), 1)
            self.assertEqual(competing, "install-release-custody-conflict-observed" in phases)
            self.assertEqual(["patch"] if competing else ["patch", "stop"], fake.actions)
            self.assertNotIn(RELEASE_TAG, fake.tag_values)

    def test_positive_replica_observed_before_later_native_failure_stays_positive_not_only_incomplete(self):
        for fault in ("environment-get","malformed-row","malformed-active-flag"):
            fake=Fake(installed=True,wakes=True)
            old=fake.model
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            native=Native(target)
            reads=0
            def resource(path,api):
                nonlocal reads
                if path==native.tag_path:
                    reads+=1
                    return {"properties":{"tags":dict(fake.tag_values)}}
                if path==target.app_id:return copy.deepcopy(fake.app)
                if path==target.environment_id:
                    if reads==2 and fault=="environment-get":raise OSError("fictional late read")
                    return copy.deepcopy(fake.environment)
                self.fail("unexpected resource")
            def revisions(*_):
                rows=copy.deepcopy(fake.revisions)
                if reads==2:
                    rows[0]["properties"]["replicas"]=1
                    if fault=="malformed-row":rows.insert(0,{"name":"bad"})
                    elif fault=="malformed-active-flag":rows[0]["properties"]["active"]=None
                return rows
            ctl=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old,inspect_with_observations=native.inspect,read_tags=native.read_tags)
            with self.subTest(fault=fault),patch("hosted_operator_install.azure.read_resource",side_effect=resource),                  patch("hosted_operator_install.optional_auth",side_effect=lambda _:copy.deepcopy(fake.auth)),                  patch("hosted_operator_install.azure.get_list",side_effect=revisions),                  self.assertRaises(ReplicaObserved):
                ctl.run("install",RECEIPT)
            self.assertEqual(["patch","stop"],fake.actions)
            self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_different_target_binding_cannot_be_asserted_on_immutable_predecessor_revision(self):
        fake=Fake(installed=True,wakes=True)
        old=fake.model
        target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        predecessor=fake.revisions[0]["name"]
        seen=False
        def inspect():
            nonlocal seen
            obs=fake.inspect()
            if "patch" in fake.actions and not seen:
                seen=True
                obs.app["properties"]["latestRevisionName"]=predecessor
                obs.app["properties"]["latestReadyRevisionName"]=predecessor
                obs.revisions[0]["name"]=predecessor
                obs.revisions[0]["id"]=target.app_id+"/revisions/"+predecessor
            return obs
        ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,current_model=old)
        with self.assertRaises(RuntimeError):ctl.run("install",RECEIPT)
        self.assertTrue(seen)
        self.assertEqual(["patch"],fake.actions)

    def test_changed_known_writable_template_probe_grace_scale_mount_or_container_never_stops_or_tags(self):
        mutations={
            "probe-period": lambda t:t["containers"][1]["probes"][0].update(periodSeconds=9),
            "probe-grace": lambda t:t["containers"][1]["probes"][0].update(terminationGracePeriodSeconds=0),
            "probe-delay": lambda t:t["containers"][1]["probes"][0].update(initialDelaySeconds=0),
            "template-grace": lambda t:t.update(terminationGracePeriodSeconds=30),
            "scale-cooldown": lambda t:t["scale"].update(cooldownPeriod=123),
            "scale-poll": lambda t:t["scale"].update(pollingInterval=12),
            "mount-options": lambda t:t["volumes"][0].update(mountOptions="cache=none"),
            "revision-suffix": lambda t:t.update(revisionSuffix="fictional-foreign"),
            "operator-probe": lambda t:t["containers"][0].update(probes=[{"type":"Startup","tcpSocket":{"port":8080},
                "timeoutSeconds":3,"periodSeconds":1,"initialDelaySeconds":1,"successThreshold":1,"failureThreshold":240}]),
            "container-count": lambda t:t["containers"].append({"name":"other","image":"docker.io/fixture/other@sha256:"+"9"*64}),
            "init-container": lambda t:t.update(initContainers=[{"name":"fictional-other"}]),
        }
        for label, mutate in mutations.items():
            fake=Fake(installed=True,wakes=True)
            old=fake.model
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            seen=False
            def inspect():
                nonlocal seen
                obs=fake.inspect()
                if "patch" in fake.actions and not seen:
                    seen=True
                    mutate(obs.app["properties"]["template"])
                    mutate(obs.revisions[0]["properties"]["template"])
                return obs
            ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old)
            with self.subTest(label=label),self.assertRaises(RuntimeError):
                ctl.run("install",RECEIPT)
            self.assertTrue(seen)
            self.assertEqual(["patch"],fake.actions)

    def test_documented_default_readback_equivalence_and_nested_merge_preserve_exact_existing_nondefault_scale(self):
        fake=Fake(installed=True)
        old=fake.model
        target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        for t in (fake.app["properties"]["template"],fake.revisions[0]["properties"]["template"]):
            t["scale"].update(cooldownPeriod=123,pollingInterval=17)
            t["volumes"][0]["mountOptions"]="cache=none"
        def patch(body):
            fake.patch(body)
            for t in (fake.app["properties"]["template"],fake.revisions[0]["properties"]["template"]):
                t["revisionSuffix"]=""
                t["initContainers"]=None
                t["serviceBinds"]=[]
                t["containers"][0]["probes"]=[]
                t["containers"][0]["resources"]["ephemeralStorage"]="8Gi"
                for probe in t["containers"][1]["probes"]:
                    probe["successThreshold"]=1
                    probe["tcpSocket"]["host"]=""
                    probe["httpGet"]=None
                    probe.pop("timeoutSeconds")
        ctl=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,patch,fake.stop,fake.tags,
                       sleep=lambda _:None,current_model=old)
        self.assertTrue(ctl.run("install",RECEIPT)["verifiedStopped"])
        self.assertEqual(["patch","tags"],fake.actions)
        t=fake.app["properties"]["template"]
        self.assertEqual(123,t["scale"]["cooldownPeriod"])
        self.assertEqual(17,t["scale"]["pollingInterval"])
        self.assertEqual("cache=none",t["volumes"][0]["mountOptions"])

    def test_unknown_prior_versioned_property_refuses_preview_and_install_before_any_write(self):
        for operation in ("preview","install"):
            fake=Fake(installed=True)
            old=fake.model
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            for t in (fake.app["properties"]["template"],fake.revisions[0]["properties"]["template"]):
                t["scale"]["unknownWritableOrProviderField"]=None
            ctl=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old)
            with self.subTest(operation=operation),self.assertRaises(ValueError):ctl.run(operation,RECEIPT)
            self.assertEqual([],fake.actions)

    def test_same_pair_projected_new_target_invalid_native_auth_sample_never_recovers_acceptance(self):
        for state in ("Running","Stopped","Progressing"):
            fake=Fake(installed=True,wakes=state=="Running")
            old=fake.model
            sampled=False
            def inspect():
                nonlocal sampled
                obs=fake.inspect()
                if "patch" in fake.actions and not sampled:
                    sampled=True
                    obs.auth["properties"]["platform"]["enabled"]=False
                    obs.app["properties"]["runningStatus"]=state
                    if state=="Progressing":obs.app["properties"]["provisioningState"]="InProgress"
                return obs
            # Same image+launch pair, actual projected new reader configuration.
            ctl=Controller(old,BOOTSTRAP,False,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old)
            with self.subTest(state=state),self.assertRaises(ReplicaObservationUnconfirmed):
                ctl.run("install",RECEIPT)
            self.assertTrue(sampled)
            self.assertEqual(["patch","stop"] if state=="Running" else ["patch"],fake.actions)
            self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_exact_projected_inprogress_allows_only_normal_power_not_other_invalid_native_metadata(self):
        for fault in (None,"missing-secret-ref","dapr-enabled","different-workload","readonly-conflict","failed-provision"):
            fake=Fake(installed=True)
            model=fake.model
            seen=False
            def inspect():
                nonlocal seen
                obs=fake.inspect()
                if "patch" in fake.actions and not seen:
                    seen=True
                    props=obs.app["properties"]
                    props["runningStatus"]="Progressing"
                    props["provisioningState"]="InProgress"
                    if fault=="missing-secret-ref":
                        props["configuration"]["secrets"]=[row for row in props["configuration"]["secrets"]
                                                         if row["name"]!="onboarding-entra-client"]
                    elif fault=="dapr-enabled":
                        props["configuration"]["dapr"]={"enabled":True}
                    elif fault=="different-workload":
                        props["workloadProfileName"]="fictional-other"
                    elif fault=="readonly-conflict":
                        props["template"]["containers"][0]["resources"]["ephemeralStorage"]="8Gi"
                        obs.revisions[0]["properties"]["template"]["containers"][0]["resources"]["ephemeralStorage"]="4Gi"
                    elif fault=="failed-provision":
                        props["provisioningState"]="Failed"
                return obs
            ctl=Controller(model,BOOTSTRAP,False,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=model)
            with self.subTest(fault=fault):
                if fault is None:
                    self.assertTrue(ctl.run("install",RECEIPT)["verifiedStopped"])
                    self.assertEqual(["patch","tags"],fake.actions)
                else:
                    with self.assertRaises(ReplicaObservationUnconfirmed):ctl.run("install",RECEIPT)
                    self.assertEqual(["patch"],fake.actions)
            self.assertTrue(seen)

    def test_coherent_other_supported_canonical_host_is_sticky_but_ingress_only_drift_is_not_a_new_binding(self):
        for coherent in (False,True):
            fake=Fake(installed=True,wakes=True)
            old=fake.model
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            seen=False
            def inspect():
                nonlocal seen
                obs=fake.inspect()
                if "patch" in fake.actions and not seen:
                    seen=True
                    ingress=obs.app["properties"]["configuration"]["ingress"]
                    ingress["customDomains"]=[{"name":target.stable_host,"bindingType":"SniEnabled",
                           "certificateId":target.environment_id+"/managedCertificates/fixture"}]
                    if coherent:
                        for t in (obs.app["properties"]["template"],obs.revisions[0]["properties"]["template"]):
                            op=next(c for c in t["containers"] if c["name"]=="operator")
                            for entry in op["env"]:
                                if entry["name"]=="AllowedHosts":entry["value"]=allowed_hosts(target.stable_host)
                                elif entry["name"]==target.prefix+"HostedAccess__Host":entry["value"]=target.stable_host
                        obs.auth["properties"]["login"]["allowedExternalRedirectUrls"]=["https://"+target.stable_host]
                return obs
            ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old)
            with self.subTest(coherent=coherent),self.assertRaises(RuntimeError if coherent else ReplicaObservationUnconfirmed):
                ctl.run("install",RECEIPT)
            self.assertTrue(seen)
            self.assertEqual(["patch"] if coherent else ["patch","stop"],fake.actions)
            self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_partial_positive_writable_component_conflicts_never_allow_later_stop(self):
        mutations={
            "init":lambda t:t.update(initContainers=[{"name":"fictional-init"}]),
            "services":lambda t:t.update(serviceBinds=[{"name":"fictional-service"}]),
            "rules":lambda t:t["scale"].update(rules=[{"name":"fictional-rule"}]),
            "volume-type":lambda t:t["volumes"][0].update(storageType="EmptyDir"),
            "volume-secret":lambda t:t["volumes"][0].update(secrets=[{"secretRef":"fictional"}]),
            "probe-period":lambda t:t["containers"][1]["probes"][0].update(periodSeconds=9,timeoutSeconds=False),
            "scale-cooldown":lambda t:t["scale"].update(cooldownPeriod=123,pollingInterval=False),
            "mount-path":lambda t:t["containers"][1]["volumeMounts"][0].update(mountPath="/fictional"),
            "container-cpu":lambda t:t["containers"][0]["resources"].update(cpu=3.0),
        }
        for label,mutate in mutations.items():
            for where in ("desired","active"):
                fake=Fake(installed=True,wakes=True)
                target=replace(fake.model,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
                seen=False
                def inspect():
                    nonlocal seen
                    obs=fake.inspect()
                    if "patch" in fake.actions and not seen:
                        seen=True
                        t=(obs.app["properties"]["template"] if where=="desired"
                           else obs.revisions[0]["properties"]["template"])
                        mutate(t)
                        t["containers"][0]["resources"].pop("memory")
                    return obs
                ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                               sleep=lambda _:None,current_model=fake.model)
                with self.subTest(label=label,where=where),self.assertRaises(RuntimeError):
                    ctl.run("install",RECEIPT)
                self.assertTrue(seen)
                self.assertEqual(["patch"],fake.actions)
                self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_partial_image_launch_binding_and_active_revision_must_fit_one_exact_cohort(self):
        for fault in ("prior-image-target-binding","target-image-prior-binding",
                      "new-revision-prior-only-binding","prior-revision-target-only-binding"):
            fake=Fake(installed=True,wakes=True)
            same_pair=fault.endswith("only-binding")
            target=fake.model if same_pair else replace(fake.model,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            prior_revision=fake.revisions[0]["name"]
            seen=False
            def inspect():
                nonlocal seen
                obs=fake.inspect()
                if "patch" in fake.actions and not seen:
                    seen=True
                    t=(obs.revisions[0]["properties"]["template"] if same_pair
                       else obs.app["properties"]["template"])
                    op=t["containers"][0]
                    if fault=="prior-image-target-binding":
                        op["image"]=fake.model.server_image
                    if fault in ("target-image-prior-binding","new-revision-prior-only-binding"):
                        for entry in op["env"]:
                            if entry["name"].endswith("RoutingDrafts__ReaderCatalogEnabled"):
                                entry["value"]="true"
                    if fault=="prior-revision-target-only-binding":
                        obs.revisions[0]["name"]=prior_revision
                        obs.revisions[0]["id"]=target.app_id+"/revisions/"+prior_revision
                    op["resources"].pop("memory")
                return obs
            ctl=Controller(target,BOOTSTRAP,False,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=fake.model)
            with self.subTest(fault=fault),self.assertRaises(RuntimeError):ctl.run("install",RECEIPT)
            self.assertTrue(seen)
            self.assertEqual(["patch"],fake.actions)
            self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_missing_environment_binding_is_incomplete_not_positive_competing_value(self):
        for fault in ("plain-missing","plain-null","secret-reference-missing"):
            fake=Fake(installed=True,wakes=True)
            target=replace(fake.model,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            seen=False
            def inspect():
                nonlocal seen
                obs=fake.inspect()
                if "patch" in fake.actions and not seen:
                    seen=True
                    op=obs.app["properties"]["template"]["containers"][0]
                    for entry in op["env"]:
                        if entry["name"]=="AllowedHosts":
                            if fault=="plain-missing":entry.pop("value")
                            elif fault=="plain-null":entry["value"]=None
                        if fault=="secret-reference-missing" and entry["name"].endswith("OperatorKey"):
                            entry.pop("secretRef")
                return obs
            ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=fake.model)
            with self.subTest(fault=fault),self.assertRaises(ReplicaObservationUnconfirmed):
                ctl.run("install",RECEIPT)
            self.assertTrue(seen)
            self.assertEqual(["patch","stop"],fake.actions)
            self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_missing_or_null_whole_required_arrays_are_not_explicit_empty_graphs(self):
        for field in ("operator-env","vendor-env","vendor-mounts","vendor-probes","volumes","containers"):
            for where in ("desired","active"):
                for fault in ("missing","null","empty"):
                    fake=Fake(installed=True,wakes=True)
                    target=replace(fake.model,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
                    seen=False
                    def inspect():
                        nonlocal seen
                        obs=fake.inspect()
                        if "patch" in fake.actions and not seen:
                            seen=True
                            t=(obs.app["properties"]["template"] if where=="desired"
                               else obs.revisions[0]["properties"]["template"])
                            if field=="operator-env":owner,key=t["containers"][0],"env"
                            elif field=="vendor-env":owner,key=t["containers"][1],"env"
                            elif field=="vendor-mounts":owner,key=t["containers"][1],"volumeMounts"
                            elif field=="vendor-probes":owner,key=t["containers"][1],"probes"
                            else:owner,key=t,field
                            self.assertTrue(owner[key],field)
                            if fault=="missing":owner.pop(key)
                            elif fault=="null":owner[key]=None
                            else:owner[key]=[]
                        return obs
                    ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                                   sleep=lambda _:None,current_model=fake.model)
                    missing=fault in ("missing","null")
                    with self.subTest(field=field,where=where,fault=fault),                            self.assertRaises(ReplicaObservationUnconfirmed if missing else RuntimeError):
                        ctl.run("install",RECEIPT)
                    self.assertTrue(seen)
                    self.assertEqual(["patch","stop"] if missing else ["patch"],fake.actions)
                    self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_inferred_nullable_scalar_default_is_not_positive_explicit_different_value(self):
        for field,default in (("template-grace",30),("vendor-probe-period",10)):
            for where in ("desired","active"):
                for fault in ("missing","null","explicit"):
                    fake=Fake(installed=True,wakes=True)
                    target=replace(fake.model,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
                    seen=False
                    def inspect():
                        nonlocal seen
                        obs=fake.inspect()
                        if "patch" in fake.actions and not seen:
                            seen=True
                            t=(obs.app["properties"]["template"] if where=="desired"
                               else obs.revisions[0]["properties"]["template"])
                            owner,key=(t,"terminationGracePeriodSeconds") if field=="template-grace" else (
                                t["containers"][1]["probes"][0],"periodSeconds")
                            self.assertNotEqual(default,owner[key])
                            if fault=="missing":owner.pop(key)
                            elif fault=="null":owner[key]=None
                            else:owner[key]=default
                        return obs
                    ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                                   sleep=lambda _:None,current_model=fake.model)
                    missing=fault!="explicit"
                    with self.subTest(field=field,where=where,fault=fault),                            self.assertRaises(ReplicaObservationUnconfirmed if missing else RuntimeError):
                        ctl.run("install",RECEIPT)
                    self.assertTrue(seen)
                    self.assertEqual(["patch","stop"] if missing else ["patch"],fake.actions)

    def test_nested_prior_http_headers_missing_or_null_remain_incomplete_not_explicit_empty(self):
        for fault in ("missing","null","empty"):
            fake=Fake(installed=True,wakes=True)
            old=fake.model
            probe={"type":"Liveness","httpGet":{"port":8080,"path":"/fixture",
                    "httpHeaders":[{"name":"x-fixture","value":"invented"}]}}
            fake.app["properties"]["template"]["containers"][0]["probes"]=[probe]
            fake.revisions[0]["properties"]["template"]=copy.deepcopy(fake.app["properties"]["template"])
            previous=fake.inspect()
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            sampled=False
            def inspect():
                nonlocal sampled
                obs=fake.inspect()
                if "patch" in fake.actions and not sampled:
                    sampled=True
                    # During propagation the known actual prior revision
                    # may still be active. Compare its own exact cohort.
                    obs.revisions[:]=copy.deepcopy(previous.revisions)
                    get=obs.revisions[0]["properties"]["template"]["containers"][0]["probes"][0]["httpGet"]
                    if fault=="missing":get.pop("httpHeaders")
                    elif fault=="null":get["httpHeaders"]=None
                    else:get["httpHeaders"]=[]
                return obs
            ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old)
            with self.subTest(fault=fault),self.assertRaises(ReplicaObservationUnconfirmed if fault!="empty" else RuntimeError):
                ctl.run("install",RECEIPT)
            self.assertTrue(sampled)
            self.assertEqual(["patch"] if fault=="empty" else ["patch","stop"],fake.actions)

    def test_positive_exact_app_scope_coordinates_stay_competing_but_missing_or_wrong_id_are_unknown(self):
        positive_faults=("environment","identity-client","region","name","identity-kind","identity-resource","environment-with-malformed-sibling")
        incomplete_faults=("missing-environment","malformed-environment","control-in-environment","space-in-resource-group",
                           "missing-identity","malformed-client","control-in-identity-id","malformed-identity-type",
                           "malformed-app-name","confusable-app-name","malformed-region","confusable-app-region","control-app-region","control-identity-type","wrong-app-id","confusable-app-id")
        for fault in (*positive_faults,*incomplete_faults):
            fake=Fake(installed=True,wakes=True)
            target=replace(fake.model,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            seen=False
            def inspect():
                nonlocal seen
                obs=fake.inspect()
                if "patch" in fake.actions and not seen:
                    seen=True
                    app=obs.app
                    props=app["properties"]
                    if fault.startswith("environment"):props["environmentId"]=target.environment_id+"-different"
                    elif fault=="identity-client":app["identity"]["userAssignedIdentities"][target.identity_id]["clientId"]="11111111-1111-4111-8111-111111111111"
                    elif fault=="region":app["location"]="East US"
                    elif fault=="name":app["name"]="fictional-other"
                    elif fault=="identity-kind":app["identity"]["type"]="SystemAssigned"
                    elif fault=="identity-resource":
                        row=app["identity"]["userAssignedIdentities"].pop(target.identity_id)
                        app["identity"]["userAssignedIdentities"][target.identity_id+"-different"]=row
                    elif fault=="missing-environment":props.pop("environmentId")
                    elif fault=="malformed-environment":props["environmentId"]="not-an-arm-resource-id"
                    elif fault=="control-in-environment":props["environmentId"]=target.environment_id+"\n"
                    elif fault=="space-in-resource-group":
                        parts=target.environment_id.split("/")
                        parts[4]+=" invalid"
                        props["environmentId"]="/".join(parts)
                    elif fault=="missing-identity":app.pop("identity")
                    elif fault=="malformed-client":app["identity"]["userAssignedIdentities"][target.identity_id]["clientId"]="invalid"
                    elif fault=="control-in-identity-id":
                        row=app["identity"]["userAssignedIdentities"].pop(target.identity_id)
                        app["identity"]["userAssignedIdentities"][target.identity_id+"\n"]=row
                    elif fault=="malformed-identity-type":app["identity"]["type"]="SystemAssigned,SystemAssigned"
                    elif fault=="malformed-app-name":app["name"]="fictional-other-"
                    elif fault=="confusable-app-name":app["name"]=target.name.replace("test","teſt")
                    elif fault=="malformed-region":app["location"]="???"
                    elif fault=="confusable-app-region":app["location"]="Weſt US 2"
                    elif fault=="control-app-region":app["location"]="West US 2\n"
                    elif fault=="control-identity-type":app["identity"]["type"]="SystemAssigned\n"
                    elif fault in ("wrong-app-id","confusable-app-id"):
                        app["id"]=(target.app_id+"-different" if fault=="wrong-app-id"
                                  else target.app_id.replace("/subscriptions/","/ſubscriptions/"))
                        app["location"]="East US"
                    if fault=="environment-with-malformed-sibling":app["identity"]=None
                return obs
            ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=fake.model)
            positive=fault in positive_faults
            with self.subTest(fault=fault),self.assertRaises(RuntimeError if positive else ReplicaObservationUnconfirmed):
                ctl.run("install",RECEIPT)
            self.assertTrue(seen)
            self.assertEqual(["patch"] if positive else ["patch","stop"],fake.actions)
            self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_positive_resource_coordinate_requires_well_formed_native_path_and_segments(self):
        model=Fake().model
        for value,provider,kind in ((model.environment_id,"microsoft.app","managedenvironments"),
                                    (model.identity_id,"microsoft.managedidentity","userassignedidentities")):
            self.assertTrue(typed_resource_coordinate(value,provider,kind))
            self.assertTrue(typed_resource_coordinate(value.upper(),provider,kind))
            self.assertTrue(typed_resource_coordinate(value+"-different",provider,kind))
            segments=value.split("/")
            for group in ("other group","other\n","other.","", "a"*91, "other/extra"):
                invalid=segments[:];invalid[4]=group
                self.assertFalse(typed_resource_coordinate("/".join(invalid),provider,kind))
            for bad in (value+"\n",value+" ",value.replace("/subscriptions/","/ſubscriptions/"),
                        value.replace(segments[2],"not-a-guid"),value+"/extra",value+"/"):
                self.assertFalse(typed_resource_coordinate(bad,provider,kind))
            # Microsoft ARM permits Unicode letters/digits in resource groups.
            unicode_group=segments[:];unicode_group[4]="fixture-组1"
            self.assertTrue(typed_resource_coordinate("/".join(unicode_group),provider,kind))

    def test_native_positive_exact_app_scope_survives_later_failed_auth_read(self):
        fake=Fake(installed=True,wakes=True)
        target=replace(fake.model,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        native=Native(target)
        reads=0
        def resource(path,api):
            nonlocal reads
            if path==native.tag_path:
                reads+=1
                return {"properties":{"tags":dict(fake.tag_values)}}
            if path==target.app_id:
                app=copy.deepcopy(fake.app)
                if reads==2:app["properties"]["environmentId"]=target.environment_id+"-different"
                return app
            if path==target.environment_id:return copy.deepcopy(fake.environment)
            self.fail("unexpected scope read")
        def auth(_):
            if reads==2:raise OSError("fictional later auth read")
            return copy.deepcopy(fake.auth)
        phases=[]
        ctl=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,current_model=fake.model,inspect_with_observations=native.inspect,
                       read_tags=native.read_tags,report_phase=phases.append)
        with patch("hosted_operator_install.azure.read_resource",side_effect=resource),                patch("hosted_operator_install.optional_auth",side_effect=auth),                patch("hosted_operator_install.azure.get_list",side_effect=lambda *_:copy.deepcopy(fake.revisions)),                self.assertRaises(RuntimeError):ctl.run("install",RECEIPT)
        self.assertEqual(["patch"],fake.actions)
        self.assertIn("install-release-custody-conflict-observed",phases)

    def test_absent_required_launch_half_is_incomplete_but_explicit_other_launch_is_positive(self):
        for field in ("command","args"):
            for fault in ("missing","null","empty","different"):
                for malformed_sibling in (False,True):
                    fake=Fake(installed=True,wakes=True)
                    target=replace(fake.model,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
                    seen=False
                    def inspect():
                        nonlocal seen
                        obs=fake.inspect()
                        if "patch" in fake.actions and not seen:
                            seen=True
                            template=obs.app["properties"]["template"]
                            vendor=template["containers"][1]
                            if fault=="missing":vendor.pop(field)
                            elif fault=="null":vendor[field]=None
                            elif fault=="empty":vendor[field]=[]
                            else:vendor[field]=["fictional-other-launch"]
                            if malformed_sibling:template["containers"][0]["resources"].pop("memory")
                        return obs
                    ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                                   sleep=lambda _:None,current_model=fake.model)
                    missing=fault in ("missing","null")
                    with self.subTest(field=field,fault=fault,malformed_sibling=malformed_sibling),                            self.assertRaises(ReplicaObservationUnconfirmed if missing else RuntimeError):
                        ctl.run("install",RECEIPT)
                    self.assertTrue(seen)
                    self.assertEqual(["patch","stop"] if missing else ["patch"],fake.actions)
                    self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_different_scoped_active_revision_after_target_admission_latches_without_template(self):
        fake=Fake(installed=True)
        target=replace(fake.model,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        pretag=seen=False
        def phase(name):
            nonlocal pretag
            if name=="install-receipt-prewrite-recheck":pretag=True
        def inspect():
            nonlocal seen
            if pretag and not seen:
                seen=True
                fake.app["properties"]["runningStatus"]="Running"
                obs=fake.inspect()
                row=obs.revisions[0]
                row["name"]=target.name+"--fictional-different"
                row["id"]=target.app_id+"/revisions/"+row["name"]
                row["properties"].pop("template")
                return obs
            return fake.inspect()
        ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,current_model=fake.model,report_phase=phase)
        with self.assertRaises(RuntimeError):ctl.run("install",RECEIPT)
        self.assertTrue(seen)
        self.assertEqual(["patch"],fake.actions)
        self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_partial_known_compatible_fields_but_missing_sibling_can_contain_without_receipt(self):
        fake=Fake(installed=True,wakes=True)
        target=replace(fake.model,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        seen=False
        def inspect():
            nonlocal seen
            obs=fake.inspect()
            if "patch" in fake.actions and not seen:
                seen=True
                obs.app["properties"]["template"]["containers"][0]["resources"].pop("memory")
            return obs
        ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,current_model=fake.model)
        with self.assertRaises(ReplicaObservationUnconfirmed):
            ctl.run("install",RECEIPT)
        self.assertTrue(seen)
        self.assertEqual(["patch","stop"],fake.actions)

    def test_native_partial_positive_topology_before_later_failed_get_remains_conflict(self):
        for where in ("desired","active"):
            fake=Fake(installed=True,wakes=True)
            target=replace(fake.model,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            native=Native(target)
            reads=0
            def corrupt(template):
                template.update(serviceBinds=[{"name":"fictional-service"}])
                template["containers"][0]["resources"].pop("memory")
            def resource(path,api):
                nonlocal reads
                if path==native.tag_path:
                    reads+=1
                    return {"properties":{"tags":dict(fake.tag_values)}}
                if path==target.app_id:
                    app=copy.deepcopy(fake.app)
                    if reads==2 and where=="desired":corrupt(app["properties"]["template"])
                    return app
                if path==target.environment_id:
                    if reads==2 and where=="active":raise OSError("fictional later environment GET")
                    return copy.deepcopy(fake.environment)
                self.fail("unexpected resource")
            def auth(_):
                if reads==2 and where=="desired":raise OSError("fictional later auth GET")
                return copy.deepcopy(fake.auth)
            def revisions(*_):
                rows=copy.deepcopy(fake.revisions)
                if reads==2 and where=="active":corrupt(rows[0]["properties"]["template"])
                return rows
            phases=[]
            ctl=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=fake.model,inspect_with_observations=native.inspect,
                           read_tags=native.read_tags,report_phase=phases.append)
            with self.subTest(where=where),patch("hosted_operator_install.azure.read_resource",side_effect=resource),                    patch("hosted_operator_install.optional_auth",side_effect=auth),                    patch("hosted_operator_install.azure.get_list",side_effect=revisions),self.assertRaises(RuntimeError):
                ctl.run("install",RECEIPT)
            self.assertEqual(["patch"],fake.actions)
            self.assertIn("install-release-custody-conflict-observed",phases)

    def test_legacy_auth_readiness_refuses_any_observed_nonauth_context_drift(self):
        for fault in ("ingress","dapr","mode","secret","workload","provisioning","env-id","env-region","env-domain"):
            fake=Fake()
            positive=False
            def inspect():
                nonlocal positive
                obs=fake.inspect()
                if "auth" in fake.actions and "patch" not in fake.actions and not positive:
                    positive=True
                    obs.auth["properties"]["platform"]["enabled"]=False
                    props=obs.app["properties"]
                    config=props["configuration"]
                    if fault=="ingress":config["ingress"]=upgrade()[1]["properties"]["configuration"]["ingress"]
                    elif fault=="dapr":config["dapr"]={"enabled":True}
                    elif fault=="mode":config["activeRevisionsMode"]="Multiple"
                    elif fault=="secret":config["secrets"]=[r for r in config["secrets"] if r["name"]!="onboarding-entra-client"]
                    elif fault=="workload":props["workloadProfileName"]="Dedicated"
                    elif fault=="provisioning":props["provisioningState"]="InProgress"
                    elif fault=="env-id":obs.environment["id"]="/fictional/environment"
                    elif fault=="env-region":obs.environment["location"]="East US"
                    elif fault=="env-domain":obs.environment["properties"]["defaultDomain"]="other.westus2.azurecontainerapps.io"
                return obs
            ctl=Controller(fake.model,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None)
            with self.subTest(fault=fault),self.assertRaises(ValueError):ctl.run("install",RECEIPT)
            self.assertTrue(positive)
            self.assertEqual(["auth"],fake.actions)
            self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_native_pending_auth_rejects_observed_ingress_before_later_auth_read(self):
        fake=Fake()
        native=Native(fake.model)
        auth_reads=0
        def resource(path,api):
            if path==native.tag_path:return {"properties":{"tags":dict(fake.tag_values)}}
            if path==fake.model.app_id:
                app=copy.deepcopy(fake.app)
                app["properties"]["configuration"]["ingress"]=upgrade()[1]["properties"]["configuration"]["ingress"]
                return app
            self.fail("unexpected later scope read")
        def auth(_):
            nonlocal auth_reads
            auth_reads+=1
            raise OSError("fictional later auth GET")
        ctl=Controller(fake.model,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,inspect_with_observations=native.inspect,read_tags=native.read_tags)
        with patch("hosted_operator_install.azure.read_resource",side_effect=resource),                patch("hosted_operator_install.optional_auth",side_effect=auth),self.assertRaises(ValueError):
            ctl.run("install",RECEIPT)
        self.assertEqual(0,auth_reads)
        self.assertEqual(["auth"],fake.actions)

    def test_environment_custody_conflict_after_patch_is_sticky_for_running_or_stopped_target(self):
        for fault in ("id","region","domain","id-with-malformed-sibling"):
            for wakes in (True,False):
                fake=Fake(installed=True,wakes=wakes)
                target=replace(fake.model,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
                seen=False
                def inspect():
                    nonlocal seen
                    obs=fake.inspect()
                    if "patch" in fake.actions and not seen:
                        seen=True
                        if fault.startswith("id"):obs.environment["id"]=target.environment_id+"-different"
                        elif fault=="region":obs.environment["location"]="East US"
                        elif fault=="domain":obs.environment["properties"]["defaultDomain"]="other.westus2.azurecontainerapps.io"
                        if fault=="id-with-malformed-sibling":obs.environment["properties"]=None
                    return obs
                ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                               sleep=lambda _:None,current_model=fake.model)
                with self.subTest(fault=fault,wakes=wakes),self.assertRaises(RuntimeError):ctl.run("install",RECEIPT)
                self.assertTrue(seen)
                self.assertEqual(["patch"],fake.actions)
                self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_malformed_returned_managed_environment_coordinates_never_admit_or_latch_positive_foreign(self):
        faults=("id-confusable","id-control","id-malformed","region-confusable","region-control",
                "region-malformed","region-nondocumented-space","domain-malformed","domain-control",
                "domain-confusable","domain-invalid-dns")
        for fault in faults:
            fake=Fake(installed=True,wakes=True)
            target=replace(fake.model,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            sampled=False
            def inspect():
                nonlocal sampled
                obs=fake.inspect()
                if "patch" in fake.actions and not sampled:
                    sampled=True
                    env=obs.environment
                    if fault=="id-confusable":env["id"]=target.environment_id.replace("/subscriptions/","/ſubscriptions/")
                    elif fault=="id-control":env["id"]=target.environment_id+"\n"
                    elif fault=="id-malformed":env["id"]="/fictional/environment"
                    elif fault=="region-confusable":env["location"]="Weſt US 2"
                    elif fault=="region-control":env["location"]="West US 2\n"
                    elif fault=="region-malformed":env["location"]="???"
                    elif fault=="region-nondocumented-space":env["location"]="West  US 2"
                    elif fault=="domain-malformed":env["properties"]["defaultDomain"]="not-a-native-domain"
                    elif fault=="domain-control":env["properties"]["defaultDomain"]="fixture.westus2.azurecontainerapps.io\n"
                    elif fault=="domain-confusable":env["properties"]["defaultDomain"]="fixture.weſtus2.azurecontainerapps.io"
                    elif fault=="domain-invalid-dns":env["properties"]["defaultDomain"]="-fixture.westus2.azurecontainerapps.io"
                return obs
            ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=fake.model)
            with self.subTest(fault=fault),self.assertRaises(ReplicaObservationUnconfirmed):ctl.run("install",RECEIPT)
            self.assertTrue(sampled)
            self.assertEqual(["patch","stop"],fake.actions)
            self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_missing_environment_coordinates_are_incomplete_not_positive_foreign_custody(self):
        fake=Fake(installed=True,wakes=True)
        target=replace(fake.model,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        sampled=False
        def inspect():
            nonlocal sampled
            obs=fake.inspect()
            if "patch" in fake.actions and not sampled:
                sampled=True
                obs.environment["properties"].pop("defaultDomain")
            return obs
        ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,current_model=fake.model)
        with self.assertRaises(ReplicaObservationUnconfirmed):ctl.run("install",RECEIPT)
        self.assertTrue(sampled)
        self.assertEqual(["patch","stop"],fake.actions)

    def test_late_pretag_environment_conflict_never_permits_containment_or_receipt(self):
        fake=Fake(installed=True)
        target=replace(fake.model,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        pretag=sampled=False
        def phase(name):
            nonlocal pretag
            if name=="install-receipt-prewrite-recheck":pretag=True
        def inspect():
            nonlocal sampled
            if pretag and not sampled:
                sampled=True
                fake.app["properties"]["runningStatus"]="Running"
                obs=fake.inspect()
                obs.environment["properties"]["defaultDomain"]="other.westus2.azurecontainerapps.io"
                return obs
            return fake.inspect()
        ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,current_model=fake.model,report_phase=phase)
        with self.assertRaises(RuntimeError):ctl.run("install",RECEIPT)
        self.assertTrue(sampled)
        self.assertEqual(["patch"],fake.actions)
        self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_final_environment_refusal_does_not_repeat_tag_or_open_new_power_lane(self):
        fake=Fake(installed=True)
        target=replace(fake.model,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        def inspect():
            obs=fake.inspect()
            if "tags" in fake.actions:
                obs.environment["location"]="East US"
            return obs
        ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,current_model=fake.model)
        with self.assertRaises(ValueError):ctl.run("install",RECEIPT)
        self.assertEqual(["patch","tags"],fake.actions)

    def test_noop_and_recovery_scope_require_same_environment_on_prewrite_and_final_reads(self):
        for mode in ("noop","reconcile"):
            for boundary in ("prewrite","final"):
                fake=Fake(installed=True)
                model=fake.model if mode=="noop" else replace(fake.model,schema=COMMON,configured_stable_host=fake.model.stable_host)
                if mode=="reconcile":
                    # Use the established common fixture assembled by the same
                    # checked migration planner, not a fabricated native state.
                    old=fake.model
                    result=plan(fake.app,fake.auth,fake.revisions,fake.environment,{},model,BOOTSTRAP,
                                reader_catalog=True,current_model=old)
                    fake.patch(result.patch)
                    fake.actions.clear()
                old_receipt={}
                calls=0
                def inspect():
                    nonlocal calls
                    calls+=1
                    obs=fake.inspect()
                    if boundary=="prewrite" and calls==2 or boundary=="final" and "tags" in fake.actions:
                        obs.environment["properties"]["defaultDomain"]="other.westus2.azurecontainerapps.io"
                    return obs
                ctl=Controller(model,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                               sleep=lambda _:None,current_model=model,expected_receipt=old_receipt if mode=="reconcile" else None)
                with self.subTest(mode=mode,boundary=boundary),self.assertRaises(ValueError):
                    if mode=="noop":ctl.run("install",RECEIPT)
                    else:ctl.reconcile(RECEIPT)
                self.assertEqual([] if boundary=="prewrite" else ["tags"],fake.actions)

    def test_legacy_auth_pending_reads_allow_only_exact_predecessor_never_foreign_model_reversion(self):
        for foreign in (False,True):
            fake=Fake()
            seen=False
            def inspect():
                nonlocal seen
                obs=fake.inspect()
                if "auth" in fake.actions and "patch" not in fake.actions and not seen:
                    seen=True
                    obs.auth["properties"]["platform"]["enabled"]=False
                    if foreign:
                        for t in (obs.app["properties"]["template"],obs.revisions[0]["properties"]["template"]):
                            t["containers"][0]["image"]="docker.io/niobiumnz/intelliman@sha256:"+"9"*64
                return obs
            ctl=Controller(fake.model,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None)
            if foreign:
                with self.assertRaises(ValueError):ctl.run("install",RECEIPT)
                self.assertEqual(["auth"],fake.actions)
            else:
                self.assertTrue(ctl.run("install",RECEIPT)["verifiedStopped"])
                self.assertEqual(["auth","patch","tags"],fake.actions)
            self.assertTrue(seen)

    def test_native_legacy_auth_readiness_observes_predecessor_before_later_get_and_never_containment(self):
        fake=Fake()
        native=Native(fake.model)
        auth_reads=0
        def resource(path,api):
            if path==native.tag_path:return {"properties":{"tags":dict(fake.tag_values)}}
            if path==fake.model.app_id:
                app=copy.deepcopy(fake.app)
                app["properties"]["template"]["containers"][0]["image"]="docker.io/niobiumnz/intelliman@sha256:"+"9"*64
                return app
            self.fail("unexpected later scope read")
        def auth(_):
            nonlocal auth_reads
            auth_reads+=1
            raise OSError("fictional later auth GET")
        ctl=Controller(fake.model,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,inspect_with_observations=native.inspect,read_tags=native.read_tags)
        with patch("hosted_operator_install.azure.read_resource",side_effect=resource),              patch("hosted_operator_install.optional_auth",side_effect=auth),self.assertRaises(ValueError):
            ctl.run("install",RECEIPT)
        self.assertEqual(0,auth_reads)
        self.assertEqual(["auth"],fake.actions)

    def test_native_null_or_missing_tag_map_is_unknown_not_empty(self):
        native=Native(Fake().model)
        for payload in ({"properties":{}},{"properties":{"tags":None}},{"properties":{"tags":[]}}):
            with self.subTest(payload=payload), patch("hosted_operator_install.azure.read_resource",return_value=payload), self.assertRaises(ValueError):
                native.read_tags()
        with patch("hosted_operator_install.azure.read_resource",return_value={"properties":{"tags":{}}}):
            self.assertEqual({},native.read_tags())

    def test_acknowledged_patch_interrupted_diagnostic_read_or_pause_still_contains_once_without_receipt(self):
        for location in ("phase","read","sleep"):
            for exception in (KeyboardInterrupt,SystemExit):
                fake=Fake(wakes=True)
                interrupted=False
                def interrupt():
                    nonlocal interrupted
                    if not interrupted:
                        interrupted=True
                        raise exception("fictional cancelled after write")
                def phase(name):
                    if location=="phase" and name=="install-template-readback":
                        interrupt()
                def inspect():
                    if location=="read" and "patch" in fake.actions:
                        interrupt()
                    return fake.inspect()
                def sleep(_):
                    if location=="sleep" and "patch" in fake.actions:
                        interrupt()
                ctl=Controller(fake.model,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                               sleep=sleep,report_phase=phase)
                with self.subTest(location=location,exception=exception),self.assertRaises(ReplicaObservationUnconfirmed):
                    ctl.run("install",RECEIPT)
                self.assertTrue(interrupted)
                self.assertEqual(["auth","patch","stop"],fake.actions)
                self.assertEqual("Stopped",fake.app["properties"]["runningStatus"])
                self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_uncertain_patch_or_stop_diagnostic_interruptions_cannot_skip_readback_or_repeat_stop(self):
        for lost_patch,lost_stop in ((True,False),(True,True),(False,True)):
            fake=Fake(wakes=True)
            phases=[]
            def patch(body):
                fake.patch(body)
                if lost_patch:
                    raise TimeoutError("fictional PATCH")
            def stop():
                fake.stop()
                if lost_stop:
                    raise TimeoutError("fictional stop")
            def report(name):
                phases.append(name)
                if name in ("install-template-response-unconfirmed","install-containment-stop-response-unconfirmed"):
                    raise KeyboardInterrupt("fictional interrupted diagnostic")
            ctl=Controller(fake.model,BOOTSTRAP,True,fake.inspect,fake.auth_put,patch,stop,fake.tags,
                           sleep=lambda _:None,report_phase=report)
            error=TemplateSubmissionUnconfirmed if lost_patch else ContainmentStopUnconfirmed
            with self.subTest(lost_patch=lost_patch,lost_stop=lost_stop),self.assertRaises(error) as refused:
                ctl.run("install",RECEIPT)
            if lost_patch:
                self.assertTrue(refused.exception.stopped)
            self.assertEqual(["auth","patch","stop"],fake.actions)
            self.assertEqual("Stopped",fake.app["properties"]["runningStatus"])
            self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_prewrite_interrupt_does_not_enter_native_mutation_or_containment(self):
        fake=Fake(installed=True)
        old=fake.model
        target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        def report(name):
            if name=="install-template-write":
                raise KeyboardInterrupt("fictional prewrite cancellation")
        ctl=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,current_model=old,report_phase=report)
        with self.assertRaises(KeyboardInterrupt):
            ctl.run("install",RECEIPT)
        self.assertEqual([],fake.actions)

    def test_template_only_patch_cannot_overwrite_concurrent_ingress_tightening(self):
        for stage in ("TEST","PROD"):
            fake=Fake(installed=True,wakes=True,stage=stage)
            old=fake.model
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            fake.app["properties"]["configuration"]["ingress"]["clientCertificateMode"]="ignore"
            def patch(body):
                self.assertEqual({"template"},set(body["properties"]))
                # Authorized external administrator tightens mTLS after the
                # final planning read, before the native JSON Merge PATCH.
                fake.app["properties"]["configuration"]["ingress"]["clientCertificateMode"]="require"
                fake.patch(body)
            ctl=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,patch,fake.stop,fake.tags,
                           sleep=lambda _:None,current_model=old)
            with self.subTest(stage=stage),self.assertRaises(ReplicaObservationUnconfirmed):
                ctl.run("install",RECEIPT)
            self.assertEqual("require",fake.app["properties"]["configuration"]["ingress"]["clientCertificateMode"])
            self.assertEqual(["patch","stop"],fake.actions)
            self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_observed_ingress_drift_cannot_be_erased_by_matching_later_reads(self):
        fake=Fake(installed=True,wakes=True)
        old=fake.model
        target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        fake.app["properties"]["configuration"]["ingress"]["clientCertificateMode"]="ignore"
        sampled=False
        def inspect():
            nonlocal sampled
            obs=fake.inspect()
            if "patch" in fake.actions and not sampled:
                sampled=True
                obs.app["properties"]["configuration"]["ingress"]["clientCertificateMode"]="require"
            return obs
        ctl=Controller(target,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                       sleep=lambda _:None,current_model=old)
        with self.assertRaises(ReplicaObservationUnconfirmed):
            ctl.run("install",RECEIPT)
        self.assertTrue(sampled)
        self.assertEqual(["patch","stop"],fake.actions)
        self.assertNotIn(RELEASE_TAG,fake.tag_values)

    def test_ingress_drift_before_write_between_plans_refuses(self):
        fake = Fake(installed=True)
        old = fake.model
        target = replace(old, server_image="docker.io/niobiumnz/intelliman@sha256:" + "e"*64)
        reads = 0
        def inspect():
            nonlocal reads
            reads += 1
            observed = fake.inspect()
            if reads > 1:
                observed.app["properties"]["configuration"]["ingress"]["clientCertificateMode"] = "require"
            return observed
        ctl = Controller(target, BOOTSTRAP, True, inspect, fake.auth_put, fake.patch, fake.stop, fake.tags,
                         sleep=lambda _: None, current_model=old)
        with self.assertRaises(ValueError):
            ctl.run("install", RECEIPT)
        self.assertEqual([], fake.actions)

    def test_actual_established_patch_preserves_controls_and_proves_final_stopped_readback_for_both_stages(self):
        for stage in ("TEST", "PROD"):
            fake = Fake(installed=True, wakes=True, stage=stage)
            old = fake.model
            target = replace(old, server_image="docker.io/niobiumnz/intelliman@sha256:" + "e"*64)
            ingress = fake.app["properties"]["configuration"]["ingress"]
            ingress.update({"transport": "http2", "clientCertificateMode": "require",
                            "ipSecurityRestrictions": [{"action":"Allow", "name":"fixture",
                                                        "ipAddressRange":"192.0.2.0/24"}],
                            "corsPolicy":{"allowCredentials":True,"allowedOrigins":["https://fixture.invalid"]},
                            "stickySessions":{"affinity":"sticky"},
                            "traffic":[{"latestRevision":True,"weight":100}]})
            before = copy.deepcopy(ingress)
            ctl = Controller(target, BOOTSTRAP, True, fake.inspect, fake.auth_put, fake.patch, fake.stop, fake.tags,
                             sleep=lambda _:None, current_model=old)
            with self.subTest(stage=stage):
                self.assertTrue(ctl.run("preview", RECEIPT)["operatorPatchPrepared"])
                self.assertEqual([], fake.actions)
                result = ctl.run("install", RECEIPT)
                self.assertTrue(result["verifiedStopped"])
                self.assertEqual(["patch","stop","tags"], fake.actions)
                self.assertEqual(before, fake.app["properties"]["configuration"]["ingress"])
                self.assertNotIn("fixture.invalid", repr(result))
                self.assertNotIn("192.0.2.0", repr(result))

    def test_lost_patch_with_transitional_read_failure_still_refuses_receipt_after_exact_containment(self):
        fake = Fake(wakes=True)
        phases = []
        missed = False
        def lost(body):
            fake.patch(body)
            raise TimeoutError("fictional PATCH")
        def inspect():
            nonlocal missed
            if "patch" in fake.actions and not missed:
                missed = True
                raise OSError("fictional unavailable observation")
            return fake.inspect()
        ctl = Controller(fake.model, BOOTSTRAP, True, inspect, fake.auth_put, lost,
                         fake.stop, fake.tags, sleep=lambda _:None, report_phase=phases.append)
        with self.assertRaises(TemplateSubmissionUnconfirmed) as refused:
            ctl.run("install", RECEIPT)
        self.assertTrue(missed)
        self.assertTrue(refused.exception.stopped)
        self.assertEqual(["auth","patch","stop"], fake.actions)
        self.assertNotIn(RELEASE_TAG, fake.tag_values)
        self.assertEqual("install-template-unconfirmed-stopped", phases[-1])

    def test_actual_ingress_drift_after_template_or_receipt_never_reports_acceptance(self):
        for drift_after_tags in (False, True):
            for field, value in (("clientCertificateMode", "ignore"), ("transport", "auto"),
                                 ("ipSecurityRestrictions", []), ("corsPolicy", None)):
                fake = Fake(installed=True, wakes=True)
                old = fake.model
                target = replace(old, server_image="docker.io/niobiumnz/intelliman@sha256:" + "e"*64)
                fake.app["properties"]["configuration"]["ingress"].update({
                    "clientCertificateMode":"require", "transport":"http2",
                    "ipSecurityRestrictions":[{"action":"Allow","name":"fixture",
                                               "ipAddressRange":"192.0.2.0/24"}],
                    "corsPolicy":{"allowCredentials":True}})
                def mutate():
                    fake.app["properties"]["configuration"]["ingress"][field] = value
                def patch(body):
                    fake.patch(body)
                    if not drift_after_tags:
                        mutate()
                def tags(receipt):
                    fake.tags(receipt)
                    if drift_after_tags:
                        mutate()
                ctl = Controller(target, BOOTSTRAP, True, fake.inspect, fake.auth_put, patch, fake.stop, tags,
                                 sleep=lambda _:None, current_model=old)
                error = ValueError if drift_after_tags else ReplicaObservationUnconfirmed
                with self.subTest(field=field, drift_after_tags=drift_after_tags), self.assertRaises(error):
                    ctl.run("install", RECEIPT)
                self.assertEqual(["patch","stop","tags"] if drift_after_tags else ["patch","stop"], fake.actions)
                self.assertEqual("Stopped",fake.app["properties"]["runningStatus"])
                self.assertEqual(drift_after_tags, RELEASE_TAG in fake.tag_values)

    def test_migration_uses_verified_current_release_and_exact_target_not_env_shape(self):
        fake = Fake(installed=True)
        old=fake.model
        target=replace(old,schema=COMMON,configured_stable_host=old.stable_host,
                       server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        prior=VerifiedOnboardingRelease(old.server_image,old.vendor_bootstrap_sha256,"a"*40,"sha256:"+"b"*64,LEGACY)
        current=current_release_model(fake.inspect(),target,prior=prior)
        self.assertEqual(old.server_image,current.server_image);self.assertEqual(LEGACY,current.schema)
        controller=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                              sleep=lambda _:None,current_model=current)
        result=controller.run("install", RECEIPT)
        self.assertTrue(result["verifiedStopped"])
        self.assertEqual(["patch","tags"],fake.actions)
        with self.assertRaises(ValueError):current_release_model(fake.inspect(),target,prior=prior)
        with self.assertRaises(ValueError):current_release_model(Fake(installed=True).inspect(),target)
        untagged = Fake(installed=True).inspect()
        with self.assertRaises(ValueError):
            current_release_model(untagged,target,legacy_image=old.server_image,
                                  legacy_vendor=old.vendor_bootstrap_sha256)
        fallback = current_release_model(untagged,old,legacy_image=old.server_image,
                                         legacy_vendor=old.vendor_bootstrap_sha256)
        self.assertEqual(LEGACY,fallback.schema)


    def test_changed_installed_provenance_before_patch_refuses(self):
        fake=Fake(installed=True)
        control=Controller(fake.model,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                           sleep=lambda _:None,expected_receipt=RECEIPT)
        with self.assertRaises(ValueError):control.run("install", RECEIPT)
        self.assertEqual([],fake.actions)


    def test_unexpected_provider_replica_is_closed_without_successful_install_receipt(self):
        fake=Fake(wakes=True,replicas=1)
        with self.assertRaises(ReplicaObserved):fake.controller().run("install",RECEIPT)
        self.assertEqual(["auth","patch","stop"],fake.actions)
        self.assertEqual("Stopped",fake.app["properties"]["runningStatus"])
        self.assertEqual(0,sum(row["properties"]["replicas"] for row in fake.revisions))
        self.assertNotIn(RELEASE_TAG,fake.tag_values)


    def test_transitional_or_missing_inventory_cannot_produce_zero_observed_receipt(self):
        for variant, failure in (("two-active-positive",ReplicaObserved),("two-replicas",ReplicaObserved),
                                 ("inactive-replica",ReplicaObserved),("two-active-zero",ReplicaObservationUnconfirmed),
                                 ("missing",ReplicaObservationUnconfirmed),("read-failed",ReplicaObservationUnconfirmed)):
            with self.subTest(variant=variant):
                fake=Fake(wakes=True)
                original=fake.inspect
                sampled=False
                def inspect():
                    nonlocal sampled
                    current=original()
                    if "patch" not in fake.actions or sampled:
                        return current
                    sampled=True
                    if variant=="read-failed":
                        raise OSError("fictional metadata read failed")
                    if variant=="missing":
                        current.revisions.clear()
                    elif variant=="two-replicas":
                        current.revisions[0]["properties"]["replicas"]=2
                    else:
                        extra=copy.deepcopy(current.revisions[0])
                        extra["name"]=fake.model.name+"--oldfixture"
                        extra["id"]=fake.model.app_id+"/revisions/"+extra["name"]
                        extra["properties"]["active"]=variant!="inactive-replica"
                        extra["properties"]["replicas"]=0 if variant=="two-active-zero" else 1
                        current.revisions.append(extra)
                        if variant=="two-active-positive":
                            current.revisions[0]["properties"]["replicas"]=1
                    return current
                controller=Controller(fake.model,BOOTSTRAP,True,inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                                      sleep=lambda _:None)
                with self.assertRaises(failure):
                    controller.run("install",RECEIPT)
                self.assertTrue(sampled)
                self.assertEqual(["auth","patch","stop"],fake.actions)
                self.assertEqual("Stopped",fake.app["properties"]["runningStatus"])
                self.assertNotIn(RELEASE_TAG,fake.tag_values)


    def test_reconcile_exact_already_stopped_common_revision_is_tag_only_not_qualification(self):
        fake=Fake(installed=True)
        old=fake.model
        target=replace(old,schema=COMMON,configured_stable_host=old.stable_host,
                       server_image="docker.io/niobiumnz/intelliman@sha256:"+"f"*64)
        desired=plan(fake.app,fake.auth,fake.revisions,fake.environment,fake.tag_values,
                     target,BOOTSTRAP,reader_catalog=True,current_model=old)
        fake.patch(desired.patch);fake.actions.clear()
        fake.model=target
        previous={RELEASE_TAG:"c"*40,RUN_TAG:"2345/1",VENDOR_TAG:"a"*64}
        fake.tag_values.update(previous)
        def control(expected, **kwargs):
            return Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,fake.tags,
                              sleep=lambda _:None,expected_receipt=expected,**kwargs)
        receipt=control(previous).reconcile(RECEIPT)
        self.assertEqual(["tags"],fake.actions)
        self.assertEqual("reconciled-stopped-only",receipt["status"])
        self.assertTrue(receipt["verifiedStopped"])
        self.assertFalse(receipt["installQualified"])
        self.assertFalse(receipt["promotionQualified"])
        self.assertFalse(receipt["operatorStartRequested"])
        self.assertEqual("retain", fake.tag_values["existing-unrelated-tag"])
        fake.actions.clear()
        self.assertFalse(control(RECEIPT).reconcile(RECEIPT,already_reconciled=True)["recoveryReceiptWritten"])
        self.assertEqual([],fake.actions)
        ctl=control(RECEIPT,current_model=target,reconciled_same_target=True)
        self.assertTrue(ctl.run("preview",RECEIPT)["reconciledReleaseRequiresNewImage"])
        with self.assertRaises(ValueError):ctl.run("install",RECEIPT)
        self.assertEqual([],fake.actions)
        fake.app["properties"]["runningStatus"]="Running";fake.revisions[0]["properties"]["replicas"]=1
        with self.assertRaises(ValueError):control(RECEIPT).reconcile(RECEIPT)
        self.assertEqual([],fake.actions)
        fake.app["properties"]["runningStatus"]="Stopped";fake.revisions[0]["properties"]["replicas"]=0
        with self.assertRaises(ValueError):control(previous).reconcile(RECEIPT)
        self.assertEqual([],fake.actions)
        # A lost selective recovery tag acknowledgement is never retried
        # and cannot report a terminal receipt. The next explicitly scoped
        # reconciliation reopens that failed workflow's exact tag.
        def uncertain(values):
            fake.tags(values)
            raise TimeoutError("fictional recovery tag acknowledgement lost")
        uncertain_control=Controller(target,BOOTSTRAP,True,fake.inspect,fake.auth_put,fake.patch,fake.stop,uncertain,
                                     sleep=lambda _:None,expected_receipt=RECEIPT)
        changed={**RECEIPT,RUN_TAG:"8765/1"}
        with self.assertRaises(TimeoutError):uncertain_control.reconcile(changed)
        self.assertEqual(["tags"],fake.actions)
        self.assertEqual("8765/1",fake.tag_values[RUN_TAG])

if __name__ == "__main__":
    unittest.main()
