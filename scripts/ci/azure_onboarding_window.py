"""Native hosted operator management; no WhatsApp API or worker activation.

Only the exact protected TEST/PROD onboarding app is handled. This entry point
must run from the trusted workflow with its native environment and concurrency.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import http.client
import json
import os
import re
import signal
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlsplit

import azure_test as azure
from check_worker_parameters import unique
from hosted_operator_policy import APP_API, AUTH_API, Expected, guid, operator_ids, same_name, validate, westus2
from hosted_release import installed_release_record, gh
from onboarding_release_schema import COMMON, LEGACY
from hosted_certificate_renewal import Renewal
from onboarding_window import ALL_KEYS, KEYS, PHASE, Lease, OperationInProgress, Snapshot, Window
from cancelled_window_origin import CLOSE, REPO, WORKFLOW, verify_origin
from hosted_linked_acceptance import run as verify_linked_test, verify_release as verify_linked_release

TAG_API = "2021-04-01"


def require(condition):
    if not condition:
        raise ValueError("The exact hosted operator, release, identity or ownership was not verified.")


def require_scope(stage):
    if stage == "TEST":
        scope = azure.checked_scope()
    else:
        from prod_preview import checked_group
        scope = checked_group(os.environ)
    account = azure.az("account", "show")
    require(account.get("environmentName") == "AzureCloud" and account.get("state") == "Enabled"
            and guid(account.get("tenantId")) == guid(os.environ["EXPECTED_TENANT"])
            and guid(account.get("id")) == guid(os.environ["EXPECTED_SUBSCRIPTION"])
            and account.get("user", {}).get("type") == "servicePrincipal"
            and guid(account["user"]["name"]) == guid(os.environ["EXPECTED_CLIENT"]))
    return scope


def expected(scope, stage):
    identity_id = scope + "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-" + stage.lower() + "-identity"
    identity = azure.read_resource(identity_id, "2024-11-30")
    tag_path = scope + "Microsoft.App/containerApps/intelliman-onboarding-" + stage.lower() + "/providers/Microsoft.Resources/tags/default"
    tags = azure.read_resource(tag_path, TAG_API)["properties"].get("tags")
    installed = installed_release_record({} if tags is None else tags, stage)
    # Compatibility for a previously explicitly pinned hosted setup. Once an
    # installed receipt exists, incomplete or unverified provenance never falls
    # back to an unrelated/latest image.
    image, vendor, schema = (installed.image, installed.vendor, installed.schema) if installed is not None else (
        os.environ["ONBOARDING_HOSTED_IMAGE"], os.environ["ONBOARDING_VENDOR_BOOTSTRAP_SHA256"], LEGACY)
    return Expected(scope, stage, image, guid(os.environ["EXPECTED_TENANT"]),
                    guid(os.environ["ONBOARDING_ENTRA_CLIENT_ID"]), operator_ids(os.environ["ONBOARDING_OPERATOR_OBJECT_IDS"]),
                    guid(identity["properties"]["clientId"]), vendor, schema=schema,
                    configured_stable_host=os.environ.get("ONBOARDING_STABLE_HOSTNAME") or None)


def stop_rejected(response, raw):
    # A conflict can license a second stop only if its entire bounded ARM
    # response is unambiguous. In particular, JSON must not pick the last
    # of two contradictory error codes or ignore a second error envelope.
    def invalid_number(_value):
        raise ValueError("Invalid JSON number.")

    # HTTPResponse can finish the first advertised length even when
    # conflicting headers make that length ambiguous.
    lengths = response.headers.get_all("Content-Length", [])
    transfer = response.headers.get_all("Transfer-Encoding", [])
    codes = response.headers.get_all("x-ms-error-code", [])
    if (not isinstance(raw, bytes) or not 0 < len(raw) <= 16384
            or response.headers.defects or response.headers.get("Content-Range") is not None
            or response.headers.get("Content-Encoding") is not None
            or codes not in ([], ["ContainerAppOperationInProgress"])
            # HTTPResponse discards trailers and tolerates incomplete chunk
            # terminators. Neither case can establish a definite rejection.
            or transfer or lengths != [str(len(raw))]):
        return False
    try:
        response = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid_number)
    except (ValueError, RecursionError):
        return False
    return (isinstance(response, dict) and set(response) == {"error"} and isinstance(response["error"], dict)
            and response["error"].get("code") == "ContainerAppOperationInProgress")


def once(method, path, version, body=None):
    # Use one HTTPS request with the existing signed-in ARM token. The Azure CLI
    # client and an automatic HTTP retry could repeat an uncertain start/stop.
    token = azure.az("account", "get-access-token", "--resource", "https://management.azure.com/",
                     "--subscription", os.environ["EXPECTED_SUBSCRIPTION"], "--query", "accessToken")
    require(isinstance(token, str) and bool(token))
    headers = {"Authorization": "Bearer " + token}
    payload = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        payload = json.dumps(body, separators=(",", ":")).encode()
    connection = http.client.HTTPSConnection("management.azure.com", timeout=45)
    try:
        connection.request(method, path + "?api-version=" + version, payload, headers)
        with connection.getresponse() as response:
            # This exact documented/observed conflict is a rejected stop, not
            # an uncertain accepted write. Only the owner controller may wait
            # and resubmit it after a fresh same-lease state read.
            if method == "POST" and path.endswith("/stop") and response.status == 409:
                raw = response.read(16385)
                # A bounded read can return a syntactically complete prefix
                # even when Content-Length says that more bytes are due.
                if response.isclosed() and stop_rejected(response, raw):
                    raise OperationInProgress("Azure explicitly rejected stop while a power operation was in progress.")
            return response.status
    except (http.client.HTTPException, OSError) as error:
        raise RuntimeError("Azure management response unconfirmed.") from error
    finally:
        connection.close()


def scoped_app(app, model):
    # The same scope/identity predicate protects complete and partial native
    # observations. It is not sufficient on its own to authorize power.
    p = app.get("properties", {})
    own = app.get("identity", {})
    assigned = own.get("userAssignedIdentities", {})
    require(app.get("id", "").lower() == model.app_id.lower() and same_name(app.get("name"), model.name)
            and westus2(app.get("location"))
            and p.get("environmentId", "").lower() == model.environment_id.lower()
            and own.get("type") == "UserAssigned" and isinstance(assigned, dict) and len(assigned) == 1
            and all(key.lower() == model.identity_id.lower() for key in assigned)
            and guid(next(iter(assigned.values())).get("clientId")) == model.managed_client)
    return p


def scoped_revision_identity(row, model):
    name, details = row.get("name"), row.get("properties", {})
    require(isinstance(name, str) and re.fullmatch(re.escape(model.name) + r"--[a-z0-9-]+", name)
            and row.get("id", "").lower() == (model.app_id + "/revisions/" + name).lower()
            and isinstance(details, dict))
    return name, details


def scoped_revision_row(row, model):
    name, details = scoped_revision_identity(row, model)
    require(type(details.get("active")) is bool and type(details.get("replicas")) is int and details["replicas"] >= 0)
    return name, details["active"], details["replicas"]

def scoped_revision_inventory(app, revisions, model, *, phase=lambda _: None):
    # Shutdown admission does not depend on the ingress/auth policy continuing
    # to be healthy, but still proves the exact app, dedicated environment, identity
    # and active revision before it may stop an owned window.
    properties = scoped_app(app, model)
    require(properties.get("runningStatus") in ("Stopped", "Running", "Progressing")
            and isinstance(revisions, list) and revisions)
    names, inventory = set(), []
    for row in revisions:
        phase("revision-status")
        item = scoped_revision_row(row, model)
        require(item[0] not in names)
        names.add(item[0])
        inventory.append(item)
    return inventory

def power(app, revisions, model, *, phase=lambda _: None):
    # Inventory is observations, not action admission. In particular, a
    # transitional inventory with multiple active revisions/replicas conveys
    # replica evidence even when it cannot authorize a power operation.
    inventory = scoped_revision_inventory(app, revisions, model, phase=phase)
    phase("active-revision-and-replicas")
    active = [name for name, selected, _ in inventory if selected]
    replicas = sum(count for _, _, count in inventory)
    require(len(active) == 1 and replicas <= 1
            and not any(count for _, selected, count in inventory if not selected))
    p = app["properties"]
    state = p["runningStatus"]
    if p.get("provisioningState") == "InProgress" or (state == "Stopped" and p.get("provisioningState") != "Succeeded"):
        state = "Progressing"
    return state, replicas, active[0]


REVISION_PREFIX_PHASE = "page-empty-after-full"
MAX_DIAGNOSTIC_ROWS = 2048


def revision_prefix_diagnostic(app, revisions, model):
    """Fixed aggregate of the returned prefix only, never a completed inventory.

    This is observational even if the inactive count equals an explicitly
    returned retention setting. It cannot prove why the provider ended the
    listing, whether other revisions exist, stopped state, or release custody.
    """
    result = {
        "schema": 1, "observation": "incomplete-revision-prefix",
        "terminalCategory": REVISION_PREFIX_PHASE,
        "inventoryComplete": False, "stoppedReleaseAccepted": False,
        "appScopeVerified": False, "returnedRows": None,
        "rowCountWithinLimit": None, "observedPrefixRowsVerified": False,
        "observedActiveRevisions": None, "observedInactiveRevisions": None,
        "observedRevisionsWithPositiveReplicas": None,
        "configuredMaxInactiveRevisions": None,
        "observedInactiveMatchesConfiguredMaximum": None,
        "latestRevisionListedInObservedPrefix": None,
        "latestReadyRevisionListedInObservedPrefix": None,
    }

    def canonical_fields(item, fields, elsewhere=()):
        # Inspect key spelling only, not unrelated values. Case folding here
        # detects competing spellings and never normalizes them as evidence.
        names = {name.casefold(): name for name in fields}
        misplaced = {name.casefold() for name in elsewhere}
        return (type(item) is dict and all(type(key) is str and key.casefold() not in misplaced
                and (key.casefold() not in names or key == names[key.casefold()]) for key in item))

    def kind_agrees(item, expected):
        # Exact IDs and names independently scope a truly omitted optional
        # type field. Explicit null/malformed/different type is uncertainty.
        if "type" not in item:
            return True
        value = item["type"]
        return type(value) is str and value.isascii() and value.lower() == expected

    try:
        app_fields = ("id", "name", "type", "location", "properties", "identity", "error")
        property_fields = ("environmentId", "configuration", "latestRevisionName", "latestReadyRevisionName", "error")
        require(model.stage == "TEST" and canonical_fields(app, app_fields, property_fields[:-1])
                and "error" not in app and kind_agrees(app, "microsoft.app/containerapps"))
        properties = app.get("properties")
        identity = app.get("identity")
        require(canonical_fields(properties, property_fields, app_fields[:-1]) and "error" not in properties
                and canonical_fields(identity, ("type", "userAssignedIdentities", "error")) and "error" not in identity)
        assigned = identity.get("userAssignedIdentities")
        require(type(assigned) is dict and all(canonical_fields(entry, ("clientId", "error"))
                and "error" not in entry for entry in assigned.values()))
        properties = scoped_app(app, model)
        require(all(type(value) is str and value.isascii() for value in (
            app["id"], properties["environmentId"], *assigned.keys())))
        result["appScopeVerified"] = True
        configuration = properties.get("configuration")
        maximum = (configuration.get("maxInactiveRevisions")
                   if canonical_fields(configuration, ("maxInactiveRevisions", "error"))
                   and "error" not in configuration else None)
        # Never infer the documented default if the returned setting is absent.
        if type(maximum) is int and 0 <= maximum <= 2147483647:
            result["configuredMaxInactiveRevisions"] = maximum
        require(type(revisions) is list)
        result["rowCountWithinLimit"] = len(revisions) <= MAX_DIAGNOSTIC_ROWS
        require(result["rowCountWithinLimit"])
        result["returnedRows"] = len(revisions)
        require(revisions)
        names = set()
        active = inactive = positive = 0
        for row in revisions:
            require(canonical_fields(row, ("id", "name", "type", "properties", "error"), ("active", "replicas"))
                    and "error" not in row and kind_agrees(row, "microsoft.app/containerapps/revisions")
                    and type(row.get("id")) is str and row["id"].isascii()
                    and canonical_fields(row.get("properties"), ("active", "replicas", "error"), ("id", "name", "type", "properties"))
                    and "error" not in row["properties"])
            name, is_active, replicas = scoped_revision_row(row, model)
            require(name not in names and len(name) <= 128)
            names.add(name)
            active += int(is_active)
            inactive += int(not is_active)
            positive += int(replicas > 0)
        result.update(observedPrefixRowsVerified=True, observedActiveRevisions=active,
                      observedInactiveRevisions=inactive, observedRevisionsWithPositiveReplicas=positive)
        if result["configuredMaxInactiveRevisions"] is not None:
            result["observedInactiveMatchesConfiguredMaximum"] = inactive == maximum
        for field, label in (("latestRevisionName", "latestRevisionListedInObservedPrefix"),
                             ("latestReadyRevisionName", "latestReadyRevisionListedInObservedPrefix")):
            name = properties.get(field)
            if type(name) is str and len(name) <= 128 and re.fullmatch(re.escape(model.name) + r"--[a-z0-9-]+", name):
                result[label] = name in names
    except (ValueError, TypeError, KeyError, AttributeError):
        pass
    return result


class AzureOperator:
    def __init__(self, model):
        self.model = model
        self.tag_path = model.app_id + "/providers/Microsoft.Resources/tags/default"
        self.host = None

    def inspect(self, *, phase=lambda _: None, strict_tags=False, observe_incomplete=None):
        phase("application")
        app = azure.read_resource(self.model.app_id, APP_API)
        require("error" not in app)
        if observe_incomplete is None:
            revisions = azure.get_list(self.model.app_id + "/revisions", APP_API, phase=phase)
        else:
            # The existing reader preserves the same prefix on refusal. Never
            # ask for another page or convert a partial result into a return.
            revisions = azure.get_list(self.model.app_id + "/revisions", APP_API,
                                       observe_incomplete=lambda rows: observe_incomplete(app, rows), phase=phase)
        phase("scoped-inventory")
        state, replicas, revision = power(app, revisions, self.model, phase=phase)
        phase("tag-read")
        resource = azure.read_resource(self.tag_path, TAG_API)
        tags = resource["properties"].get("tags")
        if strict_tags:
            # A missing map or unknown reserved key cannot attest lease absence.
            phase("tag-map")
            require("error" not in resource and isinstance(tags, dict) and len(tags) <= 50
                    and all(isinstance(k, str) and (k in ALL_KEYS or not k.lower().startswith("intelliman-operator-"))
                            for k in tags))
        tags = {} if tags is None else tags
        require(isinstance(tags, dict))
        phase("native-policy")
        native = False
        try:
            auth = azure.read_resource(self.model.app_id + "/authConfigs/current", AUTH_API)
            require("error" not in auth)
            result = validate(app, auth, revisions, self.model, stopped=state == "Stopped")
            require(result["privateRevision"] == revision)
            self.host = result["privateHost"]
            native = True
        except (ValueError, RuntimeError, KeyError, TypeError, OSError):
            self.host = None
        phase("snapshot")
        return Snapshot(state, replicas, revision, tags, native)

    def patch(self, operation, tags):
        if operation == "Merge" and set(tags) == {PHASE}:
            require(re.fullmatch(r"(available|closing)/[1-9][0-9]{0,17}/1/[a-f0-9]{64}", tags[PHASE]))
        else:
            require(operation in ("Merge", "Delete") and (set(tags) == set(KEYS)
                    or (operation == "Delete" and set(tags) == set(ALL_KEYS)))
                    and Lease.from_tags(tags) is not None)
        # No whole-resource tag replace or global delete. Exact name/value
        # selective patch from Tags Update At Scope 2021-04-01.
        status = once("PATCH", self.tag_path, TAG_API, {"operation": operation, "properties": {"tags": tags}})
        require(status == 200)

    def start(self):
        require(once("POST", self.model.app_id + "/start", APP_API) in (200, 202))

    def stop(self):
        require(once("POST", self.model.app_id + "/stop", APP_API) in (200, 202))

    def ready_probe(self):
        # Current authenticated policy was just verified by inspect. Probe the
        # same bound public HTTPS operator URL WITHOUT cookies or credentials.
        # The only successful observation is a native sign-in redirect. Do not
        # follow it or expose its location, body, or account data in Actions.
        for _ in range(12):
            observed = self.inspect()
            if not observed.native_verified or observed.power != "Running" or not self.host:
                return False
            connection = http.client.HTTPSConnection(self.host, timeout=10)
            try:
                connection.request("GET", "/operator/whatsapp/onboarding", headers={"Accept": "text/html", "User-Agent": "Mozilla/5.0 (compatible; Intelliman operator verification)"})
                with connection.getresponse() as response:
                    location = response.getheader("Location")
                    if response.status in (301, 302, 303, 307, 308) and location:
                        parsed = urlsplit(location)
                        native_path = parsed.path == "/.auth/login/aad" and (
                            not parsed.netloc or (parsed.scheme == "https" and parsed.netloc == self.host))
                        entra = (parsed.scheme == "https" and parsed.netloc == "login.microsoftonline.com"
                                 and parsed.path.endswith("/oauth2/v2.0/authorize")
                                 and parse_qs(parsed.query).get("redirect_uri") == ["https://" + self.host + "/.auth/login/aad/callback"])
                        return native_path or entra
                    if response.status not in (404, 502, 503, 504):
                        return False
            except (http.client.HTTPException, OSError):
                pass
            finally:
                connection.close()
            time.sleep(2)
        return False

    def recovery_authorized(self, lease):
        # An expired tag from an unrelated workflow/attempt isn't permission to
        # stop anything. Only the terminal originating protected operator window
        # in this same environment can authorize its own abandoned closure.
        owner, attempt = (int(part) for part in lease.owner.split("/"))
        result = subprocess.run(["gh", "api", f"/repos/{REPO}/actions/runs/{owner}/attempts/{attempt}"],
                                capture_output=True, timeout=25, check=False)
        if result.returncode or not 0 < len(result.stdout) <= 256 * 1024:
            return False
        try:
            run = json.loads(result.stdout)
            repos = [run.get("repository", {}), run.get("head_repository", {})]
            return (run.get("id") == owner and run.get("run_attempt") == attempt and run.get("head_sha") == lease.source
                    and run.get("status") == "completed"
                    and run.get("head_branch") == "main" and run.get("path") == WORKFLOW
                    and ((run.get("event") == "workflow_dispatch" and run.get("display_title") in (
                          f"Onboarding operator ({self.model.stage.lower()} / open)",
                          f"Onboarding operator ({self.model.stage.lower()} / renew-certificate)",
                          *(("Onboarding operator (test / verify-linked-test)", "Onboarding operator (test / verify-linked-test-groups)") if self.model.stage == "TEST" else ())))
                         or (self.model.stage == "TEST" and run.get("event") == "schedule" and
                             run.get("display_title") == "Onboarding operator (test / renew-certificate)"))
                    and all(repo.get("full_name") == REPO and type(repo.get("id")) is int and repo["id"] > 0 for repo in repos)
                    and repos[0]["id"] == repos[1]["id"])
        except (ValueError, TypeError, AttributeError, KeyError):
            return False


def report(value):
    print(json.dumps(value, sort_keys=True), flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        summary.write("\n~~~json\n" + json.dumps(value, indent=2, sort_keys=True) + "\n~~~\n")


def require_stopped_release(model,result,lease,*,record_path=None,parent_source=None,read_installed=installed_release_record):
    from standby_candidate import publication
    record=publication((record_path or Path(__file__).with_name("catalog-release.json")).read_bytes())
    installed=read_installed(result.tags,model.stage)
    require(installed is not None and installed.install_kind == "install"
            and installed.image == record["image"] == model.server_image
            and installed.image_source == record["source"] and installed.image_id == record["image_id"]
            and installed.vendor == model.vendor_bootstrap_sha256
            and Window.stopped(result) and result.native_verified and lease is None
            and (not parent_source or result.tags["intelliman-hosted-release-record"]==parent_source))
    return True



def require_linked_preflight(model, runner, read_installed=installed_release_record):
    # Deliberately qualify the configured stable operator host, not the
    # temporary native FQDN used during first-time certificate setup. Refuse
    # before opening/pausing an account if the selected alias is not ready.
    previous = runner.inspect()
    require(model.stage == "TEST" and previous.native_verified and Window.stopped(previous)
            and Lease.from_tags(previous.tags) is None and runner.host == model.stable_host)
    installed=read_installed(previous.tags,model.stage)
    require(installed is not None and installed.install_kind == "install"
            and installed.image == model.server_image and installed.vendor == model.vendor_bootstrap_sha256
            and installed.schema == model.schema)
    return previous


def linked_preflight_guard(model, runner, previous, observed):
    # Bind the preflight's exact installed receipt, revision and selected
    # stable origin to both sides of the claim and later acceptance reads.
    # The ordinary Window controller owns serialization/cleanup.
    return (observed.native_verified and observed.active_revision == previous.active_revision
            and Window.unrelated(observed) == previous.tags and runner.host == model.stable_host)


def close_completed(runner, run_id):
    model = runner.model
    before = runner.inspect()
    lease = Lease.from_tags(before.tags)
    # Never substitute the legacy image pin or a temporary hostname. Bind
    # the independently reopened installed release and all non-lease tags
    # through the final post-delete power and native authentication read.
    installed = installed_release_record(before.tags, model.stage)
    require(before.native_verified and runner.host == model.stable_host
            and installed is not None and installed.install_kind == "install"
            and installed.image == model.server_image and installed.vendor == model.vendor_bootstrap_sha256
            and installed.schema == model.schema == COMMON)
    baseline = Window.unrelated(before)
    start, end = verify_origin(model.stage, run_id, env=os.environ, fetch=gh)
    now = datetime.now(timezone.utc)
    require(end <= now < end + timedelta(minutes=30))

    def inspect():
        current = runner.inspect()
        require(current.active_revision == before.active_revision and Window.unrelated(current) == baseline)
        # A transitional state may be observed, never used to authorize a
        # write. The normal wait loop requires a settled state before stop.
        require(current.power == "Progressing" or (current.native_verified and runner.host == model.stable_host))
        return current

    receipt = {"operation": CLOSE, "environment": model.stage, "originatingRunId": run_id,
               "originatingAttempt": 1, "nativeAuthenticationVerified": True, "replicas": 0}
    if lease is None:
        require(Window.stopped(before) and inspect() == before)
        report({**receipt, "status": "already-stopped", "ownedWindowPresent": False, "readOnly": True})
        return
    require(lease.owner == run_id + "/1" and lease.source == os.environ["GITHUB_SHA"]
            and lease.phase in ("available", "closing") and Window.own(before, lease) and now < lease.deadline
            and any(start <= lease.deadline - timedelta(minutes=n) <= end for n in (10, 20, 30)))
    if lease.phase == "closing":
        # A prior stop or tag retirement may have been accepted. Confirm
        # zero replicas independently if possible, but never repeat either.
        require(Window.stopped(before) and inspect() == before)
        report({**receipt, "status": "stopped-lease-retained", "ownedWindowPresent": True, "readOnly": True})
        raise ValueError("Existing close intent requires expiry reconciliation.")

    # Keep the existing clock and authorization checks. A backwards sample
    # invalidates timing evidence even if the clock subsequently catches up.
    last_sample = now
    clock_ordered = True

    def observe_time():
        nonlocal last_sample, clock_ordered
        current = datetime.now(timezone.utc)
        if current < last_sample:
            clock_ordered = False
        last_sample = current
        return current

    def authorize_write(observed):
        # A later attempt, changed main or a native observation that changed
        # while checking GitHub must hold, even on an explicit 409 rejection.
        require(verify_origin(model.stage, run_id, env=os.environ, fetch=gh) == (start, end)
                and observed.native_verified and inspect() == observed and observe_time() < lease.deadline)

    def outcome(result):
        if result["status"] != "stopped" or result.get("leaseRetired") is not True:
            report(result)
            return
        # Window.close reports retirement only after its final stopped read.
        # Keep that verified result even if the observation arrived late.
        observed = observe_time()
        report({**receipt, **result, "deadlineUtc": lease.deadline.isoformat().replace("+00:00", "Z"),
                "observedUtc": observed.isoformat().replace("+00:00", "Z"),
                "verifiedBeforeDeadline": clock_ordered and observed < lease.deadline})

    window = Window(inspect=inspect, patch=runner.patch, stop=runner.stop, start=None,
                    now=observe_time, sleep=time.sleep, report=outcome, verify_available=None)
    window.close(lease, authorize_write=authorize_write)


def inspect_status(stage, operation):
    """Only ordinary TEST inspection reports a fixed failure phase, never provider text."""
    diagnostic = stage == "TEST" and operation == "inspect"
    current = "scope"
    prefix_evidence = None

    def phase(label):
        nonlocal current
        current = label

    try:
        scope = require_scope(stage)
        phase("installed-release")
        model = expected(scope, stage)

        def incomplete(app, rows):
            nonlocal prefix_evidence
            if current == REVISION_PREFIX_PHASE:
                try:
                    prefix_evidence = revision_prefix_diagnostic(app, rows, model)
                except Exception:
                    # A diagnostic failure must never replace the original
                    # native refusal or request another operation.
                    pass

        options = {"phase": phase, "strict_tags": stage == "TEST"}
        if diagnostic:
            options["observe_incomplete"] = incomplete
        result = AzureOperator(model).inspect(**options)
        phase("lease")
        lease = Lease.from_tags(result.tags)
        if operation == "inspect-stopped":
            # Ordinary inspect can report a held window. Only the independent
            # release check additionally admits the exact stopped installation.
            require_stopped_release(model, result, lease, parent_source=os.environ.get("EXPECTED_PARENT_SOURCE"))
        phase("report")
        report({"environment": stage, "status": result.power, "replicas": result.replicas,
                "nativeAuthenticationVerified": result.native_verified,
                "ownedWindowPresent": lease is not None,
                "deadlineUtc": lease.tags["intelliman-operator-deadline"] if lease else None})
    except Exception:
        if diagnostic:
            print("TEST inspection failed during " + current, file=sys.stderr, flush=True)
            if prefix_evidence is not None:
                try:
                    print("TEST revision prefix diagnostic " + json.dumps(prefix_evidence, sort_keys=True,
                                                                          separators=(",", ":"), allow_nan=False),
                          file=sys.stderr, flush=True)
                except Exception:
                    # Preserve the original fixed failure even if this new
                    # optional aggregate cannot be emitted.
                    pass
            raise RuntimeError("Incomplete TEST observation.") from None
        raise


def main():
    stage = os.environ["STAGE"]
    operation = os.environ["OPERATION"]
    require(os.environ["GITHUB_REPOSITORY"] == REPO and os.environ["GITHUB_REF"] == "refs/heads/main"
            and os.environ["GITHUB_RUN_ATTEMPT"] == "1"
            and (os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch" or
                 (os.environ["GITHUB_EVENT_NAME"] == "schedule" and stage == "TEST" and operation == "renew-certificate"))
            and stage in ("TEST", "PROD") and operation in ("inspect", "inspect-stopped", "open", CLOSE, "reconcile-expired", "renew-certificate", "verify-linked-test", "verify-linked-test-groups")
            and (operation not in ("verify-linked-test","verify-linked-test-groups") or (stage == "TEST"
                 and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch" and os.environ["WINDOW_MINUTES"] == "30")))
    origin = os.environ.get("ORIGINATING_RUN_ID", "")
    require((operation == CLOSE and re.fullmatch(r"[1-9][0-9]{0,17}", origin)
             and os.environ.get("SELECTED_ENVIRONMENT") == stage.lower())
            or (operation != CLOSE and not origin))
    if operation in ("inspect", "inspect-stopped"):
        inspect_status(stage, operation)
        return
    model = expected(require_scope(stage), stage)
    runner = AzureOperator(model)
    if operation == CLOSE:
        close_completed(runner, origin)
        return
    window = Window(inspect=runner.inspect, patch=runner.patch, start=runner.start, stop=runner.stop,
                    now=lambda: datetime.now(timezone.utc), sleep=time.sleep, report=report, verify_available=runner.ready_probe,
                    authorize_recovery=runner.recovery_authorized)
    if operation == "reconcile-expired":
        window.reconcile_expired()
        return
    # SIGTERM/SIGINT trigger the ordinary finally closure where the executor
    # remains available. A hard runner loss leaves the exact durable expiry tag
    # for the same protected workflow's reconcile-expired operation.
    def cancel(_signal, _frame):
        raise InterruptedError("Operator window interrupted.")
    signal.signal(signal.SIGTERM, cancel)
    signal.signal(signal.SIGINT, cancel)
    maintenance = None
    claim_guard = None
    if operation == "renew-certificate":
        renew = Renewal(model, inspect=runner.inspect, read=azure.read_resource,
                        put=lambda path, version, body: once("PUT", path, version, body), report=report)
        prior = renew.plan()
        if prior is None:
            return
        maintenance = lambda lease: renew.renew(lease, prior)
    if operation in ("verify-linked-test","verify-linked-test-groups"):
        # Exact immutable installed image and stable TLS/Entra policy were
        # verified independently, with a native release receipt (no legacy
        # pin fallback for this TEST-only action).
        previous = require_linked_preflight(model, runner)
        verify_linked_release(model)
        claim_guard = lambda observed: linked_preflight_guard(model, runner, previous, observed)
        def inspect_linked():
            observed = runner.inspect()
            require(claim_guard(observed))
            return observed
        maintenance = lambda lease: verify_linked_test(model, lease, inspect_linked, report,
            groups_only=operation=="verify-linked-test-groups")
    window.open(owner=os.environ["GITHUB_RUN_ID"] + "/1", source=os.environ["GITHUB_SHA"],
                minutes=int(os.environ["WINDOW_MINUTES"]), maintenance=maintenance, claim_guard=claim_guard)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, RuntimeError, OSError, TypeError, AttributeError, subprocess.SubprocessError):
        sys.exit("STOP - native operator window not verified. Inspect the exact operator/lease before any repeat.")
