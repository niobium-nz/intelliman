# Transfer the original TEST destination

> **Historical record.** [Read an existing account from its original owner](legacy-owner-inventory.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

Tracking: [IM-110 (#16)](https://github.com/niobium-nz/intelliman/issues/16) and [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17). This transfer neither sends a message nor replaces a pairing. Keep destination addresses, credentials and the original selection out of GitHub and chat; only the verified address mapping belongs in the TEST environment secret.

The existing selection is a proof of an original choice, not a group address. The new opt-in TEST sender route accepts only the two selection envelopes from the signed-in operator. The loopback adapter reuses the existing linked session and reads only the approved inventory. It can't pair, send, or change membership. The private Mac helper keeps the original file and unsealed result off the operator page; it can store only the confirmed mapping in the GitHub TEST environment.

Verified locally with synthetic data: 274 Server tests, the selection and transfer Node tests, a zero-warning AppHost build, the pinned compiled transition template and mocked prepare/inspect/retire trials. The old supervisor bundle remained byte-for-byte identical.

The TEST workflow now has a separate prepare, management-only check and retirement. Preparation requires the exact checked release, starts only from the existing observer at zero and verifies the new mode at zero without loading the operator page. Retirement restores that observer without touching its configuration or files. Do not change the release pin during a live transfer window. The update waits up to six minutes through Azure's normal revision handoff and scale-down, using management reads only. If that final check does not pass, inspect the applied revision; do not repeat the update.

## If the page cannot verify the saved selection

Read the private application and supervisor logs for the fixed `TEST selection ... stopped at ...` label. The page distinguishes copied-input errors from the normal 400, 403 and 503 responses. The labels distinguish browser validation, linked inventory, the saved selection match and stable group readback. The logs and page do not contain any group addresses, submissions, approval bodies or credentials. Do not lower the origin check, change pairing, select another group or replay an uncertain release to get past a failure.

## Operator sequence
1. Verify the branch in GitHub-hosted CI, release the tested code and pin its digest. Run `prepare-selection-sender` in the existing TEST scope, then confirm zero again with `check-selection-sender`.
2. In the owner’s private operator window, run `node scripts/direct/selection-operator.cjs --store-test <original-file>` on the Mac. Keep the Mac helper and the signed-in Sender A page private. Transfer the request and responses between those tools only. Before confirming in the helper, check all members, two controlled administrators and Sender A posting rights on the phone. The helper writes only the original group’s mapping into the protected GitHub TEST environment. Do not use the original selection as permission to send anything.
3. Close the operator page, verify zero, and restore the old observer through `retire-selection-sender`. Verify the protected standby configuration separately before cutover. Live tests and PROD are not part of this procedure.
