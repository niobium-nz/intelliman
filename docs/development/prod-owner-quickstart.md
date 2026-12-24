# PROD: onboard an account and define your relay

After Intelli verifies the installed, stopped PROD platform, the owner only
chooses the account, source(s), receiving group alias(es), and route(s).
The Azure resource and permission setup, immutable release, Edge host and
deployment machinery are Intelli's work, not an owner installation procedure.
Do not perform these steps while the Dispatcher is active.

## 1. Onboard the sender and name its receiving groups

On the configured operator Mac, use the installed private helper (no checkout,
subscription selection, role setup or template compilation is needed):

```sh
~/.intelliman-prod-owner/prod-owner open --copy-key
```

For a different authorized workstation, the equivalent commands use
`python3 -B scripts/direct/prod_owner.py` from the reviewed release checkout
with `--subscription` or the `INTELLIMAN_PROD_SUBSCRIPTION` setting for open,
close and status operations.

This Mac command starts only the private installed onboarding operator, checks
the Dispatcher is stopped and queue empty, copies the existing operator access
key privately to the clipboard, and opens a loopback proxy. Open the URL it
prints in your own browser and paste the copied key to unlock. Clear the
clipboard afterward (`pbcopy </dev/null`). On Linux omit `--copy-key` and
retrieve the existing operator key privately. Never paste a key or QR into chat.

In the UI, add your chosen account alias, scan the QR with the intended phone,
check its groups and save your own receiving group aliases. Export the selected
alias bindings to your private local file, e.g. `bindings.json`. Pause the
selected account and verify its status says **Stopped** before leaving the UI.
Close the browser tab, then interrupt the proxy (Ctrl-C). Run:

```sh
~/.intelliman-prod-owner/prod-owner close
```

This stops the private operator and verifies zero replicas. The saved account
and group mapping are preserved. A proxy disconnect is **not** an automatic
account pause: if interrupted unexpectedly, reconcile the account status first.

## 2. Choose the sources and their next hops

Save a private JSON file called `relay.json`, using only the following existing
configuration concepts. Values here are fictional examples; choose the actual
Page ID, cutoff, provider or WhatsApp reader group yourself. Select the receiving
alias you already saved in the UI. Aliases in this configuration use lowercase
letters, digits, hyphens, underscores or dots.

```json
{
  "Watchers": {
    "FacebookPage": {
      "Backend": "LurkApiPublic",
      "Sources": {
        "my-page": {
          "PageId": "125",
          "WatchStartUtc": "2026-12-25T00:00:00Z",
          "IntervalSeconds": 1800
        }
      }
    }
  },
  "Routes": {
    "FacebookPage": {
      "my-route": {
        "SourceId": "my-page",
        "NextHop": {
          "Kind": "Destination",
          "Destinations": ["news"]
        }
      }
    }
  }
}
```

- Choose `ScrapeCreatorsPublic` or `LurkApiPublic` for public Page sources,
  according to the provider you want to use. `WatchStartUtc` is a publication
  cutoff, not when the worker starts. Omit `IntervalSeconds` for the 30-minute
  default. You can optionally supply `Polling` at watcher level with
  `IntervalSeconds`, `TimeoutSeconds`, and `BatchLimit`, or a canonical Page
  `Url` in a source. The helper makes no provider calls.
- For a WhatsApp source, instead (or also) add the `WhatsApp` sections:
  `"Watchers": {"WhatsApp": {"Sources": {"inbox":
  {"AccountAlias": "reader-a", "GroupId": "111@g.us"}}}}`.
  Its corresponding `Routes.WhatsApp` entry uses `"SourceId": "inbox"` and
  the same destination next-hop shape as above. The reader account is a
  separate Edge runtime/link, not the sender's Azure session. Intelli stages
  its runtime and the owner chooses and links the actual reader account if
  needed. One Edge runtime supports one reader account.
- Multiple sources need separate named routes. One route can fan out to several
  existing receiving aliases in the exported sender account. The currently
  supported direct route is a destination next hop. The AI queue next hop is not
  yet implemented.

## 3. Save the configuration for the installed platform

```sh
~/.intelliman-prod-owner/prod-owner prepare /private/path/bindings.json /private/path/relay.json
```

This local-only command validates the selected catalog aliases and source
routes, automatically assigns a matching routing revision and preserves the
private worker keys for future revisions. It writes a new private revision
directory under `~/.intelliman-prod-owner`. It does not create a deployment,
call a Facebook endpoint, start any watcher or send a message. Keep the
directory and its parent private. The Dispatcher parameters contain its
selected receiving groups; the Edge settings and logical references do not
contain those addresses. Never paste the binding, key files, or configuration
contents into chat, or commit them to Git.

Tell Intelli that the chosen configuration is ready and give the private
directory location on the authorized operator host. Intelli handles the
platform handoff: stage the selected stopped components using the generated
inputs, verify the saved sender and any selected reader, and report actual
readiness before the owner decides to run the real route. The owner is not
asked to install role grants, issuers, Podman, Azure templates, Dapr or workers.
If you only want to check the current operator without opening it, run
`~/.intelliman-prod-owner/prod-owner status`. The first real route and
receiving-phone evidence remain separate from environment installation. A Page
source needs the selected provider’s existing authorized PROD API key; no
provider request or paid polling occurs during this preparation.
