# Existing WhatsApp joins in the onboarding console (#171)

> **Historical record.** [Read an existing account from its original owner](legacy-owner-inventory.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

This branch is a checkpoint. The pure projection only accepts exact environment
and owning role, historical verification time and operator-facing aliases; it
does not fetch providers, carry session material or prove current access.

The existing `default` Edge and Dispatcher links remain with their existing,
independently owned runtimes. Do not move or mount those credentials in the new
onboarding host, restart one from a catalog list, or offer QR/cancel against it.
The isolated TEST Sender catalog already exists. Bring-up of its separate UI is
on the TEST host branch, not part of this change.

Next, add an explicit metadata export from each owning TEST operator. Bind it to
the currently authorized runtime and the existing logical configuration. Do not
read messages or populate a fake status if the existing owner is stopped.
Transfer only the verified timestamp, role, environment and logical names;
preserve configured group alias spelling. A last-known link or logical draft
cannot authorize selection or route activation. A later fresh group check must
come from the original runtime, not from an account with the same display name.
