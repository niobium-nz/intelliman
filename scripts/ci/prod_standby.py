"""IM-111 (#17). First PROD sender installation only. No pairing, ingress or queue activation."""
from copy import deepcopy
import json
import os
from pathlib import Path
import secrets
import sys
import time
from tempfile import TemporaryDirectory
from typing import NamedTuple
from uuid import UUID

import azure_direct
import azure_direct_preview as direct
from azure_direct_standby import write_once
import azure_test as host
from azure_test import require
import check_worker_parameters as bindings
import prod_foundation as foundation
import prod_hosting as hosting
import prod_preview as preview
import standby_candidate as standby

NAME = foundation.STANDBY_NAME
PIN = "84111fc79e6d63fc9caf50d6b42e59f292fb67ac0156cf18b2309ac465887682"
TARGETS = {hosting.APP, hosting.COMPONENT}
PRIVATE = ("SENDER_GUARD_KEY", "SENDER_OPERATOR_KEY")
LEGACY_PRIVATE = ("DIRECT_GUARD_KEY", "DIRECT_OPERATOR_KEY")
VERSION = "prod-standby-unbound-v1"
PREVIEW_BINDINGS = "2dd617c0cb6932ae3c70605d40c4bf0a4369ece4be371e31587eb40efbaf578b"
MASK = "*******"
REFERENCES = {
    ("dispatcher", "WHATSAPP_SENDER_GUARD_KEY"): "guard-key",
    ("dispatcher", "WHATSAPP_SENDER_OPERATOR_KEY"): "operator-key",
    ("supervisor", "WHATSAPP_SENDER_GUARD_KEY"): "guard-key",
}


class Release(NamedTuple):
    foundation: dict
    tables: dict
    hosting: dict
    worker: foundation.Stage
    image: str
    version: str
    aliases: list


def candidate_template(data):
    """Validate the standby shape for the current TEST image without granting production admission."""
    arm = json.loads(data, object_pairs_hook=bindings.unique)
    record = standby.publication(Path(__file__).with_name("direct-release.json").read_bytes())
    image = record["image"]
    params = arm["parameters"]
    require(arm["variables"]["stage"] == "PROD" and params.keys() == bindings.FIELDS
            and params["mode"]["allowedValues"] == [params["mode"]["defaultValue"]] == ["standby"]
            and params["serverDigest"]["allowedValues"] == [params["serverDigest"]["defaultValue"]]
            == [image.removeprefix(standby.IMAGE)]
            and params["destinationAliases"] == standby.EMPTY_ALIASES,
            "Unexpected release, destination input or activation.")
    for name, kind in (("guardKey", "securestring"), ("operatorKey", "securestring"),
                       ("destinationGroups", "secureObject")):
        require(params[name]["type"] == kind and "defaultValue" not in params[name], "Unsafe binding.")
    return foundation.Stage(NAME, arm, TARGETS), image


def template(data):
    require(standby.sha(data) == PIN, "Unreviewed standby model.")
    return candidate_template(data)


def admitted(env, operation):
    require(operation in preview.STANDBY_OPERATIONS and operation == env["OPERATION"], "Unexpected operation.")
    install = operation == preview.STANDBY_INSTALL
    require(not install or env["RELEASE_REVISION"] == env["GITHUB_SHA"], "Release revision mismatch.")
    preview.settings(env)
    files = preview.package(env)
    stage, image = template(files[standby.WORKER])
    require(preview.policy(install=install) == env["APPROVAL_POLICY"], "Protection changed.")
    return Release(foundation.template(files), foundation.table_template(files), hosting.template(files),
                   stage, image, VERSION, [])


def parameters(release, private):
    guard, operator = private
    values = dict(guardKey=guard, operatorKey=operator, destinationAliases=release.aliases,
                  destinationGroups={},
                  mode="standby", serverDigest=release.image.removeprefix(standby.IMAGE),
                  configurationVersion=release.version)
    bindings.check(values, mode="standby", image=release.image, version=release.version, unbound_prod=True)
    result = {key: {"value": value} for key, value in values.items()}
    require(len(standby.canonical(result).encode()) <= 65536, "Oversized settings.")
    return result


def baseline(env, scope, release, *, installed):
    tenant = env["EXPECTED_TENANT"]
    first = foundation.deployment(env, scope, foundation.Stage(foundation.NAME, release.foundation, foundation.TARGETS))
    observed = foundation.verify_resources(scope, tenant, hosted=True, standby_installed=installed)
    tables = foundation.table_record(env, scope, release.tables)
    hosted = foundation.deployment(env, scope, foundation.Stage(hosting.NAME, release.hosting, hosting.TARGETS))
    versions = hosting.verify(scope, tenant, observed[1], standby_installed=installed)
    apps = host.get_list(scope + "Microsoft.App/containerApps")
    expected = [(scope + hosting.APP).lower()] if installed else []
    require([r["id"].lower() for r in apps] == expected, "Unexpected app inventory.")
    if not installed:
        require(not foundation.history(scope, NAME), "Previous deployment attempt.")
    return versions[0], (first, observed, tables, hosted, versions)


def check(release, scope, app, component, *, client=None):
    live = client is not None
    if live:
        storage = host.read_resource(scope + preview.ACCOUNT, hosting.STORAGE_API)["properties"]["primaryEndpoints"]["blob"]
        require(storage == "https://intellimanstdprod.blob.core.windows.net/", "Unexpected media endpoint.")
    else:
        client = f"[reference('{scope}{hosting.IDENTITY}', '2024-11-30').clientId]"
        storage = f"[reference('{scope}{preview.ACCOUNT}', '2024-01-01').primaryEndpoints.blob]"
    model = release.worker.arm["variables"]
    require(app["location"].lower().replace(" ", "") == host.REGION, "Unexpected region.")
    azure_direct.check_component(component["properties"], client, production=True)
    direct.check_application(app, scope, "standby", release.image, model["vendor"], model["script"],
                             release.version, release.aliases, client, storage, live=live, production=True)


def preview_bindings(arm):
    props = arm["resources"]["sender"]["properties"]
    projection = [props["configuration"]["secrets"],
                  [(c["name"], c["env"]) for c in props["template"]["containers"]],
                  arm["parameters"]["destinationAliases"], arm["variables"]["copy"]]
    return standby.sha(standby.canonical(projection).encode())


def preview_application(release, app):
    """Reconstruct only ARM's exact standby what-if placeholders from pinned bindings."""
    secrets = app["properties"]["configuration"]["secrets"]
    if not any(row.get("name") == MASK for row in secrets):
        return app  # A visible inventory must pass the ordinary exact checks.
    require(secrets == [{"name": MASK, "value": MASK}] * 2
            and preview_bindings(release.worker.arm) == PREVIEW_BINDINGS,
            "Unconfirmed masked standby bindings.")
    comparable = deepcopy(app)
    props = comparable["properties"]
    seen = set()
    for container in props["template"]["containers"]:
        for entry in container["env"]:
            key = (container["name"], entry["name"])
            ref = entry.get("secretRef")
            if key not in REFERENCES:
                require(ref != MASK, "Unexpected masked standby reference.")
                continue
            require(key not in seen and ref == MASK and entry.get("value") is None,
                    "Unconfirmed masked standby reference.")
            seen.add(key)
            entry["secretRef"] = REFERENCES[key]
    require(seen == set(REFERENCES), "Incomplete masked standby references.")
    props["configuration"]["secrets"] = [{"name": name} for name in ("guard-key", "operator-key")]
    return comparable


def plan(env, scope, release, params):
    with TemporaryDirectory() as folder:
        model = Path(folder) / "standby.json"
        settings = Path(folder) / "parameters.json"
        inputs = ((model, release.worker.arm), (settings, params))
        for path, value in inputs:
            path.write_text(standby.canonical(value))
        result = host.az("deployment", "group", "what-if", "--subscription", env["EXPECTED_SUBSCRIPTION"],
                         "--resource-group", preview.GROUP, "--template-file", str(model), "--parameters",
                         "@" + str(settings), "--mode", "Incremental", "--validation-level", "Provider",
                         "--no-pretty-print", "--no-prompt", "--result-format", "FullResourcePayloads")
        require(all(not path.is_symlink() and path.read_bytes() == standby.canonical(value).encode()
                    for path, value in inputs), "Provider inputs changed.")
    preview.changes(result, scope, TARGETS, existing=foundation.TARGETS | foundation.TABLES | hosting.TARGETS)
    creates = {c["resourceId"].lower(): c["after"] for c in result["changes"] if c["changeType"] == "Create"}
    app = preview_application(release, creates[(scope + hosting.APP).lower()])
    check(release, scope, app, creates[(scope + hosting.COMPONENT).lower()])


def power_down(scope):
    """The first inert deployment may start one replica despite minReplicas=0."""
    path = scope + hosting.APP
    app = host.read_resource(path, host.APP_VERSION)
    before = app["properties"]
    name = before["latestReadyRevisionName"]
    require(before["provisioningState"] == "Succeeded"
            and name == before["latestRevisionName"]
            and bindings.matches("intelliman-sender-prod--[a-z0-9-]+", name),
            "Unconfirmed first standby revision.")
    revision = path + "/revisions/" + name
    if before["runningStatus"] == "Running":
        status = write_once("POST", path + "/stop", host.APP_VERSION, None, app.get("etag"))
        require(status in (200, 202), "Power stop unconfirmed; inspect only.")
    else:
        require(before["runningStatus"] == "Stopped", "Unexpected initial power state.")
    for _ in range(36):
        props = host.read_resource(path, host.APP_VERSION)["properties"]
        require(all(props[k] == before[k] for k in ("template", "configuration", "latestRevisionName",
                                                   "latestReadyRevisionName"))
                and props["provisioningState"] == "Succeeded"
                and props["runningStatus"] in ("Running", "Stopped"),
                "Standby changed during power down.")
        if props["runningStatus"] == "Stopped":
            row, = host.get_list(path + "/revisions")
            require(row["id"].lower() == revision.lower(), "Unexpected draining revision.")
            count = row["properties"]["replicas"]
            if type(count) is int and count == 0 and host.get_list(revision + "/replicas") == []:
                return
        time.sleep(5)
    raise RuntimeError("Standby power-down did not settle; inspect only.")


def read(env, scope, release, previous):
    require(preview.checked_group(env) == scope, "Production target changed.")
    observed = baseline(env, scope, release, installed=True)
    require(previous is None or observed == previous, "Prerequisites changed.")
    pair, _ = observed
    history = foundation.deployment(env, scope, release.worker)
    public = history[1]["parameters"]
    for name, value in (("mode", "standby"), ("serverDigest", release.image.removeprefix(standby.IMAGE)),
                        ("configurationVersion", release.version), ("destinationAliases", release.aliases)):
        require(public[name]["value"] == value, "Unexpected deployed parameters.")
    component = host.read_resource(scope + hosting.COMPONENT, host.APP_VERSION)
    path = scope + hosting.APP
    app = host.read_resource(path, host.APP_VERSION)
    assigned, = app["identity"]["userAssignedIdentities"].values()
    require((UUID(assigned["clientId"]), UUID(assigned["principalId"])) == pair,
            "Unexpected live Dispatcher identity.")
    props = app["properties"]
    name = props["latestRevisionName"]
    require(props["provisioningState"] == "Succeeded" and props["runningStatus"] == "Stopped"
            and props["latestReadyRevisionName"] == name
            and bindings.matches("intelliman-sender-prod--[a-z0-9-]+", name), "Unready app.")
    row, = host.get_list(path + "/revisions")
    revision = path + "/revisions/" + name
    require(row["id"].lower() == revision.lower() and row["name"] == name, "Unexpected revision.")
    active = host.read_resource(revision, host.APP_VERSION)["properties"]
    for item in (row["properties"], active):
        # Zero alone is not enough: the app and both revision views must be stopped.
        require(item["active"] is True and type(item["replicas"]) is int and item["replicas"] == 0
                and item["provisioningState"] == "Provisioned" and not item.get("provisioningError")
                and item["runningState"] == "Stopped" and item["healthState"] in ("Healthy", "None"),
                "Unready or running revision.")
    require(host.get_list(revision + "/replicas") == [], "Unexpected replica.")
    for item in (app, dict(app, properties=dict(props, template=active["template"]))):
        check(release, scope, item, component, client=str(pair[0]))
    return observed, history, app, component, active["template"]


def run(env, operation, release, private):
    scope = preview.checked_group(env)
    previous = None
    if operation != preview.STANDBY_INSPECT:
        if operation == preview.STANDBY_PREVIEW:
            private = (secrets.token_hex(32), secrets.token_hex(32))
        params = parameters(release, private)
        previous = baseline(env, scope, release, installed=False)
        plan(env, scope, release, params)
        require(admitted(env, operation) == release and preview.checked_group(env) == scope
                and baseline(env, scope, release, installed=False) == previous, "Production inputs changed.")
        if operation == preview.STANDBY_PREVIEW:
            print("PASS - synthetic preview matched two creates. No deployment submitted.")
            return
        require(operation == preview.STANDBY_INSTALL, "Installation not requested.")
        foundation.submit(scope, release.worker, params, preview.STANDBY_INSPECT)
        power_down(scope)
    first = read(env, scope, release, previous)
    require(admitted(env, operation) == release and read(env, scope, release, previous) == first,
            "Unstable production standby.")
    print("PASS - the pinned PROD standby is power-stopped, with one provisioned revision and zero replicas.")


def main(args):
    try:
        env = os.environ
        private = tuple(standby.bindings.compatible_env(new, old, pop=True) or None
                        for new, old in zip(PRIVATE, LEGACY_PRIVATE, strict=True))
        if len(args) == 2 and args[0] in ("check", "check-candidate"):
            data = (Path(args[1]) / standby.WORKER).read_bytes()
            if args[0] == "check":
                template(data)
                print("PASS - the compiled standby matches the reviewed PROD installation model offline.")
            else:
                candidate_template(data)
                print("PASS - compiled candidate matches the TEST image and standby shape. No PROD admission.")
            return 0
        operation = env["OPERATION"]
        install = args == ["install"] and operation == preview.STANDBY_INSTALL
        require(not any(env.get(k) for k in ("ROUTING_REFERENCES", "DESTINATION_GROUPS", "DIRECT_DESTINATION_ALIASES", "DIRECT_DESTINATION_GROUPS")),
                "Unbound standby does not accept route settings.")
        require(args == ["preflight"] or args == [operation.split("-")[0]], "Unexpected action.")
        require(all(private) if install else all(v is None for v in private), "Unexpected private settings.")
        release = admitted(env, operation)
        if args == ["preflight"]:
            print("PASS - checked the protected package, target settings and TEST evidence before sign-in.")
        else:
            run(env, operation, release, private)
        return 0
    except Exception:
        print("STOP - PROD standby unconfirmed. After any submission use inspect-standby only.")
        return 1


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main(sys.argv[1:]))
