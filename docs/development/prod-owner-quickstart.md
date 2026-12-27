# PROD: onboard an account and define your relay

Use this guide only for separately authorized PROD onboarding after the operator verifies the stopped platform and installed features. See [release status](current-engineering-status.md) for the last recorded checks. The owner's only
configuration choices are the WhatsApp account, source, destination(s) and
route(s). No Azure login/CLI, development checkout, Mac helper, local JSON,
private credential clipboard or deployment template is required for the
ordinary hosted browser path. Do not configure an active relay.

## 1. Open the private operator window

Ask the deployment operator to open a PROD window when you are ready, or use the existing
[**Open or reconcile authenticated onboarding operator** workflow](https://github.com/niobium-nz/intelliman/actions/workflows/onboarding-operator-window.yml)
on `main` with `target_environment=prod`, `operation=open`, and
`window_minutes=30`. The native PROD review authorizes the bounded onboarding
operator only, not a relay start or a message. Wait for the verified ready
state and deadline; the workflow independently closes it at expiry.

Open [the permanent PROD operator](https://intelliman.niobium.co.nz/operator/whatsapp/onboarding)
in an ordinary browser and sign in with your already authorized Microsoft
account. For TEST use [its separate operator](https://test.intelliman.niobium.co.nz/operator/whatsapp/onboarding)
and a TEST-only window. Check the environment label before editing. The
stable address is independent of routine image updates. A stopped operator
is deliberately not a permanently running website.

## 2. Link the sending account and choose receiving groups

1. In **Accounts**, enter your chosen **New account alias** (a short logical
   name) and choose **Link account**. For an already linked account, simply
   select that account; do not generate a new link.
2. On the selected WhatsApp phone, open **Linked devices → Link a device** and
   scan the private QR shown by Intelliman. Use **Check link** after the phone
   confirms. If the code expires before a scan, **Get a fresh code** reuses the
   same pending slot. If the phone already shows the new device, check the
   existing link before any rescan. Do not share the QR or private credentials.
3. Select the saved account. Use **Check link status**, then **Check groups**.
   Under **Add a receiving group**, select the actual group and enter your own
   **Group alias**; choose **Save alias**. Repeat for each desired destination.
   Aliases are scoped to the selected account; another account may reuse a
   logical alias. Nothing is sent by linking or saving aliases.

## 3. Choose the source and next hop in the same browser

Open **Manage routing drafts** under **Routing drafts**, choose the linked
**Sending WhatsApp account**, and add a **Source and route**. Choose one of:

- **Facebook Page**: enter a **Source alias**, the verified **Numeric Facebook
  Page ID**, optional canonical Page URL, and **Watch starting at (UTC)**.
  The cutoff is the earliest eligible post publication time, not worker start.
  Select the configured **Page provider** (`ScrapeCreatorsPublic` or
  `LurkApiPublic` where available); the service owns its API key. The default
  polling interval is 1,800 seconds (30 minutes), with a per-source override.
  A smaller interval spends more provider credits when the route is active.
  A normal Page source is not a particular trial post.
- **WhatsApp group**: enter a **Source alias**, select the **Reading WhatsApp
  account**, then its saved **Source group alias**. This is the actual verified
  source group for that reader, not an arbitrary sender group address. If your
  chosen reader/alias is not listed, tell the operator which reader you want to
  onboard. The deployment operator prepares the separate Edge setup; only the owner's account
  choice and any needed phone scan remain manual. Do not enter a raw group ID
  in a script or substitute an unrelated account.

Supply your **Route alias**, select **Destination (direct)** as **Next hop**,
then pick one or more destination group aliases from the selected sender.
**Queue (AI preprocessing)** is offered only when an enabled rewrite profile
is actually available; choose the exact profile revision if intended. It is
not a synonym for a direct next hop. Repeat **Add source and route** for
additional sources. No new provider call, route start or send occurs here.

## 4. Save and hand off the selected configuration

Choose **Validate draft** to confirm the selected aliases and route are valid,
then **Save draft**. Select that saved draft and choose **Prepare selected saved
draft**. The page returns `Prepared revision r-…`. Preparation uses the
selected **saved** draft, not unsaved form edits, and stores its immutable
private revision. Tell the operator only the opaque prepared revision ID. Do not
send a binding file, group ID, session state or key through chat or GitHub.

Pause the selected onboarding account and verify its **Stopped** state when
finished. Lock the console and close the tab. The access window normally
closes at its deadline. To finish sooner, ask the operator to close that window.
You do not need to copy account details or run a script. Closing the tab or
cancelling a GitHub run alone leaves the operator's power state unconfirmed.

The operator follows the [protected early-close procedure](onboarding-operator-window.md#finish-an-interactive-window-early)
and verifies **Stopped**, zero replicas and no remaining lease in a separate
inspection before opening another window or proceeding with separately
authorized staging. If closure is uncertain, keep the window on hold for
inspection and protected recovery at expiry. The relay remains off.

The owner decides when real route activation and recipient acceptance should
occur. A prepared draft or verified stopped deployment is not a live send.
For a Page source, the selected provider must have the separately authorized
PROD API key before actual polling. The first PROD receiving-phone evidence
remains separate from account/configuration preparation.

The previously installed [loopback helper and local JSON procedure](https://github.com/niobium-nz/intelliman/blob/3aa6fe0c44ceba9b09c80e86ddb777e4a8953c66/docs/development/prod-owner-quickstart.md)
is an emergency-only fallback, not the ordinary setup workflow. See the
[hosted operator access and lifecycle contract](hosted-operator-access.md)
for the protected platform and stop/reconciliation details.
