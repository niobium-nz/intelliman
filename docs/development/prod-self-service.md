# Operator preparation for independent monitor and sender (#17, #18)

<a id="rule-prod"></a>

<!-- rule:prod -->
Approve and verify the on-prem monitor and Azure WhatsApp sender independently. Keep their existing owning environment, selected role-specific image/account/configuration, protected native custody and actual acceptance separate. No shared deployment-config Blob, shared routing revision or coordinated startup. Preserve original historical evidence and old queued bindings; no recipient-policy redirect, live changes or new access without their separate exact scope.
<!-- /rule -->

Read the [independent monitor and sender design](independent-roles.md) and [owner guide](prod-owner-quickstart.md). The old combined operator configuration is obsolete for the plain independent MVP.

- The on-prem monitor's own provider/source configuration, local reader session, qualified image and publisher/media/storage identity are staged independently by the [monitor's existing native stager](edge-pod.md). It does not read a sender destination map, release, account or deployment-configuration transfer. Actual local native graph/identity and startup are separately verified within their authorized scope.
- The [independent sender projection](prepared-sender-standby.md) owns the sender's own approved account, recipient policy/current groups and explicit historic compatibility binding. It preserves the existing stopped-only model/identity and attachment access. It does not stage the monitor, depend on monitor settings or perform a cloud deployment; role-specific exact native installation and separate receiving-phone acceptance remain open.
- Existing [hosted operator access](hosted-operator-access.md), [operator window/stop](onboarding-operator-window.md), [release receipt](workflow-release-receipts.md) and [deployment inputs](deployment-inputs.md) remain applicable to their own scopes. The old shared private draft/Blob was not a required runtime prerequisite in the owner's design. Do not attempt old handoff recovery, resource creation, relay activation or new permissions based on an earlier receipt. No paid active-message-count alert until more customers.

The [previous low-level runbook](https://github.com/niobium-nz/intelliman/blob/b1aa3e3d6d398678cb5ea672539c39d1e8a6c631/docs/development/prod-self-service.md) remains an immutable historical source record. Its former combined configuration, sender-first and private Blob instructions are retired; historical evidence is not a new execution procedure or acceptance.
