"""Role-local aggregate retention projection for an already authenticated owner.

No identity is acquired here. A protected host must bind the selected role to
its existing workload identity and verify the current native stopped receipt
independently. The collector cannot request a token, start an app or provider,
mutate storage, or publish any row, blob name or reference token.
"""
from dataclasses import dataclass
import re

from retention_readiness import TABLES, broker_empty, cloud_stopped, require
from retention_reference_metadata import collect_reference_metadata

@dataclass(frozen=True)
class OwnerScope:
    presence: tuple[str, ...]
    projection: tuple[str, ...]
    blob_metadata: bool

# Canonical partition of the durable tables. The dispatcher owns both
# primitive reference projections and immutable media-list reads; keeping
# them under the same reader avoids transporting content-address identities.
# These are intended capabilities from the reviewed TEST Bicep, not a claim
# that every optional grant/table has already been installed.
OWNERS = {
    "edge-storage": OwnerScope(
        ("SourceObservations", "FacebookPollProgress", "SourceHistoryCoverage",
         "SourceHistoryWatermarks", "SessionRecoveryNotices"), (), False),
    "dispatcher": OwnerScope(
        ("PreprocessInputs", "TargetDeliveries", "DeadLetterRepairIntents",
         "OperatorReplayExecutions", "RecoveryControl"),
        ("PublicationIntents", "RewriteResults"), True),
}

def receipt_key(value):
    # The protected caller verifies actual stopped custody/freshness and supplies
    # a private digest of the immutable native observation, not its raw fields.
    return isinstance(value, str) and bool(re.fullmatch(r"[a-f0-9]{64}", value))

def observation_admitted(report, queues, native_receipt):
    try:
        return (report.get("environment") == "TEST" and cloud_stopped(report)
                and broker_empty(report, queues) and receipt_key(native_receipt))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False

def collect_owner(role, report, queues, native_receipt, storage, recheck):
    """Collect only the role's fixed observation partition. No live caller yet.

    For each run, 'recheck' is the trusted controller's independently verified
    fresh cloud and native custody observation, not a caller-provided key.
    The protected controller must serialize with operations; this guard is
    neither an identity check nor a distributed transaction. Unobserved roots,
    absent permissions and changed custody stay held.
    """
    require(isinstance(role, str) and role in OWNERS)
    owner = OWNERS[role]
    if not observation_admitted(report, queues, native_receipt):
        return {"role":role,"admitted":False,"identityBinding":"controller-required",
                "hold":"stopped-cloud-empty-broker-native-custody-required",
                "payloadBodiesRead":0,"deletionsAuthorized":0,
                "unreferencedSuggestions":None}
    def presence(table):
        if table not in owner.presence:
            return 0,None,False   # Not observed, no transport call.
        return storage.table(table)

    def projection(table, marker):
        if table not in owner.projection:
            return 0,None,None
        return storage.projection(table, marker)

    def list_blobs(marker):
        if not owner.blob_metadata:
            return 0,None
        return storage.blobs(marker)

    native_stable = False
    def check():
        nonlocal native_stable
        latest, names, native = recheck()
        native_stable = (observation_admitted(latest, names, native)
                         and native == native_receipt)
        if not native_stable:
            # Do not mix privately linked reference observations if the
            # independently verified native custody has drifted.
            raise ValueError("Native stopped custody changed or unavailable.")
        return latest, names

    result = collect_reference_metadata(report, queues, presence, projection,
                                        list_blobs, check)
    aggregate = result["retentionReview"]
    require(aggregate["review_only_unreferenced"] is None)
    return {"role":role,"admitted":True,"identityBinding":"controller-required",
            "nativeStandbyStable":native_stable,
            "cloudStandbyStable":result["stableCloudStandbyAndEmptyBroker"],
            "metadataSnapshotStable":result["stableMetadataReadback"],
            "coverageBoundary":{"tablePresenceCount":len(owner.presence),
                                "primitiveProjectionCount":len(owner.projection),
                                "blobMetadataRequested":owner.blob_metadata,
                                "grantProof":"caller-required"},
            "tablePresence":result["tablePresence"],
            "completeBlobMetadata":bool(owner.blob_metadata and native_stable
                                        and result["stableCloudStandbyAndEmptyBroker"]
                                        and result["completeBlobMetadata"]),
            "knownReferenceMetadata":result["knownReferenceMetadata"],
            "inventoryReview":aggregate,
            "unreferencedSuggestions":None,"payloadBodiesRead":0,
            "deletionsAuthorized":0}

# A mistaken future scope edit cannot silently drop or duplicate a canonical
# durable table. Output numbers are per-role and may not be unioned to infer
# complete custody over time or external/legacy paths.
declared = [name for role in OWNERS.values() for name in role.presence+role.projection]
assert len(declared)==len(set(declared)) and set(declared)=={
    name for family in TABLES.values() for name in family}
