using Intelliman.Core.Direct;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class PublicationRecoveryLoopTests
{
    [TestMethod]
    public async Task StartupThenPeriodicWithoutOverlapAndStopCancelsInFlight()
    {
        var entered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var due = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var second = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        using var stop = new CancellationTokenSource();
        int calls = 0;
        List<RecoverySweepSummary> summaries = [];
        PublicationRecoveryLoop loop = new(async (pages, size, token) =>
        {
            Assert.AreEqual(2, pages); Assert.AreEqual(10, size);
            if (Interlocked.Increment(ref calls) == 1)
            {
                entered.SetResult();
                await release.Task.WaitAsync(token);
                return new(1, 3, 1, 0, false, true);
            }
            second.SetResult();
            await Task.Delay(Timeout.InfiniteTimeSpan, token);
            throw new InvalidOperationException();
        }, TimeProvider.System, (_, token) => due.Task.WaitAsync(token));
        var run = loop.RunAsync(TimeSpan.FromSeconds(15), TimeSpan.FromMinutes(1), 2, 10, summaries.Add, stop.Token);
        await entered.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.AreEqual(1, calls);
        await Assert.ThrowsAsync<InvalidOperationException>(() => loop.RunAsync(TimeSpan.FromSeconds(15),
            TimeSpan.FromMinutes(1), 2, 10, summaries.Add, stop.Token));
        release.SetResult();
        due.SetResult();
        await second.Task.WaitAsync(TimeSpan.FromSeconds(5));
        stop.Cancel();
        await run.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.AreEqual(2, calls);
        Assert.HasCount(1, summaries);
        Assert.AreEqual(1, summaries[0].Receipt!.NewlyAcknowledged);
    }

    [TestMethod]
    public async Task FailedSweepReportsOnlyAggregateAndContinues()
    {
        using var stop = new CancellationTokenSource();
        List<RecoverySweepSummary> summaries = [];
        int calls = 0;
        PublicationRecoveryLoop loop = new((_, _, _) =>
        {
            if (++calls == 1) throw new IOException("private synthetic exception");
            return Task.FromResult(new PublicationRecoveryReceipt(1, 0, 0, 0, false, true));
        }, TimeProvider.System, (_, _) => Task.CompletedTask);
        await loop.RunAsync(TimeSpan.FromSeconds(15), TimeSpan.FromSeconds(30), 1, 1, summary =>
        {
            summaries.Add(summary);
            if (summaries.Count == 2) stop.Cancel();
        }, stop.Token);
        Assert.AreEqual(RecoverySweepOutcome.Failed, summaries[0].Outcome);
        Assert.IsNull(summaries[0].Receipt);
        Assert.AreEqual(RecoverySweepOutcome.Completed, summaries[1].Outcome);
    }

    [TestMethod]
    public async Task AlreadyStoppedDoesNotSweepOrSchedule()
    {
        PublicationRecoveryLoop loop = new((_, _, _) => throw new InvalidOperationException(),
            TimeProvider.System, (_, _) => throw new InvalidOperationException());
        await loop.RunAsync(TimeSpan.FromSeconds(15), TimeSpan.FromSeconds(30), 1, 1,
            _ => Assert.Fail(), new CancellationToken(true));
    }
}
