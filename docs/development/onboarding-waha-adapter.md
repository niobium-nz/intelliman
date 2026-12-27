# Dedicated WAHA onboarding runtime

> **Supporting reference.** [Link WhatsApp accounts and save verified group aliases](whatsapp-onboarding.md).

This adapter is for the #171 private operator control plane. It must **never**
be pointed at an existing Edge reader, Dispatcher sender, or their stored
session files. Use a separately provisioned WAHA Core NOWEB 2026.11.1 instance
for each environment and role. It listens only on 127.0.0.1:3108 in the
operator service's private network namespace. Do not publish its port, Swagger
or provider dashboard. The onboarding service must not host several of these
instances in one namespace, because the port is deliberately fixed.

Use an independent API key and a separately mounted authentication directory
for each instance. Do not mount, copy, import or relink the existing
`default` session, and do not share the mount between runtime owners. Start
without automatic restart, webhook/notification defaults, connected apps,
or queue publication. The adapter creates only generated `im-...` slots
with history storage and session webhooks disabled. It refuses an existing
slot with a different storage or webhook configuration. Browser code only
calls the authenticated onboarding service; it never obtains the WAHA key or
a URL to WAHA.

In Azure TEST, mount the dedicated session share at `/mnt/onboarding`, not
over the provider's entire storage root. The [provider startup wrapper](../../src/Intelliman.AppHost/onboarding-waha-start.sh)
requires that mount, links only the `noweb` session directory into local scratch,
and keeps the `metadata/waha.sqlite3` database on the container's local
filesystem. This follows the [existing TEST sender layout](../../scripts/poc/sender.cjs)
without reusing its share or account. The onboarding sidecar could not start
with `SQLITE_BUSY: database is locked` when the SQLite database itself was on
the Azure Files SMB mount. It has separate startup and readiness checks. The
network-disabled contract test recreates the exact wrapper and two unstarted
sessions with the same persistent mount; it does not establish a WhatsApp link.

Use session status and phone verification to reconcile a failed or ambiguous
operation. Stopping a pending slot does not log out or erase its credential
directory. Pairing and group checks do not activate a route, send a test
message or connect to the live Dispatcher. Deployment, actual link checks
and any future transfer of ownership are separate operations.
