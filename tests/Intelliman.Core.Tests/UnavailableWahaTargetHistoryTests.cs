using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class UnavailableWahaTargetHistoryTests
{
    [TestMethod]
    public async Task MissingDurableHistoryNeverMakesAnAmbiguousResultCompleteOrExtendsDeadline()
    {
        DateTimeOffset now = new(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);
        DispatchPostCommand command = DispatchPostCommand.Create("route", "revision",
            new(new(SourceKind.WhatsApp, "source"), "post", now, now, "fixture", []), [new("group")]);
        var target = TargetDeliveryLedger.Freeze(command, command.Destinations[0], "sender", new string('a', 64));
        var claimed = TargetDeliveryLedger.Admit(TargetDeliveryLedger.Initial(target), now, "claim-one").State;
        var uncertain = TargetDeliveryLedger.MarkUncertain(claimed, claimed.Version, "claim-one", now, new string('b', 64));
        var request = TargetDeliveryLedger.HistoryRequest(uncertain, now);
        ITargetHistory history = new UnavailableWahaTargetHistory();
        var evidence = await history.ReadAsync(request, CancellationToken.None);
        Assert.AreEqual(HistoryStrength.Absent, evidence.Strength);
        Assert.AreEqual(0, evidence.InspectedEntries);
        Assert.IsNull(evidence.ProviderIdentitySha256);
        var observed = TargetDeliveryLedger.Reconcile(uncertain, uncertain.Version, now, evidence);
        Assert.AreEqual(TargetState.Uncertain, observed.State);
        Assert.AreEqual(uncertain.ReconcileUntil, observed.ReconcileUntil);
        Assert.AreEqual(TargetAdmission.Claimed, TargetDeliveryLedger.Admit(observed, request.Deadline, "claim-two").Admission);
        using var cancelled = new CancellationTokenSource();
        cancelled.Cancel();
        await Assert.ThrowsAsync<OperationCanceledException>(async () => await history.ReadAsync(request, cancelled.Token));
    }
}
