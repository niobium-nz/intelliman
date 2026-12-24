# #172 synthetic runtime checkpoint

Exact pinned provider source verified: WAHA NOWEB 2026.11.1 commit 985aa2de9cadd2eb9320418b669da98ed69fba30, [groups controller](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/api/groups.controller.ts#L475-L499) GET existing invite code, separate revoke; [NOWEB](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/core/engines/noweb/session.noweb.core.ts#L2409-L2417) reads groupInviteCode without rotating. [Contact registration check](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/core/engines/noweb/session.noweb.core.ts#L1115-L1127) returns numberExists and chatId; participants/v2 includes current aliases. [Send text](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/core/engines/noweb/session.noweb.core.ts#L1140-L1161) supports ordinary private messaging, but no recipient-specific native invite was established. Existing sender guard remains unchanged.

Issue explicitly requires owner-enabled existing-link fallback for selected group, and independent consenting recipient evidence. No actual group, recipient, consent source or publisher identity selected. Therefore no actual provider implementation, HTTP sender, live subscription or Program mapping registered. Existing-link transport interface is fixture-only and rejects unmatched phone address, rotated link, missing permission or changed binding. Native mode remains rejected. No direct add, link rotate, autoapprove or free-form send. Adapter returns provider acceptance only, never handset delivery or membership.

Verified isolated actual .NET 10.0.405 build, 0 warnings/errors; 13 tests passed (7 preexisting admission, 5 execution/real Dapr mapped callback fixtures, 1 actual Azure Table transaction SDK fixture). One immutable request, exact Dapr pair/topic, private consent read before claim and recheck, two bounded preflight deferrals, same-partition audit+both quota counters atomic transaction, checked CAS, no retry after lost claim/send. Azure SDK test checks actual multipart conditional audit and both quota counters. Provider fixture uses fictional number/code, no actual provider or Azure calls. The new files are source-only. Integration must supply independent verified consent reader and owner-enabled existing-link transport before mapping the queue. Do not enable from generic test flags. No deployment or public package publication.

## Inert TEST resource projection

`InvitationTestState.bicep` compiles using pinned Bicep 0.49.2. Compiled model contains precisely an invitation-only queue with status Disabled in the existing TEST Basic namespace and a distinct InvitationAudits table. Neither the relay queues nor any role assignment, app, Dapr component or provider is changed. Queue TTL 15 minutes; delivery maximum three; dead-letter-on-expiration false. A message that exhausts delivery attempts can still enter DLQ; Service Bus DLQ does not honor TTL, so before any activation define an independently approved operator-only inspection/deletion policy and cadence for expired raw phone-bearing bodies (never publish their values). The exact verified publisher identity and consent source are needed before adding queue-scoped Sender, separate worker Receiver, and table Contributor. Do not deploy or activate the current source-only candidate. No actual Azure calls were made.

## Typed provider capability continuation (source-only)

The preceding fixture-only checkpoint has now been extended on a separate
source branch from [combined 8ebb2d22](https://github.com/niobium-nz/intelliman/commit/8ebb2d22b2b6440baece3669dac267427ef6a693)
using independently preserved shared source
[Niobium 8013d3db](https://github.com/niobium-nz/Niobium/commit/8013d3db6574e97dec962ee30269025b81e15b8c).
See [verified exact pinned NOWEB provider contract](https://github.com/niobium-nz/Niobium/blob/8013d3db6574e97dec962ee30269025b81e15b8c/docs/development/waha-existing-link-invitation.md).
No changes to the pending shared package release or history draft.

The actual shared typed WAHA adapter verifies pinned version, selected
Working named slot, account fingerprint, store-disabled/no-webhook config,
current group administrator and exact recipient membership evidence, contact
registration and existing link digest. The provider's store-disabled LID
lookup is unsupported: only a positive independently returned phone-JID
contact mapping and complete group participant PN inventory (or proven
membership) permit action. Unresolved LIDs are inconclusive, not guessed
non-membership. No broad contact or LID listing, direct group add,
native recipient-specific invitation, link rotation or membership approval.

ExistingLinkInvitation's previously fixture-only wire no longer accepts
raw contact addresses, invite codes or arbitrary message strings. The
new opt-in private-source ScopedExistingLinkWire obtains the existing
configured sender account and destination-group projection, compares
CatalogDispatchBindings.BindingDigest to the frozen audit, and checks
policy producer and exact command HMAC commitment. The initial create-only
audit gets exact point-read ETag before provider preflight. Both Ready
preflight and Submitting operation require unchanged durable row and
independent consent point-read; the typed provider confirms fresh
provider state again after the affirmative claim, and calls back to C#
for exact ETag, state, expiry and consent check immediately before its
single fixed private send. This preserves the coordinator's affirmative
winning reservation as submission authority. A previously Submitting
row cannot grant new authority. A changed row or revoked/expired consent
after the claim prevents the POST. The app receives only sanitized
eligibility/receipt information, never raw provider link/contact fields.
There is no automatic retry after possible acceptance; an unexpected LID
receipt is unknown. Provider acceptance does not establish delivery,
link use or membership.

The optional build property NiobiumWahaInvitation=true with exact private
NiobiumReliabilitySourceRoot enables compilation of the concrete app wire,
not DI/host registration, consumer startup, queue authorization or a
deployment. Default remains inert. The existing normal sender guard
denies individual sends and owns the raw provider credential. Do not give
its vendor key to the application or add generic private messaging paths.
The next runtime integration needs a dedicated owning invitation
role-local typed operation (or independently reviewed isolated runtime)
which reuses the exact saved account and existing exclusive mount
ownership. It must expose only verified existing-link invitation
eligibility/one-command submission, not arbitrary vendor URLs, and cannot
concurrently open the existing sender auth share in another process.
A same-account worker would need to share the current single owning
runtime safely rather than duplicate its session; alternatively choose a
verified distinct invitation runtime/account explicitly. No production or
TEST provider operation was executed. Real independent consent source,
authorized queue publisher and operator-selected group/link digest are
still prerequisites, and the earlier DLQ retention requirement remains.

Verification: private SDK 10.0.405 Release build 0 warnings/errors;
nine Intelliman invitation Server tests passed, including actual shared
typed HTTP fixture through the real InvitationExecution coordinator,
durable reservation and independent consent checks, one exact typed
provider action, revoked consent after claim, changed audit ETag during
provider preflight, changed link, non-admin, already-member, unresolved
LID, wrong binding, lost provider response, lost reservation, duplicate
queue envelope and real Azure SDK conditional quota/audit transaction
fixture. Four new shared HTTP fixtures + ten existing WAHA receipt/admin
regressions (14/14) passed in the isolated provider proof project.
No actual provider/queue/Azure request, account, group, contact, send,
public package or deployment. Selectively merge only typed contract,
scoped app wire, optional compile flag, tests and handoff; preserve other
combined work. No generated package locks, local proof projects or
private DLLs are in the remote branch.
