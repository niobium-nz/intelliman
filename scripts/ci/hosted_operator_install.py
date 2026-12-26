"""Install only the approved checked hosted onboarding operator, left stopped.

The ordinary deployment identity must already have its dedicated Entra app,
authorized operator principal and native ACA client-secret reference. It never
lists/exports that secret or changes directory/RBAC. The prerequisites report
describes any real missing setup before this workflow runs.
"""
from copy import deepcopy
from dataclasses import dataclass, replace
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import azure_test as azure
from azure_onboarding_window import once, power, require_scope, scoped_revision_inventory
from bundle_catalog_runtime import bundle
from hosted_operator_install_plan import SDK_IMAGE, plan
from hosted_origin_repair import (derive_commitment_key, observation_commitment, verify_commitment,
                                  repair_attempt_once, current_protected_main)
from hosted_operator_policy import APP_API, AUTH_API, Expected, exact_env, guid, operator_ids, native_policy, validate, value
from standby_candidate import publication
from hosted_release import gh, installed_release_record, resolve_release, reconciliation_prior, release_attempt
from onboarding_vendor_provenance import verified_vendor_sha256
from onboarding_release_schema import COMMON, LEGACY

REPOSITORY = "niobium-nz/intelliman"
WORKFLOW = ".github/workflows/install-hosted-operator.yml"
TAG_API = "2021-04-01"
RELEASE_TAG = "intelliman-hosted-release-record"
RUN_TAG = "intelliman-hosted-install-run"
VENDOR_TAG = "intelliman-hosted-vendor-sha256"
RECEIPT_TAGS = (RELEASE_TAG, RUN_TAG, VENDOR_TAG)


def require(condition):
    if not condition:
        raise ValueError("Exact stopped hosted operator installation was not verified.")


def optional_auth(app_id):
    # Distinguish an actual not-found from permission or transport failure.
    token = azure.az("account", "get-access-token", "--resource", "https://management.azure.com/",
                     "--subscription", os.environ["EXPECTED_SUBSCRIPTION"], "--query", "accessToken")
    require(isinstance(token, str) and token)
    connection = http.client.HTTPSConnection("management.azure.com", timeout=30)
    try:
        connection.request("GET", app_id + "/authConfigs/current?api-version=" + AUTH_API,
                           headers={"Authorization": "Bearer " + token})
        with connection.getresponse() as response:
            if response.status == 404:
                return None
            require(response.status == 200)
            body = response.read(128 * 1024 + 1)
            require(0 < len(body) <= 128 * 1024)
            result = json.loads(body)
            require(result["id"].lower() == (app_id + "/authConfigs/current").lower())
            return result
    finally:
        connection.close()


@dataclass(frozen=True)
class Observed:
    app: dict
    auth: dict | None
    revisions: list
    environment: dict
    tags: dict


def admitted(model, observed, reader_catalog, *, stopped, require_ready=True):
    result = validate(observed.app, observed.auth, observed.revisions, model, stopped=stopped, require_ready=require_ready)
    op = [c for c in observed.app["properties"]["template"]["containers"] if c["name"] == "operator"]
    require(len(op) == 1 and not any(key.lower().startswith("intelliman-operator-") for key in observed.tags))
    env = exact_env(op[0])
    prefix = model.prefix + "RoutingDrafts__"
    require(value(env, prefix + "Enabled") == "true"
            and value(env, prefix + "ReaderCatalogEnabled") == ("true" if reader_catalog else "false"))
    return result


def current_release_model(observed, target, *, prior=None, legacy_image=None, legacy_vendor=None):
    """Identify only an independently verified current image and its schema.

    Tags were resolved from exact historical install provenance before calling.
    The sole pre-hosted SDK bridge is a lineage-specific historical setup,
    refused for common migration and for an exposed ingress.
    """
    operator = [c for c in observed.app["properties"]["template"]["containers"] if c["name"] == "operator"]
    require(len(operator) == 1)
    old_image = operator[0].get("image")
    if prior is not None:
        require(old_image == prior.image)
        return replace(target, server_image=prior.image, vendor_bootstrap_sha256=prior.vendor, schema=prior.schema)
    # The original explicitly pinned hosting profile did not have install
    # receipt tags. Untagged legacy compatibility never establishes schema
    # provenance for a common-image migration. Require an independently
    # verified current install receipt even if configured fallback pins match.
    require(target.schema == LEGACY)
    if old_image == SDK_IMAGE:
        require(target.schema == LEGACY and target.stage == "TEST"
                and observed.app["properties"]["configuration"].get("ingress") is None)
        return None
    require(old_image == legacy_image and isinstance(legacy_vendor, str) and re.fullmatch(r"[a-f0-9]{64}",legacy_vendor))
    return replace(target, server_image=legacy_image, vendor_bootstrap_sha256=legacy_vendor, schema=LEGACY)


def verify_origin_repair_preview(run_id, stage, source, release, fetch=gh, report_phase=lambda _: None):
    # An ordinary preview, old source, other environment, failed/retried run,
    # or different checked publication cannot authorize this one-time repair.
    value, _, _ = release_attempt(run_id, stage, fetch, source=source,
                                  operations=("preview-origin-repair",), report_phase=report_phase)
    require(value == release)


class NativeClientSecretMissing(PermissionError):
    """Exact plan verified absence of the existing native client-secret reference."""


class ReplicaObserved(RuntimeError):
    """Unexpected provider replica was independently returned to stopped; no receipt."""


class ReplicaObservationUnconfirmed(RuntimeError):
    """Post-patch replica observation was incomplete; stopped readback only."""


def best_effort_phase(sink):
    # Diagnostics must never impede native reads, accepted-write observation
    # or the one exact stop. This boundary surrounds only the diagnostic sink,
    # never real native operations. BaseException (cancel/interrupt) propagates.
    def emit(phase):
        try:
            sink(phase)
        except (OSError, ValueError, RuntimeError):
            pass
    return emit


class Controller:
    def __init__(self, model, bootstrap, reader_catalog, inspect, auth_put, patch, stop, tags, sleep=time.sleep, current_model=None, expected_receipt=None, legacy_bootstrap=False, reconciled_same_target=False, report_phase=lambda _: None):
        self.model, self.bootstrap, self.reader_catalog = model, bootstrap, reader_catalog
        self.inspect, self.auth_put, self.patch, self.stop, self.tags, self.sleep = inspect, auth_put, patch, stop, tags, sleep
        self.current_model = current_model
        self.expected_receipt = expected_receipt
        self.legacy_bootstrap = legacy_bootstrap
        self.reconciled_same_target = reconciled_same_target
        self.report_phase = best_effort_phase(report_phase)

    def planned(self, observed, *, allow_canonical_origin_repair=False):
        self.report_phase("receipt-tag-recheck")
        if self.expected_receipt is not None:
            require({key: observed.tags[key] for key in RECEIPT_TAGS if key in observed.tags} == self.expected_receipt)
        return plan(observed.app, observed.auth, observed.revisions, observed.environment, observed.tags,
                    self.model, self.bootstrap, reader_catalog=self.reader_catalog, current_model=self.current_model,
                    legacy_bootstrap=self.legacy_bootstrap, allow_canonical_origin_repair=allow_canonical_origin_repair,
                    report_phase=self.report_phase)

    def wait_auth(self, previous, host):
        for _ in range(24):
            state = self.inspect()
            power_state, replicas, revision = power(state.app, state.revisions, self.model)
            require(power_state == "Stopped" and replicas == 0 and revision == previous
                    and not any(key.lower().startswith("intelliman-operator-") for key in state.tags))
            try:
                native_policy(state.auth, self.model, host)
                return state
            except (ValueError, KeyError, TypeError, AttributeError):
                self.sleep(5)
        raise RuntimeError("Native authentication readback unconfirmed.")

    def wait_runtime(self, *, allow_stop):
        # After an accepted template patch, Azure may report Running even when
        # configured at min=0. Only stop the exact independently verified new
        # model; never stop another window or worker.
        stopped_once = False
        provider_running = False
        observed_replica_max = 0
        observation_incomplete = False
        for _ in range(48):
            try:
                observed = self.inspect()
                inventory = scoped_revision_inventory(observed.app, observed.revisions, self.model)
                # Keep valid scoped replica counts before the stricter
                # active revision/power checks, which may reject transitions.
                observed_replica_max = max(observed_replica_max, sum(count for _, _, count in inventory))
                provider_running |= observed.app["properties"]["runningStatus"] == "Running"
                state, _, _ = power(observed.app, observed.revisions, self.model)
            except (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError):
                # A missing or transitional scope/inventory can never support
                # a zero-observed claim; reconcile read-only until exact
                # ownership/power can be independently established.
                observation_incomplete = True
                self.sleep(5)
                continue
            try:
                result = admitted(self.model, observed, self.reader_catalog, stopped=True)
                if observed_replica_max:
                    raise ReplicaObserved("Provider replica was observed and exact operator is now independently stopped; no install receipt.")
                if observation_incomplete:
                    raise ReplicaObservationUnconfirmed("Post-patch replica observation incomplete; exact operator independently stopped, no install receipt.")
                return result, observed, provider_running
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
            if state == "Running" and allow_stop and not stopped_once:
                try:
                    admitted(self.model, observed, self.reader_catalog, stopped=False, require_ready=False)
                except (ValueError, KeyError, TypeError, AttributeError):
                    self.sleep(5)
                    continue
                require(observed.app["properties"]["template"]["scale"]["minReplicas"] == 0)
                self.stop()
                stopped_once = True
            self.sleep(5)
        raise RuntimeError("Stopped hosted operator state unconfirmed.")

    def run(self, operation, receipt):
        self.report_phase("plan-request")
        require(operation in ("preview", "install") and set(receipt) == set(RECEIPT_TAGS))
        self.report_phase("plan-native-inventory")
        before = self.inspect()
        first = self.planned(before)
        summary = {"environment": self.model.stage, **first.summary(), "activation": False}
        if self.reconciled_same_target:
            summary["reconciledReleaseRequiresNewImage"] = True
        if operation == "preview":
            return summary
        self.report_phase("install-admission")
        require(not self.reconciled_same_target)
        # A missing one-time secret is a prerequisite; the ordinary release
        # job never lists or exports secrets and does not invent new identities.
        if first.needs_secret:
            raise NativeClientSecretMissing("The existing ACA native client-secret reference is not prepared.")
        if first.needs_native_policy:
            self.report_phase("install-native-auth-write")
            self.auth_put(first.policy)  # one native PUT, independently read back
            self.report_phase("install-native-auth-readback")
            current = self.wait_auth(first.previous_revision, first.host)
        else:
            current = self.inspect()
        second = self.planned(current)
        require(second.previous_revision == first.previous_revision and not second.needs_secret and not second.needs_native_policy)
        if second.patch:
            self.report_phase("install-template-write")
            self.patch(second.patch)  # one native PATCH; uncertain result is never repeated
            self.report_phase("install-template-readback")
            result, final, provider_running = self.wait_runtime(allow_stop=True)
        else:
            result = admitted(self.model, current, self.reader_catalog, stopped=True)
            final = current
            provider_running = False
        if any(final.tags.get(key) != wanted for key, wanted in receipt.items()):
            self.report_phase("install-receipt-write")
            self.tags(receipt)  # selective app-scope tag merge, not tag replacement
        self.report_phase("install-final-readback")
        verified = self.inspect()
        require(all(verified.tags.get(key) == wanted for key, wanted in receipt.items()))
        verified_result = admitted(self.model, verified, self.reader_catalog, stopped=True)
        require(verified_result["privateRevision"] == result["privateRevision"])
        return {"environment": self.model.stage, "verifiedStopped": True, "replicas": 0,
                "nativeAuthenticationVerified": True, "hostedAccessVerified": True,
                "readerCatalogEnabled": self.reader_catalog, "relayActivationRequested": False, "activation": False,
                "operatorStartRequested":False,"providerRunningObserved":provider_running,"observedReplicaMaximum":0}


    def repair_origin(self, operation, *, attest, expected_commitment=None, verify_attempt=None, verify_source=None):
        """A one-time, separately gated auth-only repair. Never installs an image."""
        require(operation in ("preview-origin-repair", "repair-origin")
                and self.current_model is not None and self.expected_receipt is not None
                and set(self.expected_receipt) == set(RECEIPT_TAGS) and not self.legacy_bootstrap
                and not self.reconciled_same_target and callable(attest))
        require((expected_commitment is None and verify_attempt is None and verify_source is None)
                if operation == "preview-origin-repair" else isinstance(expected_commitment, str)
                and callable(verify_attempt) and callable(verify_source))
        self.report_phase("repair-origin-native-inventory")
        before = self.inspect()
        first = self.planned(before, allow_canonical_origin_repair=True)
        require(first.canonical_origin_repair and first.needs_native_policy
                and not first.needs_secret and bool(first.patch))
        result = {"environment": self.model.stage, "authOnly": True,
                  "requiresCanonicalOriginRepair": True, "exactStableOriginOnly": True,
                  "targetUpgradeProjectionVerified": True,
                  "verifiedStopped": True, "replicas": 0, "activation": False,
                  "operatorPatchPrepared": False, "releaseReceiptChanged": False,
                  "resourceWrites": 0, "nativeAuthWrites": 0}
        proof = attest(before, first)
        require(isinstance(proof, str) and re.fullmatch(r"[a-f0-9]{64}", proof))
        if operation == "preview-origin-repair":
            result["repairPreviewCommitment"] = proof
            return result
        verify_commitment(expected_commitment, proof)
        self.report_phase("repair-origin-once-admission")
        verify_attempt()
        # This control-plane API exposes a PUT, not a documented conditional
        # field PATCH. Re-read actual scope, tags, auth, template, all revisions
        # and power before issuing the one protected operation; a drifted
        # observation is a refusal. Never retry an uncertain result.
        self.report_phase("repair-origin-fresh-admission")
        fresh = self.inspect()
        require(fresh == before)
        again = self.planned(fresh, allow_canonical_origin_repair=True)
        require(again == first)
        verify_commitment(expected_commitment, attest(fresh, again))
        # Recheck the actual current protected branch after the fresh native
        # observation, immediately before the one exact auth PUT.
        self.report_phase("repair-origin-current-main")
        verify_source()
        self.report_phase("repair-origin-native-write")
        self.auth_put(deepcopy(first.policy))
        self.report_phase("repair-origin-native-readback")
        current = self.wait_auth(first.previous_revision, first.host)
        # Exact same properties except the independently projected one missing
        # return origin. Provider normalization, partial readback, unrelated
        # change or a live revision are unconfirmed, never permit a template
        # mutation or new release receipt here.
        require(current.auth["properties"] == first.policy["properties"]
                and current.tags == before.tags
                and current.app["identity"] == before.app["identity"]
                and current.app["properties"]["configuration"] == before.app["properties"]["configuration"]
                and current.app["properties"]["template"] == before.app["properties"]["template"]
                and current.revisions == before.revisions
                and current.environment == before.environment)
        current_result = validate(current.app, current.auth, current.revisions, self.current_model, stopped=True)
        require(current_result["privateRevision"] == first.previous_revision
                and current_result["privateHost"] == first.host)
        # The ordinary installer must now pass its unchanged actual-current
        # gate. This is read-only planning, not a second operation.
        post = self.planned(current)
        require(post.previous_revision == first.previous_revision and not post.needs_native_policy
                and not post.needs_secret and not post.canonical_origin_repair)
        result.update(requiresCanonicalOriginRepair=False, resourceWrites=1,
                      nativeAuthWrites=1, nativeAuthenticationVerified=True,
                      canonicalOriginRepairVerified=True)
        return result


    def reconcile(self, receipt, *, already_reconciled=False):
        # This is not installation or acceptance of the failed attempt. Only
        # the exact already-stopped verified target can acquire a separately
        # typed recovery receipt. Never apply another template/power/auth change.
        require(self.model.schema == COMMON and set(receipt) == set(RECEIPT_TAGS) and self.expected_receipt is not None)
        before = self.inspect()
        require({key: before.tags.get(key) for key in RECEIPT_TAGS} == self.expected_receipt)
        result = admitted(self.model, before, self.reader_catalog, stopped=True)
        after = self.inspect()
        confirmed = admitted(self.model, after, self.reader_catalog, stopped=True)
        require(after.tags == before.tags and confirmed["privateRevision"] == result["privateRevision"]
                and confirmed["privateHost"] == result["privateHost"])
        wanted = dict(after.tags)
        if not already_reconciled:
            wanted.update(receipt)
            self.tags(receipt)
        final = self.inspect()
        readback = admitted(self.model, final, self.reader_catalog, stopped=True)
        require(final.tags == wanted and readback["privateRevision"] == result["privateRevision"]
                and readback["privateHost"] == result["privateHost"])
        return {"environment": self.model.stage, "status":"reconciled-stopped-only",
                "verifiedStopped":True, "replicas":0, "nativeAuthenticationVerified":True,
                "installQualified":False, "promotionQualified":False, "operatorStartRequested":False,
                "recoveryReceiptWritten":not already_reconciled, "activation":False}


class Native:
    def __init__(self, model, report_phase=lambda _: None):
        self.model = model
        self.report_phase = best_effort_phase(report_phase)
        self.tag_path = model.app_id + "/providers/Microsoft.Resources/tags/default"

    def inspect(self):
        self.report_phase("read-native-tags")
        tags = azure.read_resource(self.tag_path, TAG_API)["properties"].get("tags")
        self.report_phase("read-native-app")
        app = azure.read_resource(self.model.app_id, APP_API)
        self.report_phase("read-native-auth")
        auth = optional_auth(self.model.app_id)
        self.report_phase("read-native-revisions")
        revisions = azure.get_list(self.model.app_id + "/revisions", APP_API)
        self.report_phase("read-native-environment")
        environment = azure.read_resource(self.model.environment_id, APP_API)
        return Observed(app, auth, revisions, environment, {} if tags is None else tags)

    def auth_put(self, body):
        require(once("PUT", self.model.app_id + "/authConfigs/current", AUTH_API, body) in (200, 201, 202))

    def auth_put_existing(self, body):
        # This repair has independently verified an already existing authConfig.
        # 201 is not expected and cannot qualify; do not reissue the PUT.
        require(once("PUT", self.model.app_id + "/authConfigs/current", AUTH_API, body) in (200, 202))

    def patch(self, body):
        require(once("PATCH", self.model.app_id, APP_API, body) in (200, 201, 202))

    def stop(self):
        require(once("POST", self.model.app_id + "/stop", APP_API) in (200, 202))

    def tags(self, receipt):
        require(set(receipt) == set(RECEIPT_TAGS))
        require(once("PATCH", self.tag_path, TAG_API, {"operation": "Merge", "properties": {"tags": receipt}}) == 200)


def public_phase(phase):
    # Only fixed source-code literals are supplied. No exception text, ARM
    # payload, provenance tag values, hostname, account, or credential data.
    print(json.dumps({"installPhase": phase}, sort_keys=True), flush=True)


def main(report_phase=public_phase):
    report_phase=best_effort_phase(report_phase)
    report_phase("workflow-context")
    stage, operation = os.environ["STAGE"], os.environ["OPERATION"]
    require(os.environ["GITHUB_REPOSITORY"] == REPOSITORY and os.environ["GITHUB_REF"] == "refs/heads/main"
            and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch" and os.environ["GITHUB_RUN_ATTEMPT"] == "1"
            and stage in ("TEST", "PROD") and operation in ("preview", "install", "reconcile-stopped", "preview-origin-repair", "repair-origin")
            and re.fullmatch(r"[a-f0-9]{40}", os.environ["GITHUB_SHA"])
            and re.fullmatch(r"[1-9][0-9]{0,17}", os.environ["GITHUB_RUN_ID"]))
    failed_run = os.environ.get("RECONCILE_FAILED_INSTALL_RUN", "")
    require(bool(re.fullmatch(r"[1-9][0-9]{0,17}",failed_run)) if operation == "reconcile-stopped" else not failed_run)
    repair_preview = os.environ.get("REPAIR_PREVIEW_RUN", "")
    preview_commitment = os.environ.get("REPAIR_PREVIEW_COMMITMENT", "")
    repair_operation = operation in ("preview-origin-repair", "repair-origin")
    require(bool(re.fullmatch(r"[1-9][0-9]{0,17}", repair_preview)
                 and re.fullmatch(r"[a-f0-9]{64}", preview_commitment))
            if operation == "repair-origin" else not repair_preview and not preview_commitment)
    # A purpose-specific, environment-scoped temporary receipt key, supplied
    # only to this step in the two exceptional modes. Never fall back to any
    # product/runtime credential. Remove it before *any* GH/Azure subprocess
    # and retain only a domain-separated HMAC key in memory.
    raw = os.environ.pop("ORIGIN_REPAIR_COMMITMENT_KEY", "")
    report_phase("repair-receipt-key-admission")
    key = derive_commitment_key(raw) if repair_operation else None
    require(repair_operation or not raw)
    del raw
    if repair_operation:
        require(os.environ.get("EXPECTED_PARENT_SOURCE") == os.environ["GITHUB_SHA"])
    report_phase("deployment-scope")
    scope = require_scope(stage)
    short = stage.lower()
    report_phase("dispatcher-identity")
    mid = azure.read_resource(scope + "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-" + short + "-identity",
                              "2024-11-30")["properties"]
    report_phase("target-publication")
    release = publication(Path(__file__).with_name("catalog-release.json").read_bytes())
    bootstrap = bundle("./catalog-operator-runtime.cjs")
    vendor_hash = hashlib.sha256(bootstrap.encode()).hexdigest()
    # Before any native mutation, prove this checked-out workflow's current
    # recipe will be independently readable from immutable source afterward.
    report_phase("current-source-vendor-provenance")
    require(verified_vendor_sha256(os.environ["GITHUB_SHA"], gh) == vendor_hash)
    report_phase("target-image-schema")
    target_release = resolve_release(release, vendor_hash)
    if operation == "repair-origin":
        report_phase("repair-origin-preview-provenance")
        verify_origin_repair_preview(int(repair_preview), stage, os.environ["GITHUB_SHA"], release,
                                     report_phase=report_phase)
    report_phase("target-operator-model")
    model = Expected(scope, stage, target_release.image, guid(os.environ["EXPECTED_TENANT"]),
                     guid(os.environ["ONBOARDING_ENTRA_CLIENT_ID"]), operator_ids(os.environ["ONBOARDING_OPERATOR_OBJECT_IDS"]),
                     guid(mid["clientId"]), target_release.vendor, schema=target_release.schema,
                     configured_stable_host=os.environ.get("ONBOARDING_STABLE_HOSTNAME") or None)

    # Read only the existing exact role assignments for the operator's reader
    # capability. Existing scoped/inherited reader permissions satisfy this;
    # missing/unverified access is reported instead of widening any role.
    from hosted_operator_prerequisites import known_read, scoped_role_assignments
    table = scope + "Microsoft.Storage/storageAccounts/intellimanstd" + short + "/tableServices/default/tables/WhatsAppReaderOnboarding"
    reader_catalog = False
    report_phase("reader-catalog-capability")
    try:
        azure.read_resource(table, "2024-01-01")
        assignments = scoped_role_assignments(table, mid["principalId"])
        reader_catalog = known_read(assignments, guid(mid["principalId"]), table) == "KnownReadGrant"
    except (KeyError, ValueError, RuntimeError, TypeError, AttributeError):
        # A Page-only operator can still be prepared. This readback does not
        # prove the missing role, and there is no implicit grant.
        pass
    native = Native(model, report_phase=report_phase)
    report_phase("initial-native-inventory")
    observed = native.inspect()
    report_phase("receipt-tag-selection")
    tag_receipt = {key:observed.tags[key] for key in RECEIPT_TAGS if key in observed.tags}
    receipt = {RELEASE_TAG: os.environ["GITHUB_SHA"], RUN_TAG: os.environ["GITHUB_RUN_ID"] + "/1", VENDOR_TAG: vendor_hash}
    if operation == "reconcile-stopped":
        report_phase("reconciliation-provenance")
        require(model.schema == COMMON)
        already = reconciliation_prior(observed.tags, stage, release, vendor_hash, int(failed_run))
        controller = Controller(model, bootstrap, reader_catalog, native.inspect, native.auth_put, native.patch,
                                native.stop, native.tags, expected_receipt=tag_receipt, report_phase=report_phase)
        report_phase("stopped-reconciliation")
        result = controller.reconcile(receipt,already_reconciled=already)
    else:
        report_phase("installed-release-provenance")
        installed = installed_release_record(observed.tags, stage, report_phase=report_phase)
        report_phase("installed-release-model")
        current_model = current_release_model(observed, model, prior=installed,
            legacy_image=os.environ.get("ONBOARDING_HOSTED_IMAGE"), legacy_vendor=os.environ.get("ONBOARDING_VENDOR_BOOTSTRAP_SHA256"))
        controller = Controller(model, bootstrap, reader_catalog, native.inspect,
                                native.auth_put_existing if repair_operation else native.auth_put, native.patch,
                                native.stop, native.tags, current_model=current_model, expected_receipt=tag_receipt,
                                legacy_bootstrap=(installed is None and model.schema == LEGACY
                                                  and observed.app["properties"]["configuration"].get("ingress") is None),
                                reconciled_same_target=(installed is not None and installed.install_kind == "reconcile-stopped"
                                                        and installed.image == model.server_image), report_phase=report_phase)
        if repair_operation:
            require(installed is not None and installed.install_kind == "install" and current_model is not None)
            source = os.environ["GITHUB_SHA"]
            run = int(os.environ["GITHUB_RUN_ID"])
            preview = int(repair_preview) if operation == "repair-origin" else run
            deployment_client = guid(os.environ["EXPECTED_CLIENT"])  # already verified by require_scope
            def attest(observation, candidate):
                return observation_commitment(key, source, preview, deployment_client, model, current_model,
                                              observation, candidate)
            result = controller.repair_origin(operation, attest=attest,
                expected_commitment=preview_commitment if operation == "repair-origin" else None,
                verify_attempt=(lambda:repair_attempt_once(run, stage, source, preview)) if operation == "repair-origin" else None,
                verify_source=(lambda:current_protected_main(source)) if operation == "repair-origin" else None)
        else:
            result = controller.run(operation, receipt)
    report_phase("result-receipt")
    public = json.dumps(result, sort_keys=True)
    print(public, flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as output:
        output.write("\n~~~json\n" + public + "\n~~~\n")


if __name__ == "__main__":
    try:
        main()
    except ReplicaObserved:
        print(json.dumps({"status":"unexpected-provider-replica-observed","verifiedStopped":True,"replicas":0,
                          "installReceiptWritten":False,"activation":False}),flush=True)
        sys.exit("STOP - provider replica observed and operator returned to stopped. No installation receipt; inspect before any further operation.")
    except ReplicaObservationUnconfirmed:
        print(json.dumps({"status":"provider-replica-observation-unconfirmed","verifiedStopped":True,"replicas":0,
                          "installReceiptWritten":False,"activation":False}),flush=True)
        sys.exit("STOP - bounded post-patch observation was incomplete; operator returned to stopped. No installation receipt; inspect before any further operation.")
    except NativeClientSecretMissing:
        sys.exit("STOP - one-time native ACA client-secret reference is missing. Complete the exact app registration and secret setup; no hosted ingress was installed.")
    except (KeyError, ValueError, RuntimeError, OSError, TypeError, AttributeError, http.client.HTTPException, subprocess.SubprocessError):
        if os.environ.get("OPERATION") == "repair-origin":
            sys.exit("STOP - one-time origin repair did not qualify. No repeat or promotion; independently reconcile the same app native policy and actual stopped/zero-replica state. No template operation requested by this repair.")
        sys.exit("STOP - exact stopped hosted install unconfirmed. Inspect the same app and native policy before retrying; no route or worker activation.")
