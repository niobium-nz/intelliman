"""Exact fictional versioned ARM property and documented default boundaries."""
import copy
import unittest

from hosted_operator_writable_model import (
    UnreviewedWritableTemplate, component_fingerprints, inferred_omission_only, merge_template_patch, versioned_fingerprint,
)
from test_hosted_operator_install_plan import upgrade


def target_template():
    _, app, _, _, _ = upgrade()
    return copy.deepcopy(app["properties"]["template"])


class WritableOperatorTemplateTests(unittest.TestCase):
    def test_only_documented_default_scalar_and_known_empty_provider_shapes_compare(self):
        before = target_template()
        normalized = copy.deepcopy(before)
        normalized["revisionSuffix"] = ""
        normalized["initContainers"] = None
        normalized["serviceBinds"] = []
        normalized["scale"].update(cooldownPeriod=300, pollingInterval=30, rules=None)
        operator, vendor = normalized["containers"]
        operator["probes"] = None
        operator["command"] = []
        operator["args"] = None
        operator["volumeMounts"] = []
        for row in normalized["containers"]:
            row["resources"]["ephemeralStorage"] = "8Gi"
            for entry in row["env"]:
                if entry.get("secretRef"):
                    entry["value"] = "*******"
        for row in vendor["probes"]:
            row["successThreshold"] = 1
            row["httpGet"] = None
            row["tcpSocket"]["host"] = ""
            row["terminationGracePeriodSeconds"] = None
            row.pop("timeoutSeconds")  # documented 1s default
        vendor["probes"][1].pop("failureThreshold")  # documented 3 default
        vendor["probes"].reverse()  # one probe per independent type
        vendor["volumeMounts"][0]["subPath"] = ""
        normalized["volumes"][0]["secrets"] = []
        normalized["volumes"][0]["mountOptions"] = ""
        self.assertEqual(versioned_fingerprint(before), versioned_fingerprint(normalized))
        self.assertEqual(component_fingerprints(before, complete=True),
                         component_fingerprints(normalized, complete=True))
        expected = dict(component_fingerprints(before, complete=True))
        self.assertTrue(all(expected[key]==value for key,value in component_fingerprints(normalized)))
        # The actual template grace default is documented 30s, distinct from
        # the explicitly reviewed 60s generated in this target plan.
        before.pop("terminationGracePeriodSeconds")
        normalized = copy.deepcopy(before)
        normalized["terminationGracePeriodSeconds"] = 30
        self.assertEqual(versioned_fingerprint(before), versioned_fingerprint(normalized))

    def test_partial_positive_component_custody_does_not_require_an_unrelated_validated_field(self):
        before = target_template()
        expected = dict(component_fingerprints(before, complete=True))
        partial = copy.deepcopy(before)
        partial["containers"][0]["resources"].pop("memory")
        partial["containers"][1]["probes"][0].update(periodSeconds=9, timeoutSeconds=False)
        # Only independently validated actual fields may contribute a
        # positive mismatch. Missing/malformed sibling values are not
        # invented as proof of configured defaults.
        observed = dict(component_fingerprints(partial))
        key=("container","onboarding-waha","probe","Startup","periodSeconds")
        self.assertIn(key,observed)
        self.assertNotEqual(expected[key],observed[key])
        self.assertNotIn(("container","operator","resources","memory"),observed)
        self.assertNotIn(("container","onboarding-waha","probe","Startup","timeoutSeconds"),observed)
        partial["containers"][1]["probes"][0]["periodSeconds"]=before["containers"][1]["probes"][0]["periodSeconds"]
        observed=dict(component_fingerprints(partial))
        self.assertTrue(all(expected[key]==value for key,value in observed.items()))

    def test_omission_only_cannot_explain_equal_completed_map_or_positive_difference(self):
        prior={("identity",):"a",("required",):"configured"}
        target={("identity",):"a",("required",):"default"}
        positive={("identity",):"a"}
        completed={("identity",):"a",("required",):"provider-default"}
        self.assertTrue(inferred_omission_only(positive,completed,(prior,target)))
        self.assertFalse(inferred_omission_only({**positive,("required",):"provider-default"},completed,(prior,target)))
        # Even another cohort with an omission cannot explain an exact
        # completed map combined with a contradictory full fingerprint.
        self.assertFalse(inferred_omission_only(positive,target,(prior,target)))

    def test_null_volume_inventory_is_incomplete_not_explicit_empty_unsupported(self):
        for fault in ("missing","null","empty"):
            template=target_template()
            if fault=="missing":template.pop("volumes")
            elif fault=="null":template["volumes"]=None
            else:template["volumes"]=[]
            with self.subTest(fault=fault),self.assertRaises(ValueError) as failed:
                versioned_fingerprint(template)
            self.assertEqual(fault=="empty",isinstance(failed.exception,UnreviewedWritableTemplate))

    def test_partial_launch_half_does_not_invent_default_but_explicit_empty_is_positive(self):
        before=target_template()
        expected=dict(component_fingerprints(before,complete=True))
        for field in ("command","args"):
            partial=copy.deepcopy(before)
            vendor=partial["containers"][1]
            key=("container","onboarding-waha",field)
            vendor.pop(field)
            self.assertNotIn(key,dict(component_fingerprints(partial)))
            vendor[field]=None
            self.assertNotIn(key,dict(component_fingerprints(partial)))
            vendor[field]=[]
            self.assertIn(key,dict(component_fingerprints(partial)))
            self.assertNotEqual(expected[key],dict(component_fingerprints(partial))[key])

    def test_component_images_and_environment_binding_distinguish_positive_and_absent(self):
        before=target_template()
        expected=dict(component_fingerprints(before,complete=True))
        partial=copy.deepcopy(before)
        op=partial["containers"][0]
        op["resources"].pop("memory")
        op["image"]="docker.io/niobiumnz/intelliman@sha256:"+"9"*64
        key=("container","operator","image")
        self.assertNotEqual(expected[key],dict(component_fingerprints(partial))[key])
        plain=next(row for row in op["env"] if row["name"]=="AllowedHosts")
        binding=("container","operator","env","AllowedHosts","binding")
        plain.pop("value")
        self.assertNotIn(binding,dict(component_fingerprints(partial)))
        with self.assertRaises(ValueError):versioned_fingerprint(partial)
        plain["value"]=None
        self.assertNotIn(binding,dict(component_fingerprints(partial)))
        plain["value"]=""
        self.assertIn(binding,dict(component_fingerprints(partial)))
        self.assertNotEqual(expected[binding],dict(component_fingerprints(partial))[binding])

    def test_known_unsupported_topology_is_positive_even_if_other_required_metadata_is_unreadable(self):
        for section in ("initContainers","serviceBinds","rules","volumeSecrets","volumeType"):
            template=target_template()
            template["containers"][0]["resources"].pop("memory")
            if section=="rules":template["scale"]["rules"]=[{"name":"fixture"}]
            elif section=="volumeSecrets":template["volumes"][0]["secrets"]=[{"secretRef":"fixture"}]
            elif section=="volumeType":template["volumes"][0]["storageType"]="EmptyDir"
            else:template[section]=[{"name":"fixture"}]
            with self.subTest(section=section),self.assertRaises(UnreviewedWritableTemplate):
                component_fingerprints(template)
            with self.subTest(section=section),self.assertRaises(UnreviewedWritableTemplate):
                versioned_fingerprint(template)

    def test_every_reviewed_writable_field_is_captured_not_only_checked_model_tuple(self):
        before = target_template()
        normal = versioned_fingerprint(before)
        mutations = {
            "grace": lambda t: t.update(terminationGracePeriodSeconds=0),
            "revision-suffix": lambda t: t.update(revisionSuffix="other"),
            "scale-cooldown": lambda t: t["scale"].update(cooldownPeriod=123),
            "scale-poll": lambda t: t["scale"].update(pollingInterval=12),
            "scale-min": lambda t: t["scale"].update(minReplicas=1),
            "volume-options": lambda t: t["volumes"][0].update(mountOptions="cache=none"),
            "volume-storage": lambda t: t["volumes"][0].update(storageName="fictional-elsewhere"),
            "mount-subpath": lambda t: t["containers"][1]["volumeMounts"][0].update(subPath="other"),
            "container-order": lambda t: t["containers"].reverse(),
            "env-order": lambda t: t["containers"][0]["env"].reverse(),
            "vendor-period": lambda t: t["containers"][1]["probes"][0].update(periodSeconds=9),
            "vendor-failure": lambda t: t["containers"][1]["probes"][0].update(failureThreshold=2),
            "vendor-initial-delay": lambda t: t["containers"][1]["probes"][0].update(initialDelaySeconds=0),
            "vendor-timeout": lambda t: t["containers"][1]["probes"][0].update(timeoutSeconds=2),
            "vendor-probe-grace": lambda t: t["containers"][1]["probes"][0].update(terminationGracePeriodSeconds=0),
            "vendor-probe-host": lambda t: t["containers"][1]["probes"][0]["tcpSocket"].update(host="fictional-host"),
            "operator-probe": lambda t: t["containers"][0].update(probes=[{"type":"Startup","tcpSocket":{"port":8080},
                "timeoutSeconds":3,"periodSeconds":1,"initialDelaySeconds":1,"successThreshold":1,"failureThreshold":240}]),
        }
        for label, mutate in mutations.items():
            candidate = copy.deepcopy(before)
            mutate(candidate)
            with self.subTest(label=label):
                self.assertNotEqual(normal, versioned_fingerprint(candidate))
        self.assertEqual(normal, versioned_fingerprint(before))

    def test_http_probe_fields_order_and_no_inferred_path_or_whole_probe_defaults(self):
        template = target_template()
        http = {"type":"Liveness","httpGet":{"port":8080,"path":"/healthy",
                                              "httpHeaders":[{"name":"x-fixture","value":"a"},{"name":"x-fixture","value":"b"}]}}
        template["containers"][0]["probes"]=[http]
        baseline=versioned_fingerprint(template)
        explicit=copy.deepcopy(template)
        explicit["containers"][0]["probes"][0]["httpGet"]["scheme"]="HTTP"
        self.assertEqual(baseline,versioned_fingerprint(explicit))
        for change in ("https","path","order","host"):
            altered=copy.deepcopy(explicit)
            get=altered["containers"][0]["probes"][0]["httpGet"]
            if change=="https":get["scheme"]="HTTPS"
            elif change=="path":get.pop("path")
            elif change=="order":get["httpHeaders"].reverse()
            else:get["host"]="fictional.invalid"
            with self.subTest(change=change):
                self.assertNotEqual(baseline,versioned_fingerprint(altered))

    def test_unknown_fields_and_explicit_unsupported_topology_never_silently_disappear(self):
        before=target_template()
        nodes=[
            lambda t:t,
            lambda t:t["scale"],
            lambda t:t["containers"][0],
            lambda t:t["containers"][0]["env"][0],
            lambda t:t["containers"][0]["resources"],
            lambda t:t["containers"][1]["probes"][0],
            lambda t:t["containers"][1]["probes"][0]["tcpSocket"],
            lambda t:t["containers"][1]["volumeMounts"][0],
            lambda t:t["volumes"][0],
        ]
        for i,node in enumerate(nodes):
            candidate=copy.deepcopy(before)
            node(candidate)["unknownWritableOrProviderField"]=None
            with self.subTest(node=i),self.assertRaises(ValueError):
                versioned_fingerprint(candidate)
        for key in ("initContainers","serviceBinds"):
            candidate=copy.deepcopy(before)
            candidate[key]=[{"name":"fictional-unsupported"}]
            with self.subTest(key=key),self.assertRaises(UnreviewedWritableTemplate):
                versioned_fingerprint(candidate)
        candidate=copy.deepcopy(before)
        candidate["scale"]["rules"]=[{"name":"fictional-extra"}]
        with self.assertRaises(UnreviewedWritableTemplate):versioned_fingerprint(candidate)
        candidate=copy.deepcopy(before)
        candidate["volumes"][0]["storageType"]="EmptyDir"
        with self.assertRaises(UnreviewedWritableTemplate):versioned_fingerprint(candidate)

    def test_merge_patch_nested_objects_persist_arrays_replace_and_null_deletes(self):
        before={"scale":{"minReplicas":0,"maxReplicas":1,"cooldownPeriod":123,"pollingInterval":17,
                         "rules":[]},"containers":[{"name":"old","probes":[1]}],"revisionSuffix":"fictional"}
        patch={"scale":{"minReplicas":0,"maxReplicas":1,"rules":[]},"containers":[{"name":"new"}],
               "revisionSuffix":None}
        original=copy.deepcopy((before,patch))
        result=merge_template_patch(before,patch)
        self.assertEqual({"scale":{"minReplicas":0,"maxReplicas":1,"cooldownPeriod":123,"pollingInterval":17,
                                   "rules":[]},"containers":[{"name":"new"}]},result)
        self.assertEqual(original,(before,patch))


if __name__=="__main__":
    unittest.main()
