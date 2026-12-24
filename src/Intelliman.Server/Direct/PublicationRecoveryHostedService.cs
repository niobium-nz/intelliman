using Intelliman.Core.Direct;

namespace Intelliman.Server.Direct;

// Register only for explicitly enabled matching Dispatcher consume mode.
// Each sweep resolves a new scope; no Edge process/message is needed.
internal sealed class PublicationRecoveryHostedService(
    IServiceScopeFactory scopes,
    ILogger<PublicationRecoveryHostedService> logger,
    TimeProvider clock) : BackgroundService
{
    protected override Task ExecuteAsync(CancellationToken stoppingToken)
    {
        PublicationRecoveryLoop loop = new(async (pages, size, token) =>
        {
            await using var scope = scopes.CreateAsyncScope();
            var recovery = scope.ServiceProvider.GetRequiredService<PublicationRecovery>();
            return await recovery.SweepAsync(pages, size, token);
        }, clock, null);

        return loop.RunAsync(TimeSpan.FromSeconds(30), TimeSpan.FromSeconds(25), 2, 25, summary =>
        {
            PublicationRecoveryReceipt? receipt = summary.Receipt;
            logger.LogInformation(
                "Recovery sweep {Outcome}: pages {Pages}, examined {Examined}, acknowledged {Acknowledged}, unresolved {Unresolved}, cursor conflict {CursorConflict}, reached end {ReachedEnd}.",
                summary.Outcome, receipt?.Pages, receipt?.Examined, receipt?.NewlyAcknowledged,
                receipt?.UnresolvedErrors, receipt?.CursorConflict, receipt?.ReachedEnd);
        }, stoppingToken);
    }
}
