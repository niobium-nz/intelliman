# Operator logical routing draft validation (#174)

<a id="rule-draft"></a>

<!-- rule:draft -->
Resolve draft aliases from the owning trusted catalogs. Require explicit reader catalog and rewrite capabilities when used. Reuse runtime source and route validation. Prepare the selected saved draft after checking its current bindings. Keep its immutable revision and private content in the correct environment. Share only the opaque reference. Treat validation, saving, preparation, installation and activation as separate operations.
<!-- /rule -->

**Implementation**  [RoutingDraftValidator.cs](../../src/Intelliman.Server/Onboarding/RoutingDraftValidator.cs), [RoutingDraftService.cs](../../src/Intelliman.Server/Onboarding/RoutingDraftService.cs), [RoutingRevisionService.cs](../../src/Intelliman.Server/Onboarding/RoutingRevisionService.cs)

**Checks**  [RoutingDraftValidatorTests.cs](../../tests/Intelliman.Server.Tests/RoutingDraftValidatorTests.cs), [RoutingDraftServiceTests.cs](../../tests/Intelliman.Server.Tests/RoutingDraftServiceTests.cs), [RoutingRevisionServiceTests.cs](../../tests/Intelliman.Server.Tests/RoutingRevisionServiceTests.cs), [test_prepared_routing.py](../../scripts/ci/test_prepared_routing.py)

The [operator endpoint](../../src/Intelliman.Server/Onboarding/OnboardingEndpoint.cs) registers drafts only on a dedicated Sender operator with `RoutingDrafts:Enabled`. Linked Reader access and rewrite profiles are separately configured. The [owner quickstart](prod-owner-quickstart.md) describes the browser path.

A logical draft names one linked sender account, optional public Page backend/default polling settings, individually named sources and one route per source. A Facebook Page source contains the pinned numeric ID, optional canonical URL, WatchStartUtc and optional interval. A WhatsApp source contains its own linked reader account alias and saved group alias, with no raw provider group address. Each route chooses Destination or Queue, references scoped sender-account/group aliases, and a Queue route selects an explicitly available rewrite profile version only when the actual preprocessing deployment permits it. The same account alias may have independently linked reader/sender roles, and two reader accounts may reuse a group alias; each reader projection still belongs to one runtime account.

`RoutingDraftValidator` resolves aliases only from the owning environment's trusted linked-account/catalog snapshots supplied by server code, never browser assertions. It builds private in-memory projections and calls the existing `PagePolling.ReadConfiguration`, `ReaderSources.Select`, `PreprocessRouteSettings.Read`, `EdgeRoutes` and `SenderDestinations` runtime validators. The Page polling setup calls that same pure validation before registering provider clients. It returns only normalized logical draft data, preserving selected destination order; runtime addresses are neither included nor retained. It makes no provider/queue calls, starts no account or watcher, saves no row and selects no release or activation.

The validator runs before draft storage. [AzureOnboardingStore](../../src/Intelliman.Server/Onboarding/AzureOnboardingStore.cs) implements both draft and revision storage. The stopped [sender preparation](prepared-sender-standby.md) and [Edge handoff](edge-prepared-handoff.md) require separate checks.


## Immutable logical draft storage

The operator can validate a proposed draft against saved, linked sender and selected reader catalogs without starting either runtime. The storage contract persists only normalized logical input in the existing sender table's environment-specific `-routing-drafts` partition. Its stable, schema-scoped draft ID is distinct from the active routing revision. A conditional insert and exact readback permit repeat saves of identical logical input without extra writes, including a lost or conflicting insert response. Read, list and insert validate the owning environment, state, time and content-derived identity. No runtime identity, raw group address, active revision, deployment credential or provider body is in the stored payload. Existing accounts and groups are not updated by draft saving.

The read-only catalog adapter takes only the role-specific authorized stores; it looks up the selected linked sender and the explicitly requested linked readers and their saved groups. Page-only drafts do not need a reader catalog. Queue/rewrite availability is supplied by the server's installed configuration rather than browser input. These storage and service contracts do not publish, activate, or install a routing revision. The authenticated HTTP/UI and deployment integration are a separate step.


## Private operator interface

On the dedicated sender operator, `RoutingDrafts:Enabled` under the selected environment's onboarding settings opts into the browser form and six private routing endpoints. No existing operator gains this capability by default. Select a linked sender and its saved group aliases; each source independently chooses its numeric public Page pin with UTC watch start and optional polling override, or its linked reader and saved group alias. One route per source selects Destination or, only when the deployed capability is configured, Queue plus an available rewrite profile revision. Validate without saving; Save produces an immutable draft; select a saved draft to reopen and edit it as a new draft.

For WhatsApp source selection, the installer must enable `RoutingDrafts:ReaderCatalogEnabled` only after it has given the operator's managed identity read-only access to the existing reader onboarding table in the same environment. The sender operator owns no reader runtime. `RoutingDrafts:PreprocessingEnabled` and indexed `RewriteProfiles` (ProfileId and Version) must reflect the installed preprocessing capabilities. These are platform installation settings, not ordinary user input. The provider keys and private runtime group bindings are never returned by the routing API. The existing protected loopback access remains unchanged; native authenticated browser hosting and revision publication are separate acceptance criteria for #174, not established by this source-only interface.


## Prepare a private routing revision

After saving a draft, select that exact saved draft and choose **Prepare selected saved draft**. Unsaved form edits are not prepared. The server reloads the immutable logical draft and current same-environment, role-specific account/group catalog entries, runs the same runtime parsers again, and creates a content-derived routing revision. No account runtime starts and no Page polling, queue write, message or deployment occurs.

The private record in the sender catalog's `-prepared-routing-revisions` partition contains the exact source and route settings (including private reader group addresses), selected sender destination group mapping, role-scoped account slots and SHA256 account fingerprints. It stores neither raw account identity nor provider/guard credentials. Browser responses only contain the prepared revision ID, draft ID, environment, creation time and Prepared state; neither this API nor the browser sends private bindings to GitHub. A conditional insert followed by independent readback handles duplicate or lost responses without repeating a write. The payload digest binds the environment, immutable draft and exact projected settings/bindings. The digest is SHA256 over UTF-8 `intelliman/prepared-routing/v1\n<environment>\n<draftId>\n<exact PayloadJson>` (literal LF separators) so protected non-.NET deployment readers can reopen the exact record without reproducing a serializer's escaping. A changed catalog binding makes a new revision rather than silently replacing an old one.

Prepared does not mean deployed or active and does not establish live group membership. A later stopped-rollout workflow must reopen the exact private record, check its content identity and current selected account/group binding, verify runtime membership through the appropriate owner-controlled path, install a checked release, and select a separate active revision. Each reader runtime must select its own saved account projection. Provider keys, service endpoints and runtime role settings remain installer-controlled, not a property of the operator's draft.


## Read-only protected handoff

The **Verify a prepared routing revision** workflow takes only its owning environment and opaque prepared revision identifier. It opens the exact sender-table revision and original draft with the existing environment workload identity, verifies both wire digests and current selected sender/reader bindings, independently compares the projected worker settings, and reports counts plus the revision and `PreparedBindingsVerified` state. It reads only the selected account/group rows. A Page-only revision does not access the reader table. No raw IDs, account identities, fingerprints, provider settings or output configuration become Actions artifacts.

The workflow uses the [Azure Storage Table entity GET](https://learn.microsoft.com/rest/api/storageservices/query-entities) and [Entra Bearer authorization](https://learn.microsoft.com/rest/api/storageservices/authorize-with-azure-active-directory). Its deployment identity needs existing same-environment Storage Table Data Reader access to the sender catalog and, only when using WhatsApp sources, reader catalog. Do not give broad storage rights for this check. A permission refusal is reported, not a request to start the operator or bypass Table access. The private `load()` result is available to the same protected future installer; the current verification does not install, link, wake a provider, or activate anything. No operator-local tooling or raw export is needed at this stage.


## Stopped component input planning

The protected verification now also derives the private component inputs in memory from the verified revision. One Pages profile owns all selected Facebook sources (no duplicate polling across reader pods), and each selected linked reader account receives only its own WhatsApp sources and route projection. The same immutable routing revision and logical destination aliases tie every component to the single selected sender. Raw receiving group addresses stay in the private Dispatcher binding; reader addresses stay in their own Edge profile, not in the sender ARM parameters or public output. The existing `catalog_worker_inputs` helper can create the exact standby sender parameters from the loaded binding and existing private runtime keys. No credential is part of a saved draft or a workflow input.

The existing Dispatcher environment mapping cannot encode two adjacent underscores or a trailing underscore in a receiving alias, so the UI's draft validator rejects that genuinely non-deployable selection before a revision is saved. Normal single underscores remain supported. A Queue projection records the need for the installed durable preprocessing runtime overlay; it is not an independently runnable configuration or permission to call a model. The actual stopped Dispatcher deployment, native Edge controller integration and real TEST acceptance remain separate.


## One protected stopped Direct preparation operation (#174/#175)

After choosing **Prepare selected saved draft** in the authenticated
operator UI, the ordinary protected hosting procedure can use **Prepare
one stopped Direct routing revision** with the owning environment and
the opaque revision ID shown by the browser. The `preview` operation
only reopens exact private bindings and previews the stopped sender and
private Edge handoff. The explicitly selected `prepare-stopped` operation
has a separate native environment-reviewed preparation job after that
plan. It independently reopens the exact source/release and immutable
review receipt and repeats the read-only plan; drift prevents a write.

The preparation job reuses the existing stopped sender verification,
one bounded scoped deployment if needed, independent stopped/empty
queue readback, immutable private Edge handoff staging and binding
readback. It records the aggregate originating stage intent and exact
verified results, including a halted operation. A failed/unknown stage
does not advance or repeat; inspect its originating run and the
corresponding existing read-only native procedures before another
operation. This is **Direct** relay preparation only: a Queue route
requires the separately installed and verified preprocessing overlay
and cannot be prepared by this combined path. Neither the native
Edge staging receipt nor a selected active revision is created here,
and no account runtime, source polling, dispatch, provider or outbound
message is started. It retains the individual existing workflows for
read-only inspection and recovery. The workflow never accepts any raw
group/phone/credential or caller-supplied commands.

The dedicated ordinary and optional Linux image integration also
exercises the real mapped authenticated browser API, Azure Table SDK
and pinned private TLS/no-network Azurite backend with fictional
role-bound accounts sharing a logical group alias. It covers stored
Page and WhatsApp sources, Destination and Queue projections,
preview-without-save, one immutable draft and prepared revision,
independent physical readback and new application reopening; no
provider/runtime operation. The same isolated fixture also supplies
six exact post-reopen SDK rows to the actual protected deployment
reader and planner, checking revision identity, role-separated
bindings, standby sender parameters and both initially stopped Edge
profiles. The selected fictional columns pass only through private
runner tmpfs; CI emits a fixed aggregate pass or failure, never row
contents or private projections. The actual combined Direct-only
preparation refuses this mixed Queue revision before any sender or
Edge preview. This is cross-language offline
acceptance, not a real Azure deployment. Queue projection acceptance
is not deployed AI runtime acceptance. Actual owner-selected PROD revision
and separately authorized native preparation/activation remain distinct.
