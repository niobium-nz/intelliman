# Optional preprocessing runtime (IM-120)

<a id="rule-preprocess"></a>

<!-- rule:preprocess -->
Keep preprocessing disabled by default. Require an explicit Queue next hop to preprocesspostcommand with a versioned profile and eventual destinations. Enable durable source and corresponding Dispatcher settings independently. Run the worker in its own hosted role with the optional AI dependency. Preserve original input, frozen output and route revision across recovery. Reject incompatible or disabled routes without sending the original as a fallback. Provider calls require separate scope.
<!-- /rule -->

**Implementation**  [PreprocessRouteSettings.cs](../../src/Intelliman.Server/Preprocessing/PreprocessRouteSettings.cs), [PreprocessorHost.cs](../../src/Intelliman.Server/Preprocessing/PreprocessorHost.cs), [VersionedRewrite.cs](../../src/Intelliman.Core/Preprocessing/VersionedRewrite.cs)

**Checks**  [VersionedRewriteTests.cs](../../tests/Intelliman.Core.Tests/VersionedRewriteTests.cs), [PreprocessRuntimeCustodyTests.cs](../../tests/Intelliman.Core.Tests/PreprocessRuntimeCustodyTests.cs), [PreprocessorRuntimeTests.cs](../../tests/Intelliman.Server.Tests/PreprocessorRuntimeTests.cs), [PreprocessDisabledRouteTests.cs](../../tests/Intelliman.Server.Tests/PreprocessDisabledRouteTests.cs), [test_preprocessor_test_models.py](../../scripts/ci/test_preprocessor_test_models.py)

Source-only candidate. The hosted runtime and Preprocessor role model are configuration-driven and disabled by default, with the same independent authority in TEST and PROD. `PreprocessorHost.bicep` is the single typed role template; the historical TEST generator uses it with its explicit compatibility context. The remaining shared consuming Dispatcher/Edge infrastructure and actual protected deployment inputs remain tracked in #185; real provider qualification is #27. Do not translate TEST resource names into a PROD deployment or enable the capability implicitly. This does not add preprocessing, paid AI calls or new accounts to the existing Direct MVP.

- The same Server image supports an independent Preprocessor role. Edge and Dispatcher remain separate. The Preprocessor has no WhatsApp account, watcher, sender or group credentials; only this role reads `OPENAI_API_KEY`.
- Configure an explicit next hop. A Destination route remains unchanged. A Queue route uses `NextHop: { "Kind": "Queue", "Queue": "preprocesspostcommand" }` and explicit eventual destination/account aliases and profile at route level:
  ```json
  {
    "SourceId": "fictional-page",
    "NextHop": { "Kind": "Queue", "Queue": "preprocesspostcommand" },
    "Preprocess": {
      "ProfileId": "caption",
      "ProfileVersion": "v1",
      "Destinations": [{ "AccountAlias": "fictional-sender", "GroupAlias": "fictional-group" }]
    }
  }
  ```
  The source still has its own backend/account and watch-start settings. This does not rename or overload the source.
- Edge requires `Relay:PublicationOutbox:Enabled` and `Relay:PreprocessSource:Enabled` for these routes. After exact media verification, its typed original command is persisted to separate `PreprocessInputs` metadata and private content-addressed Blob, then handed only to the preprocessing queue. The ordinary direct outbox receives no original AI-route command. Both capture and explicit Page history recovery use this selection. A stopped source or lost broker receipt cannot lose durable input; the owning cloud Preprocessor scans the fixed Table states with a saved cursor.
- Preprocessor requires `Preprocessing:Enabled`, its isolated hosted Preprocessor role, the explicitly deployed `Dapr:AppId` (matched to actual native `CONTAINER_APP_NAME`), and its own scoped `Dapr:PubSubName` equal to the host model's app ID plus `-bus`. Configure the separate exact Edge publisher pair and the same routing revision/projection. A merged app setting cannot substitute for native identity. Profiles are an explicit map keyed by profile ID with `Version`, `Instructions`, `MaximumTextLength`, optional `RequiredVerbatim` list. Configure an explicit HTTPS OpenAI endpoint and model. No model tools, image input, private group addressing, content telemetry, or fallback to original text on invalid output. Required literals and immutable identity/media are validated; general factual-quality guarantee still needs controlled live acceptance.
- The durable CAS claim owns each exact stored input, retries transient failures within the bounded policy, and records invalid results as ActionRequired. A saved rewrite is created conditionally at the same job identity, with request digest, profile digest (including model/provider/endpoint fingerprint), profile version and typed dispatch. Its immutable Blob payload is verified on read. Original content/media identity and destinations are preserved. The transformed dispatch is verified in the separate publication outbox before the input is acknowledged. Any lost transformed queue handoff belongs to the existing cloud Dispatcher recovery.
- Dispatcher requires `Relay:PreprocessorDispatch:Enabled` alongside durable dispatch and the exact independently configured `Dapr:PreprocessorPublisherAppId` and `Dapr:PreprocessorPublisherComponent`. Its existing Edge and native own recovery Dapr pairs remain distinct, including either-part collisions. The read-only DLQ inspector uses its own explicitly configured corresponding independent pair (its broader operator scope migration is tracked separately in #183). Before contacting the sender, verify the original input, immutable saved rewrite and exact transformed dispatch, including on target submit and recovery. A Queue-selected original cannot bypass preprocessing.
- **Retiring preprocessing is a routing revision change, not a retry instruction.** Stop the affected source and worker/recovery before changing the canonical Queue next hop to Destination (or removing a route). Reconcile all captured Input, RewriteResult, Publication and existing target states against the original job/revision/profile; retain their Tables, immutable Blobs, exact ETags and readback access. Resolve outstanding work explicitly in its original admitted revision before switching, or leave it held for operator review; do not regenerate, edit or delete old output to make it match the new route. Apply a **new** `RoutingRevision` consistently across source and Dispatcher, and keep `Relay:PreprocessSource:Enabled` and the durable source outbox enabled for historical input lookup. No selected Queue next hop means no new preprocessing; disabling the worker is independent from erasing historical lookup. Never run a second concurrent source under another revision.
- The revision is the routing admission boundary. Reusing an old revision for a Queue-to-Destination or other semantic route change is unsupported: an exact previously frozen pending output with the same projected route/targets may remain admitted under that old revision. The frozen publication digest, saved profile/request and target binding still prevent changing the job or output, but the old revision does not express the operator's new intent to hold work. With a distinct revision, historical existing inputs remain known and late exact acknowledged duplicates never rewrite; pending old-revision output is held as RouteChanged instead of publishing under the new selection. A true new post under an explicit Destination route follows ordinary Direct without AI. Retained readback is required until the operator has separately established a safe retention boundary; never disable it merely because the worker is off.
- `PreprocessorHost.bicep` is the shared candidate separate Consumption app, input/output queue- and storage-resource-scoped existing authority grants and two private tables. The template requires explicit owning stage, location, app/environment, storage/namespace, four distinct existing identity names and independent Edge app/component; it does not infer resource names from the stage. Every one of the fourteen model resources requires explicit `provision=true` (default false) and the admitted independent role/scope context. The separate `enableWorker` flag defaults false: no Dapr or worker queue/cron rule, no ingress and zero minimum replicas in standby. A later protected plan must independently verify actual resource group and native identity ownership, released image, route/profile and provider credentials, before either provisioning or enabling this capability. Source compilation does not establish native authority or activation. The old untyped TEST base is retired from active source.
- Deployment contract is **Incremental mode only**, through a protected reviewed plan with independently checked resource ownership and exact what-if before any write. Never use ARM Complete mode or treat `provision=false` as deletion, disablement, or a stop/rollback operation: it is the offline default-off model for new provisioning. Existing resources require the normal independently verified stopped lifecycle. The historical TEST compatibility generator intentionally supplies `provision=true` in its standby projection, so that artifact describes the fourteen intended standby resources if deployed, not a no-op, deployment authorization, or an alternative environment implementation. Its worker remains separately disabled. Activation also requires a nonempty, trimmed, length-bounded revision equal to the owning route projection; the canonical protected planner validates the full revision syntax.
- The pinned Bicep verification now compares the entire compiled model against the reviewed unbound ARM contract (including all parameters, variables, environment projections, workload identity, resources, scale, outputs, schema and compiler version), excluding only the compiler-generated template hash. Any difference requires a reviewed model update; false-activation and extra-authority mutations are independently refused. This is source verification, never a live what-if or a second TEST-only template.
- Private source builds can set `NiobiumAISourceRoot` to the verified shared source checkout. For the published optional build graph, set `NiobiumAI=true` to use the signed `Niobium.AI`/`Niobium.AI.OpenAI` 1.0.0-preview.1 pin and the dedicated Server/test `packages.ai.lock.json` files; `NiobiumWahaHistory=true` and `NiobiumWahaInvitation=true` select those independent compiled adapters. Ordinary builds do not acquire the AI package dependency. The existing manually dispatched Server image workflow selects all three compile flags only with `adapter_profile=optional` (ordinary remains the default). Compiling optional adapters does not enable a route, start a worker, or contact a provider. Real controlled-provider acceptance, replica lifecycle proof and the owner-selected production rewrite route remain separate.

## Shared Preprocessor export

The [shared template](../../src/Intelliman.AppHost/PreprocessorHost.bicep)
and [context check](../../scripts/ci/preprocessor_host_model.py) apply the
[recovery model's](../../src/Intelliman.AppHost/RecoveryState.bicep) name
lengths in both environments. Use 3–128 characters for each of the four
managed identities, 3–24 for storage and 6–50 for the Service Bus namespace.
Supply the namespace without a DNS suffix. The context check requires a
lowercase letter first, then lowercase letters, digits or hyphens, ending
with a letter or digit. This matches the
[Dispatcher's recovery check](../../src/Intelliman.Server/Recovery/ConfiguredDeadLetterCustody.cs).

The standalone [AppHost export](apphost.md#export-azure-definitions-without-deployment) for [IM-120 (#26)](https://github.com/niobium-nz/intelliman/issues/26) and [IM-111 environment parity (#185)](https://github.com/niobium-nz/intelliman/issues/185) uses the existing [PreprocessorHost template](../../src/Intelliman.AppHost/PreprocessorHost.bicep). Select `--include-preprocessor-host` as the only feature with `--export-azure-model`, `--environment`, `--prefix` and `--location`. Use separate empty TEST and PROD directories. Each contains only `model.json` and `intelliman-preprocessor-host.bicep`. The separate `--include-preprocessor` option adds the input queue to the base export.

Both CI profiles [compare the two exports](../../scripts/ci/check_common_preprocessor_host.py) with the reviewed compiler contract and bind disjoint fictional resources to the same fictional image. The provider, route and profile fields stay empty. Both `provision` and `enableWorker` stay false. The historical mixed-route generator below sets `provision=true` even in standby, so its output cannot substitute for this inert check.

The [offline compatibility test](../../scripts/ci/test_common_preprocessor_host.py) adds the ten conditional assignments to a fictional Direct inventory with all twelve historical preparation assignments. The Preprocessor send grant on `dispatchpostcommand` alone fails the Direct queue policy. The Edge input writer, Edge queue publisher and two Dispatcher readers also fall outside the named Direct roles. Keep the Direct checks intact. Before provisioning, independently review the optional topology, exact ownership, permissions and rollback. A matching export establishes neither installed permissions nor runtime acceptance.

## Offline mixed-route assignment evidence (#26 and #185)

Keep the existing Direct-only inventory unchanged. The separate
[assignment model](../../scripts/ci/preprocessor_access_model.py) describes the
mixed-route topology with the same 6 Direct grants, 10 conditional Preprocessor
grants, and explicitly selected previously prepared state capabilities. The
mixed-route plan includes publication state; other previously prepared
replay, history, dashboard, notice and control grants are separate selections.
It does not choose or create grants. The paired
[credential-free checks](../../scripts/ci/test_preprocessor_access_model.py)
bind disjoint fictional TEST and PROD scopes and independently compare every
role/resource tuple with DirectAccess and the existing compiled common
Preprocessor, reliability and notice/control contracts.

A later independent read-only collector must supply the exact selected group,
complete group/descendant and inherited assignment inventories, and separately
verified four-role identity binding. The collector must reject duplicate JSON
keys before supplying typed values; this pure comparison cannot attest the
original serialization. Partial, inconsistent or malformed assignment metadata
produces `unconfirmed`, not a positive match or evidence of absence. Use the
canonical [ARM role assignment response](https://learn.microsoft.com/en-us/rest/api/authorization/role-assignments/list-for-resource-group?view=rest-authorization-2022-04-01)
and flattened [Azure CLI assignment read](https://learn.microsoft.com/en-us/cli/azure/role/assignment#az-role-assignment-list)
without principal or role-name lookup. Conflicting nested/flattened authority,
alternate field spellings and unsupported known-resource path forms are
unconfirmed. Interpret only the supported simple Service Bus and Storage
resource forms using their [documented naming rules](https://learn.microsoft.com/en-us/azure/azure-resource-manager/management/resource-name-rules);
other provider paths are only lexical distinct scopes, not an assertion of
those providers' resource validity or effective access. The comparison
distinguishes missing selected grants, unexpected grants for the
named workload identities, and other visible built-in Service Bus data roles
at either selected queue or its ancestors. A specific previously designated
TEST human subscription data-owner grant, if independently supplied, remains
visible as a separate observation; it is not an application grant or an
inferred exception for PROD. Reports retain only fixed presence categories,
not principal IDs, paths, condition text or arbitrary row values.

The result `matched-selected-model` means only the supplied complete,
structurally coherent management metadata matches that explicit plan. It
does not establish effective data-plane authority, group membership, custom-role
access, atomically stable permissions, runtime/queue acceptance, provisioning
permission or deployed TEST/PROD parity. The module has no management API,
workflow, credential or write path. No actual inventory collection or worker
operation follows from this model; use the separate existing native evidence
and release process. The representative mixed-route runtime, role and
configured-input acceptance of #26 and #185 remain open.

## Offline mixed-route TEST deployment projection (#26 continuation)

Source candidate from [e4585d99](https://github.com/niobium-nz/intelliman/commit/e4585d995892aaadb0693acdeb9b974a0374fec8).
Use the separate optional `scripts/ci/preprocessor_test_models.py` tool
with the existing current canonical TEST Edge settings, existing selected
catalog sender export and one private Preprocessor profile configuration.
It reuses the ordinary #23 Direct route/source/account validation by
validating each Queue route's eventual Destination projection in a
temporary copy. It leaves the original Edge settings unchanged and
restores the exact canonical Queue next hop and typed Preprocess profile
ID, version and eventual ordered destination references in the generated
projection. Direct routes retain their exact original legacy/explicit,
scoped/unscoped destination shape and ordering. All configured sources
must still have exactly one route. Both roles use the exact same route
projection and configuration revision; there is no second route matrix.
The effective destination aliases are derived from all actual route
targets and the selected existing catalog binding; the Dispatcher only
receives bound physical groups actually referenced by those routes, and
the Edge references are generated automatically. No account/group values
are inferred or created.

The private profile file contains only TEST Preprocessor role settings.
Illustrative shape (fictional endpoint/model and no API key):

```json
{
  "Intelliman": {
    "Environment": "TEST",
    "Role": "Preprocessor",
    "PipelineMode": "Direct",
    "Preprocessing": {
      "Provider": "OpenAI",
      "Endpoint": "https://provider.example.invalid/v1/",
      "Model": "fictional-model",
      "Profiles": {
        "caption": {
          "Version": "v1",
          "Instructions": "Illustrative rewrite instructions.",
          "MaximumTextLength": 800,
          "RequiredVerbatim": []
        }
      }
    }
  }
}
```

Profiles must contain each Queue route's exact profile ID and version.
Do not add another Routes section, sender credential, storage/publisher
identity or provider key to this profile file. The fixed environment,
role, Dapr app/component, storage and mode are produced from the
template and the canonical route snapshot. A separate protected provider
key file is only needed for explicit active-worker parameter preparation,
not for the default standby model, no-provider fixture or compilation.
The Dispatcher never receives provider key, endpoint, model, instructions
or literals. The Preprocessor receives eventual logical group/account
aliases only as part of route metadata, not physical group IDs, sender
key, catalog fingerprint, slot, account credentials or auth mount.

To prepare offline in a new private directory, using the exact existing
project-pinned Bicep tool:

```sh
python3 -B scripts/ci/preprocessor_test_models.py materialize /private/new-models
bicep build /private/new-models/CatalogPreprocessorDispatchTest.bicep --stdout --no-restore > /private/dispatcher.json
bicep build /private/new-models/PreprocessorReliabilityTest.bicep --stdout --no-restore > /private/preprocessor.json
python3 -B scripts/ci/preprocessor_test_models.py check-compiled /private/dispatcher.json /private/preprocessor.json
python3 -B scripts/ci/preprocessor_test_models.py parameters /private/catalog-binding.json /private/edge-settings.json /private/profiles.json --digest <verified-image-digest> --keys /private/existing-guard-operator-keys.json --output /private/new-parameters
```

All generated parameter files have mode 0600 and their containing output
directory 0700. The result is `dispatcher.parameters.json`,
`preprocessor.parameters.json` and `edge-references.json`, solely for
offline verification. The default Dispatcher mode is standby and
Preprocessor enableWorker false; the models do not configure the optional
publisher pair or provider key in an active host by default. Both
preprocessing worker parameter values can be explicitly prepared together
later using `--enable-worker --provider-key-file /private/provider-key.json`
(the file has only providerKey). This only generates private values; it is
not deployment authorization. Verify the released AI/runtime package and
queue/provider acceptance before any actual worker activation. This
source-only check does not establish that the chosen real provider/model
or credentials work and does not call them. Do not use any actual values
from these fictional tests.

The separate generated TEST Dispatcher model reuses the existing
CatalogReliabilityTest model and exact PublicationRecoveryTestScale
module: existing TEST Edge publisher and its own recovery publisher are
unchanged, explicit PreprocessorDispatch and its exact
intelliman-preprocessor-test / intelliman-preprocessor-test-bus pair
are added only on this verified consuming mode. The separate Preprocessor
model materializes the same canonical `PreprocessorHost.bicep` source
with explicit legacy TEST context parameters, existing scoped table,
blob and queue roles, independent app ID/component, and input queue plus bounded recovery
cron scaling, constructing typed profile and route environment names rather
than accepting arbitrary environment lists. Its Dapr component permits
publish only dispatchpostcommand and subscribe only preprocesspostcommand.
Both are private, zero minimum replicas in standby; no ordinary
sender/reader/group credentials in the Preprocessor. Both generated ARM
models gate consumption on the exact owning Edge projection/role/revision and
explicit queue preprocessing mode, and the Preprocessor additionally
requires typed OpenAI settings and nonempty provider key. Runtime consent
and release validations remain separate. Do not remove or switch routes
with outstanding input/publication custody; reconcile those obligations
before using the ordinary direct-only projection again.

Verification: nine new synthetic Python tests (actual CLI private output,
mixed Queue/Destination, exact profile/version/endpoint/model, effective
group binding and role/mode/credential isolation, invalid or ambiguous
inputs) and all five existing #23 direct-only projection tests passed.
Pinned Bicep 0.49.2 compiled both generated models with no warnings,
verified by the executable compiled-model check (identical routeEnv
expression, preprocessor-only profile/key, dispatcher fixed independent
publishers, exact queue scopes and default zero). Catalog bundle syntax
passed. Original CatalogWorkerProd, PreprocessorTest, direct-only #23
and older TEST no-send smoke templates remain unmodified. No account,
provider key, live provider/queue calls, Azure writes or deployment
took place; no shared package publish/branch merge. Add these two
materialization/compilation checks to the existing CI verifier when
integrating the source, rather than changing deployment workflows.


## Retiring the Queue route without changing saved work (#27)

Source-only regression at the combined base `007ae44fd93b5fc76fa6c6db8304ec36a309d367`. The exact independent [actual #26 broker/custody receipt](https://github.com/niobium-nz/intelliman/blob/bbeb9d1213e4def7f359b17612c34d57ee987cea/scripts/direct/preprocess-fixture/management/actual-test-receipt.md) already proves typed scripted preprocessing, persisted text, and real Basic/Dapr custody, not live provider or separate process isolation.

- `RetiredQueueRouteRemainsHistoricallyKnownAfterFreshDirectEdgeHost`: two fresh actual Edge compositions, shared fictional persistence and fake Page transport. Previously captured pending Queue input 991 remains exactly known under a new Destination revision. Its row, original typed bytes and version remain unchanged; no duplicate media read, old typed signal or original-text direct fallback. Newly unseen 992 alone follows ordinary Direct with the new revision.
- `RetiredQueueRevisionCannotRewriteOrRepublishSavedOutput`: actual worker, conditional fictional input/outbox stores and saved rewrite, then reconstructed worker/outbox over those stores under the retired route revision. A late exact acknowledged original does not rewrite, publish or change the input row; a pending frozen rewritten dispatch cannot be republished with the new revision and becomes RouteChanged for operator review, preserving JobId, length/digest, input bytes, saved request/profile/output and ordered media digest/content types. Dispatcher custody rejects the stale output. This matches the existing immutable request/profile validation, including rejection of changed provider configuration under an existing profile version.
- Relevant exact private source graph Release builds (SDK10.0.405, Niobium `97a5384e5ebee254d0b79418cc7a8bad0aa54234`, Niobium.AI `76fd9c55d0b32d8dc4a0f589310abf05c70b8b16`) passed zero warnings/errors; 24/24 selected Server and 12/12 selected Core tests passed. Restored all 291 raw packages byte-matched existing local feed inventory; graph package sources show only that local feed (one public NuGet service-index metadata cache entry was observed; no claim of strictly zero metadata network). No actual provider, model, sender, Azure, route or release operation. No changes to product code, public package versions, or tracked locks. The two regression tests and operating guidance are source evidence, not authorization to change a real route.

## TEST worker topology

The [28 December 2026 NZDT protected TEST health observation](https://github.com/niobium-nz/intelliman/actions/runs/52177511059) recorded five known apps stopped with zero observed replicas and both Basic queue inventories empty. Its redacted image metadata identifies a concrete distinction that matters for #26: `intelliman-dispatcher-test` and `intelliman-preprocessor-test` reported the historical F06 image `sha256:bac2eec4977957499b04f30eb48cb430aea084302ddffdbd7d317bf7ed3cfbcc`. The **product Dispatcher** resource `intelliman-sender-test` reported `sha256:e71f939781cc88ea596f32db2e340792e5721a5d5375d7c4c86bcdb70b89e747`. Both digests differed from the [selected catalog image](https://github.com/niobium-nz/intelliman/blob/8ab42a63dc0f83d718e2096941b5b6b63583b66a/scripts/ci/catalog-release.json). The existing F06 fixture and product sender may share the Dispatcher managed identity. App names and a healthy inventory alone do not prove separate current product consumer processes, distinct role identities or the intended native scaling and Dapr bindings. The actual historical #26 broker/custody receipt is still valid within its scripted fixture scope.

Use the [TEST role observation](operations-health-comparison.md#opt-in-test-worker-topology) to distinguish the product workers from the probe before planning an upgrade. Runtime acceptance still requires separately observed Preprocessor and Dispatcher consumers using the normal queues, Dapr, recovery and persistent storage. Provider and release evidence remains separate under [#27](https://github.com/niobium-nz/intelliman/issues/27).
