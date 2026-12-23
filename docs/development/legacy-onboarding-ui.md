# Existing-account management in the private onboarding UI (#171)

On the private TEST Sender page, **Linked in the existing runtime** shows
the historical account alias and its existing group aliases even when that
runtime is stopped. The page does not claim those are currently verified.
**Check groups** verifies an account through its original owning runtime.
The browser won't start the old runtime, re-pair its account, transfer its
credentials, read a message, or configure delivery.

The old owner must already be available in its dedicated, explicitly enabled
TEST catalog-only mode, with dispatch disabled. Use the private local console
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

This branch and its tests use fictional accounts. No deployment, session
start, account move, recipient change, message or production work is part of
the checkpoint.
