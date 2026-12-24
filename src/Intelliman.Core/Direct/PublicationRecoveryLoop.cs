namespace Intelliman.Core.Direct;

public enum RecoverySweepOutcome { Completed, TimedOut, Failed }
public sealed record RecoverySweepSummary(RecoverySweepOutcome Outcome, PublicationRecoveryReceipt? Receipt);

// Awaited startup and subsequent periodic sweeps. No overlapping tasks or Edge messages.
// The scan's durable cursor, conditional claims and backoff remain authoritative.
public sealed class PublicationRecoveryLoop
{
    private readonly Func<int, int, CancellationToken, Task<PublicationRecoveryReceipt>> sweep;
    private readonly TimeProvider clock;
    private readonly Func<TimeSpan, CancellationToken, Task> delay;
    private int running;

    public PublicationRecoveryLoop(PublicationRecovery recovery, TimeProvider? clock = null)
        : this(recovery.SweepAsync, clock ?? TimeProvider.System, null) { }

    // This seam also permits deterministic offline tests with no timers or provider.
    public PublicationRecoveryLoop(Func<int, int, CancellationToken, Task<PublicationRecoveryReceipt>> sweep,
        TimeProvider clock, Func<TimeSpan, CancellationToken, Task>? delay)
    {
        this.sweep = sweep ?? throw new ArgumentNullException(nameof(sweep));
        this.clock = clock ?? throw new ArgumentNullException(nameof(clock));
        this.delay = delay ?? ((duration, token) => Task.Delay(duration, clock, token));
    }

    public async Task RunAsync(TimeSpan interval, TimeSpan sweepBudget, int maxPages, int pageSize,
        Action<RecoverySweepSummary> observe, CancellationToken stoppingToken)
    {
        if (interval < TimeSpan.FromSeconds(5) || interval > TimeSpan.FromMinutes(15) ||
            sweepBudget < TimeSpan.FromSeconds(1) || sweepBudget > TimeSpan.FromMinutes(2) ||
            maxPages is < 1 or > 16 || pageSize is < 1 or > 100)
            throw new ArgumentOutOfRangeException(nameof(interval));
        ArgumentNullException.ThrowIfNull(observe);
        if (Interlocked.Exchange(ref running, 1) != 0)
            throw new InvalidOperationException("Recovery loop is already running.");
        try
        {
            while (!stoppingToken.IsCancellationRequested)
            {
                using (var budget = new CancellationTokenSource(sweepBudget, clock))
                using (var linked = CancellationTokenSource.CreateLinkedTokenSource(stoppingToken, budget.Token))
                {
                    RecoverySweepSummary summary;
                    try
                    {
                        PublicationRecoveryReceipt receipt = await sweep(maxPages, pageSize, linked.Token);
                        linked.Token.ThrowIfCancellationRequested();
                        summary = new(RecoverySweepOutcome.Completed, receipt);
                    }
                    catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested) { break; }
                    catch (OperationCanceledException) when (budget.IsCancellationRequested)
                    {
                        summary = new(RecoverySweepOutcome.TimedOut, null);
                    }
                    catch (Exception)
                    {
                        // No exception text, payload, IDs, continuation or provider details.
                        summary = new(RecoverySweepOutcome.Failed, null);
                    }
                    if (stoppingToken.IsCancellationRequested) break;
                    observe(summary);
                }
                await delay(interval, stoppingToken);
            }
        }
        catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested) { }
        finally { Volatile.Write(ref running, 0); }
    }
}
