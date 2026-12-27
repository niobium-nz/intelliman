# Dashboard owned-scope projection

> **Supporting reference.** [Read scoped status and use private recovery controls](private-dashboard-runtime.md).

The private dashboard receives the already mapped, single owning recovery
scope from its host composition. The configured hosted profile must match
that durable scope. The registered scope, server-side route and source-level
reader alias, exact actor, and sender account must match before any storage
evidence is read. The browser does not choose an environment or a storage
authority: the endpoint qualifies each route against the registered sender,
reader alias and complete configured destination fanout before exposing it.
The browser validates the returned source key/kind and logical identifiers,
a single coherent authenticated catalog, and the full render/action-critical
status shape, including exact optional requested job and target filters,
before presenting any target choices. Missing or malformed status
clears scope-specific eligibility; ordinary unavailable status clears stale
admission and choices without treating a valid catalog as false evidence.

The core scope labels TEST and PROD continue to identify durable ownership;
LOCAL and unknown labels are not hosted recovery authorities. There is no
stage-specific dashboard evidence, provider, account, or route admission.
Both synthetic owning labels exercise the same private endpoint and bounded
Table SDK reads with fictional data. This is a source-level parity slice:
the currently separate recovery admission/bootstrap, private terminal
bridge, authorization and deployed role/grant model still require their own
common configuration migration. No operator endpoint or recovery action is
enabled merely by accepting this source; preserve default-off configuration,
exact private loopback and bearer admission, and normal protected release
approval. No sends, provider calls, credential, deployed profile or account
changes are required for the tests.
