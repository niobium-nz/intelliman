using Niobium;

namespace Intelliman.Contracts.Direct;

// One immutable source identity, one initially selected publication.
// The Table stores only the durable pointer and transition evidence, not the potentially large post.
public sealed record PublicationIntent
{
    public const string Table = "PublicationIntents";
    public const int CurrentSchema = 1;
    public const int Ready = 1;
    public const int Publishing = 2;
    public const int Acknowledged = 3;
    public const int ActionRequired = 4;
    public const int RouteChanged = 1;
    public const int InvalidPayload = 2;
    public const int AttemptsExhausted = 3;

    [EntityKey(EntityKeyKind.PartitionKey)]
    public string Source { get; init; } = null!;
    [EntityKey(EntityKeyKind.RowKey)]
    public string Post { get; init; } = null!;
    [EntityKey(EntityKeyKind.ETag)]
    public string? ETag { get; init; }
    public int SchemaVersion { get; init; }
    public string JobId { get; init; } = null!;
    public string PayloadSha256 { get; init; } = null!;
    public int PayloadLength { get; init; }
    public int State { get; init; }
    public long Version { get; init; }
    public int Attempts { get; init; }
    public DateTimeOffset CapturedAt { get; init; }
    public DateTimeOffset NextAttemptAt { get; init; }
    public string? ClaimId { get; init; }
    public DateTimeOffset? ClaimExpiresAt { get; init; }
    public DateTimeOffset? AcknowledgedAt { get; init; }
    public DateTimeOffset? ActionRequiredAt { get; init; }
    public int? Problem { get; init; }
}
