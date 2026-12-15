using Intelliman.Contracts.Poc;

namespace Intelliman.Core.Poc;

public static class TransportFixtureFactory
{
    public static PreprocessPostCommand Create(Guid jobId)
        => new(new DispatchPostCommand(
            1, jobId, "test-only", "poc-v1",
            new RelayPost("synthetic", jobId.ToString("N"), "F06 pass-through"),
            [new DestinationReference("no-send")]), "pass-through-v1");
}