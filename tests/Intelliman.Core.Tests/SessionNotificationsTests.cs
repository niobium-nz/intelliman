using System.Text.Json;
using Intelliman.Core.Recovery;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class SessionNotificationsTests
{
    private static readonly DateTimeOffset Now = new(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);
    private static readonly RecoveryScope Scope = new("TEST", RecoveryRole.Sender, "sender", [new(Guid.NewGuid(), Guid.NewGuid())], []);
    private static readonly string Receipt = new('a', 64);
    private static SessionMonitor Initial() => new("TEST", RecoveryRole.Sender, "sender", 0, 0, false, RecoveryObservedSession.Unavailable, null);
    private static RecoverySessionObservation Observe(RecoveryObservedSession state, DateTimeOffset time, bool owned = true)
        => new("TEST", RecoveryRole.Sender, "sender", time, owned, state);

    [TestMethod]
    public void RevocationAndVerifiedReauthenticationCreateExactlyOneNoticeEachAcrossRestart()
    {
        var first = SessionNotifications.Observe(Scope, Initial(), Observe(RecoveryObservedSession.AuthenticationNeeded, Now), null, Now);
        Assert.HasCount(1, first.Intents);
        Assert.AreEqual(SessionNoticeKind.AuthenticationNeeded, first.Intents[0].Kind);
        var restored = JsonSerializer.Deserialize<SessionMonitor>(JsonSerializer.Serialize(first.Monitor))!;
        var duplicate = SessionNotifications.Observe(Scope, restored, Observe(RecoveryObservedSession.AuthenticationNeeded, Now.AddSeconds(1)), null, Now.AddSeconds(1));
        Assert.IsEmpty(duplicate.Intents);
        var unknown = SessionNotifications.Observe(Scope, duplicate.Monitor,
            Observe(RecoveryObservedSession.Working, Now.AddSeconds(2), false), null, Now.AddSeconds(2));
        Assert.IsTrue(unknown.Monitor.AuthenticationIncidentOpen);
        Assert.AreEqual(RecoveryObservedSession.Unavailable, unknown.Monitor.LastObservedState);
        var recovered = SessionNotifications.Observe(Scope, unknown.Monitor,
            Observe(RecoveryObservedSession.Working, Now.AddSeconds(3)), null, Now.AddSeconds(3));
        Assert.HasCount(1, recovered.Intents);
        Assert.AreEqual(SessionNoticeKind.AuthenticationRecovered, recovered.Intents[0].Kind);
        Assert.AreNotEqual(first.Intents[0].NoticeId, recovered.Intents[0].NoticeId);
        Assert.AreEqual(first.Intents[0].IncidentSequence, recovered.Intents[0].IncidentSequence);
        Assert.IsEmpty(SessionNotifications.Observe(Scope, recovered.Monitor,
            Observe(RecoveryObservedSession.Working, Now.AddSeconds(4)), null, Now.AddSeconds(4)).Intents);
    }

    [TestMethod]
    public void ConfiguredReminderWorksWithoutAnyEdgeOrProviderObservation()
    {
        var maintenance = new SessionMaintenancePolicy("weekly", Now, 7);
        var first = SessionNotifications.Observe(Scope, Initial(), null, maintenance, Now);
        Assert.HasCount(1, first.Intents);
        Assert.AreEqual(SessionNoticeKind.MaintenanceReminder, first.Intents[0].Kind);
        Assert.AreEqual(Now, first.Intents[0].PolicyDueAt);
        Assert.AreEqual(RecoveryObservedSession.Unavailable, first.Intents[0].ObservedState);
        Assert.IsNull(first.Intents[0].ObservedAt);
        Assert.IsEmpty(SessionNotifications.Observe(Scope, first.Monitor, null, maintenance, Now.AddDays(6)).Intents);
        var next = SessionNotifications.Observe(Scope, first.Monitor, null, maintenance, Now.AddDays(21));
        Assert.HasCount(1, next.Intents); // no flood of missed intervals
        Assert.AreNotEqual(first.Intents[0].NoticeId, next.Intents[0].NoticeId);
        Assert.AreEqual(Now.AddDays(21), next.Intents[0].PolicyDueAt);
    }

    [TestMethod]
    public void HandoffFailureBeforeSubmissionHasBoundedRetriesAndReceiptIsNotDelivery()
    {
        var notice = SessionNotifications.Observe(Scope, Initial(), Observe(RecoveryObservedSession.AuthenticationNeeded, Now), null, Now).Intents[0];
        DateTimeOffset time = Now;
        for (int i = 1; i <= 3; i++)
        {
            Guid id = Guid.NewGuid();
            var claim = SessionNotifications.Advance(notice, id, time);
            Assert.AreEqual(SessionNoticeState.Claimed, claim.State);
            Assert.AreEqual(i, claim.Attempts);
            notice = SessionNotifications.RefuseBeforeHandoff(claim, claim.Version, id, time);
            Assert.AreEqual(i < 3 ? SessionNoticeState.Ready : SessionNoticeState.Exhausted, notice.State);
            time = notice.NextAttemptAt;
        }
        Assert.AreEqual(notice, SessionNotifications.Advance(notice, Guid.NewGuid(), time));
    }

    [TestMethod]
    public void LostHandoffResponseStaysUncertainAcrossRestartAndOnlyExactReadbackResolves()
    {
        var record = SessionNotifications.Observe(Scope, Initial(), Observe(RecoveryObservedSession.AuthenticationNeeded, Now), null, Now).Intents[0];
        var claim = SessionNotifications.Advance(record, Guid.NewGuid(), Now);
        var lost = SessionNotifications.Advance(claim, Guid.NewGuid(), Now.AddMinutes(1));
        Assert.AreEqual(SessionNoticeState.Uncertain, lost.State);
        var restart = JsonSerializer.Deserialize<SessionNotice>(JsonSerializer.Serialize(lost))!;
        Assert.AreEqual(restart, SessionNotifications.Advance(restart, Guid.NewGuid(), Now.AddMinutes(2)));
        Assert.ThrowsExactly<InvalidOperationException>(() => SessionNotifications.ConfirmReadback(restart, restart.Version, "wrong", Receipt));
        var receipt = SessionNotifications.ConfirmReadback(restart, restart.Version, restart.NoticeId, Receipt);
        Assert.AreEqual(SessionNoticeState.HandedOff, receipt.State);
        Assert.AreEqual(Receipt, receipt.HandoffReceiptDigest);
        Assert.ThrowsExactly<InvalidOperationException>(() => SessionNotifications.Acknowledge(claim, claim.Version, claim.ClaimId!.Value,
            Now.AddMinutes(1), Receipt));
        Assert.AreEqual(receipt, SessionNotifications.Advance(receipt, Guid.NewGuid(), Now.AddMinutes(2)));
    }

    private sealed class Store : ISessionNoticeStore
    {
        private readonly object gate = new();
        private readonly Dictionary<string, SessionNotice> notices = [];
        private SessionMonitor monitor = Initial() with { StoreETag = "fixture-initial" };
        private int tags;
        public bool LoseObserve, LoseClaim;
        public int Count => notices.Count;
        public Task<SessionMonitor?> ReadMonitorAsync(RecoveryScope scope, CancellationToken token)
        { lock (gate) return Task.FromResult<SessionMonitor?>(monitor); }
        public Task<SessionNotice?> ReadNoticeAsync(RecoveryScope scope, string noticeId, CancellationToken token)
        { lock (gate) return Task.FromResult(notices.GetValueOrDefault(noticeId)); }
        public Task<bool> TryObserveAsync(SessionMonitor expected, SessionMonitor replacement, IReadOnlyList<SessionNotice> intents, CancellationToken token)
        {
            lock (gate)
            {
                if (monitor != expected) return Task.FromResult(false);
                monitor = replacement with { StoreETag = "fixture-" + (++tags) };
                foreach (var notice in intents)
                    notices.TryAdd(notice.NoticeId, notice with { StoreETag = "fixture-" + (++tags) });
                if (LoseObserve) { LoseObserve = false; throw new IOException("synthetic lost monitor response"); }
                return Task.FromResult(true);
            }
        }
        public Task<bool> TryReplaceNoticeAsync(SessionNotice expected, SessionNotice replacement, CancellationToken token)
        {
            lock (gate)
            {
                if (notices.GetValueOrDefault(expected.NoticeId) != expected) return Task.FromResult(false);
                notices[expected.NoticeId] = replacement with { StoreETag = "fixture-" + (++tags) };
                if (LoseClaim) { LoseClaim = false; throw new IOException("synthetic lost claim response"); }
                return Task.FromResult(true);
            }
        }
    }

    private sealed class TestClock : TimeProvider
    {
        public DateTimeOffset Value = Now;
        public override DateTimeOffset GetUtcNow() => Value;
    }

    private sealed class Handoff(Func<Task<string?>> send) : ISessionNoticeHandoff
    {
        public int Calls;
        public Task<string?> HandoffAsync(SessionNotice notice, CancellationToken token)
        {
            Calls++;
            return send();
        }
    }

    [TestMethod]
    public async Task DeliveryUsesTheSameDurableNoticeAcrossRestartAndUnknownHandoffIsNeverRepeated()
    {
        var observation = Observe(RecoveryObservedSession.AuthenticationNeeded, Now);
        var intent = SessionNotifications.Observe(Scope, Initial(), observation, null, Now).Intents.Single();
        foreach (bool acknowledged in new[] { true, false })
        {
            var store = new Store();
            var clock = new TestClock();
            _ = await new SessionNoticeCoordinator(store).ObserveAsync(Scope, observation, null, Now, default);
            var handoff = new Handoff(() => acknowledged ? Task.FromResult<string?>(Receipt)
                : throw new IOException("fictional response lost"));
            var actual = await new SessionNoticeDelivery(store, handoff, clock).RunAsync(Scope, intent.NoticeId, default);
            Assert.AreEqual(acknowledged ? SessionNoticeState.HandedOff : SessionNoticeState.Uncertain, actual!.State);
            clock.Value += TimeSpan.FromMinutes(10);
            var repeated = await new SessionNoticeDelivery(store, handoff, clock).RunAsync(Scope, intent.NoticeId, default);
            Assert.IsTrue(actual == repeated);
            Assert.AreEqual(1, handoff.Calls);
        }
    }

    [TestMethod]
    public async Task OnlyKnownBeforeHandoffRefusalEnablesOneBoundedRetry()
    {
        var observation = Observe(RecoveryObservedSession.AuthenticationNeeded, Now);
        var intent = SessionNotifications.Observe(Scope, Initial(), observation, null, Now).Intents.Single();
        var store = new Store();
        var clock = new TestClock();
        _ = await new SessionNoticeCoordinator(store).ObserveAsync(Scope, observation, null, Now, default);
        var refusal = new Handoff(() => throw new NoticeNotSubmittedException());
        var pending = await new SessionNoticeDelivery(store, refusal, clock).RunAsync(Scope, intent.NoticeId, default);
        Assert.AreEqual(SessionNoticeState.Ready, pending!.State);
        var recovered = new Handoff(() => Task.FromResult<string?>(Receipt));
        _ = await new SessionNoticeDelivery(store, recovered, clock).RunAsync(Scope, intent.NoticeId, default);
        Assert.AreEqual(0, recovered.Calls);
        clock.Value = pending.NextAttemptAt;
        Assert.AreEqual(SessionNoticeState.HandedOff, (await new SessionNoticeDelivery(store, recovered, clock)
            .RunAsync(Scope, intent.NoticeId, default))!.State);
        Assert.AreEqual(1, recovered.Calls);
    }

    [TestMethod]
    public async Task DurableIntentCommitAndLostClaimReadbackNeverCreateFreshNotification()
    {
        var store = new Store { LoseObserve = true };
        var coordinator = new SessionNoticeCoordinator(store);
        var observation = Observe(RecoveryObservedSession.AuthenticationNeeded, Now);
        var intent = SessionNotifications.Observe(Scope, Initial(), observation, null, Now).Intents.Single();
        await Assert.ThrowsAsync<IOException>(() => coordinator.ObserveAsync(Scope, observation, null, Now, CancellationToken.None));
        var restarted = new SessionNoticeCoordinator(store);
        _ = await restarted.ObserveAsync(Scope, observation, null, Now, CancellationToken.None);
        Assert.AreEqual(1, store.Count);
        store.LoseClaim = true;
        await Assert.ThrowsAsync<IOException>(() => restarted.TryClaimAsync(Scope, intent.NoticeId, Guid.NewGuid(), Now, CancellationToken.None));
        Assert.IsNull(await restarted.TryClaimAsync(Scope, intent.NoticeId, Guid.NewGuid(), Now, CancellationToken.None));
        Assert.IsNull(await restarted.TryClaimAsync(Scope, intent.NoticeId, Guid.NewGuid(), Now.AddMinutes(1), CancellationToken.None));
        Assert.AreEqual(SessionNoticeState.Uncertain, (await store.ReadNoticeAsync(Scope, intent.NoticeId, CancellationToken.None))!.State);
    }
}
