"""Fictional fixed management metadata only; no Azure, provider or data plane."""

import copy
from contextlib import redirect_stdout
import io
import json
import os
import unittest
from unittest.mock import patch

import worker_topology_inventory as top

SUB = "11111111-1111-4111-8111-111111111111"
TENANT = "22222222-2222-4222-8222-222222222222"
SCOPE = f"/subscriptions/{SUB}/resourceGroups/rg-intelliman-test/providers/"
ENV = SCOPE + "Microsoft.App/managedEnvironments/" + top.ENVIRONMENT
BUS = SCOPE + "Microsoft.ServiceBus/namespaces/" + top.NAMESPACE
PIN = "docker.io/niobiumnz/intelliman@sha256:" + "a" * 64
OTHER = "docker.io/niobiumnz/intelliman@sha256:" + "b" * 64
SENDER_ID = ("33333333-3333-4333-8333-333333333333", "44444444-4444-4444-8444-444444444444")
PRE_ID = ("55555555-5555-4555-8555-555555555555", "66666666-6666-4666-8666-666666666666")


def resource(path, kind, properties, **other):
    return {
        "id": path,
        "name": path.rsplit("/", 1)[1],
        "type": kind,
        "location": "West US 2",
        "properties": properties,
        **other,
    }


def env(name, value):
    return {"name": name, "value": value}


def rule(role, name):
    return {
        "name": name,
        "custom": {
            "type": "azure-servicebus",
            "identity": top.identity_scope(SCOPE, role),
            "metadata": {"namespace": top.NAMESPACE, "queueName": role.queue, "messageCount": "1"},
            "auth": [],
        },
    }


def cron(role):
    return {
        "name": "preprocess-recovery" if role == top.PRE else "publication-recovery",
        "custom": {
            "type": "cron",
            "metadata": {
                "timezone": "Etc/UTC",
                "start": "0 * * * *",
                "end": "15 * * * *",
                "desiredReplicas": "1",
            },
            "identity": None,
        },
    }


class Fixture:
    def __init__(self, *, legacy=False, active=False):
        self.rows = {}
        self.calls = []
        self.put(ENV, top.APP_API, resource(ENV, "Microsoft.App/managedEnvironments", {}))
        self.put(
            BUS,
            top.BUS_API,
            resource(
                BUS, "Microsoft.ServiceBus/namespaces", {"disableLocalAuth": True}, sku={"name": "Basic"}
            ),
        )
        for queue in (top.DISPATCH, top.PREPROCESS):
            path = BUS + "/queues/" + queue
            self.put(
                path,
                top.BUS_API,
                resource(
                    path,
                    "Microsoft.ServiceBus/namespaces/queues",
                    {
                        "status": "Active",
                        "lockDuration": "PT1M",
                        "maxDeliveryCount": 10,
                        "requiresSession": False,
                        "requiresDuplicateDetection": False,
                        "forwardTo": None,
                        "forwardDeadLetteredMessagesTo": None,
                    },
                ),
            )
        for role, identity in ((top.SENDER, SENDER_ID), (top.PRE, PRE_ID)):
            path = top.identity_scope(SCOPE, role)
            self.put(
                path,
                top.IDENTITY_API,
                resource(
                    path,
                    "Microsoft.ManagedIdentity/userAssignedIdentities",
                    {"tenantId": TENANT, "clientId": identity[0], "principalId": identity[1]},
                ),
            )
        self.app(top.SENDER, SENDER_ID, image=OTHER if legacy else PIN, active=active)
        self.app(top.PRE, PRE_ID, image=top.LEGACY_IMAGE if legacy else PIN, legacy=legacy, active=active)
        self.app(top.PROBE, SENDER_ID, image=top.LEGACY_IMAGE, legacy=True)
        self.grant(top.DISPATCH, SENDER_ID, top.RECEIVE, "77777777-7777-4777-8777-777777777777")
        self.grant(top.DISPATCH, SENDER_ID, top.SEND, "66666666-6666-4666-8666-666666666666")
        self.grant(top.PREPROCESS, PRE_ID, top.RECEIVE, "88888888-8888-4888-8888-888888888888")
        self.grant(top.DISPATCH, PRE_ID, top.SEND, "99999999-9999-4999-8999-999999999999")

    def put(self, path, api, value, principal=None):
        self.rows[(path, api, principal)] = value

    def get(self, path, api, *, principal=None):
        self.calls.append((path, api, principal))
        assert (path, api, principal) in self.rows, (path, api, principal)
        v = self.rows[(path, api, principal)]
        return ("Read", copy.deepcopy(v)) if v is not None else ("ManagementAccessDenied", None)

    def app_path(self, role):
        return SCOPE + "Microsoft.App/containerApps/" + role.app

    def app(self, role, identity, *, image, legacy=False, active=False):
        path = self.app_path(role)
        component_path = ENV + "/daprComponents/" + role.component
        values = [
            env("Intelliman__Environment", "TEST"),
            env("Intelliman__Role", role.role),
            env("FictionalPrivateAlias", "never-output-private-value"),
            {"name": "OPENAI_API_KEY", "secretRef": "never-output-secret-name"},
        ]
        if legacy:
            values.append(env("Intelliman__TransportProbeRunId", top.LEGACY_PROBE))
        else:
            values += [
                env("AZURE_CLIENT_ID", identity[0]),
                env("Intelliman__Dapr__PubSubName", role.component),
            ]
            if active or role == top.SENDER:
                values.extend(
                    [
                        env("Intelliman__Dapr__PublisherAppId", "intelliman-edge-test"),
                        env("Intelliman__Dapr__PublisherComponent", "intelliman-edge-queues"),
                    ]
                )
            if role == top.PRE:
                values += [
                    env("Intelliman__Dapr__AppId", role.app),
                    env("Intelliman__Preprocessing__Enabled", str(active)),
                ]
            else:
                values.append(env("Intelliman__Dispatch__Enabled", str(active)))
                values += [env("Intelliman__Dapr__RecoveryPublisherAppId", role.app)]
                values += [
                    env(name, str(active))
                    for name in (
                        "Intelliman__Relay__Enabled",
                        "Intelliman__WhatsApp__Runtime__Enabled",
                        "Intelliman__WhatsApp__Catalog__Enabled",
                        "Intelliman__Relay__DurableDispatch__Enabled",
                        "Intelliman__Relay__PublicationRecovery__Enabled",
                    )
                ]
                if active:
                    values += [
                        env("Intelliman__Relay__PreprocessorDispatch__Enabled", "true"),
                        env("Intelliman__Dapr__PreprocessorPublisherAppId", top.PRE.app),
                        env("Intelliman__Dapr__PreprocessorPublisherComponent", top.PRE.component),
                    ]
        rules = (
            [rule(role, "queue")]
            if legacy
            else (
                [rule(role, "preprocess-queue" if role == top.PRE else "queue"), cron(role)] if active else []
            )
        )
        template = {
            "containers": [{"name": role.container, "image": image, "env": values}],
            "scale": {"minReplicas": 0, "maxReplicas": 1, "rules": rules},
        }
        if role == top.SENDER:
            template["containers"].append(
                {
                    "name": "supervisor",
                    "image": top.VENDOR_IMAGE,
                    "command": ["/usr/local/bin/node"],
                    "args": ["--eval", "never-output-script"],
                    "env": [env("INTELLIMAN_SENDER_MODE", "worker" if active else "standby")],
                }
            )
        d = {"enabled": active or legacy, "appId": role.app, "appPort": 8080, "appProtocol": "http"}
        revision = role.app + "--rev1"
        app = resource(
            path,
            "Microsoft.App/containerApps",
            {
                "environmentId": ENV,
                "workloadProfileName": "Consumption",
                "provisioningState": "Succeeded",
                "runningStatus": "Stopped",
                "latestRevisionName": revision,
                "latestReadyRevisionName": revision,
                "configuration": {
                    "activeRevisionsMode": "Single",
                    "ingress": None,
                    "dapr": d,
                    "secrets": [{"name": "private-name", "value": "never-output-secret-value"}],
                },
                "template": template,
            },
            identity={
                "type": "UserAssigned",
                "userAssignedIdentities": {
                    top.identity_scope(SCOPE, role): {"clientId": identity[0], "principalId": identity[1]}
                },
            },
        )
        self.put(path, top.APP_API, app)
        self.put(
            path + "/revisions",
            top.APP_API,
            {
                "value": [
                    resource(
                        path + "/revisions/" + revision,
                        "Microsoft.App/containerApps/revisions",
                        {"active": True, "replicas": 0, "template": copy.deepcopy(template)},
                    )
                ]
            },
        )
        metadata = {
            "namespaceName": top.NAMESPACE + ".servicebus.windows.net",
            "azureClientId": identity[0],
            "disableEntityManagement": "true",
            "maxActiveMessages": "1",
            "maxConcurrentHandlers": "1",
            "lockRenewalInSec": "20",
            "handlerTimeoutInSec": "60",
        }
        if role == top.PRE and not legacy:
            metadata.update(
                allowedTopics=top.PREPROCESS + "," + top.DISPATCH,
                publishingScopes=role.app + "=" + top.DISPATCH,
                subscriptionScopes=role.app + "=" + top.PREPROCESS,
                lockRenewalInSec="30",
                handlerTimeoutInSec="115",
            )
        self.put(
            component_path,
            top.APP_API,
            resource(
                component_path,
                "Microsoft.App/managedEnvironments/daprComponents",
                {
                    "componentType": "pubsub.azure.servicebus.queues",
                    "version": "v1",
                    "ignoreErrors": False,
                    "scopes": [role.app],
                    "metadata": [{"name": k, "value": v} for k, v in metadata.items()],
                },
            ),
        )

    def grant(self, queue, identity, role_id, assignment):
        path = BUS + "/queues/" + queue
        value = {
            "type": "Microsoft.Authorization/roleAssignments",
            "id": path + "/providers/Microsoft.Authorization/roleAssignments/" + assignment,
            "name": assignment,
            "properties": {
                "scope": path,
                "principalId": identity[1],
                "principalType": "ServicePrincipal",
                "roleDefinitionId": "/subscriptions/"
                + SUB
                + "/providers/Microsoft.Authorization/roleDefinitions/"
                + role_id,
                "condition": None,
            },
        }
        page = (path + "/providers/Microsoft.Authorization/roleAssignments", top.ROLE_API, identity[1])
        self.rows.setdefault(page, {"value": []})["value"].append(value)

    def result(self):
        return top.collect(SCOPE, TENANT, PIN, self)

    def app_body(self, role):
        return self.rows[(self.app_path(role), top.APP_API, None)]

    def revision(self, role):
        return self.rows[(self.app_path(role) + "/revisions", top.APP_API, None)]["value"][0]["properties"]


class WorkerTopologyTests(unittest.TestCase):
    def test_actual_legacy_fixture_shape_is_not_product_acceptance(self):
        f = Fixture(legacy=True)
        r = f.result()
        roles = r["roles"]
        self.assertTrue(r["legacyFixtureObserved"])
        self.assertTrue(r["productIdentitiesDistinct"])
        self.assertTrue(r["bothDispatchersBoundToExpectedIdentity"])
        self.assertEqual("legacy-f06-probe", roles["preprocessor"]["release"])
        self.assertEqual("legacy-f06-probe", roles["legacyDispatcherProbe"]["release"])
        self.assertEqual("other-public-product-role-image", roles["productDispatcher"]["release"])
        self.assertFalse(r["configuredProductShapeObserved"])
        self.assertFalse(r["stoppedProductPreparationObserved"])
        self.assertFalse(r["representativeRuntimeAcceptance"])
        public = json.dumps(r)
        for value in (SUB, TENANT, *SENDER_ID, *PRE_ID, "never-output", "private-name"):
            self.assertNotIn(value, public)
        self.assertEqual(len(set(f.calls)), len(f.calls))

    def test_selected_current_roles_prepared_stopped_not_active(self):
        r = Fixture().result()
        self.assertTrue(r["stoppedProductPreparationObserved"])
        self.assertFalse(r["configuredProductShapeObserved"])
        self.assertFalse(r["representativeRuntimeAcceptance"])
        self.assertTrue(all(v is True for v in r["directExpectedQueueAssignments"].values()))
        self.assertEqual("preprocessor-scoped", r["roles"]["preprocessor"]["component"])

    def test_exact_configured_roles_not_runtime_or_effective_permission_proof(self):
        r = Fixture(active=True).result()
        self.assertTrue(r["configuredProductShapeObserved"])
        self.assertFalse(r["stoppedProductPreparationObserved"])
        for key in (
            "representativeRuntimeAcceptance",
            "effectiveDataPlaneAuthorityProven",
            "providerCall",
            "runtimeStarted",
            "resourceMutation",
        ):
            self.assertFalse(r[key])
        self.assertEqual("queue-and-hourly-recovery", r["roles"]["preprocessor"]["scale"])

    def test_arm_and_literal_switch_spellings_match_across_revision_views(self):
        for active in (True, False):
            fixture = Fixture(active=active)
            for role in (top.SENDER, top.PRE):
                entries = fixture.revision(role)["template"]["containers"][0]["env"]
                for entry in entries:
                    if entry["name"].endswith("__Enabled"):
                        entry["value"] = entry["value"].lower()
            result = fixture.result()
            self.assertEqual(active, result["configuredProductShapeObserved"])
            self.assertEqual(not active, result["stoppedProductPreparationObserved"])

    def test_noncanonical_boolean_input_is_unconfirmed_in_both_views(self):
        for value in (True, 1, "1", "TRUE", " true", "true "):
            fixture = Fixture(active=True)
            for model in (fixture.app_body(top.PRE)["properties"], fixture.revision(top.PRE)):
                entries = model["template"]["containers"][0]["env"]
                next(e for e in entries if e["name"] == "Intelliman__Preprocessing__Enabled")["value"] = value
            self.assertFalse(fixture.result()["configuredProductShapeObserved"])

    def test_identity_and_dapr_overrides_prevent_both_pair_results(self):
        for role in (top.SENDER, top.PRE):
            for active in (True, False):
                for identity, dapr in (
                    ([{"identity": top.identity_scope(SCOPE, role), "lifecycle": "Init"}], {}),
                    ([{"identity": top.identity_scope(SCOPE, role), "lifecycle": "None"}], {}),
                    (False, {}),
                    (None, {"appHealth": {"enabled": True, "path": "/unserved"}}),
                    (None, {"appHealth": {"enabled": 0}}),
                    (None, {"appHealth": {}}),
                    (None, {"enableApiLogging": True}),
                    (None, {"enableApiLogging": 0}),
                ):
                    with self.subTest(role=role.label, active=active, identity=identity, dapr=dapr):
                        fixture = Fixture(active=active)
                        config = fixture.app_body(role)["properties"]["configuration"]
                        config["identitySettings"] = identity
                        config["dapr"].update(dapr)
                        result = fixture.result()
                        self.assertEqual("different", result["roles"][role.label]["productBinding"])
                        self.assertFalse(result["stoppedProductPreparationObserved"])
                        self.assertFalse(result["configuredProductShapeObserved"])

    def test_explicitly_disabled_dapr_options_match_default_policy(self):
        for active in (True, False):
            fixture = Fixture(active=active)
            for role in (top.SENDER, top.PRE):
                config = fixture.app_body(role)["properties"]["configuration"]
                config["identitySettings"] = []
                config["dapr"].update(appHealth={"enabled": False}, enableApiLogging=False)
            result = fixture.result()
            self.assertEqual(active, result["configuredProductShapeObserved"])
            self.assertEqual(not active, result["stoppedProductPreparationObserved"])

    def test_malformed_assignment_does_not_establish_a_different_identity(self):
        for path, entry in (
            ("broken", {"clientId": SENDER_ID[0], "principalId": SENDER_ID[1]}),
            (top.identity_scope(SCOPE, top.PRE), {}),
            (top.identity_scope(SCOPE, top.PRE), {"clientId": PRE_ID[0], "principalId": "broken"}),
        ):
            fixture = Fixture()
            fixture.app_body(top.SENDER)["identity"]["userAssignedIdentities"] = {path: entry}
            result = fixture.result()
            self.assertIsNone(result["roles"]["productDispatcher"]["identityBound"])
            self.assertIsNone(result["bothDispatchersBoundToExpectedIdentity"])
            self.assertFalse(result["stoppedProductPreparationObserved"])

    def test_supervisor_launch_requires_node_and_same_private_script_in_active_revision(self):
        for active in (True, False):
            for field, value in (
                ("command", None),
                ("command", ["other"]),
                ("args", ["--eval", ""]),
                ("args", ["--eval", "never-output-another-script"]),
                ("args", ["--other", "x"]),
            ):
                with self.subTest(field=field, value=value, active=active):
                    fixture = Fixture(active=active)
                    fixture.revision(top.SENDER)["template"]["containers"][1][field] = value
                    result = fixture.result()
                    self.assertFalse(result["configuredProductShapeObserved"])
                    self.assertFalse(result["stoppedProductPreparationObserved"])
                    self.assertNotIn("never-output", json.dumps(result))

    def test_missing_and_different_metadata_never_qualifies(self):
        def bad_identity(f):
            f.app_body(top.PRE)["identity"]["userAssignedIdentities"] = {
                top.identity_scope(SCOPE, top.SENDER): {"clientId": SENDER_ID[0], "principalId": SENDER_ID[1]}
            }

        def bad_component(f):
            f.rows[(ENV + "/daprComponents/" + top.PRE.component, top.APP_API, None)]["properties"][
                "scopes"
            ] = [top.SENDER.app]

        def bad_queue(f):
            f.rows[(BUS + "/queues/" + top.PREPROCESS, top.BUS_API, None)]["properties"][
                "requiresSession"
            ] = True

        def denied_grant(f):
            f.rows[
                (
                    BUS + "/queues/" + top.PREPROCESS + "/providers/Microsoft.Authorization/roleAssignments",
                    top.ROLE_API,
                    PRE_ID[1],
                )
            ] = None

        def bad_revision(f):
            f.revision(top.PRE)["template"]["containers"][0]["image"] = OTHER

        def bad_scope(f):
            f.app_body(top.PRE)["properties"]["environmentId"] = ENV + "-other"

        def bad_scaler(f):
            f.app_body(top.PRE)["properties"]["template"]["scale"]["rules"][0]["custom"]["metadata"][
                "queueName"
            ] = top.DISPATCH

        for alteration in (
            bad_identity,
            bad_component,
            bad_queue,
            denied_grant,
            bad_revision,
            bad_scope,
            bad_scaler,
        ):
            f = Fixture(active=True)
            alteration(f)
            r = f.result()
            self.assertFalse(r["configuredProductShapeObserved"], alteration.__name__)
            self.assertFalse(r["representativeRuntimeAcceptance"])

    def test_queue_only_consumer_is_not_recovery_ready(self):
        f = Fixture(active=True)
        for model in (f.app_body(top.SENDER)["properties"]["template"], f.revision(top.SENDER)["template"]):
            model["scale"]["rules"] = [rule(top.SENDER, "queue")]
        r = f.result()
        self.assertEqual("legacy-or-direct-queue", r["roles"]["productDispatcher"]["scale"])
        self.assertFalse(r["configuredProductShapeObserved"])

    def test_inherited_role_is_not_an_expected_direct_queue_assignment(self):
        f = Fixture(active=True)
        path = BUS + "/queues/" + top.PREPROCESS + "/providers/Microsoft.Authorization/roleAssignments"
        body = f.rows[(path, top.ROLE_API, PRE_ID[1])]
        direct = body["value"][0]
        inherited = copy.deepcopy(direct)
        inherited["name"] = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        rg = SCOPE.split("/providers/", 1)[0]
        inherited["id"] = rg + "/providers/Microsoft.Authorization/roleAssignments/" + inherited["name"]
        inherited["properties"]["scope"] = rg
        body["value"].append(inherited)
        self.assertTrue(f.result()["directExpectedQueueAssignments"]["preprocessorReceive"])
        body["value"] = [inherited]
        result = f.result()
        self.assertFalse(result["directExpectedQueueAssignments"]["preprocessorReceive"])
        self.assertFalse(result["configuredProductShapeObserved"])
        self.assertFalse(result["effectiveDataPlaneAuthorityProven"])

    def test_old_image_without_probe_flag_cannot_be_product(self):
        f = Fixture(legacy=True)
        entry = f.app_body(top.PRE)["properties"]["template"]["containers"][0]["env"]
        entry[:] = [x for x in entry if x["name"] != "Intelliman__TransportProbeRunId"]
        self.assertEqual("legacy-f06-image", f.result()["roles"]["preprocessor"]["release"])

    def test_malformed_known_env_and_ambiguous_revision_are_not_verified(self):
        for mutate in (
            lambda e: e.append(env("intelliman__role", "Preprocessor")),
            lambda e: e.append(env("Intelliman__Role", "Preprocessor")),
            lambda e: e.append({"name": "AZURE_CLIENT_ID", "secretRef": "private"}),
        ):
            f = Fixture()
            mutate(f.app_body(top.PRE)["properties"]["template"]["containers"][0]["env"])
            self.assertFalse(f.result()["stoppedProductPreparationObserved"])
        f = Fixture()
        value = f.rows[(f.app_path(top.PRE) + "/revisions", top.APP_API, None)]["value"]
        value.append(copy.deepcopy(value[0]))
        self.assertFalse(f.result()["stoppedProductPreparationObserved"])

    def test_untyped_false_or_missing_queue_configuration_is_unknown(self):
        for field in (
            "requiresSession",
            "requiresDuplicateDetection",
            "maxDeliveryCount",
            "forwardTo",
            "forwardDeadLetteredMessagesTo",
        ):
            for value in (0.0, False, [], {}, None, ""):
                if field.startswith("forward") and value in (None, ""):
                    continue
                if field.startswith("requires") and value is False:
                    continue
                with self.subTest(field=field, value=value):
                    f = Fixture()
                    props = f.rows[(BUS + "/queues/" + top.DISPATCH, top.BUS_API, None)]["properties"]
                    if value is None:
                        del props[field]
                    else:
                        props[field] = value
                    result = f.result()
                    self.assertIsNone(result["queueConfigurationMatches"][top.DISPATCH])
                    self.assertFalse(result["stoppedProductPreparationObserved"])

    def test_ambiguous_component_or_secret_reference_never_qualifies(self):
        for field, values in (
            ("ignoreErrors", [None, 0, [], True]),
            ("secrets", [False, 0, {}, "", ["name"]]),
            ("secretStoreComponent", [False, 0, {}, [], "store"]),
            ("secretRef", [False, 0, {}, [], "name"]),
        ):
            for value in values:
                with self.subTest(field=field, value=value):
                    f = Fixture(active=True)
                    p = f.rows[(ENV + "/daprComponents/" + top.PRE.component, top.APP_API, None)][
                        "properties"
                    ]
                    if field == "secretRef":
                        p = p["metadata"][0]
                    p[field] = value
                    r = f.result()
                    self.assertEqual(top.UNKNOWN, r["roles"]["preprocessor"]["component"])
                    self.assertFalse(r["configuredProductShapeObserved"])

    def test_dispatcher_recovery_send_is_independently_required_from_the_same_page(self):
        path = BUS + "/queues/" + top.DISPATCH + "/providers/Microsoft.Authorization/roleAssignments"
        page = (path, top.ROLE_API, SENDER_ID[1])
        for active in (True, False):
            for change in ("missing", "inherited", "condition", "duplicate", "other-principal", "no-receive"):
                with self.subTest(active=active, change=change):
                    f = Fixture(active=active)
                    rows = f.rows[page]["value"]
                    send = rows[1]
                    if change == "missing":
                        rows.pop()
                    elif change == "inherited":
                        send["properties"]["scope"] = BUS
                        send["id"] = BUS + "/providers/Microsoft.Authorization/roleAssignments/" + send["name"]
                    elif change == "condition":
                        send["properties"]["condition"] = "restricted"
                    elif change == "duplicate":
                        f.grant(top.DISPATCH, SENDER_ID, top.SEND, "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
                    elif change == "other-principal":
                        send["properties"]["principalId"] = PRE_ID[1]
                    else:
                        rows.pop(0)
                    result = f.result()
                    self.assertEqual(1, f.calls.count(page))
                    grants = result["directExpectedQueueAssignments"]
                    self.assertTrue(grants["preprocessorSend"])
                    if change in ("missing", "inherited"):
                        self.assertIs(grants["dispatcherRecoverySend"], False)
                        self.assertIs(grants["dispatcherReceive"], True)
                    elif change == "no-receive":
                        self.assertIs(grants["dispatcherRecoverySend"], True)
                        self.assertIs(grants["dispatcherReceive"], False)
                    else:
                        self.assertIsNone(grants["dispatcherRecoverySend"])
                    self.assertFalse(result["configuredProductShapeObserved"])
                    self.assertFalse(result["stoppedProductPreparationObserved"])

    def test_competing_roles_are_rejected_even_when_both_revision_views_agree(self):
        for role in (top.PRE, top.SENDER):
            for active in (False, True):
                for field in (*top.COMPETING_FLAGS, *top.DISPATCH_OPTIONS, "Intelliman__StartupProbeRunId",
                              "Intelliman__DirectProbe__RunId", "Intelliman__Relay__Enabled__Child",
                              "DOTNET_Intelliman__Invitation__Enabled", "ASPNETCORE_Intelliman__Role",
                              "Intelliman:GroupAdministration:Enabled"):
                    with self.subTest(role=role.label, active=active, field=field):
                        f = Fixture(active=active)
                        for model in (f.app_body(role)["properties"], f.revision(role)):
                            model["template"]["containers"][0]["env"].append(env(field, "True"))
                        result = f.result()
                        compatible = (active and role == top.SENDER
                                      and field == "Intelliman__Relay__RecoveryControl__Enabled")
                        self.assertEqual(compatible, result["configuredProductShapeObserved"])
                        self.assertFalse(result["stoppedProductPreparationObserved"])

    def test_target_history_requires_the_paired_node_literal_and_consuming_control(self):
        for active, control, server, supervisor, valid in (
            (True, True, "True", "true", True),
            (True, True, "true", None, False),
            (True, True, None, "true", False),
            (True, True, "true", "True", False),
            (True, True, "true", "false", False),
            (True, True, "false", "true", False),
            (True, False, "true", "true", False),
            (False, False, "false", "false", True),
            (False, False, "False", "False", True),
            (False, False, "true", "true", False),
        ):
            with self.subTest(active=active, control=control, server=server, supervisor=supervisor):
                f = Fixture(active=active)
                for model in (f.app_body(top.SENDER)["properties"], f.revision(top.SENDER)):
                    worker, guard = model["template"]["containers"]
                    if control:
                        worker["env"].append(env("Intelliman__Relay__RecoveryControl__Enabled", "true"))
                    if server is not None:
                        worker["env"].append(env("Intelliman__Relay__HistoryRecovery__TargetEnabled", server))
                    if supervisor is not None:
                        guard["env"].append(env("INTELLIMAN_TARGET_HISTORY_ENABLED", supervisor))
                result = f.result()
                self.assertEqual(valid and active, result["configuredProductShapeObserved"])
                self.assertEqual(valid and not active, result["stoppedProductPreparationObserved"])

    def test_supervisor_history_participates_in_revision_agreement(self):
        f = Fixture(active=True)
        f.revision(top.SENDER)["template"]["containers"][1]["env"].append(
            env("INTELLIMAN_TARGET_HISTORY_ENABLED", "true")
        )
        result = f.result()
        self.assertIs(result["roles"]["productDispatcher"]["revisionProjectionMatches"], False)
        self.assertFalse(result["configuredProductShapeObserved"])

    def test_consuming_notice_overlay_with_control_remains_compatible(self):
        f = Fixture(active=True)
        for model in (f.app_body(top.SENDER)["properties"], f.revision(top.SENDER)):
            for option in ("SessionNotices", "RecoveryControl"):
                model["template"]["containers"][0]["env"].append(env("Intelliman__Relay__" + option + "__Enabled", "true"))
        self.assertTrue(f.result()["configuredProductShapeObserved"])

    def test_repair_requires_recovery_control_in_both_dispatcher_views(self):
        for control in (None, "False", "True"):
            for revision_control in (None, "false", "true"):
                with self.subTest(desired=control, revision=revision_control):
                    f = Fixture(active=True)
                    for model, value in ((f.app_body(top.SENDER)["properties"], control),
                                         (f.revision(top.SENDER), revision_control)):
                        entries = model["template"]["containers"][0]["env"]
                        entries.append(env("Intelliman__Relay__DurableDispatch__RepairExecution__Enabled", "true"))
                        if value is not None:
                            entries.append(env("Intelliman__Relay__RecoveryControl__Enabled", value))
                    self.assertEqual(control == "True" and revision_control == "true",
                                     f.result()["configuredProductShapeObserved"])

    def test_both_workers_require_direct_host_pipeline_and_own_native_name(self):
        for role in (top.PRE, top.SENDER):
            for active in (False, True):
                for mode, name, valid in (("Direct", role.app, True), ("Preprocess", role.app, False),
                                           ("", role.app, False), ("Direct", "another-app", False)):
                    with self.subTest(role=role.label, active=active, pipeline=mode, app=name):
                        f = Fixture(active=active)
                        for model in (f.app_body(role)["properties"], f.revision(role)):
                            entries = model["template"]["containers"][0]["env"]
                            entries.extend([env("Intelliman__PipelineMode", mode), env("CONTAINER_APP_NAME", name)])
                        result = f.result()
                        self.assertEqual(valid and active, result["configuredProductShapeObserved"])
                        self.assertEqual(valid and not active, result["stoppedProductPreparationObserved"])

    def test_projected_switches_reject_one_sided_changes_and_allow_explicit_off(self):
        for role in (top.PRE, top.SENDER):
            f = Fixture(active=True)
            for model in (f.app_body(role)["properties"], f.revision(role)):
                model["template"]["containers"][0]["env"].extend(
                    env(field, "False") for field in (*top.COMPETING_FLAGS, *top.DISPATCH_OPTIONS)
                )
                if role == top.SENDER:
                    model["template"]["containers"][1]["env"].append(env("INTELLIMAN_TARGET_HISTORY_ENABLED", "false"))
            self.assertTrue(f.result()["configuredProductShapeObserved"])
            f.revision(role)["template"]["containers"][0]["env"][-1]["value"] = "True"
            self.assertFalse(f.result()["configuredProductShapeObserved"])

    def test_only_unconditional_exact_queue_grants(self):
        for key, value in (
            ("conditionVersion", "2.0"),
            ("condition", False),
            ("condition", "x"),
            ("delegatedManagedIdentityResourceId", "another-scope"),
            ("type", "other"),
        ):
            with self.subTest(key=key):
                f = Fixture()
                path = BUS + "/queues/" + top.DISPATCH + "/providers/Microsoft.Authorization/roleAssignments"
                item = f.rows[(path, top.ROLE_API, PRE_ID[1])]["value"][0]
                (item if key == "type" else item["properties"])[key] = value
                r = f.result()
                self.assertIsNone(r["directExpectedQueueAssignments"]["preprocessorSend"])
                self.assertFalse(r["stoppedProductPreparationObserved"])

    def test_wrong_revision_type_even_for_inactive_revision_is_unconfirmed(self):
        for active in (True, False):
            f = Fixture()
            items = f.rows[(f.app_path(top.SENDER) + "/revisions", top.APP_API, None)]["value"]
            if not active:
                other = copy.deepcopy(items[0])
                other["properties"]["active"] = False
                other["name"] += "x"
                other["id"] += "x"
                items.append(other)
            items[-1]["type"] = "Microsoft.App/containerApps"
            r = f.result()
            self.assertIsNone(r["roles"]["productDispatcher"]["stoppedZero"])
            self.assertFalse(r["stoppedProductPreparationObserved"])

    def test_container_names_and_supervisor_must_be_unambiguous_in_both_templates(self):
        for name in (None, "", "supervisor", "dispatcher", "DISPATCHER", "extra"):
            for desired in (False, True):
                with self.subTest(name=name, desired=desired):
                    f = Fixture()
                    model = f.app_body(top.SENDER)["properties"] if desired else f.revision(top.SENDER)
                    model["template"]["containers"].append({"name": name, "image": "other-image"})
                    self.assertFalse(f.result()["stoppedProductPreparationObserved"])
        f = Fixture()
        for model in (f.app_body(top.SENDER)["properties"], f.revision(top.SENDER)):
            model["template"]["containers"][1]["env"][0]["value"] = "worker"
        self.assertFalse(f.result()["stoppedProductPreparationObserved"])

    def test_unknown_identity_is_not_evidence_of_sharing_or_isolation(self):
        f = Fixture()
        f.rows[(top.identity_scope(SCOPE, top.SENDER), top.IDENTITY_API, None)] = None
        r = f.result()
        self.assertIsNone(r["bothDispatchersBoundToExpectedIdentity"])
        self.assertIsNone(r["productIdentitiesDistinct"])
        self.assertFalse(r["stoppedProductPreparationObserved"])
        f = Fixture()
        for role in (top.PROBE, top.SENDER):
            f.app_body(role)["identity"] = copy.deepcopy(f.app_body(top.PRE)["identity"])
        r = f.result()
        self.assertFalse(r["bothDispatchersBoundToExpectedIdentity"])
        self.assertNotIn("legacyDispatcherSharesProductIdentity", r)
        self.assertFalse(r["stoppedProductPreparationObserved"])

    def test_shared_principal_cannot_qualify_or_repeat_a_role_request(self):
        f = Fixture()
        f.rows[(top.identity_scope(SCOPE, top.PRE), top.IDENTITY_API, None)]["properties"]["principalId"] = (
            SENDER_ID[1]
        )
        r = f.result()
        self.assertFalse(r["productIdentitiesDistinct"])
        self.assertFalse(r["stoppedProductPreparationObserved"])
        self.assertEqual(len(set(f.calls)), len(f.calls))

    def test_configured_pair_requires_recovery_and_independent_publisher_contract(self):
        for field in (
            *top.SENDER_FLAGS,
            "Intelliman__Dapr__PreprocessorPublisherAppId",
            "Intelliman__Dapr__PublisherComponent",
            "Intelliman__Dapr__RecoveryPublisherAppId",
        ):
            with self.subTest(field=field):
                f = Fixture(active=True)
                for model in (f.app_body(top.SENDER)["properties"], f.revision(top.SENDER)):
                    envs = model["template"]["containers"][0]["env"]
                    next(x for x in envs if x["name"] == field)["value"] = "false"
                self.assertFalse(f.result()["configuredProductShapeObserved"])

    def test_native_output_is_one_redacted_receipt_bound_to_invoking_source(self):
        settings = {
            "GITHUB_REPOSITORY": top.REPOSITORY,
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_REF_PROTECTED": "true",
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_RUN_ATTEMPT": "1",
            "STAGE": "TEST",
            "EXPECTED_TENANT": TENANT,
            "EXPECTED_SUBSCRIPTION": SUB,
            "VERIFY_ROLE_TOPOLOGY": "true",
            "GITHUB_SHA": "a" * 40,
            "GITHUB_RUN_ID": "123",
        }

        def scope(stage):
            self.assertEqual("TEST", stage)
            print("never-output-diagnostic")
            return SCOPE

        out = io.StringIO()
        with (
            patch.dict(os.environ, settings, clear=True),
            patch.object(top, "require_scope", scope),
            patch.object(top.azure, "az", return_value="never-output-token"),
            patch.object(top, "ArmReader", return_value=Fixture()),
            redirect_stdout(out),
        ):
            top.main()
        r = json.loads(out.getvalue())
        self.assertEqual(("a" * 40, 123, 1), (r["source"], r["run"], r["attempt"]))
        for value in (SUB, TENANT, *SENDER_ID, *PRE_ID, "never-output", "private-name"):
            self.assertNotIn(value, out.getvalue())

    def test_bound_starts_no_more_management_reads_after_budget(self):
        f = Fixture()
        ticks = iter([0, 0, 91, 91])
        reader = top.BoundedReader(f, now=lambda: next(ticks))
        self.assertEqual((top.UNKNOWN, None), reader.get(ENV, top.APP_API))
        self.assertEqual((top.UNKNOWN, None), reader.get(BUS, top.BUS_API))
        self.assertEqual(1, len(f.calls))

    def test_native_entry_requires_explicit_test_mode_before_identity(self):
        base = {
            "GITHUB_REPOSITORY": top.REPOSITORY,
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_REF_PROTECTED": "true",
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_RUN_ATTEMPT": "1",
            "STAGE": "TEST",
            "VERIFY_ROLE_TOPOLOGY": "true",
            "GITHUB_SHA": "a" * 40,
            "GITHUB_RUN_ID": "123",
        }
        for changed in (
            {"STAGE": "PROD"},
            {"VERIFY_ROLE_TOPOLOGY": "false"},
            {"GITHUB_EVENT_NAME": "schedule"},
            {"GITHUB_RUN_ATTEMPT": "2"},
        ):
            with (
                patch.dict(os.environ, {**base, **changed}, clear=True),
                patch(
                    "worker_topology_inventory.require_scope",
                    side_effect=AssertionError("No identity admission"),
                ),
                self.assertRaises(ValueError),
            ):
                top.main()


if __name__ == "__main__":
    unittest.main()
