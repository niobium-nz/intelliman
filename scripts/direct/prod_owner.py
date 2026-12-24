#!/usr/bin/env python3
"""Owner-operated private PROD onboarding and offline relay configuration.

No account, group, or Page is inferred. Preparing files never deploys or starts
a worker. Only the explicit open/close commands affect the private operator app.
"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
from uuid import UUID, uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "ci"))
sys.path.insert(0, str(HERE / "edge"))
import catalog_worker_inputs as catalog
import stage_edge as edge

GROUP = "rg-intelliman-prod"
OPERATOR = "intelliman-onboarding-prod"
SENDER = "intelliman-sender-prod"
QUEUE = "dispatchpostcommand"
API = "2025-07-01"


class OwnerError(ValueError):
    """A fixed, nonsecret error that can be shown to the owner."""


def require(condition, reason):
    if not condition:
        raise OwnerError(reason)


def read_settings(path):
    with path.open("rb") as stream:
        raw = stream.read(65537)
    require(0 < len(raw) <= 65536, "Invalid or oversized relay JSON.")
    return json.loads(raw, object_pairs_hook=edge.configuration_object)


def canonical_fields(value, fields, required=()):
    require(isinstance(value, dict) and set(value) <= set(fields)
            and set(required) <= set(value), "Unexpected or missing relay fields.")


def alias(value):
    return catalog.checks.matches(r"[0-9A-Za-z_.-]{1,128}", value)


def bounded(value, upper):
    return type(value) is int and 1 <= value <= upper


def page_settings(watcher):
    canonical_fields(watcher, ("backend", "polling", "sources"), ("backend", "sources"))
    backend = watcher["backend"]
    require(backend in edge.PAGE_CREDENTIALS, "Choose a supported public Page backend.")
    poll = watcher.get("polling", {})
    canonical_fields(poll, ("intervalseconds", "timeoutseconds", "batchlimit"))
    interval = poll.get("intervalseconds", 1800)
    timeout = poll.get("timeoutseconds", 90)
    limit = poll.get("batchlimit", 4)
    require(bounded(interval, 86400) and bounded(timeout, 86400)
            and bounded(limit, 2147483647), "Invalid Page polling settings.")
    result = {}
    page_ids = set()
    require(isinstance(watcher["sources"], dict) and watcher["sources"], "Choose at least one Page.")
    for name, source in watcher["sources"].items():
        require(alias(name), "Invalid Page source alias.")
        canonical_fields(source, ("pageid", "url", "watchstartutc", "intervalseconds"),
                         ("pageid", "watchstartutc"))
        page_id = source["pageid"]
        start = source["watchstartutc"]
        require(catalog.checks.matches(r"[0-9]{1,32}", page_id) and page_id not in page_ids,
                "Each Page needs a distinct numeric Page ID string.")
        require(catalog.checks.matches(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", start),
                "WatchStartUtc must be an explicit UTC publication cutoff.")
        try:
            require(datetime.strptime(start, "%Y-%m-%dT%H:%M:%SZ") != datetime.min, "Invalid UTC publication cutoff.")
        except ValueError:
            raise OwnerError("Invalid UTC publication cutoff.") from None
        entry = {"PageId": page_id, "WatchStartUtc": start}
        if "url" in source:
            require(catalog.checks.matches(r"https://www\.facebook\.com/[a-zA-Z0-9._-]{1,128}/?", source["url"]),
                    "Invalid optional canonical Page URL.")
            entry["Url"] = source["url"]
        if "intervalseconds" in source:
            require(bounded(source["intervalseconds"], 86400), "Invalid per-Page interval.")
            entry["IntervalSeconds"] = source["intervalseconds"]
        result[name] = entry
        page_ids.add(page_id)
    return {"Enabled": True, "Backend": backend, "Polling": {
        "Enabled": True, "IntervalSeconds": interval, "TimeoutSeconds": timeout, "BatchLimit": limit},
        "Sources": result}


def reader_settings(watcher):
    canonical_fields(watcher, ("sources",), ("sources",))
    require(isinstance(watcher["sources"], dict) and watcher["sources"], "Choose at least one reader group.")
    result = {}
    accounts, groups = set(), set()
    for name, source in watcher["sources"].items():
        require(alias(name), "Invalid reader source alias.")
        canonical_fields(source, ("accountalias", "groupid"), ("accountalias", "groupid"))
        account, group = source["accountalias"], source["groupid"]
        require(alias(account) and catalog.checks.matches(r"[0-9]{1,32}(-[0-9]{1,32})?@g\.us", group)
                and group not in groups, "Invalid or repeated reader group.")
        accounts.add(account)
        groups.add(group)
        result[name] = {"AccountAlias": account, "GroupId": group}
    require(len(accounts) == 1, "This Edge host supports one selected reader account.")
    return {"Enabled": True, "Capture": {"Enabled": True}, "Runtime": {"AccountAlias": next(iter(accounts))},
            "Sources": result}


def compose(raw, binding, revision):
    """Apply fixed platform settings, using the existing catalog and route checks."""
    refs = catalog.references(binding, revision)
    canonical_fields(raw, ("watchers", "routes"), ("watchers", "routes"))
    watchers, routes = raw["watchers"], raw["routes"]
    canonical_fields(watchers, ("facebookpage", "whatsapp"))
    require(bool(watchers) and isinstance(routes, dict) and set(watchers) == set(routes),
            "Each chosen watcher needs a matching route section.")
    configured, mapped, route_names = {}, {}, set()
    for kind, watcher in watchers.items():
        name = {"facebookpage": "FacebookPage", "whatsapp": "WhatsApp"}[kind]
        config = page_settings(watcher) if kind == "facebookpage" else reader_settings(watcher)
        source_ids = set(config["Sources"])
        configured[name] = config
        mapped[name] = {}
        require(isinstance(routes[kind], dict) and routes[kind], "Choose routes for the watcher.")
        for route_alias, route in routes[kind].items():
            require(alias(route_alias) and route_alias not in route_names, "Route aliases must be distinct.")
            canonical_fields(route, ("sourceid", "nexthop"), ("sourceid", "nexthop"))
            source_id = route["sourceid"]
            require(isinstance(source_id, str) and source_id in source_ids,
                    "A route must select one configured source exactly once.")
            targets = edge.route_destinations(route, refs["senderAccountAlias"])
            catalog.checks.check_aliases(targets)
            require(set(targets) <= set(refs["destinationAliases"]), "A destination is not in the selected account export.")
            mapped[name][route_alias] = {"SourceId": source_id, "NextHop": {"Kind": "Destination",
                "Destinations": [{"AccountAlias": refs["senderAccountAlias"], "GroupAlias": group}
                                 for group in targets]}}
            route_names.add(route_alias)
            source_ids.remove(source_id)
        require(not source_ids, "Every configured source needs a route.")
    profile = "both" if len(configured) == 2 else "pages" if "FacebookPage" in configured else "reader"
    return refs, profile, {"Intelliman": {"Environment": "PROD", "Role": "Edge",
        "PipelineMode": "Direct", "Relay": {"Enabled": True}, "RoutingRevision": revision,
        "Dapr": {"PubSubName": "intelliman-edge-queues"}, "Storage": {
            "ApplicationState": "https://intellimanstdprod.table.core.windows.net",
            "Media": "https://intellimanstdprod.blob.core.windows.net"},
        "Watchers": configured, "Routes": mapped}}


def prepare(binding_path, relay_path, workspace):
    # Catalog validation and route checks finish before any output files are made.
    binding = catalog.read(binding_path)
    raw = read_settings(relay_path)
    revision = "r-" + uuid4().hex
    refs, profile, settings = compose(raw, binding, revision)
    image, _ = edge.release("PROD")
    digest = image.rsplit(":", 1)[1]
    workspace.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(workspace.is_dir() and not workspace.is_symlink() and workspace.stat().st_uid == os.getuid()
            and workspace.stat().st_mode & 0o077 == 0, "Choose a private owner workspace (mode 0700).")
    key_path = workspace / "sender-keys.json"
    if key_path.exists() or key_path.is_symlink():
        require(key_path.is_file() and not key_path.is_symlink() and key_path.stat().st_uid == os.getuid()
                and key_path.stat().st_mode & 0o077 == 0, "Existing private key file is not safe to reuse.")
        keys = catalog.read(key_path)
    else:
        keys = {"guardKey": secrets.token_hex(32), "operatorKey": secrets.token_hex(32)}
        catalog.create(key_path, keys)
    params = catalog.parameters(binding, revision, digest, "standby", keys)
    target = workspace / revision
    target.mkdir(mode=0o700)
    for filename, value in (
        ("binding.json", binding), ("edge-settings.json", settings),
        ("routing-references.json", refs), ("worker-standby.parameters.json", params),
        ("manifest.json", {"environment": "PROD", "profile": profile, "routingRevision": revision, "image": image}),
    ):
        catalog.create(target / filename, value)
    return target


class Azure:
    def __init__(self, subscription):
        require(str(UUID(subscription)) == subscription, "Select the explicit PROD subscription UUID.")
        self.subscription = subscription

    def run(self, *args):
        result = subprocess.run(["az", *args, "--subscription", self.subscription, "--only-show-errors",
                                 "--output", "json"], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
        require(result.returncode == 0, "Azure operation not confirmed. Inspect the PROD app state before retrying.")
        return json.loads(result.stdout) if result.stdout.strip() else None

    def app(self, name):
        return self.run("containerapp", "show", "-g", GROUP, "-n", name)

    def replicas(self, name):
        path = f"/subscriptions/{self.subscription}/resourceGroups/{GROUP}/providers/Microsoft.App/containerApps/{name}/revisions"
        def inventory(resource):
            response = self.run("rest", "--method", "get", "--url",
                                f"https://management.azure.com{resource}?api-version={API}")
            require(isinstance(response.get("value"), list) and not response.get("nextLink"),
                    "Cannot verify the complete replica inventory.")
            return response["value"]
        revisions = inventory(path)
        require(revisions, "Could not inspect revisions.")
        total = 0
        for row in revisions:
            revision = row["name"]
            require(re.fullmatch(re.escape(name) + r"--[a-z0-9-]+", revision)
                    and row["id"].lower() == (path + "/" + revision).lower(), "Unexpected revision.")
            total += len(inventory(path + "/" + revision + "/replicas"))
        return total

    def power(self, app_id, operation):
        return self.run("rest", "--method", "post", "--url",
                        f"https://management.azure.com{app_id}/{operation}?api-version={API}")

    def scale(self, count):
        return self.run("containerapp", "update", "-g", GROUP, "-n", OPERATOR, "--min-replicas", str(count))

    def check(self, *, require_idle=True):
        image, _ = edge.release("PROD")
        operator = self.app(OPERATOR)
        p = operator["properties"]
        prefix = f"/subscriptions/{self.subscription}/resourceGroups/{GROUP}/providers/Microsoft.App/"
        require(operator["id"].lower() == (prefix + "containerApps/" + OPERATOR).lower()
                and p["environmentId"].lower() == (prefix + "managedEnvironments/intelliman-aca-prod").lower(),
                "Unexpected PROD operator target.")
        template, config = p["template"], p["configuration"]
        require(p["workloadProfileName"] == "Consumption" and not config.get("ingress") and not config.get("dapr")
                and not template["scale"].get("rules") and template["scale"]["maxReplicas"] == 1
                and {c["name"]: c["image"] for c in template["containers"]} ==
                    {"operator": image, "onboarding-waha": edge.WAHA}
                and len(template["volumes"]) == 1
                and template["volumes"][0].get("storageName") == "onboarding-sender-prod",
                "Unexpected private operator model or release.")
        if not require_idle:
            return operator
        sender = self.app(SENDER)
        require(sender["properties"]["runningStatus"] == "Stopped" and self.replicas(SENDER) == 0,
                "Stop the Dispatcher before opening its shared catalog.")
        q = self.run("servicebus", "queue", "show", "-g", GROUP, "--namespace-name",
                     "intelliman-sb-prod", "-n", QUEUE)
        require(q["status"] == "Active" and q["messageCount"] == 0 and all(value == 0 for value in q["countDetails"].values()),
                "Dispatcher queue must be empty for this onboarding handoff.")
        return operator


def wait_state(azure, status, replicas, *, attempts=36):
    for _ in range(attempts):
        app = azure.app(OPERATOR)
        if app["properties"]["runningStatus"] == status and azure.replicas(OPERATOR) == replicas:
            return app
        time.sleep(5)
    raise ValueError("Operator state not confirmed; inspect before trying again.")


def open_operator(azure, port, copy_key=False):
    require(not copy_key or sys.platform == "darwin", "Clipboard option is supported on macOS.")
    app = azure.check()
    p = app["properties"]
    require(p["runningStatus"] in ("Stopped", "Running"), "Unexpected private operator power state.")
    if p["template"]["scale"]["minReplicas"] != 1:
        azure.scale(1)
    if azure.app(OPERATOR)["properties"]["runningStatus"] == "Stopped":
        azure.power(app["id"], "start")
    wait_state(azure, "Running", 1)
    if copy_key:
        row = azure.run("containerapp", "secret", "show", "-g", GROUP, "-n", OPERATOR,
                        "--secret-name", "onboarding-operator")
        key = row.get("value")
        require(isinstance(key, str) and key, "Could not obtain the existing operator key.")
        subprocess.run(["pbcopy"], input=key, text=True, capture_output=True, check=True)
        print("Existing operator key copied privately to clipboard. Paste into the page and clear clipboard afterward.")
    # Forward the original proxy's loopback URL; its console traffic is never printed.
    # Do not automatically stop an account in the middle of a pairing if the proxy exits.
    try:
        subprocess.run([sys.executable, "-B", str(HERE / "onboarding_test_proxy.py"),
                        "--environment", "PROD", "--subscription", azure.subscription, "--port", str(port)],
                       check=True)
    finally:
        print("Pause the selected account and verify Stopped in the UI before running the close command.")


def close_operator(azure):
    app = azure.check(require_idle=False)
    p = app["properties"]
    if p["runningStatus"] == "Running":
        azure.power(app["id"], "stop")
    wait_state(azure, "Stopped", 0)
    if p["template"]["scale"]["minReplicas"] != 0:
        azure.scale(0)
        if azure.app(OPERATOR)["properties"]["runningStatus"] == "Running":
            azure.power(app["id"], "stop")
    stopped = wait_state(azure, "Stopped", 0)
    require(stopped["properties"]["template"]["scale"]["minReplicas"] == 0,
            "Operator minimum replica change not confirmed.")
    azure.check()
    print("PROD operator stopped, zero replicas; Dispatcher remains stopped and queue empty.")


def main(argv=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    opening = commands.add_parser("open", help="Open the installed private operator UI (no automatic QR).")
    opening.add_argument("--subscription", default=os.environ.get("INTELLIMAN_PROD_SUBSCRIPTION"), required=False)
    opening.add_argument("--port", type=int, default=0)
    opening.add_argument("--copy-key", action="store_true", help="Copy only the existing operator key on macOS.")
    closing = commands.add_parser("close", help="Stop only the private operator after pausing its account.")
    closing.add_argument("--subscription", default=os.environ.get("INTELLIMAN_PROD_SUBSCRIPTION"), required=False)
    status = commands.add_parser("status", help="Verify the private operator and idle Dispatcher; read-only.")
    status.add_argument("--subscription", default=os.environ.get("INTELLIMAN_PROD_SUBSCRIPTION"), required=False)
    prep = commands.add_parser("prepare", help="Generate private stopped-worker and Edge inputs; no network or deployment.")
    prep.add_argument("binding", type=Path)
    prep.add_argument("relay", type=Path)
    prep.add_argument("--workspace", type=Path, default=Path.home() / ".intelliman-prod-owner")
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            target = prepare(args.binding, args.relay, args.workspace)
            print("Private PROD inputs prepared at:", target)
            print("No app changes or live activation. Give the approved configuration directory to the deployment operator privately.")
        else:
            require(args.subscription, "Use the installed PROD subscription setting or --subscription.")
            azure = Azure(args.subscription)
            if args.command == "open":
                require(0 <= args.port <= 65535, "Invalid loopback port.")
                open_operator(azure, args.port, args.copy_key)
            elif args.command == "close":
                close_operator(azure)
            else:
                operator = azure.check()
                state = operator["properties"]["runningStatus"]
                require(state in ("Stopped", "Running"), "Unexpected operator state.")
                replicas = azure.replicas(OPERATOR)
                print(f"PROD private operator {state}, {replicas} actual replicas; Dispatcher stopped, queue empty.")
        return 0
    except KeyboardInterrupt:
        print("Operator action interrupted. Confirm account and app state privately.", file=sys.stderr)
    except OwnerError as error:
        print(str(error), file=sys.stderr)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, subprocess.SubprocessError):
        # Neither JSON parsing exceptions nor Azure responses are echoed; inputs may be private.
        print("PROD operation not confirmed. Check the selected configuration and private operator state; no automatic retry.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
