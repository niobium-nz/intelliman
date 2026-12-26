import copy
from dataclasses import replace
import unittest

from hosted_operator_install_plan import SDK_IMAGE, plan
from hosted_operator_policy import PERMANENT_HOSTS, operator_ids, exact_env, validate
from onboarding_release_schema import COMMON, LEGACY, PREFIX
from test_hosted_operator_policy import BOOTSTRAP, CLIENT, IMAGE, PRINCIPAL, expect, meta


def legacy(stage="TEST"):
    model = expect(stage)
    app, auth, rev = meta(model)
    p = app["properties"]
    p["configuration"]["ingress"] = None
    p["configuration"]["secrets"].pop()
    operator, vendor = p["template"]["containers"]
    operator["image"] = SDK_IMAGE if stage == "TEST" else "docker.io/niobiumnz/intelliman@sha256:" + "b" * 64
    operator["env"] = [x for x in operator["env"] if "HostedAccess__" not in x["name"] and x["name"] != "AllowedHosts"]
    for entry in operator["env"]:
        if entry["name"] == "ASPNETCORE_URLS":
            entry["value"] = "http://127.0.0.1:8080"
    if stage == "TEST":
        operator["command"] = ["/bin/bash", "-c"]
        operator["args"] = ["synthetic SDK launch"]
        operator["env"].append({"name": "Intelliman__WhatsAppOnboarding__Test__LegacyLinksJson", "value": "{}"})
        vendor["command"] = ["/bin/sh", "-c"]
        vendor["args"] = ["synthetic legacy bootstrap"]
    env = {"id": model.environment_id, "location": "westus2",
           "properties": {"defaultDomain": "fixture.westus2.azurecontainerapps.io"}}
    return model, app, None, rev, env


def upgrade(stage="TEST", reader=True):
    model, app, auth, rev, env = legacy(stage)
    result = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=reader)
    after = copy.deepcopy(app)
    p = after["properties"]
    p["configuration"]["ingress"] = {**result.patch["properties"]["configuration"]["ingress"], "fqdn": result.host}
    p["configuration"]["secrets"].append({"name": "onboarding-entra-client"})
    p["template"].update(result.patch["properties"]["template"])
    rev[0]["properties"]["template"] = copy.deepcopy(p["template"])
    return model, after, {"id": model.app_id + "/authConfigs/current", **result.policy}, rev, env



def stable_upgrade(stage):
    model, app, auth, revs, env = upgrade(stage)
    ingress = app["properties"]["configuration"]["ingress"]
    default = ingress["fqdn"]
    ingress["customDomains"] = [{"name": model.stable_host, "bindingType": "SniEnabled",
                                  "certificateId": model.environment_id + "/managedCertificates/fixture"}]
    selected = plan(app, auth, revs, env, {}, model, BOOTSTRAP, reader_catalog=True)
    p = app["properties"]
    p["configuration"]["ingress"] = {**selected.patch["properties"]["configuration"]["ingress"], "fqdn": default}
    p["template"].update(selected.patch["properties"]["template"])
    auth = {"id": model.app_id + "/authConfigs/current", **selected.policy}
    revs[0]["properties"]["template"] = copy.deepcopy(p["template"])
    return model, app, auth, revs, env


class InstallPlanTests(unittest.TestCase):
    def test_patch_only_owned_operator_listener_image_and_exact_guard_not_shared_storage_or_secrets(self):
        for stage in ("TEST", "PROD"):
            model, app, auth, rev, env = legacy(stage)
            app['location'] = 'West US 2'
            env['location'] = 'West US 2'
            original = copy.deepcopy(app)
            result = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)
            self.assertEqual(original, app)
            self.assertTrue(result.needs_secret)
            self.assertTrue(result.needs_native_policy)
            p = result.patch["properties"]
            self.assertEqual(set(p), {"configuration", "template"})
            self.assertEqual(set(p["configuration"]), {"ingress"})
            self.assertEqual(p["configuration"]["ingress"]["targetPort"], 8080)
            self.assertFalse(p["configuration"]["ingress"]["allowInsecure"])
            self.assertEqual(p["template"]["scale"]["minReplicas"], 0)
            self.assertNotIn("volumes", p["template"])
            op, wa = p["template"]["containers"]
            self.assertEqual(op["image"], IMAGE)
            self.assertNotIn("command", op)
            self.assertNotIn("args", op)
            self.assertEqual(wa["args"], ["--eval", BOOTSTRAP])
            self.assertEqual(wa["volumeMounts"], app["properties"]["template"]["containers"][1]["volumeMounts"])
            prefix = "Intelliman__WhatsAppOnboarding__" + stage.title() + "__"
            values = {item["name"]: item.get("value") for item in op["env"]}
            self.assertEqual("true", values[prefix + "RoutingDrafts__ReaderCatalogEnabled"])
            self.assertEqual("true", values[prefix + "RoutingDrafts__Enabled"])
            self.assertEqual(PRINCIPAL, values[prefix + "HostedAccess__OperatorPrincipals"])
            self.assertEqual("localhost;127.0.0.1;[::1];" + result.host, values["AllowedHosts"])
            self.assertNotIn("Intelliman__Relay__Enabled", values)
            self.assertNotIn(PRINCIPAL, repr(result.summary()))
            self.assertNotIn(CLIENT, repr(result.summary()))

    def test_stopped_existing_common_migration_accepts_documented_read_only_provider_omission(self):
        for stage in ("TEST","PROD"):
            old,app,auth,revs,env=upgrade(stage)
            target=replace(old,schema=COMMON,configured_stable_host=old.stable_host,
                           server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            for container in app["properties"]["template"]["containers"]:
                container["resources"]["ephemeralStorage"]="8Gi"
            original=copy.deepcopy(app);original_revs=copy.deepcopy(revs)
            result=plan(app,auth,revs,env,{},target,BOOTSTRAP,reader_catalog=True,current_model=old)
            self.assertTrue(result.patch)
            self.assertEqual(original,app);self.assertEqual(original_revs,revs)
            for container in result.patch["properties"]["template"]["containers"]:
                self.assertNotIn("ephemeralStorage",container["resources"])

    def test_established_migration_reports_precise_fixed_failure_without_relaxing_guard(self):
        for stage in ("TEST", "PROD"):
            for fault, phase in (("duplicate", "plan-existing-secret-reference-shape"),
                    ("malformed", "plan-existing-secret-reference-shape"),
                    ("runtime", "plan-existing-operator-runtime-references"),
                    ("native", "plan-existing-native-client-reference"),
                    ("redirect", "plan-established-exact-canonical-origin")):
                old, app, auth, revs, env = upgrade(stage)
                target = replace(old, schema=COMMON, configured_stable_host=old.stable_host,
                                 server_image="docker.io/niobiumnz/intelliman@sha256:" + "e"*64)
                entries = app["properties"]["configuration"]["secrets"]
                if fault == "duplicate":
                    entries.append(copy.deepcopy(entries[0]))
                elif fault == "malformed":
                    entries.append({"name": 123})
                elif fault == "runtime":
                    entries[:] = [entry for entry in entries if entry["name"] != "onboarding-runtime"]
                elif fault == "native":
                    entries[:] = [entry for entry in entries if entry["name"] != "onboarding-entra-client"]
                else:
                    auth["properties"]["login"]["allowedExternalRedirectUrls"] = []
                original = copy.deepcopy((app, auth, revs, env))
                phases = []
                with self.assertRaises(ValueError):
                    plan(app, auth, revs, env, {}, target, BOOTSTRAP, reader_catalog=True,
                         current_model=old, report_phase=phases.append)
                self.assertEqual(phase, phases[-1])
                self.assertEqual(original, (app, auth, revs, env))

    def test_only_missing_bound_stable_origin_can_be_projected_by_distinct_repair(self):
        for stage in ("TEST", "PROD"):
            for absent in ("missing", None, []):
                old, app, auth, revs, env = stable_upgrade(stage)
                target = replace(old, schema=COMMON, configured_stable_host=old.stable_host,
                                 server_image="docker.io/niobiumnz/intelliman@sha256:" + "e"*64)
                if absent == "missing":
                    auth["properties"]["login"].pop("allowedExternalRedirectUrls")
                else:
                    auth["properties"]["login"]["allowedExternalRedirectUrls"] = absent
                # Preserve other verified native auth properties exactly rather
                # than replacing them with a synthesized generic policy.
                auth["properties"]["identityProviders"]["google"] = {"enabled": False}
                auth["properties"]["login"]["preserveFixtureSetting"] = {"fictional": True}
                original = copy.deepcopy((app, auth, revs, env))
                phases = []
                with self.assertRaises(ValueError):
                    plan(app, auth, revs, env, {}, target, BOOTSTRAP, reader_catalog=True, current_model=old)
                repair = plan(app, auth, revs, env, {}, target, BOOTSTRAP, reader_catalog=True,
                              current_model=old, allow_canonical_origin_repair=True, report_phase=phases.append)
                self.assertTrue(repair.canonical_origin_repair and repair.needs_native_policy)
                self.assertFalse(repair.needs_secret)
                wanted = copy.deepcopy(auth["properties"])
                wanted["login"]["allowedExternalRedirectUrls"] = ["https://" + old.stable_host]
                self.assertEqual({"properties": wanted}, repair.policy)
                self.assertEqual(original, (app, auth, revs, env))
                self.assertIn("plan-current-active-template-with-only-canonical-origin-projected", phases)

    def test_repair_refuses_nonmissing_origin_or_other_current_scope_and_template_drift(self):
        for stage in ("TEST", "PROD"):
            for fault in ("default", "foreign", "exact", "default-host", "missing-secret",
                          "authorization", "disabled-auth", "active", "revision", "lease", "not-migration"):
                old, app, auth, revs, env = stable_upgrade(stage)
                target = replace(old, schema=COMMON, configured_stable_host=old.stable_host,
                                 server_image="docker.io/niobiumnz/intelliman@sha256:" + "e"*64)
                del auth["properties"]["login"]["allowedExternalRedirectUrls"]
                tags = {}
                if fault == "default":
                    auth["properties"]["login"]["allowedExternalRedirectUrls"] = ["https://" + app["properties"]["configuration"]["ingress"]["fqdn"]]
                elif fault == "foreign":
                    auth["properties"]["login"]["allowedExternalRedirectUrls"] = ["https://other.invalid"]
                elif fault == "exact":
                    auth["properties"]["login"]["allowedExternalRedirectUrls"] = ["https://" + old.stable_host]
                elif fault == "default-host":
                    app["properties"]["configuration"]["ingress"].pop("customDomains")
                elif fault == "missing-secret":
                    app["properties"]["configuration"]["secrets"].pop()
                elif fault == "authorization":
                    auth["properties"]["identityProviders"]["azureActiveDirectory"]["validation"]["defaultAuthorizationPolicy"]["allowedPrincipals"]["identities"] = []
                elif fault == "disabled-auth":
                    auth["properties"]["platform"]["enabled"] = False
                elif fault == "active":
                    app["properties"]["runningStatus"] = "Running"
                elif fault == "revision":
                    revs[0]["properties"]["template"]["containers"][0]["image"] = "unrelated"
                elif fault == "lease":
                    tags["intelliman-operator-fictional"] = "owned"
                elif fault == "not-migration":
                    target = old
                with self.assertRaises(ValueError, msg=f"{stage}/{fault}"):
                    plan(app, auth, revs, env, tags, target, BOOTSTRAP, reader_catalog=True,
                         current_model=old, allow_canonical_origin_repair=True)

    def test_both_operator_ids_derive_from_same_protected_configuration(self):
        model, app, auth, rev, env = legacy()
        ids = operator_ids(PRINCIPAL + ",12345678-1234-1234-1234-123456789abc")
        model = replace(model, operator_principals=ids)
        result = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)
        native = result.policy["properties"]["identityProviders"]["azureActiveDirectory"]["validation"]["defaultAuthorizationPolicy"]["allowedPrincipals"]
        self.assertEqual(list(ids), native["identities"])
        values = {item["name"]: item.get("value") for item in result.patch["properties"]["template"]["containers"][0]["env"]}
        self.assertEqual(",".join(ids), values["Intelliman__WhatsAppOnboarding__Test__HostedAccess__OperatorPrincipals"])
        self.assertNotIn(PRINCIPAL, repr(result.summary()))

    def test_stopped_existing_operator_missing_host_filter_gets_exact_config_repair(self):
        model, app, auth, rev, env = upgrade()
        operator = app["properties"]["template"]["containers"][0]
        operator["env"] = [row for row in operator["env"] if row["name"] != "AllowedHosts"]
        result = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)
        values = {row["name"]: row.get("value") for row in result.patch["properties"]["template"]["containers"][0]["env"]}
        self.assertEqual("localhost;127.0.0.1;[::1];" + result.host, values["AllowedHosts"])
        self.assertFalse(result.needs_secret)
        self.assertFalse(result.needs_native_policy)
        self.assertEqual(IMAGE, result.patch["properties"]["template"]["containers"][0]["image"])

    def test_bound_stable_domain_is_selected_and_preserved_across_stopped_image_install(self):
        for stage in ("TEST", "PROD"):
            model, app, auth, rev, env = upgrade(stage)
            ingress = app["properties"]["configuration"]["ingress"]
            default = ingress["fqdn"]
            alias = PERMANENT_HOSTS[stage]
            binding = {"name": alias, "bindingType": "SniEnabled", "certificateId": model.environment_id + "/managedCertificates/fixture"}
            ingress["customDomains"] = [binding]
            result = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)
            self.assertEqual(alias, result.host)
            self.assertTrue(result.needs_native_policy)
            self.assertEqual(["https://" + alias], result.policy["properties"]["login"]["allowedExternalRedirectUrls"])
            self.assertEqual([binding], result.patch["properties"]["configuration"]["ingress"]["customDomains"])
            values = {row["name"]: row.get("value") for row in result.patch["properties"]["template"]["containers"][0]["env"]}
            self.assertEqual("localhost;127.0.0.1;[::1];" + alias, values["AllowedHosts"])
            self.assertEqual(alias, values["Intelliman__WhatsAppOnboarding__" + stage.title() + "__HostedAccess__Host"])
            p = app["properties"]
            p["configuration"]["ingress"] = {**result.patch["properties"]["configuration"]["ingress"], "fqdn": default}
            p["template"].update(result.patch["properties"]["template"])
            repaired = {"id": model.app_id + "/authConfigs/current", **result.policy}
            rev[0]["properties"]["template"] = copy.deepcopy(app["properties"]["template"])
            self.assertEqual({}, plan(app, repaired, rev, env, {}, model, BOOTSTRAP, reader_catalog=True).patch)

    def test_missing_same_stage_cookie_origin_is_a_stopped_auth_only_repair(self):
        model, app, auth, rev, env = upgrade()
        existing = copy.deepcopy(app)
        auth["properties"]["login"].pop("allowedExternalRedirectUrls")
        wanted = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)
        self.assertTrue(wanted.needs_native_policy)
        self.assertEqual(existing, app)
        self.assertEqual(["https://" + wanted.host], wanted.policy["properties"]["login"]["allowedExternalRedirectUrls"])
        repaired = {"id": model.app_id + "/authConfigs/current", **wanted.policy}
        after = plan(app, repaired, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)
        self.assertEqual({}, after.patch)
        self.assertFalse(after.needs_native_policy)
        for value in (["https://intelliman.niobium.co.nz"], ["https://foreign.invalid"], ["*"]):
            auth["properties"]["login"]["allowedExternalRedirectUrls"] = value
            with self.assertRaises(ValueError):
                plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)

    def test_already_installed_stopped_is_noop_not_repeat_patch(self):
        model, app, auth, rev, env = upgrade()
        result = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)
        self.assertEqual({}, result.patch)
        self.assertFalse(result.needs_secret)
        self.assertFalse(result.needs_native_policy)
        self.assertFalse(result.summary()["operatorPatchPrepared"])

    def test_unverified_source_context_or_active_lease_or_wrong_mount_cannot_plan(self):
        for fault in ("active", "lease", "mount", "port", "auth", "wrongenv", "bootstrap", "otheridentity"):
            model, app, auth, rev, env = upgrade()
            tags = {}
            bootstrap = BOOTSTRAP
            if fault == "active":
                app["properties"]["runningStatus"] = "Running"
                rev[0]["properties"]["replicas"] = 1
            elif fault == "lease":
                tags["intelliman-operator-owner"] = "fixture"
            elif fault == "mount":
                app["properties"]["template"]["volumes"][0]["storageName"] = "foreign"
            elif fault == "port":
                app["properties"]["configuration"]["ingress"]["targetPort"] = 3108
            elif fault == "auth":
                auth["properties"]["platform"]["enabled"] = False
            elif fault == "wrongenv":
                env["id"] = env["id"].replace("-test", "-prod")
            elif fault == "bootstrap":
                bootstrap = "unverified"
            elif fault == "otheridentity":
                app["identity"]["userAssignedIdentities"]["/other"] = {"clientId": CLIENT}
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                plan(app, auth, rev, env, tags, model, bootstrap, reader_catalog=True)

    def test_page_only_install_without_reader_grant_does_not_claim_reader_scope(self):
        model, app, auth, rev, env = upgrade(reader=False)
        result = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=False)
        self.assertEqual({}, result.patch)
        # Adding reader capability later requires a new verified plan, not an
        # implicit role change.
        with_reader = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)
        self.assertTrue(with_reader.patch)
        self.assertFalse(with_reader.needs_secret)
        self.assertFalse(with_reader.needs_native_policy)


    def test_exact_verified_legacy_to_common_is_one_stopped_custody_preserving_patch(self):
        for stage in ("TEST","PROD"):
            old, app, auth, rev, env = upgrade(stage)
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"f"*64,
                           schema=COMMON,configured_stable_host=old.stable_host)
            op=app["properties"]["template"]["containers"][0]
            historic='{"fixture": {"ordered":[1,2]}}'
            if not any(x["name"]==old.prefix+"LegacyLinksJson" for x in op["env"]):
                op["env"].append({"name":old.prefix+"LegacyLinksJson","value":historic})
            old_env=exact_env(op)
            historic=old_env[old.prefix+"LegacyLinksJson"]["value"]
            rev[0]["properties"]["template"] = copy.deepcopy(app["properties"]["template"])
            original=copy.deepcopy(app)
            result=plan(app,auth,rev,env,{},target,BOOTSTRAP,reader_catalog=True,current_model=old)
            self.assertEqual(original,app)
            self.assertFalse(result.needs_native_policy)
            self.assertFalse(result.needs_secret)
            template=result.patch["properties"]["template"]
            self.assertNotIn("volumes",template)
            self.assertEqual(original["properties"]["template"]["containers"][1]["volumeMounts"],template["containers"][1]["volumeMounts"])
            new=exact_env(template["containers"][0]);self.assertEqual(target.server_image,template["containers"][0]["image"])
            self.assertFalse(any(k.startswith(old.prefix) for k in new))
            self.assertEqual(historic,new[PREFIX+"LegacyLinksJson"]["value"])
            self.assertEqual(old_env[old.prefix+"TableEndpoint"]["value"],new[PREFIX+"TableEndpoint"]["value"])
            for key in ("OperatorKey","RuntimeKey"):
                self.assertEqual(old_env[old.prefix+key]["secretRef"],new[PREFIX+key]["secretRef"])
                self.assertNotIn("value",new[PREFIX+key])
            after=copy.deepcopy(app);props=after["properties"]
            props["template"].update(template)
            props["configuration"]["ingress"]={**result.patch["properties"]["configuration"]["ingress"],"fqdn":app["properties"]["configuration"]["ingress"]["fqdn"]}
            rev[0]["properties"]["template"] = copy.deepcopy(props["template"])
            self.assertTrue(validate(after,auth,rev,target,stopped=True)["nativeAuthenticationVerified"])
            self.assertEqual({},plan(after,auth,rev,env,{},target,BOOTSTRAP,reader_catalog=True,current_model=target).patch)
            with self.assertRaises(ValueError):plan(after,auth,rev,env,{},old,BOOTSTRAP,reader_catalog=True,current_model=target)
            with self.assertRaises(ValueError):plan(app,auth,rev,env,{},target,BOOTSTRAP,reader_catalog=True)
            with self.assertRaises(ValueError):plan(app,auth,rev,env,{},target,BOOTSTRAP,reader_catalog=True,current_model=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"9"*64))


    def test_verified_prior_same_schema_must_match_real_active_revision(self):
        for stage in ("TEST","PROD"):
            old,app,auth,rev,env=upgrade(stage)
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"f"*64)
            self.assertTrue(plan(app,auth,rev,env,{},target,BOOTSTRAP,reader_catalog=True,current_model=old).patch)
            for changed in ("image","environment","replica","latest","missing-ingress"):
                altered=copy.deepcopy(app);actual=copy.deepcopy(rev)
                if changed=="image":
                    actual[0]["properties"]["template"]["containers"][0]["image"]=target.server_image
                elif changed=="environment":
                    actual[0]["properties"]["template"]["containers"][0]["env"].append({"name":"Intelliman__Relay__Enabled","value":"true"})
                elif changed=="replica":
                    actual[0]["properties"]["replicas"]=1
                elif changed=="latest":
                    altered["properties"]["latestRevisionName"]=target.name+"--other"
                else:
                    altered["properties"]["configuration"]["ingress"]=None
                with self.subTest(stage=stage,changed=changed),self.assertRaises(ValueError):
                    plan(altered,auth,actual,env,{},target,BOOTSTRAP,reader_catalog=True,current_model=old)

    def test_structured_legacy_settings_preserved_without_packed_mixing(self):
        old,app,auth,rev,env=upgrade()
        target=replace(old,schema=COMMON,configured_stable_host=old.stable_host,
                       server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        operator=app["properties"]["template"]["containers"][0]
        operator["env"]=[item for item in operator["env"] if item["name"]!=old.prefix+"LegacyLinksJson"]
        pairs={"LegacyLinks__old-sender__VerifiedAtUtc":"2026-12-22T00:00:00.0000000+00:00",
               "LegacyLinks__old-sender__GroupAliases__0":"LegacyNews"}
        for key,val in pairs.items():operator["env"].append({"name":old.prefix+key,"value":val})
        rev[0]["properties"]["template"]=copy.deepcopy(app["properties"]["template"])
        result=plan(app,auth,rev,env,{},target,BOOTSTRAP,reader_catalog=True,current_model=old)
        new=exact_env(result.patch["properties"]["template"]["containers"][0])
        for key,val in pairs.items():self.assertEqual(val,new[PREFIX+key]["value"])
        operator["env"].append({"name":old.prefix+"LegacyLinksJson","value":"{}"})
        rev[0]["properties"]["template"]=copy.deepcopy(app["properties"]["template"])
        with self.assertRaises(ValueError):plan(app,auth,rev,env,{},target,BOOTSTRAP,reader_catalog=True,current_model=old)


if __name__ == "__main__":
    unittest.main()
