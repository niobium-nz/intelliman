# Existing-account management in the private onboarding UI (#171)

> **Supporting reference.** [Read an existing account from its original owner](legacy-owner-inventory.md).

On the private TEST Sender page, **Linked in the existing runtime** shows
the historical account alias and its existing group aliases even when that
runtime is stopped. The page does not claim those are currently verified.
**Check groups** verifies an account through its original owning runtime.
The browser won't start the old runtime, re-pair its account, transfer its
credentials, read a message, or configure delivery.

The old owner must already be available in its dedicated, explicitly enabled
TEST catalog-only mode, with dispatch disabled. The existing wrapper remains historical TEST-only, even though the common [existing-owner source admission](legacy-owner-inventory.md) validates explicit configuration and account custody in either hosted label. Use the private local console
with `scripts/direct/onboarding_test_proxy.py --with-existing-sender`. By
default the proxy does not connect to the old runtime. It authorizes the
request against the new TEST Sender catalog, checks the exact historical
alias, then delegates only that alias's group-list or alias-save operation to
the old owner's local console. The old operator credential stays inside that
owner. Without access to the original owner, previous aliases stay visible
but group edits and route reference generation are unavailable.

Choose an eligible group, enter its new alias, and select **Save receiving
alias**. The original owner's write verifies fresh group access and reopens
the saved binding; the UI then reloads it. **Show route reference** rechecks
current access before displaying only its account and group alias. It does
not publish a route. This UI preserves the installed alias and cannot
overwrite an existing one.

Keep the normal Direct worker guard identical to its reviewed capture.
The catalog-only variant is built from the existing guard plus
[`legacy-catalog-guard.patch`](../../scripts/direct/legacy-catalog-guard.patch)
in isolated staging. [Hosted verification](../../scripts/ci/verify_legacy_catalog_guard.sh)
applies and exercises the variant in disposable scratch, never on the
worker source or any deployment. It leaves the known standby template, normal
worker, pairing and production guard byte for byte unchanged.

This branch and its tests use fictional accounts. No deployment, session
start, account move, recipient change, message or production work is part of
the checkpoint.
