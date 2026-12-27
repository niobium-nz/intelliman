# Typed WhatsApp retained-history staging preflight (#21)

> **Historical record.** [Reconcile bounded Page and WhatsApp history](source-history-reconciliation.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

Baseline: [96a874c4](https://github.com/niobium-nz/intelliman/commit/96a874c400b8fa73bfa48b38a3edc82a1ec9564b)
(tree 115fdbd66bc400127e0bf7037bd12ed825badf94).
The existing normal TEST Edge staging checked global
`Relay:HistoryRecovery:WhatsAppEnabled`, durable source/outbox and normal
reader (not trial), but it could stage a reader without any selected
history-enabled source or with an old image carrying only the generic
durable-source label. The actual composition would then reject that
configuration/build at startup.

This source-only preflight uses the **same** already-private Edge
settings as runtime registration, no extra alias matrix or new setting.

- Read the actual configured WhatsApp routes and source catalog, with
  exact ordinal source keys (preserving original spelling) and
  case-insensitive configuration property names. Require the same one
  routed group per source and no duplicate group within an account.
- Read source-level `AccountAlias`, with existing watcher-level
  `AccountAlias` fallback only when a source does not provide one.
  Select the existing `Runtime:AccountAlias`, then the existing
  legacy alias; one actual source account can be inferred exactly as
  ReaderSources does. Never infer a different account in a multi-account
  reader or derive a physical fingerprint from an alias.
- Require the selected runtime's already configured
  `Runtime:AccountFingerprint` (64 lowercase hex). This validates
  metadata shape only, not actual linked identity; the typed provider
  still verifies the saved Working account before/after a retained read.
- Require at least one **selected account** source with
  `HistoryRecovery:Enabled=true` (explicit JSON boolean) and deliberate
  nondefault `WatchStartUtc` (ISO timestamp including explicit UTC
  `Z` or `+00:00` and optional fractional seconds). Do not use
  another account's source to authorize history or require its inactive
  history configuration to be valid in this pod. The existing runtime
  enforces bounded windows, identity, coverage, and current-time limits.
- When global opt-in is off, ordinary Direct/PROD does not gain any
  history requirement, fingerprint check or label check. Facebook-only
  and challenge-limited reader trial remain ineligible for WhatsApp
  history. Queue component/routing, source registration and runtime
  ownership are unchanged.

Only a successfully built image containing the matching optional
`INTELLIMAN_WAHA_HISTORY` compilation receives the additive
`nz.co.niobium.intelliman.whatsapp-retained-history=1` label.
The label condition is exactly the Directory.Build.props compile
condition (history opt-in **and** typed shared source/selected package
property). Ordinary images retain their current generic durable-source
label; that generic label is not typed retained-history evidence.
Normal opted-in TEST stage inspects both capabilities on the existing
exact pinned image, before any pod/container create. Missing/wrong new
label rejects history; no image pulling, tag switching, provider
operation or startup implied.

Verification: 47/47 existing/new mocked Edge staging tests, zero
failures, including current owner selection, exact mixed-case source
identity, valid legacy and single-owner fallback, missing and wrong
fingerprint/account/source/group/flag/watch date, other owner history
does not confer eligibility, old image denial and default ordinary
TEST/PROD unaffected. The static regression compares the exact XML
label condition with the compile symbol condition.

Actual SDK 10.0.405 MSBuild metadata evaluation (no restore/build/publish)
verified `DefineConstants` and `ContainerLabel` together across six
cases. Ordinary, history flag alone (no adapter), source adapter with
flag off, and package-property with flag off all exclude both symbol
and typed label. Source adapter plus flag and package-property plus flag
both include symbol and exactly one typed label with value 1; existing
generic durable-source label remains in every case. The package-property
case was an illustrative property-only evaluation, not a real published
version or package acceptance.

No real Podman invocation, source/account inspection, local auth-volume
read, history request, provider call, credential, package, image,
deployment, PROD change or new settings selected. The new code
prevents configuration/image mismatch prior to staging; actual
controlled history acceptance and published typed adapter still remain
separate from this proof.
