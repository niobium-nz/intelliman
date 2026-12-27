"""Pure, source-only private owner-binding contract for a future Edge handoff preview.

This module has no CLI, environment/secret reader, GitHub/Azure client, or live
workflow use. Callers would separately authenticate exact native observations.
The fingerprint is private; no helper logs, publishes, or authorizes a write.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import re
from uuid import UUID

REPOSITORY_ID = "1495945697"  # public immutable repository identifier
REPOSITORY = "niobium-nz/intelliman"
SECRET_NAME = "EDGE_HANDOFF_OWNER_BINDING"
DOMAIN = b"intelliman.edge-handoff.owner-binding.v1\x00"
MAX_LIFETIME = timedelta(minutes=60)
MESSAGE = "Private Edge owner binding unavailable."


def require(condition):
    if not condition:
        raise ValueError(MESSAGE)


def guid(value):
    require(type(value) is str and re.fullmatch(r"[0-9a-fA-F-]{36}", value))
    try:
        result = UUID(value)
    except ValueError:
        raise ValueError(MESSAGE) from None
    require(result.int != 0 and str(result) == value.lower())
    return str(result)


def digest(value, length):
    require(type(value) is str and re.fullmatch(r"[a-f0-9]{" + str(length) + r"}", value))
    return value


def run_number(value):
    require(type(value) is str and re.fullmatch(r"[1-9][0-9]{0,17}", value))
    return value


def utc_second(value):
    require(type(value) is str and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value))
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        raise ValueError(MESSAGE) from None


def creation_stamp(value):
    # Keep the exact subsecond precision from native ARM systemData. Python's
    # datetime parser would truncate a seventh fractional digit.
    require(type(value) is str)
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,7}))?Z", value)
    require(match is not None)
    utc_second(match[1] + "Z")
    fraction = (match[2] or "").rstrip("0")
    return match[1] + (("." + fraction) if fraction else "") + "Z"


def utc_clock(value):
    require(isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() == timedelta(0))
    return value


@dataclass(frozen=True, repr=False)
class PreviewBinding:
    # Inputs are checked native run metadata, not arbitrary workflow inputs.
    environment: str
    source: str
    model: str
    preview_run: str
    run_attempt: int
    preview_created_utc: str
    repository: str
    repository_id: str
    environment_id: str

    def __post_init__(self):
        require(self.environment in ("TEST", "PROD") and type(self.environment) is str)
        digest(self.source, 40)
        digest(self.model, 64)
        run_number(self.preview_run)
        require(type(self.run_attempt) is int and self.run_attempt == 1)
        utc_second(self.preview_created_utc)
        require(type(self.repository) is str and self.repository == REPOSITORY)
        require(type(self.repository_id) is str and self.repository_id == REPOSITORY_ID)
        run_number(self.environment_id)

    def fresh(self, now):
        queued = utc_second(self.preview_created_utc)
        require(queued <= utc_clock(now) < queued + MAX_LIFETIME)

    def __repr__(self):
        return "<private Edge preview binding>"


@dataclass(frozen=True, repr=False)
class OwnerIdentity:
    tenant: str
    subscription: str
    deployment_client: str
    deployment_object: str
    storage_path: str
    edge_path: str
    edge_client: str
    edge_object: str
    edge_created_utc: str

    def projection(self, stage):
        require(type(stage) is str and stage in ("TEST", "PROD"))
        tenant, sub, client, deploy, edge_client, edge = (
            guid(value) for value in (self.tenant, self.subscription, self.deployment_client,
                                     self.deployment_object, self.edge_client, self.edge_object)
        )
        require(len({tenant, sub, client, deploy, edge_client, edge}) == 6)
        # This model targets only the already fixed same-owner resource paths;
        # canonicalize case, never accept a caller-supplied alternate target.
        prefix = "/subscriptions/" + sub + "/resourcegroups/rg-intelliman-" + stage.lower() + "/providers/"
        storage = prefix + "microsoft.storage/storageaccounts/intellimanstd" + stage.lower()
        edge_path = prefix + "microsoft.managedidentity/userassignedidentities/intelliman-edge-storage-" + stage.lower() + "-identity"
        require(type(self.storage_path) is str and self.storage_path.lower() == storage
                and type(self.edge_path) is str and self.edge_path.lower() == edge_path)
        return {
            "tenant": tenant, "subscription": sub, "deploymentClient": client,
            "deploymentObject": deploy, "storagePath": storage, "edgePath": edge_path,
            "edgeClient": edge_client, "edgeObject": edge,
            "edgeCreatedUtc": creation_stamp(self.edge_created_utc),
        }

    def __repr__(self):
        return "<private Edge owner identity>"


def private_fingerprint(binding, identity):
    """Return the private expected value to a separately authorized custodian only."""
    require(type(binding) is PreviewBinding and type(identity) is OwnerIdentity)
    # Object creation time must be established before the approved run.
    owner = identity.projection(binding.environment)
    require(utc_second(owner["edgeCreatedUtc"].split(".")[0].rstrip("Z") + "Z")
            < utc_second(binding.preview_created_utc))
    model = {"environment": binding.environment, "source": binding.source,
             "model": binding.model, "previewRun": binding.preview_run,
             "runAttempt": binding.run_attempt, "previewCreatedUtc": binding.preview_created_utc,
             "repository": binding.repository, "repositoryId": binding.repository_id,
             "environmentId": binding.environment_id, "owner": owner}
    raw = json.dumps(model, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
    return hashlib.sha256(DOMAIN + raw).hexdigest()


def match(binding, identity, expected, *, now):
    """Fresh preview/prewrite identity match. This does not confer write authority."""
    require(type(binding) is PreviewBinding and type(identity) is OwnerIdentity)
    expected = digest(expected, 64)
    binding.fresh(now)
    require(hmac.compare_digest(private_fingerprint(binding, identity), expected))


def reconcile_identity(binding, identity, expected):
    """Only compare the prior admitted identity during separate read-only reconciliation.

    Expiry never allows a new operation. The caller must establish the prior
    accepted write and actual native stopped/resource custody separately.
    """
    require(type(binding) is PreviewBinding and type(identity) is OwnerIdentity)
    expected = digest(expected, 64)
    require(hmac.compare_digest(private_fingerprint(binding, identity), expected))


def same_protected_scope(binding, observation):
    # Inputs are independently reopened native repository/environment records,
    # not caller attestations. Equality does not authenticate a record.
    require(type(observation.repository) is str and observation.repository == binding.repository
            and type(observation.repository_id) is str and observation.repository_id == binding.repository_id
            and type(observation.environment) is str and observation.environment == binding.environment
            and type(observation.environment_id) is str and observation.environment_id == binding.environment_id)


@dataclass(frozen=True, repr=False)
class SecretAbsence:
    repository: str
    repository_id: str
    environment: str
    environment_id: str
    name: str
    observed_utc: str

    def __repr__(self):
        return "<private Edge binding absence observation>"


@dataclass(frozen=True, repr=False)
class SecretMetadata:
    # This is private accepted native metadata, not a secret value or an
    # authenticator. The ordinary job token does not independently read it.
    repository: str
    repository_id: str
    environment: str
    environment_id: str
    name: str
    created_utc: str
    updated_utc: str
    observed_utc: str

    def stamp(self):
        require(type(self.name) is str and self.name == SECRET_NAME)
        created = utc_second(self.created_utc)
        updated = utc_second(self.updated_utc)
        require(created == updated and created <= utc_second(self.observed_utc))
        return created

    def __repr__(self):
        return "<private Edge binding metadata>"


def verify_private_metadata_continuity(binding, absent, initial, after_preview, before_install, *,
                                       job_started_utc, job_completed_utc, now):
    """Compare scoped observations; not proof of secret immutability or uninterrupted custody.

    A genuinely eligible independent reviewer must obtain the approved identity
    separately, verify native exact environment, permission, and the identity
    at each protected decision, and hold on any known or uncertain change.
    The supplied objects cannot authenticate their provenance or rule out
    replacement between observations (including within timestamp precision).
    """
    require(type(binding) is PreviewBinding)
    binding.fresh(now)
    require(type(absent) is SecretAbsence and type(absent.name) is str and absent.name == SECRET_NAME)
    require(all(type(item) is SecretMetadata for item in (initial, after_preview, before_install)))
    for observation in (absent, initial, after_preview, before_install):
        same_protected_scope(binding, observation)
    created = initial.stamp()
    require(after_preview.stamp() == before_install.stamp() == created)
    first, after, latest = (utc_second(item.observed_utc) for item in (initial, after_preview, before_install))
    started, completed = utc_second(job_started_utc), utc_second(job_completed_utc)
    current = utc_clock(now)
    absence = utc_second(absent.observed_utc)
    require(utc_second(binding.preview_created_utc) <= absence < created <= first < started <= completed <= after < latest <= current)
    require(current - latest <= timedelta(minutes=2))
