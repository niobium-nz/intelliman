# IM-111 TEST Edge federation handoff, 22 December 2026 NZDT

This is an operational checkpoint for [#17](https://github.com/niobium-nz/intelliman/issues/17) and the [MVP goal](https://github.com/niobium-nz/intelliman/issues/2). The branch does not deploy anything and does not need merging to continue. No implementation code changed in this checkpoint.

## Completed

- Pinned reviewed source: `c1d106ead6937b2c3c7c7a37edbc10893c77451e` ([#169](https://github.com/niobium-nz/intelliman/pull/169)). The compiled AppHost federation template matched the SHA-256 pinned by the source.
- Anonymous HTTPS returned all four expected issuer documents, byte-for-byte against the public pins. The two separate role keys passed the documented offline sign-and-verify check. No assertion was sent to a provider in that check.
- Azure had zero existing Edge bindings and no initial deployment record. Azure Provider what-if reported zero changes at defaults and exactly two creates when enabled. The two TEST Edge credentials were submitted once at 11:02 NZDT, for storage and publishing only.
- The installer verified Azure deployment history `Succeeded` and read both resources back. A separate CLI check independently matched each intended issuer, subject and token audience. TEST Dispatcher still has no external binding.
- Scoped queue and storage access remained as expected. No role assignments changed during this step; existing human grants were preserved. Both PoC consumers and the resolver stayed stopped or at zero, and both queues stayed empty. No worker, live messages, or PROD changes.

- Prepared the next verification without running it: the pinned .NET 10.0.405 restore was locked and the standalone `Intelliman.EdgeStorageCheck.dll` rebuilt with warnings as errors (0 warnings, 0 errors); SHA-256 `266623f3c6e351d939b14bea91f2f6f45732cb11f86063c128d2b4c825a1a02f`. The pinned release image is visible in the operator Mac cache. No container started and no workload exchange was attempted.

## Resume without reinstalling

1. Keep the operator's original private local inputs and preview/submission receipts. The [first installation runbook](../development/deployment-inputs.md#install-the-first-test-edge-trust-pair) explains how to inspect them. **Do not rerun install** for this pair; it already succeeded.
2. GitHub protected environment `test` still needs its `EDGE_FEDERATION` setting from the same exact binding pair. Configure only TEST, without copying any signing key or assertion, and run the protected management-only `inspect-direct-access` workflow. No application activation is involved.
3. Follow the [two stopped-workload sign-in checks](../development/edge-pod.md#check-test-edge-sign-in-on-the-operator-mac) using the approved local issuer and pinned tools. Exchange, renewal, resource access, and live WhatsApp/Facebook trials each need their own evidence. Do not infer a successful sign-in or delivery from installation alone.
4. Keep [#17](https://github.com/niobium-nz/intelliman/issues/17) and dependent live acceptance items open. No MVP issue closed or changed acceptance count in this step.

Private subjects, identities, key material, assertions, raw Azure responses, and signing/projection files are deliberately not committed.
