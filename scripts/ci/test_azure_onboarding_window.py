import json
import os
import unittest
from dataclasses import replace
from copy import deepcopy
from email.message import Message
from io import BytesIO, StringIO
from onboarding_release_schema import COMMON
from hosted_release import VerifiedOnboardingRelease
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import azure_onboarding_window as native
from onboarding_window import Lease, OperationInProgress, Snapshot
from test_hosted_operator_policy import expect, meta, SUB
from test_onboarding_window import START, REV, SOURCE


class AzureWindowTests(unittest.TestCase):
    def test_error_beside_revision_data_is_never_a_complete_inventory(self):
        model = expect()
        path = model.app_id + "/revisions"
        row, = meta(model)[2]
        more = "https://management.azure.com" + path + "?api-version=" + native.APP_API + "&pageSize=1&skipToken=one"
        other = {"name": model.name + "--other", "id": path + "/" + model.name + "--other",
                 "properties": {"active": False, "replicas": 1}}
        for error in (None, {}, {"code": "Incomplete"}):
            for page in ({"value": [row], "error": error}, {"value": [dict(row, error=error)]}):
                for responses in ([page], [dict(page, nextLink=more)], [{"value": [other], "nextLink": more}, page]):
                    incomplete = []
                    with self.subTest(pages=len(responses), error=error), \
                            patch.object(native.azure, "az", side_effect=responses) as get, self.assertRaises(RuntimeError):
                        native.azure.get_list(path, native.APP_API, incomplete.extend)
                    self.assertEqual(len(responses), get.call_count)
                    self.assertEqual([item for response in responses for item in response["value"]], incomplete)

    def test_only_ordinary_test_inspection_labels_failure_and_discloses_no_values(self):
        model = expect()
        app, auth, rows = meta(model)
        prefix = "https://management.azure.com" + model.app_id + "/revisions?api-version=" + native.APP_API
        link = prefix + "&pageSize=1&skipToken=private"
        first = {"value": rows, "nextLink": link}
        cases = [
            ([RuntimeError("private")], {}, "first-read"),
            ([{"value": rows, "error": "private"}], {}, "first-envelope"),
            ([dict(first, nextLink="private")], {}, "continuation-resource"),
            ([dict(first, nextLink=link.lower())], {}, "continuation-case"),
            ([dict(first, nextLink=link + "?")], {}, "continuation-format"),
            ([first, RuntimeError("private")], {}, "continuation-read"),
            ([first, {"value": rows, "error": "private"}], {}, "page-error"),
            ([first, {"value": [dict(rows[0], error="private")]}], {}, "page-row-error"),
            ([first, {"error": "private"}], {}, "page-error"),
            ([first, "private"], {}, "page-not-object"),
            ([first, {"private": 1}], {}, "page-missing-list"),
            ([first, {"value": "private"}], {}, "page-invalid-list"),
            ([first, {"value": rows * 2}], {}, "page-oversized"),
            ([dict(first, value=[])], {}, "page-empty-first"),
            ([first, {"value": [], "nextLink": "private"}], {}, "page-empty-continuing"),
            ([first, {"value": []}], {}, "page-empty-after-full"),
            ([dict(first, nextLink=link.replace("pageSize=1", "pageSize=2")), {"value": [], "nextLink": None}],
             {}, "page-empty-after-short"),
            ([first, {"value": rows}], {}, "revision-identity"),
            ([{"value": [dict(rows[0], properties={})]}], {}, "revision-status"),
            ([{"value": [dict(rows[0], properties={"active": False, "replicas": 0})]}], {}, "active-revision-and-replicas"),
            ([{"value": rows}], None, "tag-map"),
            ([{"value": rows}], {"INTELLIMAN-Operator-other": "private"}, "tag-map"),
            ([{"value": rows}], {"intelliman-operator-phase": "private"}, "lease"),
        ]
        env = dict(GITHUB_REPOSITORY=native.REPO, GITHUB_REF="refs/heads/main", GITHUB_RUN_ATTEMPT="1",
                   GITHUB_EVENT_NAME="workflow_dispatch", STAGE="TEST", OPERATION="inspect")
        for pages, tags, expected in cases:
            with self.subTest(phase=expected), patch.dict(os.environ, env, clear=True), \
                    patch.object(native, "require_scope", return_value=model.scope), \
                    patch.object(native, "expected", return_value=model), \
                    patch.object(native.azure, "read_resource", side_effect=[app, {"properties": {"tags": tags}}, auth]), \
                    patch.object(native.azure, "az", side_effect=pages) as get, patch.object(native, "once") as write, \
                    patch.object(native, "report") as report, patch("sys.stderr", new_callable=StringIO) as errors:
                with self.assertRaisesRegex(RuntimeError, "^Incomplete TEST observation[.]$"):
                    native.main()
                if expected == native.REVISION_PREFIX_PHASE:
                    failure, aggregate = errors.getvalue().splitlines()
                    self.assertEqual("TEST inspection failed during " + expected, failure)
                    self.assertTrue(aggregate.startswith("TEST revision prefix diagnostic "))
                    value = json.loads(aggregate.removeprefix("TEST revision prefix diagnostic "))
                    self.assertEqual({
                        "schema": 1, "observation": "incomplete-revision-prefix", "terminalCategory": expected,
                        "inventoryComplete": False, "stoppedReleaseAccepted": False,
                        "appScopeVerified": True, "returnedRows": 1, "rowCountWithinLimit": True,
                        "observedPrefixRowsVerified": True, "observedActiveRevisions": 1,
                        "observedInactiveRevisions": 0, "observedRevisionsWithPositiveReplicas": 0,
                        "configuredMaxInactiveRevisions": None, "observedInactiveMatchesConfiguredMaximum": None,
                        "latestRevisionListedInObservedPrefix": True, "latestReadyRevisionListedInObservedPrefix": True,
                    }, value)
                else:
                    self.assertEqual("TEST inspection failed during " + expected + "\n", errors.getvalue())
                self.assertEqual(len(pages), get.call_count)
                write.assert_not_called()
                report.assert_not_called()
        for stage, operation in (("PROD", "inspect"), ("TEST", "inspect-stopped")):
            with patch.object(native, "require_scope", side_effect=ValueError("private")), \
                    patch("sys.stderr", new_callable=StringIO) as errors:
                with self.assertRaises(ValueError):
                    native.inspect_status(stage, operation)
                self.assertEqual("", errors.getvalue())

    def test_prefix_aggregate_observes_retention_and_replicas_without_admitting_or_reading_again(self):
        model = expect()
        app, _, rows = meta(model)
        app["type"] = "Microsoft.App/containerApps"
        app["properties"]["configuration"]["maxInactiveRevisions"] = 2
        app["properties"]["latestReadyRevisionName"] = model.name + "--other"
        # A positive inactive replica is observed, not erased by an inferred
        # stopped state or an empty terminal page.
        for index, replicas in ((1, 0), (2, 1)):
            name = model.name + "--old" + str(index)
            rows.append({"id": model.app_id + "/revisions/" + name, "name": name,
                         "type": "Microsoft.App/containerApps/revisions",
                         "properties": {"active": False, "replicas": replicas,
                                        "template": {"private": "fictional-not-for-output"}}})
        rows[0]["type"] = "Microsoft.App/containerApps/revisions"
        url = "https://management.azure.com" + model.app_id + "/revisions?api-version=" + native.APP_API
        next_link = url + "&pageSize=3&skipToken=fictionalPrivateCursor"
        with patch.object(native, "require_scope", return_value=model.scope),                 patch.object(native, "expected", return_value=model),                 patch.object(native.azure, "read_resource", return_value=app) as read,                 patch.object(native.azure, "az", side_effect=[{"value": rows, "nextLink": next_link}, {"value": []}]) as get,                 patch.object(native, "once") as write, patch.object(native, "report") as report,                 patch("sys.stderr", new_callable=StringIO) as errors:
            with self.assertRaisesRegex(RuntimeError, "^Incomplete TEST observation[.]$"):
                native.inspect_status("TEST", "inspect")
            read.assert_called_once_with(model.app_id, native.APP_API)
            self.assertEqual([call.args for call in get.call_args_list], [("rest", "--method", "get", "--url", item) for item in (url, next_link)])
            write.assert_not_called()
            report.assert_not_called()
            failure, data = errors.getvalue().splitlines()
            self.assertEqual("TEST inspection failed during page-empty-after-full", failure)
            value = json.loads(data.removeprefix("TEST revision prefix diagnostic "))
            self.assertEqual(3, value["returnedRows"])
            self.assertEqual((1, 2, 1), (value["observedActiveRevisions"], value["observedInactiveRevisions"], value["observedRevisionsWithPositiveReplicas"]))
            self.assertEqual(2, value["configuredMaxInactiveRevisions"])
            self.assertIs(value["observedInactiveMatchesConfiguredMaximum"], True)
            self.assertIs(value["latestRevisionListedInObservedPrefix"], True)
            self.assertIs(value["latestReadyRevisionListedInObservedPrefix"], False)
            self.assertIs(value["inventoryComplete"], False)
            self.assertIs(value["stoppedReleaseAccepted"], False)
            for private in (model.app_id, model.name, next_link, "fictionalPrivateCursor", "fictional-not-for-output"):
                self.assertNotIn(private, data)

    def test_prefix_aggregate_distinguishes_unknown_scope_rows_settings_and_references(self):
        model = expect()
        app, _, rows = meta(model)
        for field, invalid in (("id", "wrong"), ("type", "Other.Kind/app"), ("type", None), ("name", "conflicting")):
            other = deepcopy(app)
            other[field] = invalid
            result = native.revision_prefix_diagnostic(other, rows, model)
            self.assertIs(result["appScopeVerified"], False)
            self.assertIsNone(result["returnedRows"])
        other = deepcopy(app)
        other["properties"]["environmentId"] = "wrong"
        self.assertIs(native.revision_prefix_diagnostic(other, rows, model)["appScopeVerified"], False)
        other = deepcopy(app)
        other["properties"]["error"] = None
        self.assertIs(native.revision_prefix_diagnostic(other, rows, model)["appScopeVerified"], False)
        self.assertIs(native.revision_prefix_diagnostic(app, rows, expect("PROD"))["appScopeVerified"], False)
        for change in ({"type": "Other.Kind/revision"}, {"type": None}, {"error": {}}, {"id": "wrong"},
                       {"properties": {"active": 1, "replicas": 0}}, {"properties": {"active": True, "replicas": False}},
                       {"properties": {"active": True, "replicas": 0, "error": None}}):
            result = native.revision_prefix_diagnostic(app, [{**rows[0], **change}], model)
            self.assertIs(result["appScopeVerified"], True)
            self.assertEqual(1, result["returnedRows"])
            self.assertIs(result["observedPrefixRowsVerified"], False)
            self.assertIsNone(result["observedActiveRevisions"])
            self.assertIsNone(result["observedRevisionsWithPositiveReplicas"])
        self.assertIs(native.revision_prefix_diagnostic(app, rows * 2, model)["observedPrefixRowsVerified"], False)
        too_many = native.revision_prefix_diagnostic(app, [rows[0]] * (native.MAX_DIAGNOSTIC_ROWS + 1), model)
        self.assertIs(too_many["rowCountWithinLimit"], False)
        self.assertIsNone(too_many["returnedRows"])
        for maximum in (None, False, "100", -1, 2147483648, 0, 100):
            other = deepcopy(app)
            other["properties"]["configuration"]["maxInactiveRevisions"] = maximum
            other["properties"]["latestRevisionName"] = "foreign-private-name"
            del other["properties"]["latestReadyRevisionName"]
            value = native.revision_prefix_diagnostic(other, rows, model)
            expected = maximum if type(maximum) is int and 0 <= maximum <= 2147483647 else None
            self.assertEqual(expected, value["configuredMaxInactiveRevisions"])
            self.assertIs(value["observedInactiveMatchesConfiguredMaximum"], None if expected is None else expected == 0)
            self.assertIsNone(value["latestRevisionListedInObservedPrefix"])
            self.assertIsNone(value["latestReadyRevisionListedInObservedPrefix"])
            self.assertIs(value["inventoryComplete"], False)
            self.assertIs(value["stoppedReleaseAccepted"], False)

    def test_prefix_aggregate_refuses_competing_interpreted_field_spellings_only(self):
        model = expect()
        app, _, rows = meta(model)
        for key, value in (("Id", model.app_id), ("Type", "Microsoft.App/containerApps"),
                           ("Error", None), ("Identity", {}), ("EnvironmentId", model.environment_id)):
            changed = {**app, key: value}
            result = native.revision_prefix_diagnostic(changed, rows, model)
            self.assertIs(result["appScopeVerified"], False)
            self.assertIsNone(result["returnedRows"])
        for path, key in (("properties", "EnvironmentId"), ("properties", "LatestRevisionName"),
                          ("properties", "Error"), ("identity", "Type"), ("identity", "UserAssignedIdentities")):
            changed = deepcopy(app)
            changed[path][key] = "conflicting-irrelevant-value"
            self.assertIs(native.revision_prefix_diagnostic(changed, rows, model)["appScopeVerified"], False)
        changed = deepcopy(app)
        next(iter(changed["identity"]["userAssignedIdentities"].values()))["ClientId"] = "conflict"
        self.assertIs(native.revision_prefix_diagnostic(changed, rows, model)["appScopeVerified"], False)
        for key in ("Id", "Type", "Error", "Active", "replicas"):
            result = native.revision_prefix_diagnostic(app, [{**rows[0], key: "conflict"}], model)
            self.assertIs(result["observedPrefixRowsVerified"], False)
            self.assertIsNone(result["observedActiveRevisions"])
        for key in ("Active", "Replicas", "Error", "Id"):
            row = deepcopy(rows[0])
            row["properties"][key] = "conflict"
            result = native.revision_prefix_diagnostic(app, [row], model)
            self.assertIs(result["observedPrefixRowsVerified"], False)
            self.assertIsNone(result["observedRevisionsWithPositiveReplicas"])
        # Optional retention ambiguity never supplies a maximum and does not
        # erase independently validated returned row counts.
        for key in ("MaxInactiveRevisions", "Error", "error"):
            changed = deepcopy(app)
            changed["properties"]["configuration"].update(maxInactiveRevisions=0, **{key: None})
            result = native.revision_prefix_diagnostic(changed, rows, model)
            self.assertIs(result["observedPrefixRowsVerified"], True)
            self.assertIsNone(result["configuredMaxInactiveRevisions"])
            self.assertIsNone(result["observedInactiveMatchesConfiguredMaximum"])
        changed = {**app, "unrelatedPrivateMetadata": "never-reflect-this"}
        result = native.revision_prefix_diagnostic(changed, [{**rows[0], "other": "never-reflect-this"}], model)
        self.assertIs(result["observedPrefixRowsVerified"], True)
        self.assertNotIn("never-reflect-this", json.dumps(result))

    def test_optional_prefix_diagnostic_failure_never_replaces_original_refusal(self):
        model = expect()
        app, _, rows = meta(model)
        url = "https://management.azure.com" + model.app_id + "/revisions?api-version=" + native.APP_API
        link = url + "&pageSize=1&skipToken=private"
        with patch.object(native, "require_scope", return_value=model.scope),                 patch.object(native, "expected", return_value=model), patch.object(native.azure, "read_resource", return_value=app),                 patch.object(native.azure, "az", side_effect=[{"value": rows, "nextLink": link}, {"value": []}]) as get,                 patch.object(native, "revision_prefix_diagnostic", side_effect=RuntimeError("private")),                 patch.object(native, "once") as write, patch.object(native, "report") as report,                 patch("sys.stderr", new_callable=StringIO) as errors:
            with self.assertRaisesRegex(RuntimeError, "^Incomplete TEST observation[.]$"):
                native.inspect_status("TEST", "inspect")
            self.assertEqual(2, get.call_count)
            self.assertEqual("TEST inspection failed during page-empty-after-full\n", errors.getvalue())
            write.assert_not_called()
            report.assert_not_called()

    def test_rejected_terminal_page_preserves_every_scoped_row_and_any_short_page(self):
        model = expect()
        path = model.app_id + "/revisions"
        base = "https://management.azure.com" + path + "?api-version=" + native.APP_API + "&pageSize=2&skipToken="
        active, = meta(model)[2]
        def prior(i):
            name = model.name + "--old" + str(i)
            return {"id": path + "/" + name, "name": name, "properties": {"active": False, "replicas": 0}}

        for first, last, label in [
            ([active], {"value": []}, "page-empty-after-short"),
            ([active, prior(0)], {"value": [], "nextLink": None}, "page-empty-after-full"),
            ([active], {"value": [], "error": None}, "page-error"),
            ([active], {"value": [dict(prior(3), error={})]}, "page-row-error"),
        ]:
            phases, partial = [], []
            second = [prior(1), prior(2)]
            pages = [{"value": first, "nextLink": base + "one"},
                     {"value": second, "nextLink": base + "two"}, last]
            with self.subTest(label=label), patch.object(native.azure, "az", side_effect=pages) as get, \
                    self.assertRaisesRegex(RuntimeError, "^Invalid TEST revision page[.]$"):
                native.azure.get_list(path, observe_incomplete=partial.append, phase=phases.append)
            self.assertEqual(3, get.call_count)
            self.assertEqual(label, phases[-1])
            self.assertEqual([first + second + last["value"]], partial)

    def test_successful_test_inspection_distinguishes_present_and_absent_window(self):
        model = expect()
        app, auth, rows = meta(model)
        lease = Lease("123/1", START, REV, SOURCE)
        for tags, policy, verified in (({}, auth, True), (lease.tags, auth, True),
                                       ({}, dict(auth, error={"code": "Incomplete"}), False)):
            with patch.object(native, "require_scope", return_value=model.scope), \
                    patch.object(native, "expected", return_value=model), \
                    patch.object(native.azure, "read_resource", side_effect=[app, {"properties": {"tags": tags}}, policy]), \
                    patch.object(native.azure, "az", return_value={"value": rows}), patch.object(native, "once") as write, \
                    patch.object(native, "report") as report, patch("sys.stderr", new_callable=StringIO) as errors:
                native.inspect_status("TEST", "inspect")
                self.assertEqual("", errors.getvalue())
                report.assert_called_once_with({"environment": "TEST", "status": "Stopped", "replicas": 0,
                    "nativeAuthenticationVerified": verified, "ownedWindowPresent": bool(tags),
                    "deadlineUtc": tags.get("intelliman-operator-deadline")})
                write.assert_not_called()

    def test_operator_inventory_requires_every_test_revision_page(self):
        model = expect()
        app, auth, revisions = meta(model)
        path = model.app_id + "/revisions"
        url = "https://management.azure.com" + path + "?api-version=" + native.APP_API
        more = url + "&pageSize=20&skipToken=fictional%2Bcursor"
        prior = []
        for i in range(20):
            name = model.name + "--retired" + str(i)
            prior.append({"name": name, "id": path + "/" + name, "properties": {"active": False, "replicas": 0}})
        tags = {"properties": {"tags": {}}}
        for active_first in (True, False):
            rows = revisions + prior if active_first else prior + revisions
            pages = [{"value": rows[:20], "nextLink": more}, {"value": rows[20:]}]
            with self.subTest(active_first=active_first), patch.object(native.azure, "az", side_effect=pages) as get, \
                    patch.object(native.azure, "read_resource", side_effect=[app, tags, auth]), \
                    patch.object(native, "once") as write:
                observed = native.AzureOperator(model).inspect()
                self.assertEqual(("Stopped", 0, revisions[0]["name"]),
                                 (observed.power, observed.replicas, observed.active_revision))
                self.assertTrue(observed.native_verified)
                self.assertEqual([c.args for c in get.call_args_list],
                                 [("rest", "--method", "get", "--url", u) for u in (url, more)])
                write.assert_not_called()

        prior[-1]["properties"]["replicas"] = 1
        for last in ({"value": prior[-1:]}, {"value": revisions}, RuntimeError("missing page")):
            with self.subTest(last=type(last)), patch.object(native.azure, "az", side_effect=[
                    {"value": revisions + prior[:-1], "nextLink": more}, last]) as get, \
                    patch.object(native.azure, "read_resource", return_value=app), patch.object(native, "once") as write:
                with self.assertRaises((ValueError, RuntimeError)):
                    native.AzureOperator(model).inspect()
                self.assertEqual(2, get.call_count)
                write.assert_not_called()

    def test_operator_continuation_cannot_change_application_or_environment(self):
        path = expect().app_id + "/revisions"
        prod = expect("PROD").app_id + "/revisions"
        for original, destination in ((path, prod), (path, path.replace("onboarding", "sender")), (prod, prod)):
            row = meta(expect("PROD" if original == prod else "TEST"))[2][0]
            link = "https://management.azure.com" + destination + "?api-version=" + native.APP_API + "&pageSize=1&skipToken=fictional"
            with self.subTest(path=original, link=link), patch.object(native.azure, "az", return_value={
                    "value": [row], "nextLink": link}) as get:
                with self.assertRaises(RuntimeError):
                    native.azure.get_list(original, native.APP_API)
                self.assertEqual(1, get.call_count)

    def test_power_readback_proves_own_revision_even_if_auth_closed(self):
        model = expect()
        app, _, revisions = meta(model)
        result = native.power(app, revisions, model)
        self.assertEqual(("Stopped", 0, model.name + "--fixture"), result)
        app["properties"]["provisioningState"] = "InProgress"
        self.assertEqual("Progressing", native.power(app, revisions, model)[0])
        app["properties"]["runningStatus"] = "Running"
        self.assertEqual("Progressing", native.power(app, revisions, model)[0])
        revisions[0]["id"] = model.app_id + "/revisions/other"
        with self.assertRaises(ValueError):
            native.power(app, revisions, model)

    def test_only_exact_arm_calls_and_selective_tags(self):
        model = expect()
        operator = native.AzureOperator(model)
        lease = Lease("123/1", START, REV, SOURCE)
        with patch.object(native, "once", side_effect=[200, 202, 200, 200]) as write:
            operator.patch("Merge", lease.tags)
            operator.start()
            operator.stop()
            operator.patch("Delete", lease.tags)
            self.assertEqual([
                ("PATCH", model.app_id + "/providers/Microsoft.Resources/tags/default", native.TAG_API,
                    {"operation": "Merge", "properties": {"tags": lease.tags}}),
                ("POST", model.app_id + "/start", native.APP_API),
                ("POST", model.app_id + "/stop", native.APP_API),
                ("PATCH", model.app_id + "/providers/Microsoft.Resources/tags/default", native.TAG_API,
                    {"operation": "Delete", "properties": {"tags": lease.tags}}),
            ], [call.args for call in write.call_args_list])
        with patch.object(native, "once") as write:
            with self.assertRaises(ValueError):
                operator.patch("Replace", lease.tags)
            with self.assertRaises(ValueError):
                operator.patch("Delete", {"unrelated": "do not touch"})
            write.assert_not_called()

    def test_missing_hosted_auth_still_reports_exact_power_without_start(self):
        model = expect()
        app, _, revisions = meta(model)
        tags = {"properties": {"tags": {"unrelated": "preserve"}}}
        operator = native.AzureOperator(model)
        def read(path, _version):
            if path == model.app_id:
                return app
            if path.endswith("/tags/default"):
                return tags
            if path.endswith("/authConfigs/current"):
                raise RuntimeError("Missing.")
            self.fail("Unexpected resource read.")
        with patch.object(native.azure, "read_resource", side_effect=read), patch.object(native.azure, "get_list", return_value=revisions):
            received = operator.inspect()
            self.assertEqual("Stopped", received.power)
            self.assertEqual(0, received.replicas)
            self.assertFalse(received.native_verified)
            self.assertEqual(tags["properties"]["tags"], received.tags)

    def test_anonymous_probe_checks_only_native_redirect_never_follows_it(self):
        model = expect()
        operator = native.AzureOperator(model)
        operator.host = model.name + ".fixture.westus2.azurecontainerapps.io"
        with patch.object(operator, "inspect", return_value=Snapshot("Running", 1, REV, {}, True)):
            for code, location, accepted in (
                (302, "/.auth/login/aad?post_login_redirect_uri=%2Foperator", True),
                (302, "https://login.microsoftonline.com/tenant/oauth2/v2.0/authorize?redirect_uri=https%3A%2F%2F" + operator.host + "%2F.auth%2Flogin%2Faad%2Fcallback", True),
                (302, "https://login.microsoftonline.com/tenant/oauth2/v2.0/authorize?redirect_uri=https%3A%2F%2Funrelated.invalid%2F.auth%2Flogin%2Faad%2Fcallback", False),
                (302, "https://unrelated.invalid/.auth/login/aad", False),
                (200, None, False),
                (403, None, False),
            ):
                with patch.object(native.http.client, "HTTPSConnection") as connection:
                    channel = connection.return_value
                    result = channel.getresponse.return_value.__enter__.return_value
                    result.status = code
                    result.getheader.return_value = location
                    self.assertEqual(accepted, operator.ready_probe())
                    connection.assert_called_once_with(operator.host, timeout=10)
                    channel.request.assert_called_once_with("GET", "/operator/whatsapp/onboarding", headers={"Accept": "text/html", "User-Agent": "Mozilla/5.0 (compatible; Intelliman operator verification)"})
                    channel.close.assert_called_once()

    def test_recovery_requires_exact_terminal_native_workflow_and_source(self):
        model = expect()
        operator = native.AzureOperator(model)
        lease = Lease("123/1", START, REV, SOURCE)
        repo = {"full_name": native.REPO, "id": 17}
        run = {"id": 123, "run_attempt": 1, "head_sha": SOURCE, "status": "completed",
               "event": "workflow_dispatch", "head_branch": "main", "path": native.WORKFLOW,
               "display_title": "Onboarding operator (test / open)", "repository": repo, "head_repository": repo}
        for changed in ({}, {"status": "in_progress"}, {"head_sha": "b" * 40},
                        {"display_title": "Onboarding operator (prod / open)"}, {"path": ".github/workflows/other.yml"}):
            response = SimpleNamespace(returncode=0, stdout=json.dumps({**run, **changed}).encode())
            with patch.object(native.subprocess, "run", return_value=response) as runner:
                self.assertEqual(not changed, operator.recovery_authorized(lease))
                runner.assert_called_once()
                self.assertEqual(["gh", "api", f"/repos/{native.REPO}/actions/runs/123/attempts/1"], runner.call_args.args[0])

    def test_certificate_recovery_respects_stage_and_event(self):
        lease = Lease("123/1", START, REV, SOURCE)
        repo = {"full_name": native.REPO, "id": 17}
        run = {"id": 123, "run_attempt": 1, "head_sha": SOURCE, "status": "completed",
               "head_branch": "main", "path": native.WORKFLOW,
               "repository": repo, "head_repository": repo}
        for stage, event, title, accepted in (
                ("TEST", "schedule", "Onboarding operator (test / renew-certificate)", True),
                ("TEST", "schedule", "Onboarding operator (test / open)", False),
                ("TEST", "workflow_dispatch", "Onboarding operator (test / renew-certificate)", True),
                ("TEST", "workflow_dispatch", "Onboarding operator (test / verify-linked-test)", True),
                ("TEST", "workflow_dispatch", "Onboarding operator (test / verify-linked-test-groups)", True),
                ("PROD", "workflow_dispatch", "Onboarding operator (prod / verify-linked-test-groups)", False),
                ("TEST", "schedule", "Onboarding operator (test / verify-linked-test)", False),
                ("PROD", "workflow_dispatch", "Onboarding operator (prod / verify-linked-test)", False),
                ("PROD", "schedule", "Onboarding operator (prod / renew-certificate)", False),
                ("PROD", "workflow_dispatch", "Onboarding operator (prod / renew-certificate)", True)):
            operator = native.AzureOperator(SimpleNamespace(stage=stage, app_id=expect().app_id))
            response = SimpleNamespace(returncode=0, stdout=json.dumps({**run, "event": event, "display_title": title}).encode())
            with patch.object(native.subprocess, "run", return_value=response):
                self.assertEqual(accepted, operator.recovery_authorized(lease))

    def test_explicit_native_conflict_reports_only_the_known_rejected_stop(self):
        with patch.dict(os.environ, {"EXPECTED_SUBSCRIPTION": SUB}), patch.object(native.azure, "az", return_value="fixture"), \
                patch.object(native.http.client, "HTTPSConnection") as connection:
            response = connection.return_value.getresponse.return_value.__enter__.return_value
            response.status = 409
            response.isclosed.return_value = True
            response.headers = Message()
            response.headers["Content-Length"] = str(len(b'{"error":{"code":"ContainerAppOperationInProgress"}}'))
            response.read.return_value = b'{"error":{"code":"ContainerAppOperationInProgress"}}'
            with self.assertRaises(OperationInProgress):
                native.once("POST", expect().app_id + "/stop", native.APP_API)
            response.read.return_value = b'{"error":{"code":"OtherConflict"}}'
            self.assertEqual(409, native.once("POST", expect().app_id + "/stop", native.APP_API))
            response.read.return_value = b'{"error":{"code":"ContainerAppOperationInProgress"}}'
            self.assertEqual(409, native.once("POST", expect().app_id + "/start", native.APP_API))

    def test_ambiguous_or_incomplete_conflict_never_licenses_a_second_stop(self):
        rejected = b'{"error":{"code":"ContainerAppOperationInProgress","message":"still starting"}}'
        cases = [
            (rejected, False, True),
            (rejected, True, False),
            (rejected + b" " * 16384, False, False),
            (b'{"error":{"code":"Other","code":"ContainerAppOperationInProgress"}}', False, False),
            (b'{"error":null,' + rejected[1:], False, False),
            (b'{"code":"Other",' + rejected[1:], False, False),
            (rejected.replace(b'"still starting"', b'NaN'), False, False),
            (rejected.replace(b'"still starting"', b'"\xff"'), False, False),
            (b'{"error":null}', False, False),
            (b'[', False, False),
        ]
        for index, (body, short, accepted) in enumerate(cases):
            with self.subTest(index=index), patch.dict(os.environ, {"EXPECTED_SUBSCRIPTION": SUB}), \
                    patch.object(native.azure, "az", return_value="fixture"), \
                    patch.object(native.http.client, "HTTPSConnection") as connection:
                socket = MagicMock()
                header = f"HTTP/1.1 409 Conflict\r\nContent-Length: {len(body) + int(short)}\r\n\r\n"
                socket.makefile.return_value = BytesIO(header.encode() + body)
                response = native.http.client.HTTPResponse(socket)
                response.begin()
                channel = connection.return_value
                channel.getresponse.return_value = response
                failure = OperationInProgress if accepted else ValueError
                with self.assertRaises(failure):
                    native.AzureOperator(expect()).stop()
                channel.request.assert_called_once()
                channel.close.assert_called_once()

    def test_stop_conflict_requires_unambiguous_http_framing(self):
        body = b'{"error":{"code":"ContainerAppOperationInProgress"}}'
        length = f"Content-Length: {len(body)}\r\n"
        chunked = "Transfer-Encoding: chunked\r\n"
        chunks = f"{len(body):x}\r\n".encode() + body + b"\r\n0\r\n\r\n"
        for header, payload, expected in (
                (length + "Content-Length: 999\r\n", body, False),
                (length + "Content-Range: bytes 0-50/100\r\n", body, False),
                (length + "x-ms-error-code: AnotherConflict\r\n", body, False),
                (length + "x-ms-error-code: ContainerAppOperationInProgress\r\n", body, True),
                (chunked + length, chunks, False),
                (chunked, chunks, False),
                (chunked, chunks[:-2], False),
                (chunked, chunks[:-2] + b"x-ms-error-code: AnotherConflict\r\n\r\n", False)):
            with self.subTest(header=header):
                socket = MagicMock()
                socket.makefile.return_value = BytesIO(
                    ("HTTP/1.1 409 Conflict\r\n" + header + "\r\n").encode() + payload)
                response = native.http.client.HTTPResponse(socket)
                response.begin()
                with response:
                    self.assertIs(native.stop_rejected(response, response.read(16385)), expected)

    def test_once_has_no_retry_or_redirect(self):
        with patch.dict(os.environ, {"EXPECTED_SUBSCRIPTION": SUB}), patch.object(native.azure, "az", return_value="fictional-only"), \
                patch.object(native.http.client, "HTTPSConnection") as connection:
            response = connection.return_value.getresponse.return_value.__enter__.return_value
            response.status = 202
            path = expect().app_id + "/start"
            self.assertEqual(202, native.once("POST", path, native.APP_API))
            connection.assert_called_once_with("management.azure.com", timeout=45)
            connection.return_value.request.assert_called_once_with("POST", path + "?api-version=" + native.APP_API, None,
                                                                    {"Authorization": "Bearer fictional-only"})
            connection.return_value.close.assert_called_once()


    def test_linked_test_preflight_requires_configured_stable_host_before_start(self):
        expected=replace(expect(),schema=COMMON,configured_stable_host="qa.fixture.invalid")
        runner=MagicMock();runner.inspect.return_value=Snapshot("Stopped",0,REV,{},True)
        installed=VerifiedOnboardingRelease(expected.server_image,expected.vendor_bootstrap_sha256,"a"*40,"sha256:"+"b"*64,COMMON)
        runner.host=expected.name+".fixture.westus2.azurecontainerapps.io"
        with self.assertRaises(ValueError):native.require_linked_preflight(expected,runner,lambda *_: installed)
        runner.start.assert_not_called()
        runner.host=expected.stable_host
        self.assertEqual("Stopped",native.require_linked_preflight(expected,runner,lambda *_: installed).power)
        with self.assertRaises(ValueError):native.require_linked_preflight(expected,runner,lambda *_:replace(installed,image="other"))
        with self.assertRaises(ValueError):
            native.require_linked_preflight(expected,runner,lambda *_:replace(installed,install_kind="reconcile-stopped"))
        runner.start.assert_not_called()


    def test_linked_claim_guard_binds_host_revision_and_prior_receipt(self):
        expected=replace(expect(),schema=COMMON,configured_stable_host="qa.fixture.invalid")
        runner=MagicMock();runner.host=expected.stable_host
        tags={"intelliman-hosted-release-record":"fictional","intelliman-hosted-install-run":"123/1"}
        previous=Snapshot("Stopped",0,REV,tags,True)
        lease=Lease("123/1",START,REV,SOURCE)
        claimed=Snapshot("Stopped",0,REV,{**tags,**lease.tags},True)
        self.assertTrue(native.linked_preflight_guard(expected,runner,previous,claimed))
        for changed in (replace(claimed,active_revision=REV+"-another"),replace(claimed,native_verified=False),
                        replace(claimed,tags={**claimed.tags,"intelliman-hosted-install-run":"124/1"})):
            self.assertFalse(native.linked_preflight_guard(expected,runner,previous,changed))
        runner.host=expected.name+".fixture.westus2.azurecontainerapps.io"
        self.assertFalse(native.linked_preflight_guard(expected,runner,previous,claimed))

if __name__ == "__main__":
    unittest.main()
