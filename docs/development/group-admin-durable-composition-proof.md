# Group administration durable composition fixture (IM-122 / IM-123)

> **Historical record.** [Authorize group membership reads and changes](group-administration-operator.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

Scope: [#28](https://github.com/niobium-nz/intelliman/issues/28) and
[#29](https://github.com/niobium-nz/intelliman/issues/29). This is
an isolated source/fixture receipt, not live group acceptance.

Exact application baseline
[96a874c4](https://github.com/niobium-nz/intelliman/commit/96a874c400b8fa73bfa48b38a3edc82a1ec9564b)
(tree 115fdbd66bc400127e0bf7037bd12ed825badf94), and verified
shared source
[97a5384e](https://github.com/niobium-nz/Niobium/commit/97a5384e5ebee254d0b79418cc7a8bad0aa54234)
(tree d88e992e1f1c9898330d5f7f718196e9b58668cb). 126 tracked
files in the relevant shared WAHA/Dapr/ServiceBus/Abstractions/Helper
projects matched the previously built exact shared source, ignoring
checkout-only line-ending differences. SHA-256 of the verified shared
assemblies:

- WAHA: a9a6a9d03df4fbd5ee33a1238a677e9b689df600d4d8dd6600384f08757b552d
- Dapr: be984c6d8af421866bc36bdedea9c45519b71c380927fbfe47bbb8d81d7b4b8e
- ServiceBus: d7e070f3ad4534ffc7daf4dced140ba7b62b6c28b0e2253231e31608a25af764

The earlier tests separately exercised the private endpoint with
in-memory audit and the real Table SDK store against a fictional
transport. The new `GroupAdminDurableCompositionTests` combines actual
product role registration, private endpoint, authenticated configured
actor, exact catalog account-proof handler, existing shared typed admin
client, application execution and actual Azure.Data.Tables store.
Both terminal service transports are fictional and cannot call Azure
or WhatsApp. The fixture's Table transport persists the JSON row to an
ephemeral test-only file, simulating create-only/ETag replacement,
point-read and response-loss, so new host/DI/SDK/client instances reopen
durable state rather than sharing an application-memory audit object.
No actual app-local database is introduced. The file belongs only to
this fixture and is removed on completion.

Seven new cases cover partial per-participant outcomes and protected
owner, wrong actor/key/group and changed command/scope, actual selected
admin permission revoked between plan and reserve, lost provider reply,
committed final-write reply loss, committed claim reply loss and final
write lost before commit. The provider transport asserts the exact
durable Submitting claim already exists before its single fictional
mutation request. A fresh host remains unable to resubmit, with
provider/inventory counts unchanged on duplicate readback. The exact
ETag-conflict fixture installs a known result immediately before the
expiry replacement: readback preserves this winning result, not a
blind Unknown overwrite.

## Red and green

Before changing product code, all six initial fresh-host fixture cases
passed, confirming the previously split custody boundaries. Expiry
assertions on two loss cases then failed deterministically: after the
existing 30-second submission window and 10-second final-write budget,
a replayed command still returned Submitting/Eligible indefinitely; a
repointed group alias also returned the old status instead of conflict.
No additional provider request occurred. These were actual endpoint
responses on the prior exact source, not a hypothetical design defect.

The narrow fix checks the immutable full bound scope on duplicate
readback and uses the existing clock/submission deadline and existing
final-result budget. Before both budgets expire, Submitting remains
visible, allowing the original claimant to record its known outcome.
After both expire, the same authorized command can conditionally settle
only its outstanding Eligible targets to Recorded/Unknown. Protected,
already-completed and all known prior final outcomes are preserved.
An exact compare-and-replace conflict reads the winning row once; there
is no provider operation, resubmission, replay or automatic membership
claim. A changed actor, route revision, group identity or selected owner
scope cannot inspect/settle an old audit through the new binding.
If the final write was already committed before its response was lost,
its actual accepted/partial outcome is retained on restart. Unknown
is not success or verified membership. The old 30s/10s limits are
unchanged; no new manual wait or operator setting.

Verification: .NET SDK 10.0.405. Exact private-source graph restore and
Release Server/Core test builds both passed with zero warnings/errors;
15/15 GroupAdmin Server tests (7 new, 8 existing) and 7/7 existing
GroupAdministration Core tests passed, zero failures/skips. Both specific
red expiry paths became green; the additional simulated exact ETag race
passed. Shared source-only assemblies above, prior application pin,
package lock and provider contracts remain untouched in this commit.

This proves the application/SDK composition with a fictional persistent
service and a deterministic clock; it is not an actual Azure Table
integration run, WAHA provider call, real member/pending listing,
approval/removal or production release. Remaining acceptance: actual
released package and configured controlled TEST group/provider outcomes,
real durable Table/authorization readback and selected scoped rollout
per the issues. No real credentials, memberships, accounts, targets,
queues, cloud resources or published package were selected or changed.
