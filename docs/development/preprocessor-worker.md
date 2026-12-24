# Optional TEST preprocessing runtime (IM-120)

Source-only candidate. The runtime is isolated to TEST and disabled by default. It does not add preprocessing, paid AI calls or new accounts to the existing Direct MVP.

- The same Server image supports an independent Preprocessor role. Edge and Dispatcher remain separate. The Preprocessor has no WhatsApp account, watcher, sender or group credentials; only this role reads `OPENAI_API_KEY`.
- Configure an explicit next hop. A Destination route remains unchanged. A Queue route uses `NextHop: { "Kind": "Queue", "Queue": "preprocesspostcommand" }` and explicit eventual destination/account aliases and profile at route level:
  ```json
  {
    "SourceId": "fictional-page",
    "NextHop": { "Kind": "Queue", "Queue": "preprocesspostcommand" },
    "Preprocess": {
      "ProfileId": "caption",
      "ProfileVersion": "v1",
      "Destinations": [{ "AccountAlias": "fictional-sender", "GroupAlias": "fictional-group" }]
    }
  }
  ```
  The source still has its own backend/account and watch-start settings. This does not rename or overload the source.
- Edge requires `Relay:PublicationOutbox:Enabled` and `Relay:PreprocessSource:Enabled` for these routes. After exact media verification, its typed original command is persisted to separate `PreprocessInputs` metadata and private content-addressed Blob, then handed only to the preprocessing queue. The ordinary direct outbox receives no original AI-route command. Both capture and explicit Page history recovery use this selection. A stopped source or lost broker receipt cannot lose durable input; the owning cloud Preprocessor scans the fixed Table states with a saved cursor.
- Preprocessor requires `Preprocessing:Enabled`, role Preprocessor, TEST, app ID `intelliman-preprocessor-test` and component `intelliman-preprocessor-test-bus`. Configure exact Edge publisher pair and the same routing revision/projection. Profiles are an explicit map keyed by profile ID with `Version`, `Instructions`, `MaximumTextLength`, optional `RequiredVerbatim` list. Configure an explicit HTTPS OpenAI endpoint and model. No model tools, image input, private group addressing, content telemetry, or fallback to original text on invalid output. Required literals and immutable identity/media are validated; general factual-quality guarantee still needs controlled live acceptance.
- The durable CAS claim owns each exact stored input, retries transient failures within the bounded policy, and records invalid results as ActionRequired. A saved rewrite is created conditionally at the same job identity, with request digest, profile digest (including model/provider/endpoint fingerprint), profile version and typed dispatch. Its immutable Blob payload is verified on read. Original content/media identity and destinations are preserved. The transformed dispatch is verified in the separate publication outbox before the input is acknowledged. Any lost transformed queue handoff belongs to the existing cloud Dispatcher recovery.
- Dispatcher requires `Relay:PreprocessorDispatch:Enabled` alongside actual TEST durable dispatch and the exact configured Preprocessor publisher pair. Its existing Edge and own recovery Dapr pairs remain distinct. Before contacting the sender, verify the original input, immutable saved rewrite and exact transformed dispatch, including on target submit and recovery. A Queue-selected original cannot bypass preprocessing.
- When changing source next hops or disabling the optional route, stop the source, reconcile all captured Input/Publication states, and keep the deployed PreprocessSource capability enabled for historical input lookup (no Queue next hop means no new preprocessing); retained tables and readback access stay available. Decide how outstanding jobs are handled. Reused revision or profile version cannot silently repoint a stored job. Do not start a second concurrently capturing source with a different route revision.
- `PreprocessorTest.bicep` is a candidate separate Consumption app, input/output queue-scoped role grants and two private tables. Default no Dapr or worker queue/cron rule; no ingress; zero minimum replicas. Enabling the worker requires separately generated exact route/profile/provider configuration and credentials, an independently verified released build, and controlled TEST. Do not deploy this template as an activation proof. 
- Private source builds can set `NiobiumAISourceRoot` to the verified shared source checkout; a future pinned published package version uses `NiobiumAIPackageVersion`. Default builds do not activate the AI dependency. There are no invented package versions. Publication of shared dependencies, real controlled-provider acceptance, replica lifecycle proof and owner-selected production rewrite route are outstanding.
