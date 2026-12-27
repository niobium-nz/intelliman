# Group administration / session-notice test evidence

> **Historical record.** [Verify session incidents and email delivery](session-notice-test-projection.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

Exact application baseline: [6a05ad4](https://github.com/niobium-nz/intelliman/commit/6a05ad435c68068b1cf1e50e5bddfde38214a581).
Private framework source references used in this check:
[Niobium 91c778](https://github.com/niobium-nz/Niobium/commit/91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4)
and [Niobium.AI 1127d058](https://github.com/niobium-nz/Niobium.AI/commit/1127d058a2ec2ae6aaaf0dd4c73baacd58a98ea8).
No runtime code, package pins, deployment templates, or coverage thresholds changed.

- Real registered group administration endpoint: independent TEST role, owner
  identity/fingerprint and destination proof, minimum owner redundancy, rejected
  invalid host/forwarded/foreign group, explicit members/pending inventory,
  unauthorized/current permission loss, provider unavailable, invalid media/body
  types, conflicting durable command, actor/revision from trusted configuration.
  Typed WAHA provider calls are intercepted in process and use fictional IDs.
- Actual SessionNoticeHostedService and TableSessionNoticeStore with the Azure
  SDK intercepted in process: exact durable monitor creation, conditional
  monitor+notice batch, ETag/claim readback, accepted-result response loss without
  another handoff, unavailable provider not opening/closing incident, verified
  recovery, Reader durable maintenance notice without an email client, scoped
  Dispatcher retry of proven refusal and no retry after uncertain result.
  Cancellation while provider observation is blocked never proceeds to queue
  inspection or handoff. Tests also prove exact configured recipient,
  environment/role restrictions and supported session-state mapping.
  The SDK transport fixture refuses every host except a fictional invalid host,
  checks partition/read scopes and real SDK ETags; no actual service or email.

SDK 10.0.405, Release build, zero warnings/errors. Both targeted classes:
13/13 passed, including 8 new test methods (two admin, six session notice);
the same 13 passed under Coverlet 10.1.1. This is a source-only
private combined build, not a published package integration check.
The focused test coverage was compared by exact matching application module,
source file, class and line against the combined baseline report (9,119
matching lines, zero extra measured lines). It adds 129 previously uncovered
authored lines: 59 GroupAdminEndpoint, 60 SessionNoticeHostedService,
7 TableSessionNoticeStore, 2 GroupAdministration, 1 SessionNoticeDelivery.
Union with the baseline reaches 102/108 in GroupAdminEndpoint, 146/155 in
SessionNoticeHostedService, and 112/139 in TableSessionNoticeStore, from
43/108, 86/155, and 105/139 respectively. These are scoped incremental
coverage gains, not a full re-run or proof of the complete release gate.

Selective files: the two test classes and this evidence note. Re-run merged
Core/Server/AppHost coverage with all other reviewed changes and the unchanged
80% per-module / 90% combined quality gate. No provider messages, group
membership operations, real accounts/recipients, Azure calls, public publication,
or deployment took place.
