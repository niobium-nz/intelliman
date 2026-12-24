# Opt-in Dispatcher publication recovery (#23)

The candidate adds a cloud-owned runtime registration, default disabled.
Enable only with the matching TEST consuming Dispatcher configuration:

- Relay:PublicationRecovery:Enabled = true, Relay:Enabled = true,
  Dispatch:Enabled = true, WhatsApp:Runtime:Enabled = true.
- The actual Dapr app ID must be intelliman-sender-test and its existing scoped
  component intelliman-sender-test-bus. Set Dapr:RecoveryPublisherAppId and
  Dapr:PubSubName respectively; preserve the existing exact Edge publisher
  pair. The queue remains dispatchpostcommand.
- Configure Storage:ApplicationState to the reviewed TEST table endpoint,
  existing Storage:Media and destination aliases/account, and the complete
  current Routes:WhatsApp and Routes:FacebookPage (where configured). Supply
  the same RoutingRevision and exact ordered source/route/destination mapping
  as the Edge capture configuration. The constructor snapshots these values
  and does not read watcher/provider settings on the cloud Dispatcher.
  A route for another sender or unknown alias fails startup; a frozen intent
  with a changed revision, source, route or ordered destinations becomes
  ActionRequired rather than silently republishing.
- Register the shared PublicationIntent and PublicationScanCursor repositories
  against the one existing PublicationIntents table. Existing Blob payload and
  media readers verify the original immutable bytes during recovery. The real
  Dapr publisher is used for a bounded startup/periodic sweep, with the same
  retry policy and conditional claims as Edge. No Edge wake or provider poll.
- Existing workers with the flag absent/false use their original one-pair Dapr
  subscription and do not register scanning/hosted recovery. Active recovery
  is rejected outside explicitly consuming TEST Dispatcher.

The additive exact publisher pair API is verified in Niobium source commit
97c88d3c22cd6c0e27dde4d359eb9e4d7fecb024. The consuming public 5.0.96 package
does not support it: the candidate source requires the scoped released
Niobium.Messaging.Dapr version and matching lock update before normal builds.
A private local assembly of that exact source was used for these tests.
No local reference or lock change is intended for delivery.

The synthetic integration exercises an Edge capture with persisted due work,
then constructs a fresh Dispatcher with the actual composition and in-memory
durable storage/transport. The sweep publishes the identical logical job and
media digest, acknowledges its durable intent, and rejects a changed routing
revision or corrupted media; standby and wrong role/pair cannot schedule
recovery. No actual hosts, provider calls, broker, Azure grants or deployment
were used. This does not establish external exactly-once delivery.

The separate durable target runtime now supplies both the acknowledged-publication
materialization scan and unfinished-target due scan. See [runtime handoff](m2-runtime-handoff.md).
Actual TEST activation still requires the published shared pins, #23 two state
tables/grants and scale projection incorporation, private current route/configuration,
and a separately verified TEST release. No PROD action follows.
