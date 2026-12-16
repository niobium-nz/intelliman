using Intelliman.Contracts.Poc;

namespace Intelliman.Core.Poc;

public static class TransportFixtureFactory
{
    public static DispatchPostCommand CreateStartup(Guid jobId)
        => new(1, jobId, "startup-only", "poc-v1",
            new RelayPost("synthetic", jobId.ToString("N"), "F05 startup wait"),
            [new DestinationReference("no-send")]);

    public static PreprocessPostCommand Create(Guid jobId)
        => new(new DispatchPostCommand(
            1, jobId, "test-only", "poc-v1",
            new RelayPost("synthetic", jobId.ToString("N"), "F06 pass-through"),
            [new DestinationReference("no-send")]), "pass-through-v1");
}