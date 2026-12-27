# IM-113 publication storage adapter evidence

> **Historical record.** [Persist a source publication before queue handoff](publication-outbox.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

This is an offline extension of [publication-outbox.md](publication-outbox.md).
No deployment, storage account, live provider or user data was involved. No
shared framework release was added or requested. The live adapter remains
default-off pending the rest of the reliability workflow and issue #18.

The application-specific [storage adapter](../../src/Intelliman.Server/Direct/PublicationStorage.cs)
uses the existing Niobium `IRepository<PublicationIntent>` and
`IFileService`. Existing storage dependencies are sufficient for this slice:
Niobium.Database.StorageTable 5.0.0, Niobium.File.Blob 5.0.106, Azure.Data.Tables
12.12.0 and Azure.Storage.Blobs 12.29.2. The versioned publication payload uses
`intelliman-media` at logical path `/publication/v1/<sha256>`; the tested SDK
normalizes that to the same single-slash HTTP object path. No table/container
creation or media overwrite is requested by the adapter.

| Operation | Observed actual package wire semantics and evidence |
| --- | --- |
| Table conditional create | POST with original mapped Source/Post, one row. Duplicate `EntityAlreadyExists` (409) maps to false; any other error propagates. A response lost after an accepted create was recovered through a fresh point read. |
| Table conditional replacement | PUT with actual mapped read ETag in If-Match, replacement not merge. A second competing claim with the original ETag gets 412 and cannot replace the successful claim. A response lost after an accepted replacement remains unknown until readback. |
| Table read | Full point read recovers mapped ETag even when response-to-model conversion on writes omits it. Stale acknowledgment cannot overwrite later state. The domain normalizes ETag metadata separately from its immutable business snapshot. |
| Blob conditional create | PUT with If-None-Match: *. Only the known BlobAlreadyExists/ConditionNotMet conflict path can be reconciled by exact readback; other failures propagate. Repeated content-addressed upload leaves the original single object unchanged. |
| Blob accepted/response lost | First call raises; reattempt of the same immutable create yields conflict; digest/length and exact-byte readback establish existing content. No overwrite or arbitrary retry of a different payload. |
| Blob read | Actual bounded package path reads properties, conditions the GET on the observed ETag, and application checks exact expected length/digest. Missing or corrupted object cannot become published evidence. |

For an enabled outbox host, set the existing Blob module
`StorageBlobOptions.MaximumDownloadBytes=MediaReference.MaximumBytes` (8 MiB)
to bound its buffered reads before the application stream check. The publication
envelope additionally has a fixed 1 MiB bound and exact expected length. A
default-off host need not change its existing image path or storage options.
Use separate environment endpoints and only the already-approved matching
runtime identities. The new Table is not deployed by this adapter; it requires
its own exact resource-level data grant.

Verification used the [synthetic SDK transport fixture](../../tests/Intelliman.Server.Tests/PublicationStorageTests.cs)
with actual installed packages, synthetic Shared Key credentials restricted to
a fake HTTP message handler, no networking or ambient credential chain, and
a unique synthetic test-only Blob factory cache entry removed in finally. All
three fixtures passed; release compile had no warnings or errors. The
standalone scratch harness linked the exact adapter and test code (no changes to
the repository's dependency graph). These are SDK wire and state-machine
checks, not provider or Azure authorization evidence, and no production
activation follows from them.
