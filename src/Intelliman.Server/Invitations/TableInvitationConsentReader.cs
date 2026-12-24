#if INTELLIMAN_WAHA_INVITATION
using Azure;
using Azure.Data.Tables;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Invitations;

namespace Intelliman.Server.Invitations;

// Transport only: the independently trusted issuer determines consent and
// revocation. This worker cannot create a grant or turn a command into one.
internal sealed class TableInvitationConsentReader : IInvitationConsentReader
{
    internal const string TableName = "InvitationConsents";
    internal const string TestEndpoint = "https://intellimanstdtest.table.core.windows.net";
    private static readonly string[] Fields = [
        "PartitionKey", "RowKey", "Schema", "KeyVersion", "Environment", "Producer",
        "RecipientCommitment", "BindingDigest", "ConsentReference", "VerifiedAt", "ExpiresAt",
        "AuthorizedToInvite", "ExplicitConsent", "OptedOut"
    ];
    private readonly TableClient table;
    private readonly string environment, producer, keyVersion, partition;
    private readonly HashSet<string> bindings;

    internal TableInvitationConsentReader(TableClient table, string environment, string producer,
        string keyVersion, IEnumerable<string> bindingDigests)
    {
        if (environment != "TEST" || table.Name != TableName)
            throw new InvalidOperationException("Consent store must belong to the private TEST invitation projection.");
        this.table = table;
        this.environment = environment;
        this.producer = SourceIdentity.RequireAlias(producer);
        this.keyVersion = SourceIdentity.RequireAlias(keyVersion);
        // Aliases cannot contain the delimiter, and all commitments/digests
        // have a fixed canonical shape. The same exact tuple is verified in
        // the row itself; no cross-producer, alias or key-version query.
        partition = environment + "|" + keyVersion + "|" + producer;
        var configured = bindingDigests.ToArray();
        bindings = new(configured, StringComparer.Ordinal);
        if (configured.Length == 0 || bindings.Count != configured.Length || !configured.All(Digest))
            throw new InvalidOperationException("Consent store requires exact configured invitation bindings.");
    }

    private static bool Digest(string? value) => value is { Length: 64 } && value.All(char.IsAsciiHexDigitLower);
    private static InvalidOperationException InvalidRow() => new("Invalid invitation consent projection.");

    public async Task<InvitationConsent?> ReadAsync(string environment, string producer,
        string recipientCommitment, string bindingDigest, CancellationToken token)
    {
        if (environment != this.environment || producer != this.producer || !Digest(recipientCommitment)
            || !Digest(bindingDigest) || !bindings.Contains(bindingDigest))
            throw new InvalidOperationException("Invitation consent lookup scope differs.");
        string rowKey = recipientCommitment + "-" + bindingDigest;
        // Fresh, one exact point read at every existing admission boundary.
        // 404 alone is absence. Dependency errors propagate; no speculative
        // negative/positive result or locally fabricated verified timestamp.
        var response = await table.GetEntityIfExistsAsync<TableEntity>(
            partition, rowKey, Fields, cancellationToken: token);
        if (!response.HasValue) return null;
        TableEntity row = response.Value ?? throw InvalidRow();
        if (row.PartitionKey != partition || row.RowKey != rowKey || row.ETag == default || row.ETag == ETag.All
            || row.GetInt32("Schema") != 1 || row.GetString("KeyVersion") != keyVersion
            || row.GetString("Environment") != environment || row.GetString("Producer") != producer
            || row.GetString("RecipientCommitment") != recipientCommitment || row.GetString("BindingDigest") != bindingDigest
            || row.GetString("ConsentReference") is not { } reference || !Digest(reference)
            || row.GetDateTimeOffset("VerifiedAt") is not { } verified || verified.Offset != TimeSpan.Zero
            || row.GetDateTimeOffset("ExpiresAt") is not { } expires || expires.Offset != TimeSpan.Zero || expires <= verified
            || row.GetBoolean("AuthorizedToInvite") is not { } authorized
            || row.GetBoolean("ExplicitConsent") is not { } explicitConsent
            || row.GetBoolean("OptedOut") is not { } optedOut)
            throw InvalidRow();
        // Preserve the issuer's observed timestamp, expiry and revocation,
        // including a valid expired or opted-out row. InvitationAdmission and
        // ScopedExistingLinkWire already own current-time/consent decisions.
        return new(environment, producer, recipientCommitment, bindingDigest, reference,
            verified, expires, authorized, explicitConsent, optedOut);
    }
}
#endif
