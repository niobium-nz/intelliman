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
from azure_onboarding_window import once, power, require_scope, scoped_app, scoped_revision_inventory, scoped_revision_identity
from bundle_catalog_runtime import bundle
from hosted_operator_install_plan import SDK_IMAGE, ingress_identity, plan
from hosted_operator_writable_model import UnreviewedWritableTemplate, component_fingerprints, inferred_omission_only, merge_template_patch, versioned_fingerprint
from hosted_operator_policy import APP_API, AUTH_API, Expected, checked_template, exact_env, guid, operator_ids, native_policy, selected_host, typed_app_name, typed_environment_domain, typed_region_coordinate, typed_resource_coordinate, validate, value, westus2
from standby_candidate import publication
from hosted_release import gh, installed_release_record, resolve_release, reconciliation_prior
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


def checked_tag_map(tags):
    require(isinstance(tags, dict) and len(tags) <= 50
            and all(isinstance(key, str) and isinstance(value, str) for key, value in tags.items()))
    return tags


def relevant_receipt_tags(tags):
    require(isinstance(tags, dict))
    return {key: value for key, value in tags.items()
            if isinstance(key, str) and key.casefold() in RECEIPT_TAGS}


def exact_receipt_tags(tags):
    # ARM tag operations are case-insensitive but the evidence contract is
    # canonical. Never project away an alias or case-duplicate reserved key.
    checked_tag_map(tags)
    relevant = relevant_receipt_tags(tags)
    require(set(relevant) <= set(RECEIPT_TAGS))
    return relevant


def competing_ownership(tags, expected_receipt):
    require(exact_receipt_tags(expected_receipt) == expected_receipt)
    relevant = relevant_receipt_tags(tags)
    # Latch positive foreign custody even if a distinct malformed tag makes
    # the complete map unusable. Missing evidence, on the other hand, never
    # constitutes an affirmative empty tag map.
    if (any(isinstance(key, str) and key.casefold().startswith("intelliman-operator-") for key in tags)
            or not set(relevant) <= set(RECEIPT_TAGS)
            or any(key not in expected_receipt or value != expected_receipt[key] for key, value in relevant.items())):
        return True
    return exact_receipt_tags(tags) != expected_receipt


def immutable_image(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./:_-]{0,511}@sha256:[a-f0-9]{64}", value))
    return value


def launch_identity(container):
    launch = []
    for key in ("command", "args"):
        items = container.get(key)
        require(items is None or isinstance(items, list) and len(items) <= 128
                and all(isinstance(part, str) and len(part) <= 2 * 1024 * 1024 for part in items))
        launch.append(items or [])
    return hashlib.sha256(json.dumps(launch, separators=(",", ":")).encode()).hexdigest()


def immutable_release_identity(template):
    require(isinstance(template, dict) and isinstance(template.get("containers"), list)
            and len(template["containers"]) == 2 and all(isinstance(row, dict) for row in template["containers"])
            and {row.get("name") for row in template["containers"]} == {"operator", "onboarding-waha"})
    by_name = {row["name"]: row for row in template["containers"]}
    # Bind both pinned images and each launch/guard hash; never expose either
    # container's launch/bootstrap or any environment value.
    return tuple(value for name in ("operator", "onboarding-waha")
                 for value in (immutable_image(by_name[name].get("image")), launch_identity(by_name[name])))


def binding_fingerprint(template, model, host):
    # Preserve the shared product admission; its derived tuple is not the
    # whole writable versioned ARM model. Bind every admitted writable field.
    checked_template(template, model, host)
    return versioned_fingerprint(template)


def environment_coordinates(environment, model):
    # Exact environment resource identity, region and provider domain are
    # independent evidence, not implied by the app's environmentId alone.
    require(isinstance(environment, dict))
    identifier, location = environment.get("id"), environment.get("location")
    props = environment.get("properties")
    require(isinstance(props, dict))
    domain = props.get("defaultDomain")
    require(typed_resource_coordinate(identifier, "microsoft.app", "managedenvironments")
            and identifier.lower() == model.environment_id.lower()
            and westus2(location) and typed_environment_domain(domain)
            and model.valid_host.fullmatch(model.name + "." + domain))
    return (identifier.lower(), "westus2", domain)


def nonauth_predecessor(app, model):
    properties = scoped_app(app, model)
    config = properties["configuration"]
    require(properties.get("workloadProfileName") == "Consumption"
            and properties.get("provisioningState") == "Succeeded"
            and config.get("activeRevisionsMode") == "Single"
            and (config.get("dapr") is None or config["dapr"].get("enabled") is False))
    names = config.get("secrets")
    require(isinstance(names, list) and all(isinstance(row, dict) and isinstance(row.get("name"), str)
            and bool(row["name"]) for row in names))
    refs = tuple(sorted(row["name"] for row in names))
    require(len(set(refs)) == len(refs) and {"onboarding-operator", "onboarding-runtime"} <= set(refs))
    # Only names, never secret values. Disabled Dapr representations can
    # differ in provider-added defaults; their required state cannot change.
    return (ingress_identity(config.get("ingress")), properties["workloadProfileName"],
            config["activeRevisionsMode"], False, refs)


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


class NativeClientSecretMissing(PermissionError):
    """Exact plan verified absence of the existing native client-secret reference."""


class ReplicaObserved(RuntimeError):
    """Unexpected provider replica was independently returned to stopped; no receipt."""


class ReplicaObservationUnconfirmed(RuntimeError):
    """Post-patch observation/custody was incomplete; stopped readback only."""


class ContainmentStopUnconfirmed(RuntimeError):
    """Stop response lost; exact stopped readback, but no installation receipt."""


class OwnershipConflictObserved(RuntimeError):
    """A competing lease/receipt was seen; later stopped readback only, no receipt."""


@dataclass
class RuntimeObservation:
    # One shared observation budget and irreversible containment/ownership
    # latches survive a caught Python interruption. Never restart this budget.
    predecessor_revision: str
    predecessor_release: tuple[str, ...]
    target_release: tuple[str, ...]
    predecessor_model: Expected
    host: str
    predecessor_binding: str
    target_binding: str
    target_ingress_identity: str
    predecessor_components: tuple
    target_components: tuple
    environment: tuple
    predecessor_nonauth: tuple
    pending: Observed | None = None
    remaining: int = 48
    stopped_once: bool = False
    stop_unconfirmed: bool = False
    provider_running: bool = False
    replica_max: int = 0
    replica_observed: bool = False
    incomplete: bool = False
    ownership_conflict: bool = False
    verified_revision: str | None = None
    ingress_drift: bool = False
    interrupted: bool = False

    @property
    def target_lineage(self):
        return self.target_release, self.target_binding, self.host, self.environment


class TemplateSubmissionUnconfirmed(RuntimeError):
    """Template response lost/rejected; no install receipt even after containment."""

    def __init__(self, *, stopped, ownership_conflict):
        super().__init__("Template submission unconfirmed; no install receipt.")
        self.stopped = stopped
        self.ownership_conflict = ownership_conflict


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
    def __init__(self, model, bootstrap, reader_catalog, inspect, auth_put, patch, stop, tags,
                 sleep=time.sleep, current_model=None, expected_receipt=None, legacy_bootstrap=False,
                 reconciled_same_target=False, report_phase=lambda _: None, inspect_with_observations=None, read_tags=None):
        self.model, self.bootstrap, self.reader_catalog = model, bootstrap, reader_catalog
        self.inspect, self.auth_put, self.patch, self.stop, self.tags, self.sleep = inspect, auth_put, patch, stop, tags, sleep
        self.current_model = current_model
        self.expected_receipt = expected_receipt
        self.legacy_bootstrap = legacy_bootstrap
        self.reconciled_same_target = reconciled_same_target
        self.report_phase = best_effort_phase(report_phase)
        self.inspect_with_observations, self.read_tags = inspect_with_observations, read_tags

    def tag_observed_read(self, read, extract, observe):
        # The native adapter reports its tag point GET before other resource
        # reads or even complete map validation. Preserve positive conflict
        # evidence immediately; a failed later GET cannot erase that latch.
        snapshots = []
        def capture(tags):
            observe(tags)
            checked_tag_map(tags)
            require(not snapshots)
            snapshots.append(dict(tags))
        result = read(capture)
        require(len(snapshots) == 1 and extract(result) == snapshots[0])
        return result

    def inspected_with_observation(self, observe_tags, observe_app=lambda _: None,
                                   observe_revisions=lambda _app, _rows: None):
        def aggregate(capture):
            app_samples, revision_samples = [], []
            def capture_app(app):
                observe_app(app)
                require(not app_samples)
                app_samples.append(deepcopy(app))
            def capture_revisions(app, revisions):
                observe_revisions(app, revisions)
                require(not revision_samples)
                revision_samples.append((deepcopy(app), deepcopy(revisions)))
            if self.inspect_with_observations is not None:
                result = self.inspect_with_observations(capture, capture_app, capture_revisions)
            else:
                result = self.inspect()  # fictional injected aggregate adapter
                capture(result.tags)
                capture_app(result.app)
                capture_revisions(result.app, result.revisions)
            require(len(app_samples) == len(revision_samples) == 1 and app_samples[0] == result.app
                    and revision_samples[0] == (result.app, result.revisions))
            return result
        return self.tag_observed_read(aggregate, lambda result: result.tags, observe_tags)

    def tag_point(self, observe):
        def read(capture):
            if self.read_tags is not None:
                return self.read_tags(capture)
            tags = self.inspect().tags  # fictional injected aggregate adapter
            capture(tags)
            return tags
        return self.tag_observed_read(read, lambda result: result, observe)

    def refuse_competing_ownership(self, tags, prior_receipt):
        if competing_ownership(tags, prior_receipt):
            self.report_phase("install-ownership-conflict-observed")
            require(False)

    def remember_ownership(self, tags, prior_receipt, observation):
        if competing_ownership(tags, prior_receipt):
            first = not observation.ownership_conflict
            observation.ownership_conflict = True
            observation.incomplete = True
            if first:
                self.report_phase("install-ownership-conflict-observed")

    def latch_release_conflict(self, observation):
        first = not observation.ownership_conflict
        observation.ownership_conflict = True
        observation.incomplete = True
        if first:
            self.report_phase("install-release-custody-conflict-observed")

    def remember_template(self, template, observation, revision=None, observed_host=None):
        # Retain independently positive component evidence even if a distinct
        # sibling field/row is malformed and the full immutable pair fails.
        # Scope-verified active revision identity itself is positive even
        # when its template is unavailable. Before the first admitted target,
        # only the captured predecessor revision can contain prior-only
        # components; a different active revision can only be the target.
        # The desired app may legitimately project either during propagation.
        if revision is not None and observation.verified_revision is not None and revision != observation.verified_revision:
            self.latch_release_conflict(observation)
        try:
            components = component_fingerprints(template)
            prior = dict(observation.predecessor_components)
            target = dict(observation.target_components)
            known = ((prior, target) if revision is None else
                     (prior,) if revision == observation.predecessor_revision else (target,))
            compatible = tuple(candidate for candidate in known
                               if all(candidate.get(key) == fingerprint for key, fingerprint in components))
            if not compatible:
                self.latch_release_conflict(observation)
                return None
        except UnreviewedWritableTemplate:
            self.latch_release_conflict(observation)
            return None
        # Complete typed versioned evidence is still mandatory. Only after
        # it validates may the complete image/launch pair be derived.
        try:
            raw_binding = versioned_fingerprint(template)
            identity = immutable_release_identity(template)
        except UnreviewedWritableTemplate:
            self.latch_release_conflict(observation)
            return None
        except (ValueError, KeyError, TypeError, AttributeError):
            observation.incomplete = True
            return None
        if observed_host is not None and observed_host != observation.host:
            # Derive the supported real canonical host from scoped ingress,
            # then verify its coherent actual binding. An ingress-only drift
            # with the captured host's unchanged binding is not by itself a
            # positively admitted competing model.
            for pair, candidate in ((observation.predecessor_release, observation.predecessor_model),
                                    (observation.target_release, self.model)):
                if identity != pair:
                    continue
                try:
                    binding_fingerprint(template, candidate, observed_host)
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                self.latch_release_conflict(observation)
                break
        # Compare the complete reviewed writable projection, not only
        # approved image/env fields. A valid different versioned template
        # is positive unrelated custody even if its image and launch agree.
        old_matches = identity == observation.predecessor_release and raw_binding == observation.predecessor_binding
        target_matches = identity == observation.target_release and raw_binding == observation.target_binding
        eligible_match = ((old_matches or target_matches) if revision is None else
                          old_matches if revision == observation.predecessor_revision else target_matches)
        if not eligible_match:
            # A structurally typed ARM object can normalize omitted/null
            # arrays or scalars to documented defaults. That is sufficient
            # for exact full-model equality, not affirmative evidence that
            # a required nondefault field in an incomplete sample changed.
            # Compare the completed component map with the same compatible
            # cohort: any difference must be confined to components absent
            # from the actual positive map. Equal complete components but
            # a different full binding are unexplained competing custody,
            # as are independently positive different fields (already held).
            actual_positive = dict(components)
            completed = dict(component_fingerprints(template, complete=True))
            if inferred_omission_only(actual_positive, completed, compatible):
                observation.incomplete = True
                return None
            self.latch_release_conflict(observation)
        return identity

    def observed_canonical_host(self, properties, observation):
        try:
            ingress = properties["configuration"].get("ingress")
            return None if ingress is None else selected_host(ingress, self.model)
        except (ValueError, KeyError, TypeError, AttributeError):
            observation.incomplete = True
            return None

    def remember_app_coordinates(self, app, observation):
        # Only an actual exact resource-ID response can establish competing
        # app coordinates. Independently typed positive region, environment
        # or assigned identity differences cannot be erased by a missing
        # sibling or by a later matching GET. Wrong/unreadable app identity
        # itself is unscoped, not proof of another app's configuration.
        if not isinstance(app, dict):
            return
        actual_id = app.get("id")
        if not isinstance(actual_id, str) or actual_id.lower() != self.model.app_id.lower():
            return
        name, location = app.get("name"), app.get("location")
        if (typed_app_name(name) and name.lower() != self.model.name.lower()
                or typed_region_coordinate(location) not in (None, "westus2")):
            self.latch_release_conflict(observation)
        properties = app.get("properties")
        if isinstance(properties, dict):
            environment_id = properties.get("environmentId")
            if (typed_resource_coordinate(environment_id, "microsoft.app", "managedenvironments")
                    and environment_id.lower() != self.model.environment_id.lower()):
                self.latch_release_conflict(observation)
        own = app.get("identity")
        if not isinstance(own, dict):
            return
        kind = own.get("type")
        # Only recognized literal native enum representations. Never strip
        # arbitrary control whitespace into a positive identity type.
        if kind in ("SystemAssigned", "None", "SystemAssigned,UserAssigned", "SystemAssigned, UserAssigned"):
            self.latch_release_conflict(observation)
        assigned = own.get("userAssignedIdentities")
        if not isinstance(assigned, dict):
            return
        for identifier, row in assigned.items():
            if (typed_resource_coordinate(identifier, "microsoft.managedidentity", "userassignedidentities")
                    and identifier.lower() != self.model.identity_id.lower()):
                self.latch_release_conflict(observation)
            if (not isinstance(identifier, str) or identifier.lower() != self.model.identity_id.lower()
                    or not isinstance(row, dict)):
                continue
            try:
                actual_client = guid(row.get("clientId"))
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            if actual_client != self.model.managed_client:
                self.latch_release_conflict(observation)

    def remember_app_custody(self, app, observation):
        self.remember_app_coordinates(app, observation)
        try:
            properties = scoped_app(app, self.model)
        except (ValueError, KeyError, TypeError, AttributeError):
            observation.incomplete = True
            return None
        if properties.get("runningStatus") not in ("Stopped", "Running", "Progressing"):
            observation.incomplete = True
        elif properties["runningStatus"] == "Running":
            observation.provider_running = True
        if observation.verified_revision is not None:
            latest = properties.get("latestRevisionName")
            if not isinstance(latest, str) or not re.fullmatch(re.escape(self.model.name) + r"--[a-z0-9-]+", latest):
                observation.incomplete = True
            elif latest != observation.verified_revision:
                self.latch_release_conflict(observation)
        return self.remember_template(properties.get("template"), observation,
                                      observed_host=self.observed_canonical_host(properties, observation))

    def remember_revision_custody(self, app, revisions, observation):
        try:
            properties = scoped_app(app, self.model)
            require(isinstance(revisions, list) and bool(revisions))
        except (ValueError, KeyError, TypeError, AttributeError):
            observation.incomplete = True
            return set()
        identities, names = set(), set()
        host = self.observed_canonical_host(properties, observation)
        for row in revisions:
            try:
                name, details = scoped_revision_identity(row, self.model)
            except (ValueError, KeyError, TypeError, AttributeError):
                observation.incomplete = True
                continue
            count = details.get("replicas")
            if type(count) is int and count >= 0:
                if count > 0:
                    # The exact row proves a positive replica, even if its
                    # sibling or the subsequent environment GET fails. Do not
                    # claim a complete aggregate count from this partial view.
                    observation.replica_observed = True
            else:
                observation.incomplete = True
            if name in names or type(details.get("active")) is not bool:
                observation.incomplete = True
            names.add(name)
            if details.get("active") is not True:
                continue  # inactive historical revision releases are irrelevant
            identity = self.remember_template(details.get("template"), observation, name, host)
            if identity is not None:
                identities.add(identity)
        return identities

    def remember_environment_custody(self, environment, observation):
        # Positive independently typed incompatible coordinates remain
        # conflicting even when another field is absent or malformed.
        if isinstance(environment, dict):
            identifier, location = environment.get("id"), environment.get("location")
            props = environment.get("properties")
            domain = props.get("defaultDomain") if isinstance(props, dict) else None
            if (typed_resource_coordinate(identifier, "microsoft.app", "managedenvironments")
                    and identifier.lower() != observation.environment[0]
                    or typed_region_coordinate(location) not in (None, "westus2")
                    or typed_environment_domain(domain) and domain != observation.environment[2]):
                self.latch_release_conflict(observation)
        try:
            require(environment_coordinates(environment, self.model) == observation.environment)
        except (ValueError, KeyError, TypeError, AttributeError):
            observation.incomplete = True

    def observation_for(self, current, second):
        properties = current.app["properties"]
        old = immutable_release_identity(properties["template"])
        active, = [row for row in current.revisions if row["name"] == second.previous_revision
                   and row["properties"]["active"]]
        old_template = active["properties"]["template"]
        old_binding = versioned_fingerprint(old_template)
        require(immutable_release_identity(old_template) == old
                and versioned_fingerprint(properties["template"]) == old_binding)
        old_model = self.current_model or self.model
        if self.current_model is not None and not self.legacy_bootstrap:
            require(binding_fingerprint(old_template, old_model, second.host) == old_binding)
        projected = merge_template_patch(properties["template"], second.patch["properties"]["template"])
        return RuntimeObservation(second.previous_revision, old, immutable_release_identity(projected),
                                  old_model, second.host, old_binding,
                                  binding_fingerprint(projected, self.model, second.host),
                                  second.target_ingress_identity,
                                  component_fingerprints(old_template, complete=True),
                                  component_fingerprints(projected, complete=True),
                                  environment_coordinates(current.environment, self.model),
                                  nonauth_predecessor(current.app, self.model))

    def verify_target_templates(self, observed, lineage, revision, *, predecessor_revision=None):
        expected_release, expected_binding, host, expected_environment = lineage
        validate_environment = environment_coordinates(observed.environment, self.model)
        require(validate_environment == expected_environment
                and observed.app["properties"]["configuration"]["ingress"]["fqdn"]
                == self.model.name + "." + expected_environment[2])
        require(predecessor_revision is None or revision != predecessor_revision)
        active, = [row for row in observed.revisions
                   if row["name"] == revision and row["properties"]["active"]]
        for template in (observed.app["properties"]["template"], active["properties"]["template"]):
            require(immutable_release_identity(template) == expected_release
                    and binding_fingerprint(template, self.model, host) == expected_binding)

    def projected_target_context(self, observed, observation, active_revision):
        # Negative-only qualification of a completely projected new
        # template while the provider may legitimately be InProgress.
        # Check actual non-power metadata; never synthesize a completed
        # power state or use this helper to authorize stop/receipt.
        properties = scoped_app(observed.app, self.model)
        config = properties["configuration"]
        require(properties.get("workloadProfileName") == "Consumption"
                and properties.get("provisioningState") in ("Succeeded", "InProgress")
                and properties.get("latestRevisionName") == active_revision
                and config.get("activeRevisionsMode") == "Single"
                and (config.get("dapr") is None or config["dapr"].get("enabled") is False))
        names = config.get("secrets")
        require(isinstance(names, list) and all(isinstance(row, dict) and isinstance(row.get("name"), str) for row in names)
                and len({row["name"] for row in names}) == len(names)
                and {"onboarding-operator", "onboarding-runtime", "onboarding-entra-client"} <= {row["name"] for row in names})
        require(selected_host(config["ingress"], self.model) == observation.host
                and ingress_identity(config["ingress"]) == observation.target_ingress_identity)
        native_policy(observed.auth, self.model, observation.host)
        # Actual checked_metadata also refuses two conflicting returned
        # provider-readOnly ephemeral quantities, while allowing omission.
        # Preserve that negative evidence during normal provisioning too.
        active, = [row for row in observed.revisions
                   if row["name"] == active_revision and row["properties"]["active"]]
        desired = {row["name"]: row for row in properties["template"]["containers"]}
        actual = {row["name"]: row for row in active["properties"]["template"]["containers"]}
        for name in ("operator", "onboarding-waha"):
            left = desired[name]["resources"].get("ephemeralStorage")
            right = actual[name]["resources"].get("ephemeralStorage")
            require(not left or not right or left == right)

    def admitted_target(self, observed, lineage, *, stopped, require_ready=True, predecessor_revision=None):
        result = admitted(self.model, observed, self.reader_catalog, stopped=stopped, require_ready=require_ready)
        require(result["privateHost"] == lineage[2])
        self.verify_target_templates(observed, lineage, result["privateRevision"],
                                     predecessor_revision=predecessor_revision)
        return result

    def exact_predecessor_app(self, app, observation):
        properties = scoped_app(app, self.model)
        require(properties.get("runningStatus") == "Stopped"
                and properties.get("latestRevisionName") == observation.predecessor_revision
                and immutable_release_identity(properties["template"]) == observation.predecessor_release
                and versioned_fingerprint(properties["template"]) == observation.predecessor_binding
                and nonauth_predecessor(app, self.model) == observation.predecessor_nonauth)

    def exact_predecessor_revisions(self, app, revisions, observation):
        inventory = scoped_revision_inventory(app, revisions, self.model)
        require([name for name, active, _ in inventory if active] == [observation.predecessor_revision]
                and all(count == 0 for _, _, count in inventory))
        row, = [item for item in revisions if item["name"] == observation.predecessor_revision
                and item["properties"]["active"]]
        template = row["properties"]["template"]
        require(immutable_release_identity(template) == observation.predecessor_release
                and versioned_fingerprint(template) == observation.predecessor_binding)

    def noop_target_lineage(self, observed, host):
        template = observed.app["properties"]["template"]
        lineage = (immutable_release_identity(template), binding_fingerprint(template, self.model, host), host,
                   environment_coordinates(observed.environment, self.model))
        self.admitted_target(observed, lineage, stopped=True)
        return lineage

    def planned(self, observed):
        self.report_phase("receipt-tag-recheck")
        receipt = exact_receipt_tags(observed.tags)
        self.refuse_competing_ownership(observed.tags, receipt if self.expected_receipt is None else self.expected_receipt)
        return plan(observed.app, observed.auth, observed.revisions, observed.environment, observed.tags,
                    self.model, self.bootstrap, reader_catalog=self.reader_catalog, current_model=self.current_model,
                    legacy_bootstrap=self.legacy_bootstrap,
                    report_phase=self.report_phase)

    def wait_auth(self, previous, host, prior_receipt, predecessor):
        for _ in range(24):
            # Native authentication readiness is the only condition allowed
            # to wait. Any positive different predecessor or missing scope
            # aborts before template submission; no pre-template power lane.
            state = self.inspected_with_observation(
                lambda tags: self.refuse_competing_ownership(tags, prior_receipt),
                lambda app: self.exact_predecessor_app(app, predecessor),
                lambda app, rows: self.exact_predecessor_revisions(app, rows, predecessor))
            self.refuse_competing_ownership(state.tags, prior_receipt)
            require(environment_coordinates(state.environment, self.model) == predecessor.environment)
            power_state, replicas, revision = power(state.app, state.revisions, self.model)
            require(power_state == "Stopped" and replicas == 0 and revision == previous
                    and not any(key.lower().startswith("intelliman-operator-") for key in state.tags))
            try:
                native_policy(state.auth, self.model, host)
                return state
            except (ValueError, KeyError, TypeError, AttributeError):
                self.sleep(5)
        raise RuntimeError("Native authentication readback unconfirmed.")

    def record_interruption(self, observation):
        first = not observation.interrupted
        observation.interrupted = True
        observation.incomplete = True
        if first:
            try:
                self.report_phase("install-postpatch-interruption-observed")
            except (KeyboardInterrupt, SystemExit):
                pass

    def wait_runtime(self, *, prior_receipt, expected_ingress, observation):
        # After an accepted template patch, Azure may report Running even when
        # configured at min=0. Only stop the exact independently verified new
        # model; never stop another window or worker. A positively observed
        # competing lease or receipt permanently disables this admission.
        while observation.remaining > 0:
            observation.remaining -= 1
            try:
                try:
                    if observation.pending is None:
                        observed = self.inspected_with_observation(
                            lambda tags: self.remember_ownership(tags, prior_receipt, observation),
                            lambda app: self.remember_app_custody(app, observation),
                            lambda app, rows: self.remember_revision_custody(app, rows, observation))
                    else:
                        observed = observation.pending
                        observation.pending = None
                        self.remember_ownership(observed.tags, prior_receipt, observation)
                        self.remember_app_custody(observed.app, observation)
                        self.remember_revision_custody(observed.app, observed.revisions, observation)
                    self.remember_environment_custody(observed.environment, observation)
                    if competing_ownership(observed.tags, prior_receipt):
                        self.sleep(5)
                        continue
                    # Independently scoped full inventory remains necessary
                    # for power/count admission. The checked early callbacks
                    # already retained positive partial model evidence.
                    inventory = scoped_revision_inventory(observed.app, observed.revisions, self.model)
                    # Preserve positive scoped replica evidence across transitions.
                    observation.replica_max = max(observation.replica_max, sum(count for _, _, count in inventory))
                    observation.provider_running |= observed.app["properties"]["runningStatus"] == "Running"
                    state, _, active_revision = power(observed.app, observed.revisions, self.model)
                    projected_target = False
                    try:
                        self.verify_target_templates(observed, observation.target_lineage, active_revision,
                                                     predecessor_revision=observation.predecessor_revision)
                        projected_target = True
                    except (ValueError, KeyError, TypeError, AttributeError):
                        pass  # known old/target propagation remains possible
                    if projected_target:
                        try:
                            self.projected_target_context(observed, observation, active_revision)
                        except (ValueError, KeyError, TypeError, AttributeError):
                            observation.incomplete = True
                    if expected_ingress is not None:
                        # An established ingress was not in the PATCH. Any
                        # returned access-control drift prevents acceptance,
                        # but doesn't widen the exact-target stop predicate.
                        try:
                            unchanged = (ingress_identity(observed.app["properties"]["configuration"].get("ingress"))
                                         == expected_ingress)
                        except (ValueError, KeyError, TypeError, AttributeError):
                            unchanged = False
                        if not unchanged:
                            first_drift = not observation.ingress_drift
                            observation.ingress_drift = True
                            observation.incomplete = True
                            if first_drift:
                                self.report_phase("install-ingress-drift-observed")
                except (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError,
                        http.client.HTTPException, subprocess.SubprocessError):
                    # Unreadable/inexact scope cannot prove zero observation.
                    observation.incomplete = True
                    self.sleep(5)
                    continue
                try:
                    result = self.admitted_target(observed, observation.target_lineage, stopped=True,
                                                  predecessor_revision=observation.predecessor_revision)
                    if observation.ownership_conflict:
                        raise OwnershipConflictObserved("Competing ownership was observed; later stopped readback only, no install receipt.")
                    if observation.stop_unconfirmed:
                        raise ContainmentStopUnconfirmed("Containment acknowledgement lost; exact stopped readback, no install receipt.")
                    if observation.replica_observed or observation.replica_max:
                        raise ReplicaObserved("Provider replica was observed and exact operator is now independently stopped; no install receipt.")
                    if observation.incomplete:
                        raise ReplicaObservationUnconfirmed("Post-patch observation incomplete; exact operator independently stopped, no install receipt.")
                    observation.verified_revision = result["privateRevision"]
                    return result, observed, observation.provider_running
                except (ValueError, KeyError, TypeError, AttributeError):
                    pass
                if state == "Running" and not observation.ownership_conflict and not observation.stopped_once:
                    try:
                        running = self.admitted_target(observed, observation.target_lineage, stopped=False,
                                                        require_ready=False, predecessor_revision=observation.predecessor_revision)
                    except (ValueError, KeyError, TypeError, AttributeError):
                        # A stable target-image sample which cannot admit the
                        # actual target is not proven normal old/new propagation.
                        if projected_target:
                            observation.incomplete = True
                        self.sleep(5)
                        continue
                    if observation.verified_revision is None:
                        observation.verified_revision = running["privateRevision"]
                    elif observation.verified_revision != running["privateRevision"]:
                        self.latch_release_conflict(observation)
                        self.sleep(5)
                        continue
                    require(observed.app["properties"]["template"]["scale"]["minReplicas"] == 0)
                    # Refresh the exact tag point as close as possible to
                    # the scoped stop. This is not an atomic external lock.
                    try:
                        self.tag_point(lambda tags: self.remember_ownership(tags, prior_receipt, observation))
                    except (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError,
                            http.client.HTTPException, subprocess.SubprocessError):
                        observation.incomplete = True
                        self.sleep(5)
                        continue
                    if observation.ownership_conflict:
                        self.sleep(5)
                        continue
                    # Consume before the one stop. Any uncertainty thereafter
                    # permits GET-only assessment, never another stop.
                    observation.stopped_once = True
                    try:
                        self.stop()
                    except (Exception, KeyboardInterrupt, SystemExit):
                        observation.stop_unconfirmed = True
                        self.report_phase("install-containment-stop-response-unconfirmed")
                if state == "Stopped" and projected_target:
                    observation.incomplete = True
                self.sleep(5)
            except (KeyboardInterrupt, SystemExit):
                # An ordinary Python cancellation while this process survives
                # cannot convert a partially observed PATCH into acceptance or
                # reset the one-stop latch. Continue within the original bound.
                self.record_interruption(observation)
        raise RuntimeError("Stopped hosted operator state unconfirmed.")

    def observe_after_patch(self, prior_receipt, expected_ingress, observation, *, phase):
        try:
            self.report_phase(phase)
            return self.wait_runtime(prior_receipt=prior_receipt, expected_ingress=expected_ingress,
                                     observation=observation)
        except (KeyboardInterrupt, SystemExit):
            # Cover an interruption at the readback diagnostic/loop boundary.
            # Resume the same budget/latches, not a second observation lane.
            self.record_interruption(observation)
            return self.wait_runtime(prior_receipt=prior_receipt, expected_ingress=expected_ingress,
                                     observation=observation)

    def unconfirmed_submission(self, prior_receipt, expected_ingress, observation):
        # A native response may be lost after Azure accepts the PATCH. Never
        # replay it or regard later readback as acceptance. While this process
        # survives, the original bounded observation can still contain the
        # exact independently admitted target if it has unexpectedly started.
        stopped = False
        try:
            self.observe_after_patch(prior_receipt, expected_ingress, observation,
                                     phase="install-template-response-unconfirmed")
            stopped = True
        except (ReplicaObserved, ReplicaObservationUnconfirmed, ContainmentStopUnconfirmed, OwnershipConflictObserved):
            # These typed refusals only follow an exact stopped readback.
            stopped = True
        except (Exception, KeyboardInterrupt, SystemExit):
            pass
        try:
            self.report_phase("install-template-unconfirmed-stopped" if stopped
                              else "install-template-unconfirmed-containment-unconfirmed")
        except (KeyboardInterrupt, SystemExit):
            pass  # never turn the uncertain submission into acceptance
        raise TemplateSubmissionUnconfirmed(stopped=stopped, ownership_conflict=observation.ownership_conflict) from None

    def refuse_late_pretag(self, prior_receipt, expected_ingress, observation, ready):
        # An exact first stopped sample is not the end of the safety lane:
        # a later pre-tag wake/failed read must use the same remaining budget.
        # Feed a returned sample into the original state, consume at most the
        # original one stop, and irreversibly refuse installation acceptance.
        observation.incomplete = True
        observation.pending = ready
        self.observe_after_patch(prior_receipt, expected_ingress, observation,
                                 phase="install-pretag-state-unconfirmed")
        raise RuntimeError("Late stopped verification unconfirmed; no install receipt.")

    def run(self, operation, receipt):
        self.report_phase("plan-request")
        require(operation in ("preview", "install") and set(receipt) == set(RECEIPT_TAGS))
        self.report_phase("plan-native-inventory")
        before = self.inspect()
        first = self.planned(before)
        prior_receipt = exact_receipt_tags(before.tags)
        first_observation = None
        self.report_phase("plan-exact-release-lineage")
        if first.patch:
            first_observation = self.observation_for(before, first)
            first_target_lineage = first_observation.target_lineage
        else:
            first_target_lineage = self.noop_target_lineage(before, first.host)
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
            require(first_observation is not None)
            self.report_phase("install-native-auth-write")
            self.tag_point(lambda tags: self.refuse_competing_ownership(tags, prior_receipt))
            self.auth_put(first.policy)  # one native PUT, independently read back
            self.report_phase("install-native-auth-readback")
            current = self.wait_auth(first.previous_revision, first.host, prior_receipt, first_observation)
        else:
            current = self.inspect()
        second = self.planned(current)
        self.report_phase("install-ingress-prewrite-recheck")
        require(second.previous_revision == first.previous_revision and not second.needs_secret and not second.needs_native_policy
                and second.current_ingress_identity == first.current_ingress_identity
                and second.target_ingress_identity == first.target_ingress_identity)
        self.refuse_competing_ownership(current.tags, prior_receipt)
        observation = None
        expected_ingress = second.current_ingress_identity  # established only
        if second.patch:
            observation = self.observation_for(current, second)
            require(first_observation is not None and observation == first_observation)
            target_lineage = observation.target_lineage
            self.report_phase("install-template-write")
            self.tag_point(lambda tags: self.refuse_competing_ownership(tags, prior_receipt))
            try:
                try:
                    self.patch(second.patch)  # one native PATCH; uncertain result is never repeated
                except (Exception, KeyboardInterrupt, SystemExit):
                    self.unconfirmed_submission(prior_receipt, expected_ingress, observation)
                result, final, provider_running = self.observe_after_patch(
                    prior_receipt, expected_ingress, observation, phase="install-template-readback")
            except (KeyboardInterrupt, SystemExit):
                # A surviving interruption between submission and observation
                # still uses the original budget and consumed stop latch.
                self.record_interruption(observation)
                self.unconfirmed_submission(prior_receipt, expected_ingress, observation)
        else:
            require(not first.patch or first.needs_native_policy)
            target_lineage = self.noop_target_lineage(current, second.host)
            require(target_lineage == first_target_lineage)
            result = self.admitted_target(current, target_lineage, stopped=True)
            final = current
            provider_running = False
        ready = None
        tag_submission_attempted = False
        def pretag_observer(tags):
            if observation is not None:
                self.remember_ownership(tags, prior_receipt, observation)
                require(not observation.ownership_conflict)
            else:
                self.refuse_competing_ownership(tags, prior_receipt)
        try:
            # Include this first stopped recheck and every later pre-tag
            # diagnostic/read in the original post-PATCH safety boundary.
            self.report_phase("install-ingress-stopped-recheck")
            require(ingress_identity(final.app["properties"]["configuration"].get("ingress"))
                    == second.target_ingress_identity)
            if any(final.tags.get(key) != wanted for key, wanted in receipt.items()):
                self.report_phase("install-receipt-prewrite-recheck")
                ready = self.inspected_with_observation(
                    pretag_observer,
                    lambda app: self.remember_app_custody(app, observation) if observation is not None else None,
                    lambda app, rows: self.remember_revision_custody(app, rows, observation)
                    if observation is not None else None)
                ready_result = self.admitted_target(ready, target_lineage, stopped=True,
                                                   predecessor_revision=observation.predecessor_revision
                                                   if observation is not None else None)
                require(ready_result["privateRevision"] == result["privateRevision"]
                        and ready_result["privateHost"] == result["privateHost"]
                        and ingress_identity(ready.app["properties"]["configuration"].get("ingress"))
                        == second.target_ingress_identity
                        and (observation is None or not observation.incomplete and not observation.ownership_conflict))
                # If a later point check fails, require a fresh full read
                # rather than reusing the earlier stopped sample.
                ready = None
                self.report_phase("install-receipt-write")
                self.tag_point(pretag_observer)
                tag_submission_attempted = True
                self.tags(receipt)  # selective app-scope tag merge, not tag replacement
            self.report_phase("install-final-readback")
            verified = self.inspect()
            self.refuse_competing_ownership(verified.tags, receipt)
            verified_result = self.admitted_target(verified, target_lineage, stopped=True,
                                                  predecessor_revision=observation.predecessor_revision
                                                  if observation is not None else None)
            require(verified_result["privateRevision"] == result["privateRevision"]
                    and ingress_identity(verified.app["properties"]["configuration"].get("ingress"))
                    == second.target_ingress_identity)
        except (Exception, KeyboardInterrupt, SystemExit) as error:
            if observation is not None and not tag_submission_attempted:
                if isinstance(error, (KeyboardInterrupt, SystemExit)):
                    self.record_interruption(observation)
                self.refuse_late_pretag(prior_receipt, expected_ingress, observation, ready)
            # A failure/wake after receipt submission is not a successful
            # installation. Do not repeat a tag write or open a fresh power lane.
            try:
                self.report_phase("install-final-stopped-state-unconfirmed")
            except (KeyboardInterrupt, SystemExit):
                pass
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                raise RuntimeError("Final stopped verification unconfirmed; independently inspect.") from None
            raise
        return {"environment": self.model.stage, "verifiedStopped": True, "replicas": 0,
                "nativeAuthenticationVerified": True, "hostedAccessVerified": True,
                "readerCatalogEnabled": self.reader_catalog, "relayActivationRequested": False, "activation": False,
                "operatorStartRequested":False,"providerRunningObserved":provider_running,"observedReplicaMaximum":0}


    def reconcile(self, receipt, *, already_reconciled=False):
        # This is not installation or acceptance of the failed attempt. Only
        # the exact already-stopped verified target can acquire a separately
        # typed recovery receipt. Never apply another template/power/auth change.
        require(self.model.schema == COMMON and set(receipt) == set(RECEIPT_TAGS) and self.expected_receipt is not None)
        before = self.inspect()
        self.refuse_competing_ownership(before.tags, self.expected_receipt)
        result = admitted(self.model, before, self.reader_catalog, stopped=True)
        lineage = self.noop_target_lineage(before, result["privateHost"])
        expected_ingress = ingress_identity(before.app["properties"]["configuration"].get("ingress"))
        after = self.inspect()
        confirmed = self.admitted_target(after, lineage, stopped=True)
        require(ingress_identity(after.app["properties"]["configuration"].get("ingress")) == expected_ingress)
        self.refuse_competing_ownership(after.tags, self.expected_receipt)
        require(after.tags == before.tags and confirmed["privateRevision"] == result["privateRevision"]
                and confirmed["privateHost"] == result["privateHost"])
        wanted = dict(after.tags)
        if not already_reconciled:
            wanted.update(receipt)
            require(self.tag_point(lambda tags: self.refuse_competing_ownership(tags, self.expected_receipt)) == after.tags)
            self.tags(receipt)
        final = self.inspect()
        readback = self.admitted_target(final, lineage, stopped=True)
        self.refuse_competing_ownership(final.tags, receipt if not already_reconciled else self.expected_receipt)
        require(final.tags == wanted and readback["privateRevision"] == result["privateRevision"]
                and readback["privateHost"] == result["privateHost"]
                and ingress_identity(final.app["properties"]["configuration"].get("ingress")) == expected_ingress)
        return {"environment": self.model.stage, "status":"reconciled-stopped-only",
                "verifiedStopped":True, "replicas":0, "nativeAuthenticationVerified":True,
                "installQualified":False, "promotionQualified":False, "operatorStartRequested":False,
                "recoveryReceiptWritten":not already_reconciled, "activation":False}


class Native:
    def __init__(self, model, report_phase=lambda _: None, revision_reader=None):
        self.model = model
        self.revision_reader = revision_reader
        self.report_phase = best_effort_phase(report_phase)
        self.tag_path = model.app_id + "/providers/Microsoft.Resources/tags/default"

    def read_tags(self, observe=lambda _: None):
        self.report_phase("read-native-tags")
        data = azure.read_resource(self.tag_path, TAG_API)
        properties = data.get("properties")
        require(isinstance(properties, dict) and isinstance(properties.get("tags"), dict))
        tags = properties["tags"]
        observe(tags)  # before other GETs or complete map validation
        return checked_tag_map(tags)

    def inspect(self, observe_tags=lambda _: None, observe_app=lambda _: None,
                observe_revisions=lambda _app, _rows: None):
        tags = self.read_tags(observe_tags)
        self.report_phase("read-native-app")
        app = azure.read_resource(self.model.app_id, APP_API)
        observe_app(app)  # preserve positively scoped desired release before later GETs
        self.report_phase("read-native-auth")
        auth = optional_auth(self.model.app_id)
        self.report_phase("read-native-revisions")
        def observe_incomplete(rows):
            observe_revisions(app, rows)
        revisions = (azure.get_list(self.model.app_id + "/revisions", APP_API, observe_incomplete)
                     if self.revision_reader is None else self.revision_reader(observe_incomplete, self.report_phase))
        observe_revisions(app, revisions)  # preserve each positively scoped active row now
        self.report_phase("read-native-environment")
        environment = azure.read_resource(self.model.environment_id, APP_API)
        return Observed(app, auth, revisions, environment, tags)

    def auth_put(self, body):
        require(once("PUT", self.model.app_id + "/authConfigs/current", AUTH_API, body) in (200, 201, 202))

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
            and stage in ("TEST", "PROD") and operation in ("preview", "install", "reconcile-stopped")
            and re.fullmatch(r"[a-f0-9]{40}", os.environ["GITHUB_SHA"])
            and re.fullmatch(r"[1-9][0-9]{0,17}", os.environ["GITHUB_RUN_ID"]))
    failed_run = os.environ.get("RECONCILE_FAILED_INSTALL_RUN", "")
    require(bool(re.fullmatch(r"[1-9][0-9]{0,17}",failed_run)) if operation == "reconcile-stopped" else not failed_run)
    # Obsolete repair inputs cannot activate any ordinary operation or reach
    # a subprocess in a stale caller. No current workflow supplies them.
    retired = [os.environ.pop(name, "") for name in (
        "REPAIR_PREVIEW_RUN", "REPAIR_PREVIEW_COMMITMENT", "ORIGIN_REPAIR_COMMITMENT_KEY")]
    require(not any(retired))
    del retired
    report_phase("deployment-scope")
    scope = require_scope(stage)
    short = stage.lower()
    report_phase("dispatcher-identity")
    mid = azure.read_resource(scope + "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-" + short + "-identity",
                              "2024-11-30")["properties"]
    report_phase("target-publication")
    catalog_raw = Path(__file__).with_name("catalog-release.json").read_bytes()
    release = publication(catalog_raw)
    bootstrap = bundle("./catalog-operator-runtime.cjs")
    vendor_hash = hashlib.sha256(bootstrap.encode()).hexdigest()
    # Before any native mutation, prove this checked-out workflow's current
    # recipe will be independently readable from immutable source afterward.
    report_phase("current-source-vendor-provenance")
    require(verified_vendor_sha256(os.environ["GITHUB_SHA"], gh) == vendor_hash)
    report_phase("target-image-schema")
    target_release = resolve_release(release, vendor_hash)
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
    from poc_operator_install_revision_pages import ordinary_reader
    native = Native(model, report_phase=report_phase, revision_reader=ordinary_reader(model, operation, catalog_raw))
    report_phase("initial-native-inventory")
    observed = native.inspect()
    report_phase("receipt-tag-selection")
    tag_receipt = exact_receipt_tags(observed.tags)
    receipt = {RELEASE_TAG: os.environ["GITHUB_SHA"], RUN_TAG: os.environ["GITHUB_RUN_ID"] + "/1", VENDOR_TAG: vendor_hash}
    if operation == "reconcile-stopped":
        report_phase("reconciliation-provenance")
        require(model.schema == COMMON)
        already = reconciliation_prior(observed.tags, stage, release, vendor_hash, int(failed_run))
        controller = Controller(model, bootstrap, reader_catalog, native.inspect, native.auth_put, native.patch,
                                native.stop, native.tags, expected_receipt=tag_receipt, report_phase=report_phase,
                                inspect_with_observations=native.inspect, read_tags=native.read_tags)
        report_phase("stopped-reconciliation")
        result = controller.reconcile(receipt,already_reconciled=already)
    else:
        report_phase("installed-release-provenance")
        installed = installed_release_record(observed.tags, stage, report_phase=report_phase)
        report_phase("installed-release-model")
        current_model = current_release_model(observed, model, prior=installed,
            legacy_image=os.environ.get("ONBOARDING_HOSTED_IMAGE"), legacy_vendor=os.environ.get("ONBOARDING_VENDOR_BOOTSTRAP_SHA256"))
        controller = Controller(model, bootstrap, reader_catalog, native.inspect,
                                native.auth_put, native.patch,
                                native.stop, native.tags, current_model=current_model, expected_receipt=tag_receipt,
                                legacy_bootstrap=(installed is None and model.schema == LEGACY
                                                  and observed.app["properties"]["configuration"].get("ingress") is None),
                                reconciled_same_target=(installed is not None and installed.install_kind == "reconcile-stopped"
                                                        and installed.image == model.server_image), report_phase=report_phase,
                                inspect_with_observations=native.inspect, read_tags=native.read_tags)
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
    except OwnershipConflictObserved:
        print(json.dumps({"status":"competing-ownership-observed", "verifiedStopped":True,
                          "ownershipCustodyVerified":False,"installReceiptWritten":False,"activation":False}),flush=True)
        sys.exit("STOP - competing ownership observed; later stopped readback is not installation acceptance. No receipt or further stop; independently inspect.")
    except TemplateSubmissionUnconfirmed as error:
        print(json.dumps({"status": "template-submission-unconfirmed", "verifiedStopped": error.stopped,
                          "ownershipConflictObserved": error.ownership_conflict,
                          "installReceiptWritten": False, "activation": False}), flush=True)
        sys.exit("STOP - native template submission unconfirmed; no installation receipt, no retry. Independently inspect the exact app.")
    except ContainmentStopUnconfirmed:
        print(json.dumps({"status": "containment-stop-response-unconfirmed", "verifiedStopped": True,
                          "replicas": 0, "installReceiptWritten": False, "activation": False}), flush=True)
        sys.exit("STOP - containment response unconfirmed; exact operator observed stopped. No installation receipt or retry; independently inspect.")
    except NativeClientSecretMissing:
        sys.exit("STOP - one-time native ACA client-secret reference is missing. Complete the exact app registration and secret setup; no hosted ingress was installed.")
    except (KeyError, ValueError, RuntimeError, OSError, TypeError, AttributeError, http.client.HTTPException, subprocess.SubprocessError):
        sys.exit("STOP - exact stopped hosted install unconfirmed. Inspect the same app and native policy before retrying; no route or worker activation.")
