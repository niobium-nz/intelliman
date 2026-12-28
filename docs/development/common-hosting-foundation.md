# Common unbound private hosting foundation

> **Supporting reference.** [Compare TEST and PROD under the common model](environment-parity-audit.md).

The historical `ProdHosting.bicep` and its exact protected release/ARM
receipts remain immutable evidence of the originally installed prerequisites.
The older synthetic TEST fixture is not a product hosting descriptor. A new
common AppHost export mode, `--include-hosting-foundation`, emits the same
unbound typed Bicep in either supported owning label; the label only appears
in the export manifest. The caller supplies explicit owning resource names
and region, not an environment-derived product variant. The existing
protected installation path is unchanged.

The model contains exactly a Consumption managed environment, Dispatcher
managed identity, dedicated sender Files account and share, and registration
of that same share. All five resource conditions are false by default; there
is no app, queue, role grant, federation, network policy change to application
storage, or provider/account configuration. The conditional ARM reference to
the newly defined dedicated Files account key remains inside its mount only;
there are no outputs or credentials in operator inputs or receipts. This does
not confer access to an actual storage account.

Hosted CI exports and compiles both owning labels with the same pinned
compiler, compares the entire normalized unbound ARM model (only the
compiler-derived template hash is omitted), and compiles two distinct
fictional, inert parameter bindings. No ARM request, deployment, grant,
account, worker, provider, route or message is made. Before replacing any
historical protected installer, separately qualify the actual existing
resources/identity and exact native read-only plan and approvals. Exporting
this model is not authorization to install or mutate anything.

## Common onboarding catalog

The adjacent source-only AppHost mode `--include-onboarding-catalog` emits one
byte-identical unbound model for either owning scope. Protected deployment
configuration supplies the existing application storage account, existing
onboarding identity, resource-group name/location and explicit reader/sender
workload; the hosted environment label is only manifest custody metadata.
There is no actual resource selection in this export.

Both resources default to disabled. Applying the model with provision enabled
would create/configure the one existing role's catalog table and exact Table
Data Contributor assignment scoped solely to that table. The historical
catalog table name, grant identity formula and principal type are preserved;
there are no applications, account links, queue settings, or output secrets.
Actual deployment requires separate protected ownership/identity-continuity,
resource and exact what-if checks, and explicit authorization. A resource-group
name check alone does not prove the existing principal, role, or account
identity. A future protected migration must use Incremental mode only and
refuse any owning resource-group, location or identity mismatch rather than
accept an empty conditional result. Require the exact intended table and its
one table-only assignment, refuse any unexpected delete/write or broader
scope, and never use provision=false to undo a deployed table or grant.
Conditional resources are not a stop/deprovision action; Complete mode is
not admitted. The historical TEST/PROD catalog templates and their current scoped
installers remain unchanged until covered by a verified migration. This is
not an execution instruction for an operator.

Both ordinary and optional CI compile both exports with the pinned compiler, verifies their
complete normalized templates including default-off condition, exact role and
scope, and binds four fictional combinations (each workload in each owning
label). No ARM deployment or data-plane access is required for source
qualification; actual environment parity and deployed acceptance remain
separate proof.

## Dedicated Edge issuer metadata

For [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) and
[environment parity (#185)](https://github.com/niobium-nz/intelliman/issues/185),
the standalone AppHost export `--include-edge-issuer` emits one
[unbound storage model](../../src/Intelliman.AppHost/EdgeIssuer.bicep) for
both TEST and PROD. It covers only the optional self-managed issuer’s public
discovery documents. The existing [TEST](edge-pod.md#optional-local-test-issuer)
and [PROD](prod-self-service.md) templates and installation paths remain
unchanged.

Both resources default to disabled. The owning configuration supplies the
full resource group ID, its location and the issuer namespace. The namespace
preserves the existing account name formula, purpose tag and container path.
The model accepts no arbitrary storage account name. The dedicated account
requires HTTPS and disables shared key access. The container permits
anonymous reads of known public documents only. The export creates no keys,
documents, federation bindings, permissions or workloads.

Both CI distributions export and compile the same template for each scope.
The [offline check](../../scripts/ci/check_common_edge_issuer.py) compares
the complete compiled contract, ignoring only the derived compiler hash,
and binds two distinct fictional resource groups with provisioning off.
These checks do not establish deployed parity, issuer ownership or private
Edge recipient identity.

Any future deployment requires separate authorization and independent
verification of the protected environment, subscription, resource group,
location, issuer namespace and exclusive administrative control. Reject
any mismatch, even an empty conditional plan. Require an Incremental preview
with exactly two creates for a fresh dedicated account and its container.
Never repurpose an existing account or make application data public. An
existing issuer requires separate inventory and continuity evidence.
Complete mode and conditional deprovisioning are outside this model.
Publishing discovery documents and establishing trust remain separate
decisions.


### Historical migration compatibility (source evidence only)

The current common model adds a paired offline compatibility comparison
against both unchanged historical `TestIssuer.bicep` and `ProdIssuer.bicep`.
Both ordinary and optional CI compile those fixed sources with the same
checksum-pinned compiler used for the common exports. The exact historical
compiled model is compared to a restrictive projection of the reviewed
common contract: only the legacy owning resource-group admission, fixed
historical location, stage-derived account/container and purpose tag
expressions may differ. All resource kinds, condition references, API
versions, SKU, HTTPS/TLS and shared-key/cross-tenant/public-read policy,
dependency, default-off provisioning, compiler and absence of extra
resources/outputs remain exact. In particular this does not permit an
anonymous listing policy, an application-data container or an extra role.

The comparison does not evaluate ARM expressions or prove a resource's
ownership, actual deployment or uninterrupted issuer custody. It verifies
source compatibility and rejects wrong-stage/changed naming, scope,
properties, compiler or resource graph. The historical templates and
operating paths are not modified. A future reviewed deployment must
independently verify the exact environment and existing resource
ownership before any authorized create-only preview. This model comparison
publishes no public document, creates no trust, key or grant, calls no
provider, and neither stages nor deploys an actual configured Edge host.
The existing path-triggered native Edge CI may separately stage disposable
network-disabled fixture pods on GitHub-hosted runners. That rehearsal
is not target-host staging, current installed state or live acceptance.

## Notice and recovery control state

For [IM-111](https://github.com/niobium-nz/intelliman/issues/17) and
[environment parity #185](https://github.com/niobium-nz/intelliman/issues/185),
the standalone AppHost option `--include-notice-control-state` exports
[one unbound template](../../src/Intelliman.AppHost/NoticeControlState.bicep).
Use a separate empty export directory for each owning label. To bind either
model, supply the owning resource group ID and location,
existing application storage account, Edge storage identity and Dispatcher
identity. The model checks the group ID and location and requires distinct
identity names, ignoring case. Each switch defaults to false.

| Switch | Table | Table Data Contributor on that table |
| --- | --- | --- |
| `provisionNotices` | `SessionRecoveryNotices` | Edge storage and Dispatcher |
| `provisionControl` | `RecoveryControl` | Dispatcher only |

Both CI profiles run the [offline comparison](../../scripts/ci/check_common_notice_control.py).
They compile byte-identical TEST and PROD exports with the pinned compiler,
compare the complete [compiled contract](../../scripts/ci/notice-control-state-compiled-contract.json)
apart from its derived template hash, and bind distinct fictional inputs
with both switches off. The comparison recompiles both unchanged
[historical TEST preparations](reliability-test-state-preparation.md),
checks their recorded hashes and verifies the same table names, assignment
ID formulas, principal references, dependencies and table scopes after substituting
the historical names. The [role matrix tests](../../scripts/ci/test_common_notice_control.py)
also check agreement with the normal TEST inventory.

These checks do not evaluate ARM expressions, verify existing ownership or
permissions, or qualify deployment. A future installation requires separate
authorization, verification of the actual group, storage and principals, and
an Incremental preview limited to the selected table and its exact grants.
Reject a mismatched or unexpectedly empty plan. Never use Complete mode or
interpret a false condition as deprovisioning. The export creates no resources,
starts no workload, initializes no gate and sends no notice.

## Publication, replay, history and dashboard state (IM-111, #185)

Use `--include-recovery-state` as the only capability in an AppHost Azure
model export. Give each environment its own empty output directory.
The [common template](../../src/Intelliman.AppHost/RecoveryState.bicep)
leaves the owning resource group ID and location, storage account,
Service Bus namespace and the two identity names unbound. All four switches
default to false. Every capability also requires the specified group and
location and distinct Edge and Dispatcher identity names.

| Switch | Tables defined by this capability | Assignments when enabled |
| --- | --- | --- |
| `provisionPublication` | `PublicationIntents`, `TargetDeliveries` | Edge storage and Dispatcher can write intents. Dispatcher alone can write targets and send to the existing `dispatchpostcommand` queue. |
| `provisionReplay` | `OperatorReplayExecutions` | Dispatcher can write replay records. |
| `provisionHistory` | `SourceHistoryCoverage`, `SourceHistoryWatermarks` | Edge storage can write both history tables. |
| `provisionDashboard` | None | Dispatcher receives read access to the existing `SourceObservations` and `FacebookPollProgress` tables. |

Each write assignment is Storage Table Data Contributor on the named
table. Dashboard uses Storage Table Data Reader on each table. The
recovery publisher uses Azure Service Bus Data Sender on one queue.

Both build profiles compile the TEST and PROD exports and run the
[offline check](../../scripts/ci/check_common_reliability_state.py). It
compares the [compiled model](../../scripts/ci/reliability-state-compiled-contract.json)
with the [four historical preparations](reliability-test-state-preparation.md)
after checking their compiler digests. The [inventory tests](../../scripts/ci/test_common_reliability_state.py)
also include the three notice and control assignments. Across the two
models each of the twelve historical grants must occur exactly once.

Compilation does not evaluate live ARM expressions or confirm installed
access. Before any separately authorized installation, verify actual
ownership, existing resources, role assignments and data custody. Use an
Incremental preview and check every selected resource and scope. Stop on
unexpected additions, omissions, replacements or removals. Keep existing
state and workers unchanged. This export provides no authority to start
a worker, publish a message or issue a replay.

## Edge federation for the two existing identities

The standalone `--include-edge-trust` export for [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17)
and [#185](https://github.com/niobium-nz/intelliman/issues/185) uses a
[single template](../../src/Intelliman.AppHost/EdgeTrust.bicep). Both
environments use the storage identity for the application and the publisher
identity for Dapr. Each has its own subject and a single Azure exchange
audience. The template defines no keys, identity creation, role assignments,
issuer storage or workload. The existing TEST export `--include-edge-federation`
and the protected PROD installation path retain their own checked templates.

Use the [AppHost export](apphost.md#export-azure-definitions-without-deployment)
with the trust option alone in a separate empty directory for each environment.
The owning group ID, location, identity namespace and secure binding pair are
required inputs to the compiled template. Provisioning defaults to off. The
condition also checks the current group ID, location, namespace in the group
name and distinct subjects. The [paired CI check](../../scripts/ci/check_common_edge_trust.py)
binds only fictional inputs validated by the existing Edge parser. It checks
the entire compiled model, including the role-specific subject and issuer
expressions. The historical comparisons preserve the old literal names,
the empty secure object default and the different historical group guards.
Legacy TEST had only the provisioning switch. Neither CI job submits a plan.

These offline checks cannot establish trust ownership or migration readiness.
Any future deployment requires separate approval, independent verification
of the environment, tenant, subscription, group, existing identities and
issuer control, and private validation of the exact subject pair. Refuse
existing or partial bindings, scope drift and mismatched plans. Require an
Incremental preview of exactly two new bindings and independent readback.
An empty conditional plan proves neither correct placement nor removal.
Never replace or remove existing trust to qualify a preview.
