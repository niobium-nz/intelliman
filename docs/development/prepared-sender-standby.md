# Prepare the Azure WhatsApp sender independently

<a id="rule-standby"></a>

<!-- rule:standby -->
Prepare only the sender's approved account, recipient policy, existing queue/media scope and qualified image. The independent stopped-model projection does not read the monitor's settings, shared private revision or deployment Blob. No worker start or delivery is qualified by this source projection. Keep exact old binding and unresolved-work policy custody; actual native preview/install/readback remain separately scoped.
<!-- /rule -->

See the [independent monitor and sender design](independent-roles.md). The [sender-only policy projection](../../scripts/ci/independent_sender_policy.py) is offline source: it takes the owning sender's existing private catalog binding, its own approved source-to-receiving-alias policy, optional *explicit* retained historical version/account/group mapping, selected image digest and already authorized runtime-key input. It derives the existing stopped one-app ARM model with role-local configuration only. No private combined draft access, Azure read or mutation, monitor installation, account wake or send is performed. The compiled model comparison is part of the offline source qualification. The actual role-specific native stopped preparation and verified activation remain separate [#17](https://github.com/niobium-nz/intelliman/issues/17) / [#18](https://github.com/niobium-nz/intelliman/issues/18) / [#175](https://github.com/niobium-nz/intelliman/issues/175) acceptance gates.

The [prior combined sender-standby document](https://github.com/niobium-nz/intelliman/blob/b1aa3e3d6d398678cb5ea672539c39d1e8a6c631/docs/development/prepared-sender-standby.md) and [its workflow source](https://github.com/niobium-nz/intelliman/blob/b1aa3e3d6d398678cb5ea672539c39d1e8a6c631/.github/workflows/prepared-sender-standby.yml) remain immutable historical evidence; the old live workflow entry is retired, not a substitute procedure. Original receipts and failed operations are unchanged. No deployment Blob or new resource/grant is required by the new model.
