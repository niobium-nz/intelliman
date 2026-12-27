# Automated operational metadata inventory (#177)

The [operational metadata workflow](../../.github/workflows/operations-health.yml) provides an on-demand TEST or PROD observation without requiring a local checkout, scripts, run IDs, provider keys or a development computer. A small daily scheduled observation is TEST only; PROD remains an explicitly selected native protected environment job, not a recurring owner approval. The job **only** reads the selected resource group's ARM metadata through its existing environment-specific OIDC identity. It cannot start anything, contact WhatsApp/Facebook/OpenAI, peek or consume messages, inspect private session data, run a repair, change a setting, create/delete resources, or deploy. There are no new roles or external notification recipients from this source.

Choose TEST or PROD and leave `expect_standby` false for ordinary observation. Select true only when you expect the known components to be in stopped standby; it reports drift but never stops them. The workflow reports both fixed Basic queue status/counts (including scheduled/active/dead-letter), recognized sender/onboarding/dispatcher/preprocessor/catalog-smoke power, provisioning, revisions and observed replica counts, and any immutable public app image digests actually listed by ARM. The observed digest is not necessarily the latest checked source or desired release. Other apps in the isolated group are counted, not inspected or stopped; optional absent roles are explicitly not installed. A nonempty queue during normal activity is not automatically a fault; dead letters, unavailable metadata, failed provisioning and inconsistent stopped/replica state are findings. A completed inspection means data capture succeeded, not necessarily every service is healthy; missing values are `null`/unknown, never inferred zero. False standby expectation is not imposed during actual approved TEST workflows.

The summary and short private-operation-style aggregate artifact include only role labels, public digest(s), counts, stable finding codes and a SHA256 signature of the code set for later deduplicated notifications. Raw subscription/tenant/client IDs, runtime parameters, account/group identifiers, credentials, message bodies, provider tokens and raw Azure responses never enter the output. No external notification or automatic recovery, deletion, replay or spend setting is performed. Cost/credit and retention review collection, a deduplicated notification path and authorized bounded repair invocation remain distinct #177 work. The separate application-owned #23 scheduled recovery is unaffected.

Actual source fixture tests validate TEST/PROD exact reads, expected standby behavior, running zero scale, unknown versus zero, malformed/repeated IDs, unrelated resources, queue failure/dead letters and public-image-only readback. Actual GitHub TEST observation and native allowed PROD inspection are separate evidence. Do not call this a real delivery or selected production pilot.

### What “resolved” means in the comparison

The schema-2 comparison lists a previous finding under `resolvedFindings` only
when the latest comparable observation establishes that its condition cleared.
For example, both dead-letter counts must now be zero. A queue read failure, a
missing count, or an absent resource is not proof that old messages were handled.
A previous finding no longer reported but not positively cleared is listed under
`unconfirmedPriorFindings`. These are comparisons of two observations, not a
durable incident tracker or evidence of a particular repair. The original
observations, repeat-alert policy, PROD alert setting and read permissions are unchanged.
