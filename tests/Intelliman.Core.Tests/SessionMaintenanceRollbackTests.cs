using Intelliman.Core.Recovery;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class SessionMaintenanceRollbackTests
{
    private static readonly DateTimeOffset Now = new(2026,12,25,0,0,0,TimeSpan.Zero);
    private static readonly RecoveryScope Scope = new("TEST",RecoveryRole.Sender,"fixture-sender",[new(Guid.NewGuid(),Guid.NewGuid())],[]);
    private static readonly SessionMaintenancePolicy A = new("revision-a",Now,7), B = new("revision-b",Now,7);
    private static RecoverySessionObservation AuthenticationNeeded(DateTimeOffset time) => new(Scope.Environment,Scope.Role,Scope.AccountAlias,time,true,RecoveryObservedSession.AuthenticationNeeded);

    [TestMethod]
    public async Task RevertedPolicyDoesNotRollbackSimultaneousAuthenticationIncidentOrResetOriginalNotice()
    {
        var store=new AtomicStore();var coordinator=new SessionNoticeCoordinator(store);
        Assert.IsNotNull(await coordinator.ObserveAsync(Scope,null,A,Now,default));
        var old=store.Notices.Values.Single();var claim=SessionNotifications.Advance(old,Guid.NewGuid(),Now);
        Assert.IsTrue(await store.TryReplaceNoticeAsync(old,claim,default));
        var claimed=store.Notices[old.NoticeId];var handoff=SessionNotifications.Acknowledge(claimed,claimed.Version,claimed.ClaimId!.Value,Now,new string('a',64));
        Assert.IsTrue(await store.TryReplaceNoticeAsync(claimed,handoff,default));var terminal=store.Notices[old.NoticeId];
        Assert.IsNotNull(await coordinator.ObserveAsync(Scope,null,B,Now.AddSeconds(1),default));
        var time=Now.AddSeconds(2);var reopened=await new SessionNoticeCoordinator(store).ObserveAsync(Scope,AuthenticationNeeded(time),A,time,default);
        Assert.IsNotNull(reopened);Assert.AreEqual(A.Revision,reopened.PolicyRevision);Assert.AreEqual(0L,reopened.LastReminderSlot);
        Assert.IsTrue(reopened.AuthenticationIncidentOpen);Assert.AreEqual(1L,reopened.IncidentSequence);Assert.AreEqual(3L,reopened.Version);
        Assert.AreEqual(3,store.Notices.Count);Assert.AreEqual(terminal,store.Notices[terminal.NoticeId]);
        Assert.AreEqual(1,store.LastBatch.Count);Assert.AreEqual(SessionNoticeKind.AuthenticationNeeded,store.LastBatch.Single().Kind);
        Assert.AreEqual(reopened,await new SessionNoticeCoordinator(store).ObserveAsync(Scope,AuthenticationNeeded(time),A,time,default));
        Assert.AreEqual(3,store.Notices.Count);Assert.AreEqual(terminal,store.Notices[terminal.NoticeId]);
    }

    [TestMethod]
    public async Task ReusedMaintenanceIdWithConflictingDueDateFailsClosed()
    {
        var store=new AtomicStore();var coordinator=new SessionNoticeCoordinator(store);
        Assert.IsNotNull(await coordinator.ObserveAsync(Scope,null,A,Now,default));var old=store.Notices.Values.Single();
        Assert.IsNotNull(await coordinator.ObserveAsync(Scope,null,B,Now.AddSeconds(1),default));var before=store.Monitor;
        store.Notices[old.NoticeId]=old with{PolicyDueAt=Now.AddDays(1)};
        var time=Now.AddSeconds(2);
        await Assert.ThrowsAsync<InvalidDataException>(()=>coordinator.ObserveAsync(Scope,AuthenticationNeeded(time),A,time,default));
        Assert.AreEqual(before,store.Monitor);Assert.AreEqual(2,store.Notices.Count);
    }

    [TestMethod]
    public async Task ReconciledMaintenanceStillRequiresCurrentMonitorCasAndAuthCreateOnly()
    {
        var store=new AtomicStore();var coordinator=new SessionNoticeCoordinator(store);
        Assert.IsNotNull(await coordinator.ObserveAsync(Scope,null,A,Now,default));
        Assert.IsNotNull(await coordinator.ObserveAsync(Scope,null,B,Now.AddSeconds(1),default));var before=store.Monitor;
        var time=Now.AddSeconds(2);store.RejectNext=true;
        Assert.IsNull(await coordinator.ObserveAsync(Scope,AuthenticationNeeded(time),A,time,default));
        Assert.AreEqual(before,store.Monitor);Assert.AreEqual(2,store.Notices.Count);
        var (_,intents)=SessionNotifications.Observe(Scope,before,AuthenticationNeeded(time),A,time);
        var auth=intents.Single(n=>n.Kind==SessionNoticeKind.AuthenticationNeeded);
        // An auth duplicate is not maintenance reconciliation; fail closed on a corrupted pre-existing auth identity.
        store.Notices.Add(auth.NoticeId,auth with{StoreETag="orphan-etag"});
        Assert.IsNull(await coordinator.ObserveAsync(Scope,AuthenticationNeeded(time),A,time,default));
        Assert.AreEqual(before,store.Monitor);Assert.AreEqual(3,store.Notices.Count);
    }

    // Enforce actual Table create-only semantics: any duplicate intent aborts every write in the batch.
    private sealed class AtomicStore:ISessionNoticeStore
    {
        internal SessionMonitor Monitor=new(Scope.Environment,Scope.Role,Scope.AccountAlias,0,0,false,RecoveryObservedSession.Unavailable,null){StoreETag="initial"};
        internal readonly Dictionary<string,SessionNotice> Notices=[];
        internal IReadOnlyList<SessionNotice> LastBatch=[];
        internal bool RejectNext;
        private int tags;
        private string Tag()=>"etag-"+(++tags);
        public Task<SessionMonitor?> ReadMonitorAsync(RecoveryScope scope,CancellationToken token)=>Task.FromResult<SessionMonitor?>(Monitor);
        public Task<SessionNotice?> ReadNoticeAsync(RecoveryScope scope,string id,CancellationToken token)=>Task.FromResult(Notices.GetValueOrDefault(id));
        public Task<bool> TryObserveAsync(SessionMonitor expected,SessionMonitor replacement,IReadOnlyList<SessionNotice> intents,CancellationToken token)
        {
            LastBatch=intents.ToArray();if(RejectNext){RejectNext=false;return Task.FromResult(false);}
            if(Monitor!=expected||intents.Any(n=>Notices.ContainsKey(n.NoticeId)))return Task.FromResult(false);
            Monitor=replacement with{StoreETag=Tag()};foreach(var notice in intents)Notices.Add(notice.NoticeId,notice with{StoreETag=Tag()});return Task.FromResult(true);
        }
        public Task<bool> TryReplaceNoticeAsync(SessionNotice expected,SessionNotice replacement,CancellationToken token)
        {if(Notices.GetValueOrDefault(expected.NoticeId)!=expected)return Task.FromResult(false);Notices[expected.NoticeId]=replacement with{StoreETag=Tag()};return Task.FromResult(true);}
    }
}
