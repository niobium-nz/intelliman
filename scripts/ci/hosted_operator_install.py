"""Install only the approved checked hosted onboarding operator, left stopped.

The ordinary deployment identity must already have its dedicated Entra app,
authorized operator principal and native ACA client-secret reference. It never
lists/exports that secret or changes directory/RBAC. The prerequisites report
describes any real missing setup before this workflow runs.
"""
from dataclasses import dataclass
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import sys
import time

import azure_test as azure
from azure_onboarding_window import once, power, require_scope
from bundle_catalog_runtime import bundle
from hosted_operator_install_plan import plan
from hosted_operator_policy import APP_API, AUTH_API, Expected, exact_env, guid, operator_ids, native_policy, validate, value
from standby_candidate import publication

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


def admitted(model, observed, reader_catalog, *, stopped):
    result = validate(observed.app, observed.auth, observed.revisions, model, stopped=stopped)
    op = [c for c in observed.app["properties"]["template"]["containers"] if c["name"] == "operator"]
    require(len(op) == 1 and not any(key.startswith("intelliman-operator-") for key in observed.tags))
    env = exact_env(op[0])
    prefix = f"Intelliman__WhatsAppOnboarding__{model.stage.title()}__RoutingDrafts__"
    require(value(env, prefix + "Enabled") == "true"
            and value(env, prefix + "ReaderCatalogEnabled") == ("true" if reader_catalog else "false"))
    return result


class Controller:
    def __init__(self, model, bootstrap, reader_catalog, inspect, auth_put, patch, stop, tags, sleep=time.sleep):
        self.model, self.bootstrap, self.reader_catalog = model, bootstrap, reader_catalog
        self.inspect, self.auth_put, self.patch, self.stop, self.tags, self.sleep = inspect, auth_put, patch, stop, tags, sleep

    def planned(self, observed):
        return plan(observed.app, observed.auth, observed.revisions, observed.environment, observed.tags,
                    self.model, self.bootstrap, reader_catalog=self.reader_catalog)

    def wait_auth(self, previous):
        for _ in range(24):
            state = self.inspect()
            power_state, replicas, revision = power(state.app, state.revisions, self.model)
            require(power_state == "Stopped" and replicas == 0 and revision == previous
                    and not any(key.startswith("intelliman-operator-") for key in state.tags))
            try:
                native_policy(state.auth, self.model)
                return state
            except (ValueError, KeyError, TypeError, AttributeError):
                self.sleep(5)
        raise RuntimeError("Native authentication readback unconfirmed.")

    def wait_runtime(self, *, allow_stop):
        # After an accepted template patch, Azure may report Running even when
        # configured at min=0. Only stop the exact independently verified new
        # model; never stop another window or worker.
        stopped_once = False
        for _ in range(48):
            observed = self.inspect()
            try:
                state, _, _ = power(observed.app, observed.revisions, self.model)
            except (ValueError, KeyError, TypeError, AttributeError):
                # ACA may be switching the active revision. Observe again
                # without another mutation; do not act on unknown ownership.
                self.sleep(5)
                continue
            try:
                return admitted(self.model, observed, self.reader_catalog, stopped=True), observed
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
            if state == "Running" and allow_stop and not stopped_once:
                try:
                    admitted(self.model, observed, self.reader_catalog, stopped=False)
                except (ValueError, KeyError, TypeError, AttributeError):
                    self.sleep(5)
                    continue
                require(observed.app["properties"]["template"]["scale"]["minReplicas"] == 0)
                self.stop()
                stopped_once = True
            self.sleep(5)
        raise RuntimeError("Stopped hosted operator state unconfirmed.")

    def run(self, operation, receipt):
        require(operation in ("preview", "install") and set(receipt) == set(RECEIPT_TAGS))
        before = self.inspect()
        first = self.planned(before)
        summary = {"environment": self.model.stage, **first.summary(), "activation": False}
        if operation == "preview":
            return summary
        # A missing one-time secret is a prerequisite; the ordinary release
        # job never lists or exports secrets and does not invent new identities.
        if first.needs_secret:
            raise PermissionError("The existing ACA native client-secret reference is not prepared.")
        if first.needs_native_policy:
            self.auth_put(first.policy)  # one native PUT, independently read back
            current = self.wait_auth(first.previous_revision)
        else:
            current = self.inspect()
        second = self.planned(current)
        require(second.previous_revision == first.previous_revision and not second.needs_secret and not second.needs_native_policy)
        if second.patch:
            self.patch(second.patch)  # one native PATCH; uncertain result is never repeated
            result, final = self.wait_runtime(allow_stop=True)
        else:
            result = admitted(self.model, current, self.reader_catalog, stopped=True)
            final = current
        if any(final.tags.get(key) != wanted for key, wanted in receipt.items()):
            self.tags(receipt)  # selective app-scope tag merge, not tag replacement
        verified = self.inspect()
        require(all(verified.tags.get(key) == wanted for key, wanted in receipt.items()))
        verified_result = admitted(self.model, verified, self.reader_catalog, stopped=True)
        require(verified_result["privateRevision"] == result["privateRevision"])
        return {"environment": self.model.stage, "verifiedStopped": True, "replicas": 0,
                "nativeAuthenticationVerified": True, "hostedAccessVerified": True,
                "readerCatalogEnabled": self.reader_catalog, "relayActivationRequested": False, "activation": False}


class Native:
    def __init__(self, model):
        self.model = model
        self.tag_path = model.app_id + "/providers/Microsoft.Resources/tags/default"

    def inspect(self):
        tags = azure.read_resource(self.tag_path, TAG_API)["properties"].get("tags")
        return Observed(azure.read_resource(self.model.app_id, APP_API), optional_auth(self.model.app_id),
                        azure.get_list(self.model.app_id + "/revisions", APP_API),
                        azure.read_resource(self.model.environment_id, APP_API), {} if tags is None else tags)

    def auth_put(self, body):
        require(once("PUT", self.model.app_id + "/authConfigs/current", AUTH_API, body) in (200, 201, 202))

    def patch(self, body):
        require(once("PATCH", self.model.app_id, APP_API, body) in (200, 201, 202))

    def stop(self):
        require(once("POST", self.model.app_id + "/stop", APP_API) in (200, 202))

    def tags(self, receipt):
        require(set(receipt) == set(RECEIPT_TAGS))
        require(once("PATCH", self.tag_path, TAG_API, {"operation": "Merge", "properties": {"tags": receipt}}) == 200)


def main():
    stage, operation = os.environ["STAGE"], os.environ["OPERATION"]
    require(os.environ["GITHUB_REPOSITORY"] == REPOSITORY and os.environ["GITHUB_REF"] == "refs/heads/main"
            and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch" and os.environ["GITHUB_RUN_ATTEMPT"] == "1"
            and stage in ("TEST", "PROD") and operation in ("preview", "install")
            and re.fullmatch(r"[a-f0-9]{40}", os.environ["GITHUB_SHA"])
            and re.fullmatch(r"[1-9][0-9]{0,17}", os.environ["GITHUB_RUN_ID"]))
    scope = require_scope(stage)
    short = stage.lower()
    mid = azure.read_resource(scope + "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-" + short + "-identity",
                              "2024-11-30")["properties"]
    release = publication(Path(__file__).with_name("catalog-release.json").read_bytes())
    bootstrap = bundle("./catalog-operator-runtime.cjs")
    vendor_hash = hashlib.sha256(bootstrap.encode()).hexdigest()
    model = Expected(scope, stage, release["image"], guid(os.environ["EXPECTED_TENANT"]),
                     guid(os.environ["ONBOARDING_ENTRA_CLIENT_ID"]), operator_ids(os.environ["ONBOARDING_OPERATOR_OBJECT_IDS"]),
                     guid(mid["clientId"]), vendor_hash)

    # Read only the existing exact role assignments for the operator's reader
    # capability. Existing scoped/inherited reader permissions satisfy this;
    # missing/unverified access is reported instead of widening any role.
    from hosted_operator_prerequisites import known_read
    table = scope + "Microsoft.Storage/storageAccounts/intellimanstd" + short + "/tableServices/default/tables/WhatsAppReaderOnboarding"
    reader_catalog = False
    try:
        azure.read_resource(table, "2024-01-01")
        assignments = azure.az("role", "assignment", "list", "--scope", table, "--assignee-object-id", guid(mid["principalId"]),
                               "--all", "--include-inherited", "--fill-principal-name", "false", "--fill-role-definition-name", "false")
        reader_catalog = known_read(assignments, guid(mid["principalId"]), table) == "KnownReadGrant"
    except (KeyError, ValueError, RuntimeError, TypeError, AttributeError):
        # A Page-only operator can still be prepared. This readback does not
        # prove the missing role, and there is no implicit grant.
        pass
    native = Native(model)
    controller = Controller(model, bootstrap, reader_catalog, native.inspect, native.auth_put, native.patch,
                            native.stop, native.tags)
    receipt = {RELEASE_TAG: os.environ["GITHUB_SHA"], RUN_TAG: os.environ["GITHUB_RUN_ID"] + "/1", VENDOR_TAG: vendor_hash}
    result = controller.run(operation, receipt)
    public = json.dumps(result, sort_keys=True)
    print(public, flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as output:
        output.write("\n~~~json\n" + public + "\n~~~\n")


if __name__ == "__main__":
    try:
        main()
    except PermissionError:
        sys.exit("STOP - one-time native ACA client-secret reference is missing. Complete the exact app registration and secret setup; no hosted ingress was installed.")
    except (KeyError, ValueError, RuntimeError, OSError, TypeError, AttributeError, http.client.HTTPException):
        sys.exit("STOP - exact stopped hosted install unconfirmed. Inspect the same app and native policy before retrying; no route or worker activation.")
