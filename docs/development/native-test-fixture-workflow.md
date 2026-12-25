# Reusable isolated native TEST fixture (#178)

**Run or inspect isolated native TEST fixture** is a purpose-named hosted
workflow. Its first scenario, `edge-handoff-storage`, uses the existing
dedicated private handoff Blob container and exact protected TEST identity,
not any original media, queue, saved account or runtime. It creates only
`test-fixtures/<workflow run>-1.json` containing a completely fictional
prepared Page + reader revision and synthetic logical routing references.
No real account, contact/group, provider, model, QR, or WhatsApp action.

For a normal run the path must be absent, then exactly one conditional Blob
creation is attempted, exact bytes independently read and validated with
the ordinary private projection contract, and in a finally block only that
verified fixture is deleted using its fresh ETag. A fresh absence readback
is required before the aggregate receipt is called complete. A foreign or
preexisting record is never overwritten/deleted; uncertain responses are
reconciled by readback, never retried blindly.

The same workflow has **inspect** and **reconcile** for an interrupted
originating run. Enter the exact terminal run ID (the output workflow link).
The controller derives its original source from authenticated GitHub run
metadata, proves repository/workflow/attempt/branch and compatible fixture
source, and independently verifies the expected synthetic body. Inspect
does not delete; reconcile deletes only that precise closed verified
fixture and independently verifies absence. Normal operation needs no
manual file, credentials, host or development checkout. No other resource,
provider or payload is affected.

Six fictional regressions prove the exact path and body, lost-create/delete
readback and cleanup, untouched foreign/preexisting records, exact terminal
fixture reconciliation and interruption handling. Actual hosted
[normal fixture 51766059915](https://github.com/niobium-nz/intelliman/actions/runs/51766059915)
created one synthetic two-profile Blob, reopened exact bytes and verified
conditional cleanup/final absence. The `interrupt-after-readback` mode
deliberately enters the same cleanup after a checked create and readback:
[51784250949](https://github.com/niobium-nz/intelliman/actions/runs/51784250949)
passed, with separate read-only terminal-run
[inspection 51784387550](https://github.com/niobium-nz/intelliman/actions/runs/51784387550)
also confirming absence. This is a controlled exception, not proof of an
uncontrolled runner kill. The earlier real queue/storage/AI synthetic
acceptance receipts remain distinct (not replaced by this no-provider
handoff fixture).


## Retained hosted session-notice fixture preview

**Verify isolated Intelliman fixture proof** now has an optional
`preview_native` flag on the manual `notice-hosted` scenario. Its ordinary
push/manual offline behavior is unchanged. The same workflow first reopens
the historically reviewed public fixture source, exact SDK and raw package
hashes, reruns its offline proof, compiles and verifies the exact four-create
model, and retains the model/hash receipt. Only first-attempt protected main
manual runs with the new flag use the existing TEST OIDC identity. The next
job reopens the same-run artifact, checks source, historical pin, package
count and compiled model bytes, reruns the exact model verifier, derives a
run-specific nonce without operator input, and runs Azure provider validation
and a full read-only what-if. Success allows exactly one new isolated Table,
one UAMI, one role scoped to that precise Table and one manual Consumption Job,
with no other changes. A different grant scope, existing target, missing
create, different source or nonfinal result is not an acceptance.

The preview does not submit any deployment, create a role, start a job or
contact a provider; it cannot replace the previously retained actual
[hosted notice receipt](../../scripts/direct/notice-hosted-fixture/actual-test-receipt.md).
The actual four-resource create/one-execution/verified-cleanup lifecycle and
closed-run reconciliation are a separate follow-on, not silently enabled by
the preview flag.
