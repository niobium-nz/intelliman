# Historical TEST recovery admission gate initialization

> **Historical record.** [Pause recovery, resume a job or authorize replay](operator-replay-runtime.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

The recovery admission adapter intentionally refuses missing, unverified or paused state. The Table setup creates the table only; previously the create-only gate initialization primitive was tested but not callable by the deployment operator. The existing Dispatcher release now has an explicit one-shot command, using its already-verified configured account/source/actor and TEST Table identity:

`dotnet /app/Intelliman.Server.dll --initialize-test-recovery-gate`

Invoke only within the already-running and scoped, approved TEST durable recovery Dispatcher with RecoveryControl enabled and exact existing TEST Dapr pairs and application-state endpoint. The historical command retains its exact original TEST role/profile and Dapr-pair preflight separately from the common read/relay dashboard bridge. Common console eligibility cannot initialize a gate. The command takes no account, actor, endpoint or credential arguments. Wrong/malformed command, distinct role or missing required TEST profile rejects before host startup. The command builds the existing DI composition but never starts the listener, hosted workers, Dapr consumer, scheduling or provider access. It reads the gate, and only on a confirmed absent row uses the existing create-only primitive to initialize version 0 paused. It point-reads exact resulting durable state and reports whether the create response was confirmed and whether the observed row is paused and its version, without showing identifiers or credentials. Any already existing gate (open or paused, including higher versions and concurrent create) is read unchanged; it is never reset or implicitly unpaused. After unknown create response, one exact point-read is allowed; no second create, mutation, observation of success from response alone or implicit fallback. An unconfirmed read/receipt yields distinct nonzero exit. The already-authorized operator or deployment workflow can explicitly resume admission through its existing audited endpoint when the scoped TEST trial is ready; no new credential or manual owner configuration required by the bootstrap itself.

Exact ordinary source Server/test Release compile zero warnings/errors; eight RecoveryGateStorageTests passed, including three new fixture cases using actual Azure Table SDK transport with fictional data: first-exact paused initialization and non-reset of existing open gate; committed and uncommitted lost response with no resend; wrong scope or unavailable storage with no create. Two real CLI invocations with intentionally absent/malformed profile exited 2 before host startup. No actual gate initialization, account, provider, storage request or deployment occurred with this command. The actual isolated Azure Table transaction fixture is a separate verified test and does not authorize a real gate change.

## Current common runtime configuration (source-only parity)

Normal hosted sender recovery registration is explicitly controlled by the
existing `Relay:RecoveryControl:Enabled` capability, durable publication and
consuming sender configuration, validated owning Dispatcher profile and exact
independent Dapr recovery publisher verified against native app identity. The
same registered scope binds the operator, account, configured source allowlist,
route revision and Table custody in either hosted owning label. Private gate,
replay and resume admission use that scope, independent actor, existing exact
point evidence, one-purpose conditional permits and the unchanged explicit
operator confirmation. Unknown/absent gate, foreign scope, mismatched publisher,
ambiguous registration or unverified evidence still refuse. The label selects
persisted custody, not the recovery capability.

The historical command above remains precisely TEST-scoped and is not a PROD
bootstrap procedure. Common actual deployment, eligible native identity,
protected paused-gate initialization, replay operator custody and any real
provider/worker action still require their separate reviewed environment
qualification. Source and paired fictional transport tests do not authorize
creating a gate, resuming admission, activating a worker or resending anything.
