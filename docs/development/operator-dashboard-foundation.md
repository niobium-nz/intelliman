# Operator dashboard read contract (IM-125 / #31)

> **Historical record.** [Read scoped status and use private recovery controls](private-dashboard-runtime.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

This is a fixture-tested, read-only endpoint contract. It is not a deployed
dashboard, an authentication implementation, a new database, or a production
health receipt. The existing private onboarding endpoint is not reused: its
bearer key does not identify a recovery actor (tenant and subject).

Suggested private HTTP binding:

```
GET /operator/dashboard/api/status?environment=TEST&sourceKey=1-fixture-source&routeId=fixture-route
GET /operator/dashboard/api/status?environment=TEST&sourceKey=1-fixture-source&routeId=fixture-route&jobId=<64-hex>&targetKey=<64-hex>
```

The future authenticated HTTP adapter must derive the operator identity and
route grants server-side, never accept grants, role, scope, or actor from the
query, enforce private access before any storage read, and set
`Cache-Control: no-store`. Scope is the exact environment/source/route and
owning sender, with an independently authorized Reader scope where applicable.
A target filter requires an exact job. All aliases are logical, not provider
addresses. No post body, image, permalink, QR, provider IDs, receipt hashes,
credential or storage ETag are returned in the view. The adapter must return
generic failures rather than exposing exception details or private input.
No new mutating endpoint is registered. Recovery commands, if added to the
browser later, must use the separate #24 server authorization, actor/reason,
audit and one-use admission contract; a visible button or filter is not
authority to replay or resume. Never call a provider from a dashboard refresh.

## Evidence and display semantics

- A configured route is not a healthy route. The request can return separate
  Cloud Dispatcher and source Edge-role observations. The latter is a logical
  workload role, not a claim about physical placement: a Facebook-only Edge
  process can run in the cloud. The host adapter must attest actual ownership,
  environment, workload identity and read time. The fixture keys are the sender
  alias for Dispatcher and source key for the source role.
- The real source observation and Page checkpoint come from #24. A Page never
  has a WAHA Reader; Reader status is null (not applicable), even if a fixture
  contains an unrelated session. For WhatsApp the owning Reader is separately
  authorized and unavailable if no fresh verified observation. Sender and
  workload statuses never imply one another.
- Each job uses the exact #19 durable publication payload, verified against its
  stored pointer/hash/source/job, to establish route membership. The actual
  publication ETag comes from the storage adapter's `StoredPublicationIntent`,
  not the embedded record. The #20 manifest is verified against those same
  bytes, and #24 calculates overall job status from authoritative target rows.
- Target status is unavailable when a row is absent; pending when Ready;
  in-flight during a live claim; uncertain after ambiguous result/expired
  claim; provider-accepted after all ordered operations have accepted evidence.
  Accepted operation count is not a delivery/read receipt and does not imply
  group-member visibility. Missing or stale reads never become pending, zero
  acceptance, or a healthy session by default.
- An unverified publication payload cannot establish route membership, so its
  identifier is omitted and the listing is marked incomplete. A selected
  missing job or target also gives an incomplete listing, not evidence of
  absence. Wrong route/environment/source or duplicate evidence fails closed.
  The listing is bounded at 50 jobs and each target list uses the #20 maximum.
  A complete listing is a promise from the future adapter about this bounded
  query, not a global historical count or a cross-partition snapshot.

## Remaining integration and acceptance

Implement private authentication/authorization and route grants on the
operator host; derive stable source/route identities from trusted
configuration, not query text. Add a bounded authorized job index or
point-read lookup into the existing #19/#20 stores; there is no efficient
arbitrary reverse lookup by route/job in the publication source/post storage
contract today. No new authoritative status store is needed; an optional
index is only a reference, and all payloads and target rows must still be
verified. Read actual host/session freshness through the respective scoped
monitoring adapters and show unavailable on missing evidence. Do not obtain
live WAHA state or Facebook material solely for dashboard refresh.

A private browser view can render this redacted DTO and display partial
results and incomplete listings explicitly. It must not fetch raw provider
records, present a provider-accepted state as delivered, or imply a paused
gate has completed in-flight work. Recovery controls and notification history
must use their own authoritative read/action endpoints, not infer from
dashboard status. Add pagination continuation if the bounded query exceeds
the result limit; do not silently treat the first 50 as exhaustive.

Remaining TEST proof: authenticated actor checks including cross-environment
and cross-route denial, a bounded real storage job lookup with missing/stale
rows, independent cloud Dispatcher and Edge-role readback, Facebook Page
checkpoint without WAHA Reader, then browser rendering of synthetic
pending/uncertain/accepted target data. No actual provider request, group
operation, invitation, notification or replay is required for this proof.
