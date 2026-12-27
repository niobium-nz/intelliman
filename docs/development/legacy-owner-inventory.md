# Legacy owner inventory checkpoint (#171)

<a id="rule-legacy"></a>

<!-- rule:legacy -->
Use the original account owner and its explicit catalog-only profile with dispatch disabled. Keep saved aliases distinct from freshly verified group access. Delegate only the selected account's permitted operations and revalidate access before saving. Keep the legacy TEST wrapper within its historical scope. Never start a sender, transfer credentials or pair again to fill a missing inventory entry.
<!-- /rule -->

**Implementation**  [LegacySenderCatalogScope.cs](../../src/Intelliman.Server/Onboarding/LegacySenderCatalogScope.cs), [LegacySenderCatalogInventory.cs](../../src/Intelliman.Server/Onboarding/LegacySenderCatalogInventory.cs), [LegacyGroupManager.cs](../../src/Intelliman.Server/Onboarding/LegacyGroupManager.cs)

**Checks**  [LegacySenderCatalogScopeTests.cs](../../tests/Intelliman.Server.Tests/LegacySenderCatalogScopeTests.cs), [LegacySenderCatalogInventoryTests.cs](../../tests/Intelliman.Server.Tests/LegacySenderCatalogInventoryTests.cs), [LegacyGroupManagerTests.cs](../../tests/Intelliman.Server.Tests/LegacyGroupManagerTests.cs), [verify_legacy_catalog_guard.sh](../../scripts/ci/verify_legacy_catalog_guard.sh)

The existing Sender guard can answer one exact local, authenticated metadata
request when explicitly enabled in its isolated historical catalog-only operator mode and already owning a
running session. It never starts a session for this read and doesn't expose it
in worker or bootstrap mode. The request verifies the same account before and
after the bounded group/count read. The companion Server client reuses the
normal group eligibility filters; contact and group addresses remain inside
the owning runtime.

When the original private operator explicitly enables it, the authenticated
local endpoints under `/operator/whatsapp/{alias}/legacy-catalog/groups` can list
eligible groups and save an alias to the configured owning sender catalog after a fresh
group and account check and durable readback. The original configured aliases
cannot be overwritten. No QR, login transfer, route enablement, queue operation,
or test post is part of this path.

## Common configured source admission (#182/#183)

An equivalent hosted compatibility profile now qualifies solely through explicit
same-environment configuration: the existing `WhatsApp:LegacyCatalog:Enabled`
opt-in (never a consuming or ordinary recovery worker) and `Environment`,
`OwningAppName`, `ClientId`, and `TableEndpoint` beneath that section.
The actual native app and selected managed identity must match, the canonical
application-state Table endpoint must be identical, and the existing configured
sender alias and catalog account fingerprint must be valid. A verified owned
inventory must match that exact account fingerprint before it can supply
groups or allow an alias operation. Fresh account proof precedes any catalog or
alias collision read; the exact historical and ordinary normalized alias must
have no ordinary AccountBinding. Even a matching identity in a distinct ordinary
named session is not evidence of the original legacy owner. A present row or
changed/ambiguous point read refuses; no account row is created, adopted or
migrated. Recheck before and after the existing create-if-absent and readback.
The future protected deployment must preserve the original alias reservation in
ordinary onboarding; separate Table partitions do not provide an atomic cross-host
lock. The legacy group endpoints retain the exact private loopback authority and
existing bearer; no change to normal status/QR. An enabled but incompatible
legacy profile refuses before another role can silently shadow it.
The same persisted role partition naming
preserves existing TEST custody; the label selects only the configured catalog
partition, never a different storage endpoint or runtime provider.

The existing historical TEST console wrapper remains separately scoped to its
already-authorized original owner. No new wrapper, grant, deployment, session
transfer, actual account lookup or group action is implied. Older source-only
profiles without the exact explicit binding refuse; any future upgrade of an
existing historical installation requires verified existing configuration, not
a substitute identity/account or changed storage.

This branch is **source-only**. No old app or credential mount was updated, no
account started, and no sends. Wiring the console's legacy account action to
the known owning operator is separate; the current historical view is not
proof of current access. Do not copy or remount the existing authentication
volume in the new standalone operator.
