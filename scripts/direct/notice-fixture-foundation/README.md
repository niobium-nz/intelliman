# Dedicated TEST synthetic notice fixture foundation

This is a separate, **inactive** fixture foundation for #178. It does not change the immutable historical four-create proof at 877519124673b841866806610d5dc0b76f76b5df or allow that fixture to run against this account. A separately reviewed new per-run model and fixture pin are needed. No runtime storage/account, provider, messages, worker, job start, production resources, secrets or RBAC writes are included here.

Exact resources in existing rg-intelliman-test / westus2:

- Storage account `intellimanfixturetest`: StorageV2, Standard_LRS, HTTPS required/TLS1.2 minimum, shared-key and public blob access off, OAuth default, dedicated to fictional isolated fixture tables. Name availability is checked; unavailable means stop, not choose a replacement.
- User-assigned identity `intelliman-notice-fixture-test`: no federated credentials.

The protected main-only GitHub Actions workflow **Dedicated TEST notice fixture foundation** offers preview, install, inspect, verify-grant. First preview must show exactly two creates, on stopped TEST with unchanged baseline. Install is separate, requires owner authorization and the protected TEST environment, repeats validation and what-if, refuses partial/adopt/update and any previous deployment when absent, and submits one incremental deployment. Inspect independently checks exact resources. Do not rerun an uncertain install; inspect and reconcile separately. Neither operation creates role assignments.

After exact installed receipt, a separate authorized administrator must create only one Storage Table Data Contributor grant (role ID 0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3) for the fixed fixture identity at this **isolated storage account**, not at runtime storage, RG or subscription. The separate verify-grant option checks exact visible account and fixture-principal assignments, recognizes one matching unconditioned role only, rejects additional direct or broader grants, and emits only aggregate counts. This is control-plane readback within the configured subscription, not proof of token propagation or global Entra effective permissions. No permissions are requested for the GitHub deployment principal to read or write actual table data; only exact existing control-plane authority. If a future job cannot attach this UAMI, stop and assess its exact assign permission separately.

No automatic deployment triggers. Keep foundation empty outside the bounded future nonce fixture runs; no data is created by foundation. Managed identity has no additional fee; storage transactions/data and future one-shot Consumption runtime are metered. No dedicated compute allocation.

Offline source tests: `cd scripts/ci && python3 -B -m unittest -q test_notice_fixture_foundation`. They simulate the provider and cannot prove actual Azure permission or name availability. Actual protected workflow must verify those. Never publish raw provider responses, keys, identity IDs, or table data.
