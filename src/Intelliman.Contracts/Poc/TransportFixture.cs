namespace Intelliman.Contracts.Poc;

// IM-103 synthetic fixtures only. No provider identifiers or real destinations.
public sealed record RelayPost(string SourceId, string ProviderPostId, string Text);

public sealed record DestinationReference(string DestinationId);

public sealed record DispatchPostCommand(
    int SchemaVersion,
    Guid JobId,
    string RouteId,
    string ConfigurationVersion,
    RelayPost Post,
    DestinationReference[] Destinations);

public sealed record PreprocessPostCommand(DispatchPostCommand Dispatch, string ProfileVersion);