using Intelliman.Core.Direct;

namespace Intelliman.Server.Direct;

// Separately bounded lanes for materialization and target retry. Rotate
// between them while awake, so a long provider wait in one lane cannot
// starve the other behind a single shared sweep budget.
internal sealed class DurableTargetRecoveryHostedService(IServiceScopeFactory scopes,
    ILogger<DurableTargetRecoveryHostedService> logger, TimeProvider clock) : BackgroundService
{
    protected override Task ExecuteAsync(CancellationToken stoppingToken) =>
        RunAsync(async (lane, token) =>
        {
            await using var scope = scopes.CreateAsyncScope();
            if (lane == 0)
            {
                var result = await scope.ServiceProvider.GetRequiredService<AcknowledgedPublicationRecovery>()
                    .SweepAsync(2, 25, token);
                logger.LogInformation("Acknowledged recovery examined {Examined}, materialized {Materialized}, existing {Existing}, unresolved {Unresolved}.",
                    result.Examined, result.Materialized, result.Existing, result.Unresolved);
            }
            else
            {
                var result = await scope.ServiceProvider.GetRequiredService<TargetRecovery>()
                    .SweepAsync(2, 25, token);
                logger.LogInformation("Target recovery examined {Examined}, jobs {Jobs}, complete {Complete}, unresolved {Unresolved}.",
                    result.Examined, result.Jobs, result.Complete, result.Unresolved);
            }
        }, lane => logger.LogWarning("Durable recovery lane {Lane} did not complete.", lane),
            (delay, token) => Task.Delay(delay, clock, token), clock, stoppingToken);

    // Startup invocation, then periodic while awake. Await the previous lane
    // even after its cancellation; never spin up overlapping sweeps. The
    // invoked components own bounded storage/provider calls and durable claims.
    internal static async Task RunAsync(Func<int, CancellationToken, Task> run, Action<int> incomplete,
        Func<TimeSpan, CancellationToken, Task> delay, TimeProvider clock, CancellationToken stoppingToken)
    {
        int lane = 0;
        try
        {
            while (!stoppingToken.IsCancellationRequested)
            {
                using (var budget = new CancellationTokenSource(TimeSpan.FromSeconds(110), clock))
                using (var linked = CancellationTokenSource.CreateLinkedTokenSource(budget.Token, stoppingToken))
                {
                    try
                    {
                        await run(lane, linked.Token);
                        linked.Token.ThrowIfCancellationRequested();
                    }
                    catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested) { break; }
                    catch (Exception) { incomplete(lane); }
                }
                lane = 1 - lane;
                await delay(TimeSpan.FromSeconds(30), stoppingToken);
            }
        }
        catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested) { }
    }
}
