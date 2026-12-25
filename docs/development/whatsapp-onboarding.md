# Private WhatsApp onboarding (#171)

The operator page is separate from Edge capture and the Dispatcher. It opens at
`/operator/whatsapp/onboarding` on an owning **loopback-only** Intelliman Server.
It is off by default and cannot start with capture, dispatch, a live route, or
the earlier operator/transport probes. Use a port-forward or local terminal to
reach it. Do not expose it as public Container Apps ingress.

## Account and group setup

1. Open the private page on loopback and enter that environment/role's separate
   operator key. The browser keeps the key in memory until it is locked or
   closed. The scope label shows the fixed environment and whether this is the
   Reader or Sender catalog; a browser request cannot change either.
2. Add an account alias and select **Link account**. On the intended WhatsApp
   phone, open **Linked devices → Link a device** and scan the private code. Wait
   for **Linked**. Only this candidate is checked. An interrupted attempt can be
   checked or cancelled. If your phone already shows a newly linked device,
   use **Check link** before scanning again. The visible page follows provider QR
   rotation on each status check and hides a code if the provider has advanced.
   **Get a fresh code** resumes the same
   pending provider slot on your explicit click; it never creates another
   account binding, starts a different slot, or logs one out. Wait for the
   private page and QR to be visibly ready before opening the phone scanner.
3. Select a linked account to see its saved aliases without waking the runtime.
   **Check groups** explicitly checks that account's current membership and
   ability to post to an ordinary group. It makes no test post. Choose a group,
   give it a short alias and save. The pair `account / group` is the reference;
   another account can reuse the group alias. If membership or posting access
   changes, the old alias stays listed but cannot be selected as verified.
   **Show route reference** rechecks one binding and returns only the
   `AccountAlias` and `GroupAlias` for the Destination next-hop array.
   After Check groups, select the verified aliases and choose **Export selected
   sender bindings**. The private JSON contains its environment, selected account alias,
   saved provider slot, identity fingerprint and selected receiving map. It is
   an explicit private deployment input, not a live route. Keep the file out
   of source and logs, and use only in the matching environment. The
   current Dispatcher is still one sender per route; don't combine accounts in
   one fanout or run competing consumers in an attempt to do it.
4. **Pause this account** stops the selected runtime without logging out, while
   keeping both its link and saved aliases. **Check groups** can later reconnect
   that same saved link. Lock the console when done. No action on this screen publishes or starts
   a route, changes membership, or logs out another linked account.

## Deployment wiring

Use distinct TEST and PROD application state accounts, and distinct Reader and
Sender private WAHA instances and persistent auth mounts. The control catalog
uses separate `WhatsAppReaderOnboarding` and `WhatsAppSenderOnboarding` tables
in the selected environment's application state account. This gives Azure a
resource-level role boundary rather than relying on partition filters for
access control. Grant Table data access only to the relevant role identity.
Partitions also include the environment and role. No QR image or credential
is stored in either table.
Use a single active operator process per environment/role. Existing routes and
legacy session lifecycles are unchanged.

- `Intelliman:WhatsAppOnboarding:Enabled=true` is an explicit operator-only mode.
- Supply the selected `Intelliman:WhatsAppOnboarding:Test` or `:Prod` section
  with `TableEndpoint`, `ClientId`, and independent secret values
  `OperatorKey` and `RuntimeKey`. The sender uses its user-assigned managed
  identity. The reader uses its workload identity and also requires
  `TenantId` and the existing absolute `TokenFile` mount path.
- The provider must be the [dedicated pinned NOWEB runtime](onboarding-waha-adapter.md).
  Never use existing Reader/Dispatcher auth mounts or copy sessions. Linking the
  same underlying account in both roles is supported by separate devices and
  storage, not by sharing one login.
- The [actual TEST acceptance](https://github.com/niobium-nz/intelliman/issues/171#issuecomment-8011832161)
  established a saved link, cold restart, group-alias save/readback and route
  reference. The optional individual pause still requires live verification
  ([#173](https://github.com/niobium-nz/intelliman/issues/173)). The PROD model
  below is separate, and replacing the reviewed private sender allowlist at
  activation is not yet delivered. Existing plain aliases and v1 messages
  stay unchanged. Scoped references are v2 messages, so an old binary rejects
  them rather than silently sending to another account.

## Private TEST Sender bring-up without image publication

[The operator-only test template](../../src/Intelliman.AppHost/OnboardingHostTest.bicep)
reuses the verified TEST catalog, Consumption Container Apps environment,
Dispatcher identity, and TEST Files account. It allocates a new auth share and
mount: never reuse the old Dispatcher or Edge mount. The template sets neither
ingress nor Dapr, creates no queue or grants, and never configures a route. The
default is zero replicas. Stop the operator before applying any later revision
over the same auth mount to keep one runtime owner.

The operator host builds one exact, already-verified GitHub source revision with
the pinned official .NET SDK image, passing locked restore. WAHA uses the
existing pinned public vendor image. The Intelliman binary stays inside TEST;
this does not push any GitHub or Docker registry release. Use two independent
private keys through secure ARM inputs; don't place them in a workflow log or use
an existing worker key.

With an explicitly opened operator replica, inspect `/health` and the browser
assets on that replica's loopback from its authorized console. No public
browser URL or standing external access is created. From a machine with the
existing authorized TEST Azure CLI session, run:

```bash
python3 -B scripts/direct/onboarding_test_proxy.py
```

Open the printed loopback URL and use the operator key from the private TEST
setup. The local proxy closes when the command exits; it forwards only the
onboarding page and its authenticated API through the existing Azure console.
It cannot access any other application or send a message. Do not scan a QR,
wake an old account, or enable delivery to verify the app started.

## Prepare the private PROD Sender operator (offline model)

[PROD catalog](../../src/Intelliman.AppHost/OnboardingCatalogProd.bicep)
creates only the chosen role's table and table-scoped data grant on the existing
`intellimanstdprod` account. [PROD host](../../src/Intelliman.AppHost/OnboardingHostProd.bicep)
creates a dedicated `onboarding-sender-prod` share and mount in the existing
`intellimansendprod` account and an operator-only Container App. The default is
zero replicas, no ingress, Dapr or queue scaling rule. Neither template modifies
or starts the existing `intelliman-sender-prod` Dispatcher. Both are models,
not evidence of installation. The operator is distinct from the live worker.

Compile both PROD models using `scripts/ci/bundle_catalog_runtime.py` into a separate local directory as described in the manual procedure. Unlike the private TEST source-build host, PROD uses a checked, published
Server image selected by the exact immutable `serverDigest` (64 hex digits,
without `sha256:`) and the same pinned WAHA backend. Use a fresh independent
operator/runtime key pair supplied through a protected parameter file.
Do not use the old standby image to test this feature. After the separate
PROD owner deployment/verification and an explicitly opened private operator
replica, run on your own machine with the authorized Azure CLI session:

```sh
python3 -B scripts/direct/onboarding_test_proxy.py --environment PROD --subscription "$PROD_SUBSCRIPTION_ID"
```

The script requires an explicit subscription and targets the fixed PROD host
and image location; the legacy TEST sender bridge is excluded. Verify the page
header says `PROD / Sender`. The same UI actions above apply. Closing the proxy
closes the private browser connection, not the app. Return the isolated app to
stopped standby and verify zero before transferring ownership or changing the
image. The group alias is an inert catalog binding: the current live Dispatcher
still uses its separately reviewed sender session and receiving-group map.
Do not copy session files between mounts or start competing owners. The
[manual selected-account release procedure](prod-self-service.md) describes the separate catalog-to-worker handoff. PROD live acceptance is not established by the offline model.

## Verify before moving past onboarding

The normal verification workflow exercises the real HTML, CSS and JavaScript in
Chrome with a loopback-only fictional account API. It records a screenshot only
after the fictional link has finished and never records a QR. The pinned WAHA
workflow independently checks two disposable, unstarted slots before and after
recreating the network-disabled container. The Table contract tests use the
real SDK with a local fixture for conditional writes, partition scope and
readback.

For the first private TEST deployment, reserve a named operator-only host and
its own auth volume, and use the [TEST catalog template](../../src/Intelliman.AppHost/OnboardingCatalogTest.bicep)
to preview and create only the selected TEST role's table and table-scoped
contributor assignment. It reuses the existing TEST account and identity; it
does not start any app or touch PROD. Verify access for the owning identity.
With all relay flags
off, inspect the loopback health and console first. Use one intentionally
selected TEST phone to link, verify a second account can be added or cancelled,
save an accessible receiving alias, and recreate the owning process with the
same volume and table. After restart, check the saved link and alias without
sending a message. A saved provider can remain Starting longer than the initial
connection check; the group picker reports that state and retries only the
metadata read until the existing account is Working. A changed or failed account
still refuses the group read, and no send or alias update is repeated.
Individual Pause is confirmed only by a Stopped readback. A provider timeout
may leave the stop operation running; the console checks state without repeating
the stop, retains the saved link if unverified, and never treats Pausing as success.
See [#173](https://github.com/niobium-nz/intelliman/issues/173) for the observed
WAHA NOWEB provider timeout, separate from stopping the isolated TEST host. No proof from an unstarted fixture should be reported as a
live restored WhatsApp login.

[Acceptance criteria and owner decisions](https://github.com/niobium-nz/intelliman/issues/171).

### Waiting for an operator action

Manual account, group and routing actions show their specific pending operation in
a visible status bar and on the triggering button. Conflicting action controls are
temporarily disabled; the current form values and saved account or group remain
in place. A completion, rejection or request timeout restores the controls. The
status is available to screen readers and the spinner honors reduced motion.
Automatic QR polling keeps its own pairing status and does not flash a manual
loading bar. A manual action attempted during a background status request is not
queued or automatically repeated. Existing identity and route boundaries, and
uncertain-result handling, are unchanged.
