# Optional TEST session notices (#24)

<a id="rule-notices"></a>

<!-- rule:notices -->
Enable notices explicitly for the owning WhatsApp runtime and approved recipient. Require verified account evidence before opening or resolving a session incident. Report unavailable metadata honestly. Keep maintenance reminders distinct from observed authentication failures. Preserve conditional incident and delivery records across retries. Treat provider acceptance, mailbox receipt and operator action separately. Keep credentials, addresses and message data private.
<!-- /rule -->

**Implementation**  [SessionNoticeHostedService.cs](../../src/Intelliman.Server/Recovery/SessionNoticeHostedService.cs), [SessionNotifications.cs](../../src/Intelliman.Core/Recovery/SessionNotifications.cs), [SessionNoticeDelivery.cs](../../src/Intelliman.Core/Recovery/SessionNoticeDelivery.cs)

**Checks**  [SessionNotificationsTests.cs](../../tests/Intelliman.Core.Tests/SessionNotificationsTests.cs), [SessionNoticeHostedTests.cs](../../tests/Intelliman.Server.Tests/SessionNoticeHostedTests.cs), [SessionNoticeEmailTests.cs](../../tests/Intelliman.Server.Tests/SessionNoticeEmailTests.cs), [SessionNoticeStorageTests.cs](../../tests/Intelliman.Server.Tests/SessionNoticeStorageTests.cs)

## Shared runtime and TEST deployment

The application admits an explicitly enabled owning Reader or durable Sender in TEST or PROD. [Reader observations](reader-notice-account-evidence.md) require verified metadata. The model below describes the TEST sender overlay only. See the [historical isolated receipt](../../scripts/direct/notice-hosted-fixture/actual-test-receipt.md) for what was exercised and the [withdrawn fixture proposal](../../scripts/direct/notice-hosted-reusable/README.md) for the retired design.

The session-notice model extends only the optional gated TEST Dispatcher
(Direct or mixed Queue). The ordinary #23, #26, gated non-notification
models and PROD stay unchanged. It uses the existing verified private
operator actor metadata and operator key from the gated projection.
Without an explicit private notice file there are no notice flags,
provider credentials or recipients; stopped remains the default.

The notice configuration is a separate private JSON document with exact
fields `environment` (TEST), `from` and `to` (one explicitly selected
mailbox each), and `resendApiKey` (existing authorized provider
credential). An optional `maintenance` object has `revision` (logical
alias), `anchorUtc` (UTC ISO timestamp) and `intervalDays` (1–365).
Maintenance is a configured reminder, not predicted session expiry.
The code does not choose a real sender, recipient, credential or cadence.
It stores these values only in the protected Dispatcher parameter input
and role-local secret references; the Edge/Preprocessor have no email
provider credentials or recipient fields.

Reader scope is derived from the *same* canonical Edge configuration:
each routed WhatsApp source has its configured source-level AccountAlias,
or a valid legacy watcher-level AccountAlias when no source alias was
set. The Dispatcher receives the logical account aliases and their
exact `1-<SourceId>` values, neither provider group IDs nor reader
fingerprints. A Facebook-only configuration adds no Reader scope or
Reader runtime flag. A selected isolated Edge runtime uses the existing
Runtime.AccountAlias selection (or the supported legacy/single-account
fallback), retaining the existing private Runtime.AccountFingerprint;
do not create another address, account alias, credential or fingerprint.
If the fingerprint was not already configured, the verified account
observation remains unavailable (not a guessed authentication state).
Actual authenticated Reader observations require the released matching
typed account-evidence adapter; older runtime builds truthfully remain
unavailable. Maintenance can still record its configured reminder.

The generated private Edge settings preserve routes, storage, Dapr,
watcher/runtime values and the existing role; they add only
Relay:SessionNotices, optional cadence, and existing operator tenant
and subject (not enabling dispatcher-only RecoveryControl). Reader
persists state in the existing TEST SessionRecoveryNotices table through
the existing scoped Edge storage writer grant; Dispatcher uses its
scoped writer grant on the same table. The state projection remains
SessionNoticeTestState.bicep; no new identity or access change here.
When multiple isolated runtimes exist, use the same canonical source
catalog but each runtime's existing private selection, not a separate
manually maintained scope list.

Generate separate TEST source models and compile with pinned Bicep:

```sh
python3 -B scripts/ci/session_notice_test_models.py materialize /private/notice-model
python3 -B scripts/ci/session_notice_test_models.py materialize /private/notice-mixed --mixed
bicep build /private/notice-model/CatalogSessionNoticeTest.bicep --stdout --no-restore > /private/notice-direct.json
bicep build /private/notice-mixed/CatalogSessionNoticePreprocessorDispatchTest.bicep --stdout --no-restore > /private/notice-mixed.json
python3 -B scripts/ci/session_notice_test_models.py check-compiled /private/notice-direct.json /private/gated-direct.json
python3 -B scripts/ci/session_notice_test_models.py check-compiled /private/notice-mixed.json /private/gated-mixed.json
```

Generate private parameters in standby (notice omitted):
```sh
python3 -B scripts/ci/session_notice_test_models.py parameters /private/catalog-binding.json /private/edge-settings.json --digest <verified-image-digest> --keys /private/existing-guard-operator-keys.json --output /private/notice-standby
```

For an explicitly consuming gated TEST deployment, the separate private
configuration projection can be prepared with `--enable-worker
--operator-metadata /private/verified-existing-operator.json
--private-notice /private/session-notice.json`. For mixed Queue add
`--private-profiles /private/profiles.json --provider-key-file
/private/provider-key.json`. This creates only private parameter files
(0600, directory 0700), the generated Edge settings and automatically
derived Edge references. Do not deploy these against a package without
the corresponding gated Dispatcher/Reader runtime acceptance. No new
provider call, message, email, account, worker start, gate change,
resource grant or deployment is performed by this tool.

Verification: seven new fictional tests plus twenty existing gated,
preprocessing and Direct projection tests passed. Both optional Bicep
models compiled without warnings using 0.49.2. The compiled-model
comparison verifies only the separate notice flags/protected references
and exact derived logical reader scope were added; all gated worker,
route, private role, Dapr/publisher, identity, mount, queue/cron and zero
standby settings are unchanged. Add these optional compile comparisons
and tests to the existing source CI when integrating.


### Current source-only target history projection

The single optional `--target-history` input in the gated TEST Dispatcher generator (including mixed and notice variants) now generates both C# and named-supervisor switches from the one consuming mode; no manual dual maintenance or Edge/provider/PROD change. See [the exact tested projection](target-history-test-projection.md). The earlier source-only no-template state above is superseded only for this explicit generated TEST option; actual matching published image and controlled acceptance are still required.

## Read-only TEST notice and recovery access

The [main CI inventory](../../.github/workflows/azure-test-feature.yml) checks
the ordinary TEST table assignments for IM-111 [#17](https://github.com/niobium-nz/intelliman/issues/17),
[#177](https://github.com/niobium-nz/intelliman/issues/177),
[#178](https://github.com/niobium-nz/intelliman/issues/178) and
[#185](https://github.com/niobium-nz/intelliman/issues/185).
The extra observation runs after the Direct inventory only when both the
successful main push verification and its protected inventory are on their
first attempt. Feature pushes continue to receive the Direct inventory alone.

| Existing table | Edge storage identity | Dispatcher identity |
| --- | --- | --- |
| [SessionRecoveryNotices](../../src/Intelliman.AppHost/SessionNoticeTestState.bicep) | Table Data Contributor | Table Data Contributor |
| [RecoveryControl](../../src/Intelliman.AppHost/RecoveryControlTestState.bicep) | Empty filtered assignment list | Table Data Contributor |

Find `noticeAndControlModel` in the inventory summary. Match the source,
CI and inventory run IDs and attempts with GitHub. A successful inventory
job alone does not establish the optional role model.

- `ExpectedDirectAssignmentsObserved` means the two normal managed
  identities, tables and all four filtered assignment lists matched. Each
  writer must have exactly one unconditional table-scoped direct grant.
- `Unconfirmed` means the observation was unavailable, incomplete or
  different. Never infer a missing role or add a grant from that result.

The [collector](../../scripts/ci/notice_access_inventory.py) makes at most
eight ARM GETs in a 60-second observation window after login and scope
verification. It discards late results. It reads no rows, invokes no
provider, and never initializes a recovery gate. Samples are independent.
Group-derived grants, deny assignments, effective workload access, runtime
observations and successful notification delivery remain unverified.

The [historical state deployments](reliability-test-state-preparation.md)
provide dated evidence. A current match still cannot establish partition
ownership or conditional cleanup. Keep fictional SDK tests separate from
deployed evidence. Do not run the historical empty-table fixture against
the normal TEST tables.
