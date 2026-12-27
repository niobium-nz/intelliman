# First-wave ordinary release readiness (source-only)

> **Historical record.** [Publish a checked image and prepare its immutable pin](workflow-release-receipts.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

Exact combined code `eee484a8aff87c425fb7e42f1ac492a700f3acc0`,
tree `57247f1f0abe69f6bd49f5ff49b3c98bcc5ab93c`. The one final test-only
explicit initializer corrects a genuine warning-as-error (CS0649) in
the feature-off build observed on `d7835f9`; raw remote test fixture
blob `b3175c49f78131b5964462f86999e37edeffe77b` independently matched.
No product differences between these two trees. Independent ordinary
package-only rehearsals both used this exact corrected source, with
fresh isolated graphs and local lock rechecks, seven Release projects,
0 warnings/errors, no failures/skips, no shared-source references,
no AI/history/invitation compile switches. Actual evaluated Server
defines include the current typed WAHA administration/receipt support
only; typed retained-history image label absent.

| ordinary Waha candidate | Core | Server | AppHost | Authored lines | Coverage |
|---|---:|---:|---:|---:|---:|
| First wave 5.0.121 | 154 | 516 | 56 | 8,888 / 9,822 | 90.49% |
| Successor 5.0.122 | 154 | 516 | 56 | 8,890 / 9,822 | 90.51% |

Both pass the **unchanged** Coverlet 10.1.1 official authored gate (90%
combined, each of four modules >=80%). First-wave module details:
AppHost 472/476, Contracts 355/362, Core 3023/3307, Server 5038/5677.
Candidate exact four-package raw hashes from shared source `91c778f1`:
- Niobium.Messaging.Dapr 5.0.121:
  `6db33b8170484d151d3710e1f6d810ef940357ed9d56d37c8d44b4b9480b2d52`
- Niobium.Messaging.ServiceBus 5.0.121:
  `e0165c47decd037edd98487898d114d8dd30ac2f6964df4fda34b32733e49c85`
- Niobium.Platform.ServiceBus 5.0.121:
  `2da6226293db1dd9c4c2561b9ee68cc5c46100583d926655a2eb966eaf219b58`
- Niobium.WhatsApp.Waha 5.0.121:
  `fe79235c772ef2e13fb9f1240541a688ccaf50ae0cc4d41ae01fbba91a4ad93a`

Platform.ServiceBus is a verified reverse-dependency release item; the
application does **not** consume it and should not add an unnecessary
dependency. The ordinary application used the other three candidate
versions as package entries, not project references. These local raw
files are unsigned release rehearsal only; their versions/bytes are
not the actual public signed output.

## Optional features retain a separate release path

The fully integrated optional source `d7835f9bd1fc669647eaead69268c628989a3a0b`
passed 751/751 (156 Core +539 Server +56 AppHost) and **9,407/10,366 =
90.75%** combined authored gate, all modules >=80%, all seven builds 0/0.
It used the exact five candidate local package entries recorded in the
combined handoff. The only successor product difference is none;
`eee484a8` corrected one fictional test initializer. The exact
corrected optional invitation/consent class retest passed 22/22, 0/0
Release build. Full Python 728/728 and Node 58/58 tests passed on d783;
script/model bytes unchanged by that one-line test correction.

This answers the first-wave question: **ordinary integration can
proceed immediately after the four actual approved adapters publish,
without waiting for the optional Waha successor or separate AI
libraries.** Ordinary runtime options still default off; some later
feature source is present but compiled out or explicitly inactive.
Do not enable history, invitation or actual AI features from this
first-wave ordinary build. Legacy released Waha 5.0.104 cannot compile
the new required receipt interface.

## After the exact pending publication authorization

Do not treat this rehearsal as release authorization. The pending
selection concerns only [Niobium PR #23](https://github.com/niobium-nz/Niobium/pull/23)
exact head `91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4` and the existing
[verified 255-test four-package detector/dry run](https://github.com/niobium-nz/Niobium/actions/runs/51609197678).
The observed PR remains draft/open, mergeable, main
`0faf0b83fa3bdb4c96c41d90143189fc93875cd3`; no assumption that the
owner selected publication. When approved:

1. Verify exact current base/head, actual native checks and permitted
   merge workflow; publish only the four detected packages through the
   existing designated release pipeline. Confirm actual signed public
   versions, package provenance/component scope, release and native
   run result; never substitute the unsigned rehearsal bytes.
2. On the current Intelliman source, verify latest main ancestry and
   actual public package graph. Set the established
   `NiobiumWahaAdminPackageVersion` to the actual published receipt/admin
   package by default for the ordinary release, and pin actual
   Dapr/ServiceBus versions in the consuming project. Keep
   `NiobiumWahaHistory`, `NiobiumWahaInvitation`, AI package/source
   props unset/default off; no local candidate feeds, artifacts,
   source roots or manually supplied locks. Keep deterministic
   typed labels and no default new deployment options. Regenerate
   normal consuming lock files from actual public sources with audit,
   then verify locked Release, full tests/unchanged coverage and
   actual normal hosted checks. Only after verified changes, normal
   merge/fast-forward or direct push to main as the owner's current
   GitHub workflow permits. Main's publication remains separately
   controlled; source integration does not enable an app or send.
3. The follow-on exact Waha adapter for typed retained history, Reader
   session evidence and existing-link invitations is separate from the
   above publication. The AI library-only release is also separate
   (do not trigger unrelated application/production workflows).
   Verify actual signed versions and optional compile/image capability
   only when these distinct package release scopes are authorized.
4. The single named TEST target-history opt-in, independently
   authorized consent reader, role-scoped session notices,
   Preprocessor/dispatcher and final TEST/PROD runtime selection
   retain existing independent acceptance boundaries. No actual
   account, source, destination, contact, provider model, recipient
   or message is selected by any package/source release.

All exact publication, default graph and operation constraints are
documented to reduce repeated manual maintenance. No public package,
image, deployment, recipient, source/account data or production
activity was performed by these rehearsals.
