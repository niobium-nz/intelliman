# Optional invitation consent point-reader (#172, #184)

<a id="rule-invitations"></a>

<!-- rule:invitations -->
Require the optional invitation build and a separate hosted worker with verified native ownership. Bind producer, account, group, recipient and existing link to the current policy. Recheck independent consent and eligibility before submission. Preserve quota and audit claims atomically. Treat lost submission evidence as uncertain. Keep direct adds, link rotation, arbitrary messages and automatic approval outside this path. Real invitations need explicit authorization.
<!-- /rule -->

**Implementation**  [InvitationWorkerRegistration.cs](../../src/Intelliman.Server/Invitations/InvitationWorkerRegistration.cs), [ScopedExistingLinkWire.cs](../../src/Intelliman.Server/Invitations/ScopedExistingLinkWire.cs), [InvitationExecution.cs](../../src/Intelliman.Core/Invitations/InvitationExecution.cs)

**Checks**  [InvitationAdmissionTests.cs](../../tests/Intelliman.Core.Tests/InvitationAdmissionTests.cs), [InvitationConsentReaderTests.cs](../../tests/Intelliman.Server.Tests/InvitationConsentReaderTests.cs), [InvitationExecutionTests.cs](../../tests/Intelliman.Server.Tests/InvitationExecutionTests.cs), [Invitation callback telemetry](../../tests/Intelliman.Server.Tests/InvitationExecutionTests.Telemetry.cs), [InvitationAuditStorageTests.cs](../../tests/Intelliman.Server.Tests/InvitationAuditStorageTests.cs), [test_invitation_standby_models.py](../../scripts/ci/test_invitation_standby_models.py)

This is an optional transport for the existing
`IInvitationConsentReader`. It is **not a consent issuer** and does not
enable invitations. Use it only if the independently verified existing
consent/opt-out workflow can populate this exact private projection.
A trusted issuer's own suitable API/custom reader remains supported
instead. No issuer or real recipient, group, account, producer, identity,
credential, or activation is selected here.

When the independent private hosted invitation worker is
explicitly configured, set `Intelliman:Invitation:ConsentStore=AzureTable`
if the issuer uses this projection. No selection means exactly one
explicit custom `IInvitationConsentReader` must already have been
registered. Missing, unknown, nested, duplicate or competing selection
fails startup; the ordinary/default disabled role registers no consent
reader. The worker uses its existing validated producer, exact current
configured group binding digests, `CommitmentKeyVersion`, its explicit
`Intelliman:Invitation:OwningAppName` bound to actual native Container
Apps process metadata (not merged application configuration),
`Intelliman:Storage:ApplicationState`, and `AZURE_CLIENT_ID`; no separate operator-maintained lists, access key,
new provider, or default dummy consent.

## Exact Table contract

One point-read in the explicitly configured environment-owned Azure
Table HTTPS endpoint, `Intelliman:Storage:ApplicationState`, separate
table `InvitationConsents`. The deployed protected role supplies the
owning app name and distinct managed identity and messaging component.
The same implementation and consent/authority rules apply in either
hosted scope; scope is persisted identity, not a feature selector.
The current grant identity is:

- PartitionKey = `<Scope>|<CommitmentKeyVersion>|<Producer>` (the exact
  owning durable deployment scope, TEST or PROD).
- RowKey = `<RecipientCommitment>-<BindingDigest>` (both exactly 64
  lowercase hex characters). Existing logical alias syntax prevents
  delimiter ambiguity; these identifiers are case-sensitive.

Property schema (actual native Azure Table types, not untyped strings):

- Schema (Int32) = 1; KeyVersion, Environment, Producer,
  RecipientCommitment, BindingDigest (String), exactly equal to the
  requested tuple/current worker configuration.
- ConsentReference (String, 64 lowercase hex): opaque stable reference
  to the independently verified existing grant; not a raw phone or link.
- VerifiedAt and ExpiresAt (DateTimeOffset/Edm.DateTime, UTC, expiry
  strictly later than verification): recorded by the actual issuer,
  not fabricated at read time. A valid expired or future-dated row is
  returned unchanged; the existing admission/wire rejects it for new
  authority.
- AuthorizedToInvite, ExplicitConsent, OptedOut (Boolean): current
  independently verified flags, not values extracted from the queue.
- Native response ETag must be present, nonblank, non-wildcard and unpadded. An opaque token is never trimmed or replaced; no worker write.

The issuer must use the same existing
`InvitationAdmission.RecipientCommitment` algorithm (protected
environment-specific key/version and canonical E.164 normalization) and
the exact existing binding digest for the owning account/group. Do not
grant an untrusted queue producer authority to generate consent or put
a raw phone, invite link, group address, evidence payload or credential
in this table. The issuer's evidence stays with the issuer.

For the same grant, refresh or revoke the row as the issuer's domain
requires without inventing a new ConsentReference. Revocation must be
visible on the current point-read (explicit opt-out or removal of the
grant). Re-granting is a new reference; a previously frozen command
cannot silently adopt it. The existing admission/wire checks the
reference and current authorization at each existing boundary; an
external revocation racing the very last read and provider submission
cannot be made atomic across the systems. No extra consent policy,
time window or approval loop is introduced.

On redelivery, the worker checks the frozen binding and deadline before
asking for consent again. It can record a disabled policy, expiry, a
changed destination or a withdrawn producer grant without looking up a
retired binding. If the issuer reports an opt-out before preflight, the
worker uses that observation for the conditional audit update and skips
both the provider and a second issuer lookup. A replay of the recorded
opt-out stays terminal. When preflight runs, even if it fails, the worker
rechecks scope and refreshes consent for an eligible command before
claiming or deferring it. If a required lookup fails, the error propagates.
The worker cannot treat missing evidence as consent.

The read adapter rejects cross-environment, cross-producer, unknown
binding and malformed commitments before HTTP. It requests only the
listed fields via one exact Azure SDK point-read, validating every
returned tuple, schema, ETag and timestamp/flag type. 404 means absent.
403, throttling, transport errors and malformed data propagate as
unavailable/fail-closed. No list, query scan, write, positive/negative
cache, raw body logging or distributed request trace. Authorization
remains in the existing invitation admission and proven owning runtime.

## Exact future resource projection (not deployed)

When an actual consent issuer and this Table contract are authorized,
the protected deployment must derive the following from the same
environment configuration and isolated invitation role model, not
special TEST resources or a default bootstrap:

1. Table resource: the environment-owned application-state storage
   account, existing `tableServices/default`, child
   `tables/InvitationConsents`
   (Microsoft.Storage/storageAccounts/tableServices/tables@2024-01-01).
2. Exactly one scoped role assignment on that **table resource only**:
   Storage Table Data Reader, role definition
   `76199698-9eea-4c19-bc75-cec21354c6b6`, with principal ID obtained
   from the verified invitation worker managed identity whose client
   ID equals that worker's `AZURE_CLIENT_ID`. Deterministic role
   assignment name `guid(table.id, workerIdentity.id, readerRoleId)`.
   The separate existing audit/quota contract uses the exact owning
   `InvitationAudits` table, with table-scoped Storage Table Data
   Contributor for that worker. Never give the worker consent writes.

The exact same current owning scope, owning app name and group/link projection
must configure the dedicated supervisor using
`INTELLIMAN_INVITATION_SCOPE`, `INTELLIMAN_INVITATION_OWNING_APP`,
`INTELLIMAN_INVITATION_BINDINGS` and explicit `INTELLIMAN_INVITATION_ENABLED`.
Its native `CONTAINER_APP_NAME` must match; no TEST-only stage flag.
The generated protected bindings are a bounded (at most 32 KiB) JSON array
of one to 100 exact ASCII group/link-digest string records. Duplicate
properties or groups, escapes, wrong primitive types, and malformed or
foreign bindings refuse startup before claim/provider activity; ordinary
JSON whitespace and property order are allowed. Keep the projection
machine-generated from the single checked owner configuration, not a
separately hand-maintained allowlist.
The role's app name, component, account projection, producer binding,
consent issuer and audit storage remain explicitly owned by the
protected deployment. The audit store rejects another scope before
any native point operation, conditional update or quota transaction.
The expected conditional audit token is also validated as exact, nonblank,
non-wildcard and unpadded before either replacement or quota SDK operation.
Actual role modeling, resource/grant readback, disabled standby and
controlled real acceptance remain separate (#185). The source does not
create a resource, grant permission, configure a recipient or send.

This projection deliberately creates no issuer/writer grant. A genuine
upstream owner-approved issuer with its own independently verified
writer authority is a separate prerequisite; queue send permission
alone is not issuer authorization. Actual table/role/identity selection,
grant/deployment and issuer configuration are not performed or implied
by this source. If the issuer exposes another trustworthy lookup, use
the custom reader with no duplicate Table.

## Invitation privacy checks (#172)

Run the [callback tests](../../tests/Intelliman.Server.Tests/InvitationExecutionTests.Telemetry.cs)
with the [optional build profile](dependency-baseline.md). The tests use a
fictional recipient, group and guard. They check the Dapr response and
intercept the exported logs, traces and metrics in memory. Each signal must
contain evidence of the callback. The tests check for the fixture's phone
digits, link material, group address and credentials without printing
the captured data. They cover malformed input, acceptance and an uncertain
result after submission. Provider acceptance does not prove delivery or a join.

The client can finish reading a response before the host records its server
span. The tests wait for the callback context to finish before flushing
telemetry. Separate [execution tests](../../tests/Intelliman.Server.Tests/InvitationExecutionTests.cs)
hold the simulated provider reply open during a second delivery of the same
command. Caller cancellation and provider timeout both leave one reservation,
one submission and an `Unknown` audit result. A subsequent duplicate cannot
submit again. These checks use a fictional store and provider.

Keep the [standby queue](common-invitation-standby-model.md) disabled.
The active queue's 15-minute lifetime does not expire dead letters.
Before enabling invitations, obtain an independently approved policy for
who may inspect expired bodies, the maximum time they may remain, the
cleanup schedule and the evidence of removal. Keep phone numbers and
links out of diagnostics. The offline tests do not inspect the broker or
establish consent, retention or live delivery.

## Historical offline verification receipt (#172)

Exact source baseline [96a874c4](https://github.com/niobium-nz/intelliman/commit/96a874c400b8fa73bfa48b38a3edc82a1ec9564b)
(tree 115fdbd66bc400127e0bf7037bd12ed825badf94) and reviewed shared
[97a5384e](https://github.com/niobium-nz/Niobium/commit/97a5384e5ebee254d0b79418cc7a8bad0aa54234)
private-source assembly set (same exact shared custody as earlier
combined receipts). .NET SDK 10.0.405; optional Release and independent
default-off Release Server/test builds both zero warnings/errors.

Seven new tests passed against the actual Azure.Data.Tables SDK with a
fictional terminal HTTP transport (not a live Azure Table test). The
SDK performs exclusively the exact GET point path with selected fields
and its wire-format query, no operation can leave the fixture transport.
Re-read current, opted-out, expired, absent and re-granted rows; no
caching; reject fifteen malformed/wrong-identity/version/schema/ETag/
timestamp/flag rows; reject cross-scope before HTTP; preserve existing
future/negative-consent policy; propagate 403, 429, 503 and lost response.
Actual registration accepts explicit Table or one existing custom
reader without network; rejects missing/unknown/conflicting/nested or
cross-role selections; disabled mode registers no new reader.

Optional invitation suite 19/19 (7 new, 12 existing) passed; compiled
default-off Invitation/DirectHost regression suite 24/24 passed (no
failures or skips). No source changes to InvitationExecution, admission,
existing invitation tests, package locks/pins, public release or
deployed runtime. Actual verified source/issuer contract, table-reader
scope and controlled real TEST acceptance remain separate.
