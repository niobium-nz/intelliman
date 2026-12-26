"""Native protected stopped Dispatcher preparation from one private revision."""
from contextlib import contextmanager
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

import azure_test as azure
from azure_onboarding_window import once, require_scope
from azure_prepared_routing import load as read_prepared
from bundle_catalog_runtime import bundle
from catalog_worker_inputs import create
from operations_health import COUNT_FIELDS
from prepared_route_plan import plan as route_plan, sender_parameters
from prepared_routing import unique
from prepared_sender_standby import (OPTIONAL_QUEUE_STATES, SENDER_ADMISSION_CODES, SENDER_WHAT_IF_CHANGES, CURRENT_MODEL_STATES, HASH, WhatIfRefused,
                                     active_sender_app, changed_sender, checked_sender_model, existing_keys, require,
                                     scoped_app, template, verify_model)
from standby_candidate import publication

APP_API = "2025-07-01"
QUEUE_API = "2024-01-01"


class AdmissionRefused(ValueError):
    def __init__(self, code):
        require(code in SENDER_ADMISSION_CODES)
        self.code = code
        super().__init__(code)


@contextmanager
def admission(code):
    try:
        yield
    except AdmissionRefused:
        raise
    except (KeyError, ValueError, RuntimeError, OSError, TypeError, AttributeError, subprocess.SubprocessError, http.client.HTTPException):
        # The code is fixed by the caller, never derived from a private ARM
        # response, credential, binding, exception string or caller input.
        raise AdmissionRefused(code) from None


def exact_child(row, collection, name, resource_type):
    require(isinstance(row, dict) and "error" not in row
            and isinstance(row.get("id"), str) and row["id"].lower() == (collection + "/" + name).lower()
            and ("name" not in row or isinstance(row["name"], str) and row["name"].lower() == name.lower())
            and ("type" not in row or isinstance(row["type"], str) and row["type"].lower() == resource_type.lower()))


def complete_rows(collection, version, pattern, resource_type):
    # For absence, consume the actual documented ARM collection envelope and
    # reject any surprising metadata, partial listing or contradiction. Never
    # follow a nextLink, or infer absence from an authorization/transport error.
    response = azure.az("rest", "--method", "get", "--url",
                        "https://management.azure.com" + collection + "?api-version=" + version)
    require(isinstance(response, dict) and set(response) <= {"value", "nextLink"}
            and response.get("nextLink") is None and isinstance(response.get("value"), list)
            and len(response["value"]) <= 128)
    rows = {}
    for row in response["value"]:
        require(isinstance(row, dict) and isinstance(row.get("name"), str)
                and re.fullmatch(pattern, row["name"]) and row["name"].lower() not in rows)
        exact_child(row, collection, row["name"], resource_type)
        rows[row["name"].lower()] = row
    return rows


def listed_queue_consistent(row):
    # Collection properties are optional in ARM list results. Any supplied
    # field that contradicts the immediately preceding exact empty point read
    # is a hold, never discarded merely because this is an absence check.
    properties = row.get("properties", {})
    require(isinstance(properties, dict))
    if "status" in properties:
        require(properties["status"] == "Active")
    if "messageCount" in properties:
        require(type(properties["messageCount"]) is int and properties["messageCount"] == 0)
    if "countDetails" in properties:
        counts = properties["countDetails"]
        require(isinstance(counts, dict) and all(type(counts[k]) is int and counts[k] == 0
                                                for k in COUNT_FIELDS if k in counts))


def listed_app_consistent(row):
    # Exact point scope, replica list and stopped model are still mandatory.
    # List properties need not repeat all of those fields, but explicit
    # non-stopped or non-success provisioning values cannot qualify absence.
    properties = row.get("properties", {})
    require(isinstance(properties, dict))
    if "runningStatus" in properties:
        require(properties["runningStatus"] == "Stopped")
    if "provisioningState" in properties:
        require(properties["provisioningState"] == "Succeeded")
    if "template" in properties:
        require(isinstance(properties["template"], dict))
        if "scale" in properties["template"]:
            scale = properties["template"]["scale"]
            require(isinstance(scale, dict))
            if "minReplicas" in scale:
                require(type(scale["minReplicas"]) is int and scale["minReplicas"] == 0)


def empty_queue(resource):
    properties = resource["properties"]
    counts = properties["countDetails"]
    require(properties["status"] == "Active" and type(properties["messageCount"]) is int
            and properties["messageCount"] == 0 and all(type(counts.get(key)) is int and counts[key] == 0
                                                              for key in COUNT_FIELDS))


class Native:
    def __init__(self, scope, stage, managed_client):
        self.scope, self.stage, self.short, self.client = scope, stage, stage.lower(), managed_client
        self.app_id = scope + "Microsoft.App/containerApps/intelliman-sender-" + self.short

    def read_app(self, role):
        aid = self.scope + "Microsoft.App/containerApps/intelliman-" + role + "-" + self.short
        return azure.read_resource(aid, APP_API), azure.get_list(aid + "/revisions", APP_API)

    def boundary(self, queue_routes):
        with admission("direct-revision-unconfirmed"):
            require(type(queue_routes) is int and queue_routes == 0)
        for role, code in (("sender", "sender-stopped-unconfirmed"),
                           ("onboarding", "onboarding-stopped-unconfirmed")):
            with admission(code):
                app, versions = self.read_app(role)
                scoped_app(self.scope, self.stage, role, app, versions, self.client, stopped=True)
                require(all(azure.get_list(row["id"] + "/replicas", APP_API) == [] for row in versions))
        collection = self.scope + f"Microsoft.ServiceBus/namespaces/intelliman-sb-{self.short}/queues"
        with admission("dispatch-queue-unconfirmed"):
            empty_queue(azure.read_resource(collection + "/dispatchpostcommand", QUEUE_API))
        # Optional does not mean unknown. If present, it must be active and
        # empty. An unavailable point read can establish absence only through a
        # complete, validated same-namespace listing and absence of its worker
        # in the complete same-resource-group app listing. No broadening of the
        # identity's rights, guesses about 404s, or environment-name exception.
        with admission("optional-queue-state-unconfirmed"):
            optional_id = collection + "/preprocesspostcommand"
            try:
                # Separate the actual fixed point request from validation. A
                # malformed/foreign *successful* response is a contradiction,
                # not absence, and must never take the listing path.
                optional = azure.az("rest", "--method", "get", "--url",
                                    "https://management.azure.com" + optional_id + "?api-version=" + QUEUE_API)
            except RuntimeError:
                queues = complete_rows(collection, QUEUE_API, r"[A-Za-z0-9._-]{1,260}", "Microsoft.ServiceBus/namespaces/queues")
                require("dispatchpostcommand" in queues and "preprocesspostcommand" not in queues)
                listed_queue_consistent(queues["dispatchpostcommand"])
                app_collection = self.scope + "Microsoft.App/containerApps"
                apps = complete_rows(app_collection, APP_API, r"[a-z0-9-]{1,64}", "Microsoft.App/containerApps")
                required = {"intelliman-sender-" + self.short, "intelliman-onboarding-" + self.short}
                require(required <= apps.keys() and "intelliman-preprocessor-" + self.short not in apps)
                for name in required:
                    listed_app_consistent(apps[name])
                return "VerifiedAbsent"
            exact_child(optional, collection, "preprocesspostcommand", "Microsoft.ServiceBus/namespaces/queues")
            empty_queue(optional)
            return "PresentEmpty"

    def same_boundary(self, route, expected):
        with admission("optional-queue-changed"):
            require(self.boundary(route["queueRoutes"]) == expected)

    def secrets(self, names):
        require(isinstance(names, list) and names and len(set(names)) == len(names)
                and all(re.fullmatch(r"(?:guard-key|operator-key|catalog-slot|catalog-account-fingerprint|destination-[0-9]+)", name)
                        for name in names))
        query = "value[?" + " || ".join("name=='" + name + "'" for name in names) + "].{name:name,value:value}"
        rows = azure.az("rest", "--method", "post", "--url", "https://management.azure.com" + self.app_id
                        + "/listSecrets?api-version=" + APP_API, "--query", query)
        require(isinstance(rows, list) and len(rows) == len(names) and all(isinstance(row["value"], str) for row in rows))
        values = {row["name"]: row["value"] for row in rows}
        require(set(values) == set(names))
        return values

    def current_sender(self, worker, *, stopped):
        app, rev = self.read_app("sender")
        scoped_app(self.scope, self.stage, "sender", app, rev, self.client, stopped=stopped)
        active, = [row for row in rev if row["properties"]["active"] is True]
        observed = azure.read_resource(active["id"], APP_API)
        state, model, fingerprint, actual_app = active_sender_app(self.scope, self.stage, app, rev,
                                                                   self.client, observed, worker, stopped=stopped)
        if stopped:
            require(all(azure.get_list(row["id"] + "/replicas", APP_API) == [] for row in rev))
        return state, model, fingerprint, app, actual_app, rev

    def verify_current(self, state, app, actual_app, rev, route, image, worker, keys, *, stopped):
        # Both desired and independently point-read ready revision must
        # match the selected model. Keep exact secret read local/in memory.
        def read(names):
            return self.secrets(names)
        for item in (app, actual_app):
            require(verify_model(self.scope, self.stage, item, rev, self.client, route, image, worker,
                                 keys, read, stopped=stopped) == state)
        return state

    def observe_current(self, route, image, worker, keys):
        state, model, fingerprint, app, actual_app, rev = self.current_sender(worker, stopped=True)
        require(existing_keys(self.secrets) == keys)
        # Only a positive, independently agreed and well-formed existing
        # image or route identity difference permits a selected replacement.
        # An exception in verification is never evidence of difference.
        active = app["properties"]["latestReadyRevisionName"]
        if model["image"] != image or model["revision"] != route["revision"]:
            return "VerifiedDifferent", fingerprint, active, model
        self.verify_current(state, app, actual_app, rev, route, image, worker, keys, stopped=True)
        return "VerifiedMatched", fingerprint, active, model

    def verify(self, route, image, worker, keys, *, stopped, previous_revision=None):
        state, _, _, app, actual_app, rev = self.current_sender(worker, stopped=stopped)
        result = self.verify_current(state, app, actual_app, rev, route, image, worker, keys, stopped=stopped)
        # A positively differing immutable model can only become selected
        # through a newly ready revision. Same-ID changed exact content is
        # contradictory even if both native template views report it.
        if previous_revision is not None and app["properties"]["latestReadyRevisionName"] == previous_revision:
            raise AdmissionRefused("stopped-revision-unchanged")
        return result

    def wait_stopped(self, route, image, worker, keys, queue_state, previous_revision):
        closed = False
        for _ in range(40):
            try:
                self.verify(route, image, worker, keys, stopped=True, previous_revision=previous_revision)
            except AdmissionRefused:
                raise
            except (ValueError, RuntimeError, KeyError, TypeError, AttributeError):
                pass
            else:
                # Once the selected stopped model is observed, a boundary
                # disagreement is terminal, not an eventual-consistency wait.
                self.same_boundary(route, queue_state)
                return
            if not closed:
                # Apply may wake the resource's power state despite min=0;
                # close only this exact independently verified no-runtime model.
                try:
                    state = self.verify(route, image, worker, keys, stopped=False, previous_revision=previous_revision)
                except AdmissionRefused:
                    raise
                except (ValueError, RuntimeError, KeyError, TypeError, AttributeError):
                    state = None
                if state == "Running":
                    require(once("POST", self.app_id + "/stop", APP_API) in (200, 202))
                    closed = True
            time.sleep(5)
        raise RuntimeError("Stopped prepared sender readback unconfirmed.")


def main():
    stage, operation = os.environ["STAGE"], os.environ["OPERATION"]
    require(os.environ["GITHUB_REPOSITORY"] == "niobium-nz/intelliman" and os.environ["GITHUB_REF"] == "refs/heads/main"
            and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch" and os.environ["GITHUB_RUN_ATTEMPT"] == "1"
            and stage in ("TEST", "PROD") and operation in ("preview", "install"))
    with admission("scope-unconfirmed"):
        scope = require_scope(stage)
        identity = azure.read_resource(scope + "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-" + stage.lower() + "-identity",
                                        "2024-11-30")
        native = Native(scope, stage, identity["properties"]["clientId"])
    with admission("direct-revision-unconfirmed"):
        route = route_plan(read_prepared(stage, os.environ["PREPARED_REVISION"]))
        # Queue routes still require the separately installed/prepared role.
        require(type(route["queueRoutes"]) is int and route["queueRoutes"] == 0)
    queue_state = native.boundary(route["queueRoutes"])
    # The combined protected write child receives this state only from its
    # exact immutable reviewed plan. Bind it at the FIRST native observation,
    # before keys, compilation, what-if or any PUT. The older standalone native
    # install lane has no immutable plan receipt: retain its original required
    # present-and-empty optional queue boundary, not the new absence path.
    reviewed_queue = os.environ.get("APPROVED_OPTIONAL_PREPROCESS_QUEUE", "")
    reviewed_change = os.environ.get("APPROVED_SENDER_WHAT_IF_CHANGE", "")
    reviewed_model = os.environ.get("APPROVED_SENDER_CURRENT_MODEL", "")
    reviewed_fingerprint = os.environ.get("APPROVED_SENDER_CURRENT_FINGERPRINT", "")
    with admission("optional-queue-changed"):
        if operation == "install":
            require((not reviewed_queue or reviewed_queue in OPTIONAL_QUEUE_STATES)
                    and queue_state == (reviewed_queue or "PresentEmpty"))
        else:
            require(not reviewed_queue)
    with admission("sender-what-if-changed"):
        if operation == "install" and reviewed_queue:
            require(reviewed_change in SENDER_WHAT_IF_CHANGES)
        else:
            require(not reviewed_change)
    with admission("sender-current-model-changed"):
        if operation == "install" and reviewed_queue:
            require(reviewed_model in CURRENT_MODEL_STATES and HASH.fullmatch(reviewed_fingerprint))
        else:
            require(not reviewed_model and not reviewed_fingerprint)
    with admission("existing-runtime-keys-unconfirmed"):
        keys = existing_keys(native.secrets)
    with admission("prepared-template-unconfirmed"):
        release = publication(Path(__file__).with_name("catalog-release.json").read_bytes())
        worker = bundle("./catalog-worker-runtime.cjs")
        params = sender_parameters(route, release["image"].rsplit(":", 1)[1], keys)
    with admission("sender-what-if-current-model-unconfirmed"):
        current_observation = native.observe_current(route, release["image"], worker, keys)
        model_state, fingerprint, previous_revision, _ = current_observation
    with admission("sender-current-model-changed"):
        if operation == "install" and reviewed_queue:
            require((model_state, fingerprint) == (reviewed_model, reviewed_fingerprint))
    group = "rg-intelliman-" + stage.lower()
    run_id = os.environ["GITHUB_RUN_ID"]
    require(re.fullmatch(r"[1-9][0-9]{0,17}", run_id))
    deployment_name = "intelliman-" + stage.lower() + "-prepared-sender-" + route["revision"][2:14] + "-" + run_id
    deployment = scope + "Microsoft.Resources/deployments/" + deployment_name
    with tempfile.TemporaryDirectory(prefix="intelliman-prepared-sender-") as directory:
        with admission("prepared-template-unconfirmed"):
            root = Path(directory)
            (root / "catalog-worker-bundle.cjs").write_text(worker)
            source = Path(__file__).resolve().parents[2] / "src/Intelliman.AppHost/CatalogWorkerProd.bicep"
            model = root / "PreparedSender.bicep"
            model.write_text(template(source.read_text(), stage))
            compiled = subprocess.run([os.environ["PINNED_BICEP"], "build", str(model), "--no-restore"],
                                      capture_output=True, timeout=90, check=False)
            require(compiled.returncode == 0)
            compiled_path = model.with_suffix(".json")
            compiled_bytes = compiled_path.read_bytes()
            compiled_model = checked_sender_model(json.loads(compiled_bytes, object_pairs_hook=unique), stage, params, worker)
            private_params = root / "parameters.json"
            create(private_params, params)
            params_bytes = private_params.read_bytes()
            def check_inputs():
                require(not compiled_path.is_symlink() and not private_params.is_symlink()
                        and compiled_path.read_bytes() == compiled_bytes and private_params.read_bytes() == params_bytes
                        and json.loads(params_bytes, object_pairs_hook=unique) == params)
        # ARM secure parameters and a resource-ID-only what-if avoid returning
        # raw receiving group values or runtime keys to a public summary.
        args = ["--resource-group", group, "--name", deployment_name, "--mode", "Incremental", "--template-file", str(compiled_path),
                "--parameters", "@" + str(private_params)]
        native.same_boundary(route, queue_state)
        with admission("prepared-template-unconfirmed"):
            check_inputs()
        with admission("sender-what-if-cli-unconfirmed"):
            preview = azure.az("deployment", "group", "what-if", *args, "--no-pretty-print", "--no-prompt",
                               "--result-format", "ResourceIdOnly")
        with admission("sender-what-if-unconfirmed"):
            try:
                change = changed_sender(preview, native.app_id, deployment)
            except WhatIfRefused as error:
                raise AdmissionRefused(error.code) from None
        # Bind the child's own fresh observation, not only the repeated
        # parent plan. A standalone legacy write has no reviewed Deploy.
        with admission("sender-what-if-changed"):
            if operation == "install":
                require(change == reviewed_change if reviewed_queue else change in ("Modify", "NoChange"))
        with admission("prepared-template-unconfirmed"):
            check_inputs()
        with admission("sender-what-if-current-model-unconfirmed"):
            require(change != "NoChange" or model_state == "VerifiedMatched")
        with admission("sender-current-model-changed"):
            require(native.observe_current(route, release["image"], worker, keys) == current_observation)
        if operation == "install":
            already = model_state == "VerifiedMatched"
            if not already:
                with admission("sender-what-if-current-model-unconfirmed"):
                    require(change in ("Modify", "Deploy"))
                # Re-read fresh selected binding and stopped boundary before
                # the only native deployment. Never switch a source/destination
                # due to catalog changes or repeat an uncertain submission.
                with admission("direct-revision-unconfirmed"):
                    current = route_plan(read_prepared(stage, route["revision"]))
                    require(current["binding"] == route["binding"] and current["edge"] == route["edge"]
                            and type(current["queueRoutes"]) is int and current["queueRoutes"] == 0)
                native.same_boundary(route, queue_state)
                with admission("existing-runtime-keys-unconfirmed"):
                    require(existing_keys(native.secrets) == keys)
                with admission("sender-current-model-changed"):
                    require(native.observe_current(route, release["image"], worker, keys) == current_observation)
                # Exactly one native ARM PUT, then read-only poll. Never ask
                # an SDK/CLI retry policy to repeat an uncertain deployment.
                with admission("prepared-template-unconfirmed"):
                    check_inputs()
                body = {"properties": {"mode": "Incremental", "template": compiled_model,
                                       "parameters": params["parameters"]}}
                with admission("stopped-deployment-unconfirmed"):
                    require(once("PUT", deployment, "2025-04-01", body) in (200, 201, 202))
                    for _ in range(60):
                        state = azure.read_resource(deployment, "2025-04-01")["properties"]["provisioningState"]
                        if state == "Succeeded":
                            break
                        require(state in ("Accepted", "Creating", "Running"))
                        time.sleep(5)
                    else:
                        raise RuntimeError("Prepared sender deployment still pending.")
                with admission("stopped-readback-unconfirmed"):
                    native.wait_stopped(route, release["image"], worker, keys, queue_state, previous_revision)
            else:
                native.same_boundary(route, queue_state)
                with admission("sender-current-model-changed"):
                    require(native.observe_current(route, release["image"], worker, keys) == current_observation)
        else:
            already = False
        result = {"environment": stage, "revision": route["revision"], "change": change,
                  "dispatcherStoppedVerified": operation == "install", "edgeStaged": False,
                  "destinationCount": len(route["binding"]["destinationGroups"]), "sourceProfiles": len(route["edge"]),
                  "deploymentAlreadyMatched": already, "optionalPreprocessQueue": queue_state,
                  "currentModel": model_state, "currentFingerprint": fingerprint, "activation": False}
    public = json.dumps(result, sort_keys=True)
    print(public, flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
        stream.write("\n~~~json\n" + public + "\n~~~\n")


if __name__ == "__main__":
    try:
        main()
    except AdmissionRefused as error:
        sys.exit("STOP - stopped sender admission: " + error.code)
    except (KeyError, ValueError, RuntimeError, OSError, TypeError, AttributeError, subprocess.SubprocessError, http.client.HTTPException):
        sys.exit("STOP - exact prepared stopped sender preview/deployment unconfirmed. Inspect current custody before any repeat; no activation requested.")
