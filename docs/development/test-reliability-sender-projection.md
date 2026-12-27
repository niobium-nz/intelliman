# TEST-only existing sender reliability deployment projection (#23)

> **Supporting reference.** [Export and check the Direct worker model](direct-worker.md).

This is an offline projection for the existing `intelliman-sender-test`
container app, not a new app, not the no-send catalog smoke, and not PROD.
It reuses the reviewed named-slot catalog worker supervisor and the existing
`onboarding-sender-test` managed-environment storage binding. No mount,
account, queue, component or identity is created by this model.
The existing `PublicationRecoveryTestScale.bicep` output-only module supplies
the queue and cron scale rules; the app template consumes that exact output.
The nested ARM deployment contains no provider resources of its own.

The default `standby` has zero minimum and one maximum replica, no scale
rules, ingress or Dapr, and does not start the sender runtime. The supervisor
receives its inert standby mode and does not open the named-slot auth mount.
Explicit `worker` (TEST binding only) enables the existing
`dispatchpostcommand` queue rule with the exact Dispatcher identity and the
existing fifteen-minute hourly UTC recovery window; no operator or arbitrary
mode is available. The Server gets the exact TEST runtime flags
`Relay:Enabled`, `Relay:PublicationRecovery:Enabled`,
`Relay:DurableDispatch:Enabled`, `Dispatch:Enabled`,
`WhatsApp:Runtime:Enabled`, and the private selected catalog fingerprint.
It uses the existing TEST media and application-state endpoints, namespace,
Dapr app ID and publisher pairs. There is no optional AI preprocessing,
history, session notice, recovery-control or administration runtime flag.

## Existing configuration, not a second route matrix

Use the same private canonical TEST Edge settings JSON used for the intended
capture revision and the existing selected TEST sender catalog binding export.
The projection verifies TEST role/environment/storage/component, the enabled
watchers and their exact source aliases, unique routes, ordered destination
groups and the selected sender account on scoped references. Both legacy
unscoped destination lists and explicit Destination next hops are preserved
without converting an unscoped command to an account-scoped command. That
conversion changes the frozen route contract. Queue/preprocessing next hops,
conflicting legacy fields, other environments/accounts, ambiguous configuration
paths, duplicate routes and unknown destinations fail before private output.

The one existing routing revision is read from the Edge's
`RoutingRevision` (or its single legacy `ConfigurationVersion` field).
No second revision is generated. The mapping is generated directly from its
route definitions and the binding export; there is no independently maintained
alias matrix. Raw source group IDs, Page IDs and watcher credentials are not
copied to the Dispatcher. Physical destination groups, operator/guard keys,
slot and fingerprint remain restricted to the private parameter file or secret
references. For a legacy unscoped Edge route the account is intentionally not
encoded in its queued destination; the currently selected private TEST binding
must be the one independently verified for that route/alias inventory. A
same-alias substitute binding is not evidence of the correct account or group.

Offline materialization and preparation only:

```sh
python3 -B scripts/ci/reliability_test_models.py materialize /private/new-test-model
bicep build /private/new-test-model/CatalogReliabilityTest.bicep --no-restore
python3 -B scripts/ci/reliability_test_models.py check-compiled /private/new-test-model/CatalogReliabilityTest.json
python3 -B scripts/ci/reliability_test_models.py parameters \
  /private/current-test-binding.json /private/current-test-edge-settings.json \
  --digest VERIFIED_TEST_SERVER_DIGEST \
  --keys /private/existing-test-sender-keys.json \
  --output /private/new-standby.parameters.json
```

The digest argument is the 64-hex digest of the independently verified immutable
TEST Server release. The default is standby. No release digest, key, account,
group, source or revision is guessed. The output is created once with mode 0600;
neither command contacts Azure, WAHA, Service Bus or a real provider.
For an explicitly consuming `--mode worker` projection, optional bounded target
retry flags are documented in [the target retry policy](target-retry-policy.md).
All other standard TEST Dispatcher worker projections use the same options;
no retry values are emitted for standby or other roles.

## Before a later explicit TEST worker trial

- Publish the required shared dependency versions; verify the exact consuming
  locks, normal hosted verification and immutable TEST image. Do not use an
  old image merely because its named-slot supervisor exists.
- Confirm the existing TEST namespace/queue and scoped
  `intelliman-sender-test-bus` component (publisher and receiver access,
  no broker entity management), the existing Dispatcher identity, private media
  read, and the two #23 state tables and four resource-specific grants declared
  by `PublicationRecoveryTestState.bicep`.
- Verify the selected current TEST catalog binding and actual named-slot mount
  privately against the intended canonical Edge config; the prior sender and
  any no-send smoke owner of that slot must be stopped/zero and no concurrent
  claim may remain. Do not copy or delete auth files.
- Before an explicit bounded trial, verify the private Edge and Dispatcher use
  the same revision and exact ordered route mapping. For publication recovery
  acceptance, use the matching already-reviewed Edge durable capture configuration
  (`Relay:PublicationOutbox:Enabled`); this model never changes Edge. Keep the normal standby
  fallback (no rules, no Dapr, no ingress). Any actual trial requires the
  approved TEST source/destination scope and real queue/target receipts; the
  offline projection does not attest to a real send, recovery SLA or phone
  receipt.

Regular CI compiles the derived model and inspects its exact nested scale
output, identity, Dapr configuration, mode-gated flags and private references.
Synthetic fixture tests cover legacy/explicit route custody, crossed scope,
unknown/different bindings, ambiguous paths and the unchanged no-send smoke.
The existing PROD and no-send smoke templates, parameters and behavior remain
unchanged. No Azure role, image, deployment, app, worker, queue or gate was
changed by this work.
