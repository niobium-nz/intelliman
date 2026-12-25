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

Four fictional regressions prove the exact path and body, lost-create/delete
readback and cleanup, untouched foreign/preexisting records, and exact
terminal fixture reconciliation. Actual isolated Azure Blob acceptance
follows the newly compiled private TEST container/role installation; no
real fixture has been created by the source commit alone. The earlier real
queue/storage/AI synthetic acceptance receipts remain distinct (not replaced
by this no-provider handoff fixture).
