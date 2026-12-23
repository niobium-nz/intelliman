# Dedicated WAHA onboarding runtime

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

Use session status and phone verification to reconcile a failed or ambiguous
operation. Stopping a pending slot does not log out or erase its credential
directory. Pairing and group checks do not activate a route, send a test
message or connect to the live Dispatcher. Deployment, actual link checks
and any future transfer of ownership are separate operations.
