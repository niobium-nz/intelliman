# Private recovery dashboard console (#31, #183)

> **Supporting reference.** [Read scoped status and use private recovery controls](private-dashboard-runtime.md).

The existing dashboard and recovery actions operate only on the owning,
already-active durable recovery Dispatcher, when explicitly configured. The historical local TEST wrapper remains TEST-only; the common source profile does not authorize a new PROD transport or operation. This source-only console
does not deploy, start, wake, reconfigure, or scale a worker. It does not create
a public ingress, general HTTP tunnel, new secret, or alternate provider path.
It is distinct from the existing TEST/PROD onboarding and no-send smoke
consoles: those profiles retain their previous command and behavior.

When the verified TEST image and authorized private recovery Dispatcher are
already running, the operator may connect their local browser through:

```sh
python3 scripts/direct/dashboard_test_proxy.py --subscription TEST_SUBSCRIPTION_UUID
```

The CLI requires an explicit TEST subscription, binds only to
`127.0.0.1`, and prints one local URL. It execs only the existing
`rg-intelliman-test/intelliman-sender-test` Dispatcher container, with the
fixed `--dashboard-console-bridge` command. The command checks the explicitly
configured durable publication/recovery/gate, native owning app, route revision
and independent Dapr publisher/component pairs using the same role metadata in
either supported hosted label,
and exits instead of starting the ordinary host if that profile is unavailable
or the command is malformed. The fixed nonsecret role projection also refuses
competing role switches and known probe markers, including malformed switches.
This preflight does not prove the current listener exists or that its effective
configuration equals the local metadata; the mapped private endpoints remain
responsible for all actual authorization and durable checks. An inactive app
is not started or otherwise altered. Closing the console ends the local bridge, not the worker.

Enter the existing recovery operator bearer in the browser dashboard as
already required. The console never retrieves it from Azure or the container
environment, substitutes it, prints it, or includes it in command arguments.
Only the actual private HTTP endpoints apply authorization and durable scope.
Shell/assets may load without a key; all catalog/status and recovery actions
require the browser's existing bearer. The local handler rejects other
hosts/origins, forwarded headers, duplicate sensitive headers, non-JSON bodies,
and any method/path/operation not in this explicit table:

| Method and exact path | Required operation header |
| --- | --- |
| GET `/operator/dashboard`, `/operator/dashboard/app.js`, `/operator/dashboard/style.css` | None |
| GET `/operator/dashboard/api/catalog`, `/operator/recovery/admission` | None |
| POST `/operator/dashboard/api/status` | `dashboard` |
| POST `/operator/recovery/admission/pause` | `pause` |
| POST `/operator/recovery/admission/resume` | `resume` |
| POST `/operator/recovery/resume-job` | `recovery` |
| POST `/operator/recovery/replay/preview`, `/admit`, `/status`, `/execute` | `recovery` |

The four replay suffixes above all belong to `/operator/recovery/replay`.
No onboarding/QR/session, group administration, dead-letter repair, Dapr,
health, arbitrary provider, or arbitrary path is exposed by this bridge. The historical TEST wrapper does not target PROD.

Gate pause/resume accepts the endpoint's existing 1 KiB JSON body budget (the Server separately validates the reason);
dashboard/status and replay/resume accept the existing 4 KiB JSON budget.
The relay permits the recovery endpoint's 110-second operation budget plus
bounded transport margin. The local console serializes operations, does not
queue another mutation behind a busy action, and stops reusing a transport
after an ambiguous timeout or failure. It never resends automatically. If a
mutation completes uncertainly, inspect its existing durable status before an
explicit new action. No caching, redirects, cookies, or external proxy
forwarding is used.

Synthetic HTTP and terminal/profile tests are included in ordinary test
discovery. They substitute fake local HTTP and terminal transports; no
actual Azure exec, worker, selected account, queue, provider or live operator
credential is used by the verification.
