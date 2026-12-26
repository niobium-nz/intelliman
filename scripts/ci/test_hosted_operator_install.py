import copy
import contextlib
import io
import json
from dataclasses import replace
import unittest
from unittest.mock import patch

from hosted_operator_install import Controller, Observed, RELEASE_TAG, RUN_TAG, VENDOR_TAG, ReplicaObserved, ReplicaObservationUnconfirmed, current_release_model, NativeClientSecretMissing, Native, public_phase
from hosted_release import VerifiedOnboardingRelease
from onboarding_release_schema import COMMON, LEGACY
from test_hosted_operator_install_plan import legacy, upgrade, stable_upgrade
from hosted_operator_install_plan import plan
from test_hosted_operator_policy import BOOTSTRAP, PRINCIPAL


RECEIPT = {RELEASE_TAG: "a" * 40, RUN_TAG: "1234/1", VENDOR_TAG: "b" * 64}


class Fake:
    def __init__(self, *, secret=True, installed=False, wakes=False, replicas=0):
        self.model, self.app, self.auth, self.revisions, self.environment = upgrade() if installed else legacy()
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
        p["configuration"]["ingress"] = {**body["properties"]["configuration"]["ingress"],
             "fqdn": self.model.name + ".fixture.westus2.azurecontainerapps.io"}
        p["template"].update(body["properties"]["template"])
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
        self.assertEqual("projected-metadata-power-and-replicas",phases[-1])
        self.assertEqual(previous,fake.inspect())
        self.assertEqual([],fake.actions)

    def repair_fixture(self, stage):
        fake = Fake(installed=True)
        fake.model, fake.app, fake.auth, fake.revisions, fake.environment = stable_upgrade(stage)
        fake.auth["properties"]["login"].pop("allowedExternalRedirectUrls")
        fake.auth["properties"]["identityProviders"]["google"] = {"enabled": False}
        fake.tag_values.update(RECEIPT)
        old = fake.model
        target = replace(old, schema=COMMON, configured_stable_host=old.stable_host,
                         server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        return fake, old, target

    def repair_controller(self, fake, old, target, inspect=None, auth_put=None):
        return Controller(target, BOOTSTRAP, True, inspect or fake.inspect, auth_put or fake.auth_put,
                          fake.patch, fake.stop, fake.tags, sleep=lambda _:None, current_model=old,
                          expected_receipt=RECEIPT)

    def test_repair_preview_and_actual_fictional_write_are_auth_only_and_do_not_qualify_install(self):
        for stage in ("TEST", "PROD"):
            fake, old, target = self.repair_fixture(stage)
            controller = self.repair_controller(fake, old, target)
            before = fake.inspect()
            with self.assertRaises(ValueError):
                controller.run("preview", RECEIPT)
            result = controller.repair_origin("preview-origin-repair")
            self.assertTrue(result["authOnly"] and result["requiresCanonicalOriginRepair"])
            self.assertTrue(result["exactStableOriginOnly"] and result["targetUpgradeProjectionVerified"])
            self.assertTrue(result["verifiedStopped"])
            self.assertEqual(0,result["resourceWrites"])
            self.assertFalse(result["operatorPatchPrepared"] or result["releaseReceiptChanged"] or result["activation"])
            self.assertEqual(before, fake.inspect())
            self.assertEqual([], fake.actions)
            repaired = controller.repair_origin("repair-origin")
            self.assertTrue(repaired["canonicalOriginRepairVerified"])
            self.assertEqual(1,repaired["nativeAuthWrites"])
            self.assertEqual(["auth"],fake.actions)
            current = fake.inspect()
            expected = copy.deepcopy(before.auth)
            expected["properties"]["login"]["allowedExternalRedirectUrls"] = ["https://"+old.stable_host]
            self.assertEqual(replace(before,auth=expected),current)
            self.assertTrue(controller.run("preview",RECEIPT)["operatorPatchPrepared"])
            with self.assertRaises(ValueError):
                controller.repair_origin("repair-origin")
            self.assertEqual(["auth"],fake.actions)

    def test_repair_refuses_state_drift_and_does_not_repeat_uncertain_auth_or_accept_unrelated_change(self):
        for stage in ("TEST","PROD"):
            fake, old, target = self.repair_fixture(stage)
            reads = 0
            def drift():
                nonlocal reads
                reads += 1
                if reads == 2:
                    fake.tag_values["unrelated-drift"] = "fictional"
                return fake.inspect()
            with self.assertRaises(ValueError):
                self.repair_controller(fake,old,target, inspect=drift).repair_origin("repair-origin")
            self.assertEqual([],fake.actions)
            fake, old, target = self.repair_fixture(stage)
            fake.fail="auth"
            controller=self.repair_controller(fake,old,target)
            with self.assertRaises(RuntimeError):
                controller.repair_origin("repair-origin")
            self.assertEqual(["auth"],fake.actions)
            with self.assertRaises(ValueError):
                controller.repair_origin("repair-origin")
            self.assertEqual(["auth"],fake.actions)
            fake, old, target = self.repair_fixture(stage)
            def unrelated_policy_change(body):
                fake.auth_put(body)
                fake.auth["properties"]["login"]["additional-fictional-setting"] = True
            with self.assertRaises(ValueError):
                self.repair_controller(fake,old,target,auth_put=unrelated_policy_change).repair_origin("repair-origin")
            self.assertEqual(["auth"],fake.actions)

    def test_origin_repair_native_put_refuses_unexpected_create_and_never_repeats(self):
        fake = Fake(installed=True)
        native = Native(fake.model)
        for status in (200,202,201):
            with patch("hosted_operator_install.once",return_value=status) as write:
                if status == 201:
                    with self.assertRaises(ValueError):
                        native.auth_put_existing({"properties":{}})
                else:
                    native.auth_put_existing({"properties":{}})
                self.assertEqual(1,write.call_count)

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
