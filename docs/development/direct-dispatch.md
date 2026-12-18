# Direct Dispatcher

[IM-110 (#16)](https://github.com/niobium-nz/intelliman/issues/16) adds an opt-in queue consumer to the [Direct Dispatcher profile](direct-storage.md). No watcher credentials or running Edge are required. Use an independent sender account, private storage and environment-specific secrets. Keep the [operator-only profile](#operator-access) separate from the live subscription.

## Configuration

This illustrative fragment extends the Dispatcher example under `Intelliman`. The default configuration leaves the sender and its queue subscription off. Enable the runtime for a private operator window. Set `Dispatch:Enabled` to true only for a reviewed and authorized route set with a working, verified sender. The local Dapr subscription uses the contract-derived queue `dispatchpostcommand`. Its publisher app ID and publisher component must match the permitted Edge producer. Give both ends the same configuration version and change it whenever a binding changes.

```json
{
  "ConfigurationVersion": "synthetic-v1",
  "WhatsApp": {
    "AccountAlias": "sender",
    "Runtime": { "Enabled": true }
  },
  "Dispatch": { "Enabled": false },
  "Dapr": {
    "PubSubName": "receiver",
    "PublisherAppId": "edge",
    "PublisherComponent": "publisher"
  }
}
```

Give the C# service and its private supervisor a fresh shared `WHATSAPP_SENDER_GUARD_KEY` of 32 random bytes encoded as 64 lowercase hex digits. Only C# gets `WHATSAPP_SENDER_OPERATOR_KEY`, an independent random secret of 32 to 128 printable ASCII characters without spaces. Keep both out of the shell history, browser URLs and logs. WAHA gets a separate ephemeral credential from its supervisor.

## Supervisor

Run [the supervisor](../../scripts/direct/guard.cjs) as the parent process of the pinned WAHA NOWEB 2026.11.1 runtime. Keep [the version selector](../../scripts/poc/sender-version.cjs) at its relative path in the runtime bundle. Only the supervisor and WAHA share a filesystem. The application uses loopback port 3000 with a guard response marker. The child uses port 3001. Keep both ports and the Dapr callback off external ingress. The operator and Dapr requests must come from trusted local processes. Reject untrusted forwarded headers and keep the app channel private.

Choose exactly one `INTELLIMAN_SENDER_MODE` in the supervisor environment.

| Mode | Session policy | Sends |
| --- | --- | --- |
| `bootstrap` | Explicit initial pairing on an empty approved share, or inspect an existing configuration | Denied |
| `operator` | Requires the existing session configuration | Denied |
| `worker` | Requires the existing configuration and nonempty credentials | Allowed only after ownership and working status |

Use the [proven storage layout](../evidence/core-poc.md) with one dedicated Azure Files CIFS mount at `/mnt/sender`. Only the NOWEB directory links into the temporary WAHA root. Metadata stays local to the replica. Use a single active revision and zero to one replicas. An exclusive owner directory and checked witness protect against overlap during replacement. The supervisor checks writable storage and ownership during runtime and before each submit. In worker mode every ownership check also requires a regular nonempty credential file. On loss it stops the child and leaves the claim for private investigation. Normal shutdown waits for the child to exit before releasing the claim. Never take over an unknown claim, wipe the session or start a second owner to recover.

## Operator access

Use a private local connection to the C# service. Supply the operator token as a Bearer credential. Read `/operator/whatsapp/sender/status` and substitute the configured account alias where appropriate. The first authenticated request can initiate ownership acquisition. A 503 can indicate initialization. Only a linked working session may send. An authorized operator can read a no-store PNG at `/operator/whatsapp/sender/qr` when the session requests a scan. Treat the QR as a credential. Never scan to replace a valid login. Pairing, membership and live messages need the appropriate private operator actions.

Application readiness at `/health` remains independent of sender state. Operator-only mode advertises no subscription. On a private worker the released Dapr adapter validates the CloudEvent at `/dapr/receive`. The host rejects Forwarded and X-Forwarded-For headers on discovery and callback routes. Keep ingress disabled even if a proxy removes these headers. Restrict queue writers and Dapr components to the intended environment. Producer metadata provides a routing check only.

## Delivery and recovery

Before sending, the dispatcher validates the configuration version and resolves the complete list of destination aliases against its own group allowlist. It allows 30 seconds for normal startup within the callback and waits 500 ms between observations. A QR request, failed state, late result, cancellation or missing ownership prevents success. The handler checks working status before each operation and verifies media references against Blob contents. For each group, a text-only post becomes one text. An album becomes individual photos in source order with the original text on the first photo only.

The handler returns success only after all required provider receipts match. Failures or uncertainty return the Dapr failure result where possible. A timeout or partial fanout can leave messages accepted at some destinations. The platform can redeliver the job. There is no application retry, transaction, outbox, per-target ledger or delivery guarantee. Inspect the queue and receiving phones privately before recovery. Do not replay any PoC approval or uncertain attempt.

The offline checks use synthetic CloudEvents and media, a simulated WAHA transport and disposable ownership fixtures. [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) owns packaging, access, queue scaling and deployed verification. A local pass does not demonstrate real login persistence, callback timing for a particular album, group delivery or production release.
