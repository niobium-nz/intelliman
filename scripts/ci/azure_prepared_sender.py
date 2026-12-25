"""Native protected stopped Dispatcher preparation from one private revision."""
import json
import os
from pathlib import Path
import re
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
from prepared_sender_standby import changed_sender, existing_keys, require, scoped_app, template, verify_model
from standby_candidate import publication

APP_API = "2025-07-01"
QUEUE_API = "2024-01-01"


class Native:
    def __init__(self, scope, stage, managed_client):
        self.scope, self.stage, self.short, self.client = scope, stage, stage.lower(), managed_client
        self.app_id = scope + "Microsoft.App/containerApps/intelliman-sender-" + self.short

    def read_app(self, role):
        aid = self.scope + "Microsoft.App/containerApps/intelliman-" + role + "-" + self.short
        return azure.read_resource(aid, APP_API), azure.get_list(aid + "/revisions", APP_API)

    def boundary(self):
        for role in ("sender", "onboarding"):
            app, versions = self.read_app(role)
            scoped_app(self.scope, self.stage, role, app, versions, self.client, stopped=True)
            require(all(azure.get_list(row["id"] + "/replicas", APP_API) == [] for row in versions))
        # Both durable Basic work queues exist in the prepared environments.
        # Do not stage a changed revision while their work is still pending.
        for name in ("dispatchpostcommand", "preprocesspostcommand"):
            path = self.scope + f"Microsoft.ServiceBus/namespaces/intelliman-sb-{self.short}/queues/" + name
            properties = azure.read_resource(path, QUEUE_API)["properties"]
            counts = properties["countDetails"]
            require(properties["status"] == "Active" and type(properties["messageCount"]) is int
                    and properties["messageCount"] == 0 and all(type(counts.get(key)) is int and counts[key] == 0
                                                                  for key in COUNT_FIELDS))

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

    def verify(self, route, image, worker, keys, *, stopped):
        app, rev = self.read_app("sender")
        return verify_model(self.scope, self.stage, app, rev, self.client, route, image, worker,
                            keys, self.secrets, stopped=stopped)

    def wait_stopped(self, route, image, worker, keys):
        closed = False
        for _ in range(40):
            try:
                self.verify(route, image, worker, keys, stopped=True)
                self.boundary()
                return
            except (ValueError, RuntimeError, KeyError, TypeError, AttributeError):
                pass
            if not closed:
                # Apply may wake the resource's power state despite min=0;
                # close only this exact independently verified no-runtime model.
                try:
                    state = self.verify(route, image, worker, keys, stopped=False)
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
    scope = require_scope(stage)
    identity = azure.read_resource(scope + "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-" + stage.lower() + "-identity",
                                    "2024-11-30")
    native = Native(scope, stage, identity["properties"]["clientId"])
    native.boundary()
    route = route_plan(read_prepared(stage, os.environ["PREPARED_REVISION"]))
    # The optional AI runtime/role composition is separately checked. This
    # stopped direct sender path must not accept an uninstalled Queue overlay.
    require(route["queueRoutes"] == 0)
    keys = existing_keys(native.secrets)
    release = publication(Path(__file__).with_name("catalog-release.json").read_bytes())
    worker = bundle("./catalog-worker-runtime.cjs")
    params = sender_parameters(route, release["image"].rsplit(":", 1)[1], keys)
    group = "rg-intelliman-" + stage.lower()
    with tempfile.TemporaryDirectory(prefix="intelliman-prepared-sender-") as directory:
        root = Path(directory)
        (root / "catalog-worker-bundle.cjs").write_text(worker)
        source = Path(__file__).resolve().parents[2] / "src/Intelliman.AppHost/CatalogWorkerProd.bicep"
        model = root / "PreparedSender.bicep"
        model.write_text(template(source.read_text(), stage))
        import subprocess
        compiled = subprocess.run([os.environ["PINNED_BICEP"], "build", str(model), "--no-restore"],
                                  capture_output=True, timeout=90, check=False)
        require(compiled.returncode == 0)
        private_params = root / "parameters.json"
        create(private_params, params)
        # ARM secure parameters and a resource-ID-only what-if avoid returning
        # raw receiving group values or runtime keys to a public summary.
        args = ["--resource-group", group, "--mode", "Incremental", "--template-file", str(model.with_suffix(".json")),
                "--parameters", "@" + str(private_params)]
        native.boundary()
        preview = azure.az("deployment", "group", "what-if", *args, "--no-pretty-print", "--no-prompt",
                           "--result-format", "ResourceIdOnly")
        change = changed_sender(preview, native.app_id)
        if operation == "install":
            try:
                native.verify(route, release["image"], worker, keys, stopped=True)
                already = True
            except (RuntimeError, ValueError, KeyError, TypeError, AttributeError):
                already = False
            if not already:
                require(change == "Modify")
                # Re-read fresh selected binding and stopped boundary before
                # the only native deployment. Never switch a source/destination
                # due to catalog changes or repeat an uncertain submission.
                current = route_plan(read_prepared(stage, route["revision"]))
                require(current["binding"] == route["binding"] and current["edge"] == route["edge"])
                native.boundary()
                require(existing_keys(native.secrets) == keys)
                run_id = os.environ["GITHUB_RUN_ID"]
                require(re.fullmatch(r"[1-9][0-9]{0,17}", run_id))
                deployment = scope + "Microsoft.Resources/deployments/intelliman-" + stage.lower() + "-prepared-sender-" + route["revision"][2:14] + "-" + run_id
                # Exactly one native ARM PUT, then read-only poll. Never ask
                # an SDK/CLI retry policy to repeat an uncertain deployment.
                body = {"properties": {"mode": "Incremental", "template": json.loads(model.with_suffix(".json").read_bytes()),
                                       "parameters": params["parameters"]}}
                require(once("PUT", deployment, "2025-04-01", body) in (200, 201, 202))
                for _ in range(60):
                    state = azure.read_resource(deployment, "2025-04-01")["properties"]["provisioningState"]
                    if state == "Succeeded":
                        break
                    require(state in ("Accepted", "Creating", "Running"))
                    time.sleep(5)
                else:
                    raise RuntimeError("Prepared sender deployment still pending.")
                native.wait_stopped(route, release["image"], worker, keys)
            else:
                native.boundary()
        else:
            already = False
        result = {"environment": stage, "revision": route["revision"], "change": change,
                  "dispatcherStoppedVerified": operation == "install", "edgeStaged": False,
                  "destinationCount": len(route["binding"]["destinationGroups"]), "sourceProfiles": len(route["edge"]),
                  "deploymentAlreadyMatched": already, "activation": False}
    public = json.dumps(result, sort_keys=True)
    print(public, flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
        stream.write("\n~~~json\n" + public + "\n~~~\n")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, RuntimeError, OSError, TypeError, AttributeError):
        sys.exit("STOP - exact prepared stopped sender preview/deployment unconfirmed. Inspect current custody before any repeat; no activation requested.")
