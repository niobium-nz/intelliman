# Versioned rewrite core (#26 / IM-120, offline foundation)

> **Historical record.** [Route posts through the optional Preprocessor](preprocessor-worker.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

The separate Preprocess route will publish the versioned `PreprocessPostCommand` on
`preprocesspostcommand`. It contains the complete frozen original dispatch
envelope (logical destinations, source identity, original post/media, revision)
and selected profile ID/version. Direct routes keep publishing the existing
`DispatchPostCommand` unchanged. Neither route selection nor queue activation has
been changed by this isolated core slice.

The typed adapter returns only a nullable text/caption result. It does not own
authoritative source fields or route destinations. Construct the dispatch using
the original identity, dates, permalink, ordered media references and destinations.
An enabled profile selects its instructions, length limit and exact required
verbatim fragments from the original. This deterministic check can ensure those
fragments are present; it cannot prove semantic factual equivalence, and real
profile-specific fact extraction and controlled evaluation remain required.
Invalid, missing, oversized or destructive empty results fail closed. No implicit
pass-through, media replacement, automatic repair, or provider call is added.

The adapter/store boundary is private and has no concrete cloud implementation in
this slice. Before dispatch publish, `PrepareAsync` reads the saved result,
validates the profile and frozen request, or generates a new candidate and
conditionally creates the result keyed by the original dispatch job identity.
Always reread the saved winner. An ambiguous write raises an error and the next
delivery rereads first. Replays preserve the exact saved text, profile version,
original fields and stable dispatch identity. A changed request/profile on the
same identity or invalid stored fields blocks rather than silently rewriting.
Concurrent generation can occur before a winner commits, but cannot replace it.
Use a versioned result serialization and create-only immutable storage; changing
the digest serialization requires an explicitly compatible new result schema.
Durable publication must consume the verified saved result through #19, not call
the provider on each publication retry. The caller chooses the repair policy; this
slice only rejects invalid results, without logging text or source data.

Remaining: persistent result adapter and durable claim/recovery, active route
selection with immutable profiles, actual Niobium AI integration/package release,
separate ACA and scoped queues/identities/scaling, selected repair policy and
controlled TEST acceptance. No real provider, account, message or infrastructure
has been used for these fixture tests.
