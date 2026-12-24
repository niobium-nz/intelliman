using System.Text.Json;
using Azure.Data.Tables;
using Intelliman.Core.Recovery;
using Intelliman.Server.Recovery;

internal static class Program
{
    private static readonly RecoveryActor Actor = new(Guid.Parse("11111111-1111-1111-1111-111111111111"),Guid.Parse("22222222-2222-2222-2222-222222222222"));
    private static readonly RecoveryScope Reader=new("TEST",RecoveryRole.Reader,"fixture-reader",[Actor],["1-fixture-source"]);
    private static readonly RecoveryScope Sender=new("TEST",RecoveryRole.Sender,"fixture-sender",[Actor],["1-fixture-source"]);
    private static readonly DateTimeOffset Now=new(2026,12,25,0,0,0,TimeSpan.Zero);
    private static readonly SessionMaintenancePolicy Policy=new("fixture-policy",Now,7), AlternatePolicy=new("fixture-policy-b",Now,7);
    internal static readonly string?[] Partitions=[TableSessionNoticeStore.Partition(Reader.Environment,Reader.Role,Reader.AccountAlias),TableSessionNoticeStore.Partition(Sender.Environment,Sender.Role,Sender.AccountAlias)];
    private static void Check(bool condition,string label){if(!condition)throw new InvalidDataException(label);}
    private static void Reject(Action action,string label){try{action();}catch(InvalidOperationException){return;}throw new InvalidDataException(label);}
    private static RecoverySessionObservation Observation(RecoveryScope scope,RecoveryObservedSession state,DateTimeOffset now,bool verified=true)=>new(scope.Environment,scope.Role,scope.AccountAlias,now,verified,state);
    private static SessionNotice Notice(IEnumerable<SessionNotice> intents,SessionNoticeKind kind)=>intents.Single(n=>n.Kind==kind);
    public static async Task<int> Main(string[] args)
    {
        try
        {
            if(args is ["--self-test"])
            {
                var initial=new SessionMonitor("TEST",Reader.Role,Reader.AccountAlias,0,0,false,RecoveryObservedSession.Unavailable,null){StoreETag="fixture"};
                var (opened,intents)=SessionNotifications.Observe(Reader,initial,Observation(Reader,RecoveryObservedSession.AuthenticationNeeded,Now),Policy,Now);
                Check(opened.AuthenticationIncidentOpen&&opened.IncidentSequence==1&&intents.Length==2,"initial incident and maintenance");
                Check(SessionNotifications.Observe(Reader,opened,Observation(Reader,RecoveryObservedSession.AuthenticationNeeded,Now),Policy,Now).Intents.IsEmpty,"duplicate model");
                var n=Notice(intents,SessionNoticeKind.AuthenticationNeeded);var claimId=Guid.NewGuid();var claimed=SessionNotifications.Advance(n,claimId,Now);Check(claimed.State==SessionNoticeState.Claimed&&claimed.Attempts==1,"claim projection");
                Check(SessionNotifications.RefuseBeforeHandoff(claimed,claimed.Version,claimId,Now).State==SessionNoticeState.Ready,"known before submit retry");
                Check(SessionNotifications.Advance(claimed,Guid.NewGuid(),Now.AddMinutes(1)).State==SessionNoticeState.Uncertain,"crash uncertainty");
                var unavailable=SessionNotifications.Observe(Reader,opened,Observation(Reader,RecoveryObservedSession.Working,Now.AddSeconds(1),false),Policy,Now.AddSeconds(1));
                Check(unavailable.Monitor.AuthenticationIncidentOpen&&unavailable.Intents.IsEmpty,"unverified recovery unavailable");
                var recovered=SessionNotifications.Observe(Reader,unavailable.Monitor,Observation(Reader,RecoveryObservedSession.Working,Now.AddSeconds(2)),Policy,Now.AddSeconds(2));
                Check(!recovered.Monitor.AuthenticationIncidentOpen&&recovered.Intents.Single().Kind==SessionNoticeKind.AuthenticationRecovered,"verified recovery");
                var nextPolicy=SessionNotifications.Observe(Reader,recovered.Monitor,null,Policy,Now.AddDays(7));
                Check(nextPolicy.Intents.Single() is { Kind:SessionNoticeKind.MaintenanceReminder,ObservedState:RecoveryObservedSession.Unavailable,ObservedAt:null },"maintenance not inferred authentication expiry");
                Check(FixtureManifest.TableName("0123456789abcdef")=="im124n0123456789abcdef","fixture-only table");Reject(()=>FixtureManifest.TableName("SessionRecoveryNotices"),"nonfixture table");
                Console.WriteLine("PASS offline notice model self-test; NO Azure calls or provider");return 0;
            }
#if FIXTURE_OFFLINE
            throw new InvalidOperationException("Offline build supports only --self-test");
#else
            if(args is not ["--execute",var account,var nonce,var client])throw new InvalidOperationException("Explicit fixture manifest required");
            using var deadline=new CancellationTokenSource(TimeSpan.FromMinutes(5));await RealRun.RunAsync(FixtureManifest.Parse(account,nonce,client),deadline.Token);
            Console.WriteLine("PASS actual isolated Table notification state; fictional handoff only");return 0;
#endif
        }
        catch(Exception e){Console.Error.WriteLine($"FAIL {e.GetType().Name}: fixture not verified");return 1;}
    }
    internal static async Task RunAsync(Func<TableSessionNoticeStore> open,TableClient physical,CancellationToken token)
    {
        await foreach(var row in physical.QueryAsync<TableEntity>(maxPerPage:1,cancellationToken:token))throw new InvalidOperationException("Fixture is not empty");
        var store=open();await store.EnsureMonitorAsync(Reader,token);await store.EnsureMonitorAsync(Sender,token);
        async Task<SessionMonitor> Monitor(RecoveryScope s)=>await store.ReadMonitorAsync(s,token)??throw new InvalidDataException("missing monitor");
        async Task<SessionNotice> Read(RecoveryScope s,string id)=>await store.ReadNoticeAsync(s,id,token)??throw new InvalidDataException("missing notice");
        async Task<SessionMonitor> Observe(RecoveryScope s,RecoverySessionObservation? obs,SessionMaintenancePolicy? policy,DateTimeOffset time)=>await new SessionNoticeCoordinator(store).ObserveAsync(s,obs,policy,time,token)??throw new InvalidDataException("observation conflict");
        var r0=await Monitor(Reader);var s0=await Monitor(Sender);await store.EnsureMonitorAsync(Reader,token);Check(await Monitor(Reader)==r0,"ensure no overwrite");
        var start=Observation(Reader,RecoveryObservedSession.AuthenticationNeeded,Now);var (r1,intents)=SessionNotifications.Observe(Reader,r0,start,Policy,Now);var auth=Notice(intents,SessionNoticeKind.AuthenticationNeeded);var reminder=Notice(intents,SessionNoticeKind.MaintenanceReminder);
        var opened=await Observe(Reader,start,Policy,Now);Check(opened.Version==1&&opened.AuthenticationIncidentOpen&&opened.IncidentSequence==1,"actual monitor+two notice batch");
        Check(await Read(Reader,auth.NoticeId) with {StoreETag=null}==auth&&await Read(Reader,reminder.NoticeId) with {StoreETag=null}==reminder,"exact deterministic rows");
        Check(await Observe(Reader,start,Policy,Now)==opened,"identical observation no write");Check(!await store.TryObserveAsync(r0,r1,intents,token),"stale monitor CAS reject");
        Check(!await store.TryObserveAsync(opened,opened with {Version=2},intents,token),"duplicate row batch rollback");Check(await Monitor(Reader)==opened,"monitor unchanged after duplicate");
        Check(await store.ReadNoticeAsync(Sender,auth.NoticeId,token)==null&&await Monitor(Sender)==s0,"roles isolated");
        // Actual due query obtains only these exact fixture IDs; continuation is bounded and persists across store restart.
        var seen=new HashSet<string>();var page=await store.ReadDueAsync(Reader,Now,1,token);int pages=0;bool persistedCursor=false;
        while(true){Check(++pages<=4&&page.NoticeIds.Count<=1,"bounded due page");foreach(var id in page.NoticeIds)Check(seen.Add(id),"duplicate due id");Check(await store.AdvanceDueAsync(Reader,page,token),"due cursor CAS");if(page.Continuation==null)break;if(!persistedCursor)Check(!await store.AdvanceDueAsync(Reader,page,token),"duplicate cursor CAS rejected");persistedCursor=true;store=open();page=await store.ReadDueAsync(Reader,Now,1,token);}
        Check(persistedCursor&&seen.SetEquals([auth.NoticeId,reminder.NoticeId]),"exact due ids and persisted continuation");
        // Unknown, wrong-account and unverified recovery cannot close the existing auth incident.
        var wrong=Observation(Reader with {AccountAlias="other-fixture"},RecoveryObservedSession.Working,Now.AddSeconds(1));Check(await Observe(Reader,wrong,Policy,Now.AddSeconds(1))==opened,"wrong ownership ignored");
        var unavailable=await Observe(Reader,Observation(Reader,RecoveryObservedSession.Working,Now.AddSeconds(2),false),Policy,Now.AddSeconds(2));Check(unavailable.AuthenticationIncidentOpen&&unavailable.LastObservedState==RecoveryObservedSession.Unavailable,"unverified no recovery");
        var stopped=await Observe(Reader,Observation(Reader,RecoveryObservedSession.Stopped,Now.AddSeconds(3)),Policy,Now.AddSeconds(3));Check(stopped.AuthenticationIncidentOpen,"stopped no expiry inference");
        // A→B→A configuration rollback: preserve the first maintenance intent and
        // concurrently record the verified authentication recovery in the atomic monitor batch.
        var maintenanceClock=new FixtureClock(Now.AddSeconds(3));
        var maintenanceTransport=new MaintenanceHandoff(reminder.NoticeId);
        var priorReminder=await new SessionNoticeDelivery(store,maintenanceTransport,maintenanceClock).RunAsync(Reader,reminder.NoticeId,token);
        Check(priorReminder is {State:SessionNoticeState.HandedOff,Attempts:1}&&maintenanceTransport.Calls==1,"first policy handed off fictionally");
        var (_,alternateIntents)=SessionNotifications.Observe(Reader,stopped,null,AlternatePolicy,maintenanceClock.Now);
        var alternateReminder=Notice(alternateIntents,SessionNoticeKind.MaintenanceReminder);
        var alternate=await Observe(Reader,null,AlternatePolicy,maintenanceClock.Now);
        Check(alternate.PolicyRevision==AlternatePolicy.Revision&&alternate.AuthenticationIncidentOpen,"alternate policy without incident change");
        var recoveryObs=Observation(Reader,RecoveryObservedSession.Working,Now.AddSeconds(4));var (_,recoveryIntents)=SessionNotifications.Observe(Reader,alternate,recoveryObs,Policy,Now.AddSeconds(4));var recovered=Notice(recoveryIntents,SessionNoticeKind.AuthenticationRecovered);
        Check(Notice(recoveryIntents,SessionNoticeKind.MaintenanceReminder).NoticeId==reminder.NoticeId,"reverted deterministic identity");
        store=open();var closed=await Observe(Reader,recoveryObs,Policy,Now.AddSeconds(4));Check(!closed.AuthenticationIncidentOpen&&closed.IncidentSequence==1&&closed.PolicyRevision==Policy.Revision,"same-account verified recovery despite reverted prior policy ID");
        Check(await Read(Reader,reminder.NoticeId)==priorReminder&&maintenanceTransport.Calls==1,"original terminal maintenance row and ETag unchanged, no extra handoff");Check(await Observe(Reader,recoveryObs,Policy,Now.AddSeconds(4))==closed,"recovered duplicate no write");
        var senderObs=Observation(Sender,RecoveryObservedSession.AuthenticationNeeded,Now);var (_,senderIntents)=SessionNotifications.Observe(Sender,s0,senderObs,null,Now);var senderAuth=Notice(senderIntents,SessionNoticeKind.AuthenticationNeeded);Check(senderAuth.NoticeId!=auth.NoticeId,"role-specific deterministic ID");var senderOpened=await Observe(Sender,senderObs,null,Now);Check(senderOpened.AuthenticationIncidentOpen&&senderOpened.IncidentSequence==1,"sender independent incident");
        // Inject only a fictional handoff object. Actual durable store owns every retry/claim/result.
        var clock=new FixtureClock(Now.AddSeconds(10));var transport=new ScriptedHandoff(auth.NoticeId,senderAuth.NoticeId);var delivery=new SessionNoticeDelivery(store,transport,clock);
        var first=await delivery.RunAsync(Reader,auth.NoticeId,token);Check(first is {State:SessionNoticeState.Ready,Attempts:1}&&first.NextAttemptAt==clock.GetUtcNow().AddMinutes(1)&&transport.Known==1,"known-before-submit retry");
        store=open();delivery=new SessionNoticeDelivery(store,transport,clock);Check((await delivery.RunAsync(Reader,auth.NoticeId,token))?.Version==first!.Version&&transport.Known==1,"restart early no resubmit");clock.Now=first.NextAttemptAt;
        var accepted=await delivery.RunAsync(Reader,auth.NoticeId,token);Check(accepted is {State:SessionNoticeState.HandedOff,Attempts:2}&&accepted.HandoffReceiptDigest==ScriptedHandoff.Receipt(auth.NoticeId)&&transport.Known==2,"stable ID accepted on exact retry");
        var unknown=await delivery.RunAsync(Sender,senderAuth.NoticeId,token);Check(unknown is {State:SessionNoticeState.Uncertain,Attempts:1}&&transport.Unknown==1,"unknown handoff no ready");
        clock.Now=clock.Now.AddMinutes(2);store=open();delivery=new SessionNoticeDelivery(store,transport,clock);Check((await delivery.RunAsync(Sender,senderAuth.NoticeId,token))?.Version==unknown!.Version&&transport.Unknown==1,"restart unknown never resubmits");Reject(()=>SessionNotifications.ConfirmReadback(unknown!,unknown!.Version,auth.NoticeId,ScriptedHandoff.Receipt(senderAuth.NoticeId)),"wrong independent readback rejected");
        // Exact competing claim CAS, both from the same actual ETag; one winner, no call is attempted.
        var ready=await Read(Reader,recovered.NoticeId);var claimA=SessionNotifications.Advance(ready,Guid.NewGuid(),clock.Now);var claimB=SessionNotifications.Advance(ready,Guid.NewGuid(),clock.Now);var claims=await Task.WhenAll(store.TryReplaceNoticeAsync(ready,claimA,token),store.TryReplaceNoticeAsync(ready,claimB,token));Check(claims.Count(x=>x)==1,"one competing claim");
        var winner=await Read(Reader,recovered.NoticeId);Check(winner.ClaimId==(claims[0]?claimA.ClaimId:claimB.ClaimId)&&winner.StoreETag!=ready.StoreETag,"winning exact claim readback");
        store=open();delivery=new SessionNoticeDelivery(store,transport,clock);Check((await delivery.RunAsync(Reader,recovered.NoticeId,token))?.State==SessionNoticeState.Claimed,"restart live claim not submitted");clock.Now=winner.ClaimExpiresAt!.Value;
        Check((await delivery.RunAsync(Reader,recovered.NoticeId,token)) is {State:SessionNoticeState.Uncertain,Attempts:1},"expired claim uncertain not resubmitted");
        // Policy reminder lifetime is not provider authentication expiry. On an unavailable observation the next maintenance slot is separate.
        clock.Now=Now.AddDays(7);Check((await delivery.RunAsync(Reader,alternateReminder.NoticeId,token)) is {State:SessionNoticeState.Exhausted,Attempts:0},"old notice lifetime only");
        var prior=await Monitor(Reader);var (_,newSlot)=SessionNotifications.Observe(Reader,prior,null,Policy,clock.Now);var nextReminder=Notice(newSlot,SessionNoticeKind.MaintenanceReminder);var next=await Observe(Reader,null,Policy,clock.Now);Check(!next.AuthenticationIncidentOpen&&next.IncidentSequence==1&&next.LastReminderSlot==1,"maintenance not authentication expiry");Check(nextReminder.NoticeId!=reminder.NoticeId&&nextReminder.PolicyDueAt==clock.Now&&nextReminder.ObservedState==RecoveryObservedSession.Unavailable&&nextReminder.ObservedAt==null,"maintenance separate absent observation");Check(await Observe(Reader,null,Policy,clock.Now)==next,"same slot duplicate");
        // Direct SDK readback exact row set, not merely the store's logical projection.
        var expected=new Dictionary<(string?,string),SessionNotice>{[(Partitions[0],auth.NoticeId)]=await Read(Reader,auth.NoticeId),[(Partitions[0],reminder.NoticeId)]=await Read(Reader,reminder.NoticeId),[(Partitions[0],alternateReminder.NoticeId)]=await Read(Reader,alternateReminder.NoticeId),[(Partitions[0],recovered.NoticeId)]=await Read(Reader,recovered.NoticeId),[(Partitions[0],nextReminder.NoticeId)]=await Read(Reader,nextReminder.NoticeId),[(Partitions[1],senderAuth.NoticeId)]=await Read(Sender,senderAuth.NoticeId)};
        var rows=new List<TableEntity>();await foreach(var row in physical.QueryAsync<TableEntity>(cancellationToken:token)){Check(Partitions.Contains(row.PartitionKey)&&rows.Count<9&&row.GetInt32("SchemaVersion")==1,"physical scope/count/schema");rows.Add(row);}
        Check(rows.Count==8+(persistedCursor?1:0)&&rows.Count(r=>r.RowKey=="monitor")==2&&rows.Count(r=>r.RowKey.StartsWith("notice-",StringComparison.Ordinal))==6,"exact physical row count");
        var json=new JsonSerializerOptions(JsonSerializerDefaults.Web);foreach(var row in rows.Where(r=>r.RowKey.StartsWith("notice-",StringComparison.Ordinal))){var stored=expected[(row.PartitionKey,row.RowKey[7..])];var decoded=JsonSerializer.Deserialize<SessionNotice>(row.GetString("StateJson")!,json);Check(decoded==stored with{StoreETag=null}&&row.ETag.ToString()==stored.StoreETag&&row.GetBoolean("RecoveryActive")== (stored.State is SessionNoticeState.Ready or SessionNoticeState.Claimed)&&row.GetDateTimeOffset("DueUtc")== (stored.State==SessionNoticeState.Claimed?stored.ClaimExpiresAt:stored.NextAttemptAt),"physical notice identity/state/ETag/due");}
        foreach(var row in rows.Where(r=>r.RowKey=="monitor")){var saved=row.PartitionKey==Partitions[0]?next:senderOpened;Check(JsonSerializer.Deserialize<SessionMonitor>(row.GetString("StateJson")!,json)==saved with{StoreETag=null}&&row.ETag.ToString()==saved.StoreETag,"physical monitor state");}
        var cursor=rows.Single(r=>r.RowKey=="due-cursor");var cursorState=JsonSerializer.Deserialize<TableSessionNoticeStore.DueCursor>(cursor.GetString("StateJson")!,json);Check(cursor.PartitionKey==Partitions[0]&&cursorState is {Version:>=2,Continuation:null,Cutoff:null,StoreETag:null},"physical cursor complete");
        Check(transport.Known==2&&transport.Unknown==1,"exact fictional transport attempts");Console.WriteLine($"EVIDENCE rows={rows.Count} monitors=2 notices=6 cursor={(persistedCursor?1:0)} readerVersion={next.Version} senderVersion={senderOpened.Version} handedOff=2 uncertain=2 exhausted=1 ready=1 knownAttempts=2 unknownAttempts=1 maintenanceAttempts=1 revertedMaintenancePreserved=true dueIds=2 competingClaimWinners=1");
    }
    private sealed class FixtureClock(DateTimeOffset now):TimeProvider {public DateTimeOffset Now{get;set;}=now;public override DateTimeOffset GetUtcNow()=>Now;}
    private sealed class MaintenanceHandoff(string noticeId):ISessionNoticeHandoff
    {
        public int Calls{get;private set;}
        public Task<string?> HandoffAsync(SessionNotice claim,CancellationToken token)
        {if(claim.NoticeId!=noticeId||++Calls!=1)throw new InvalidOperationException("Unexpected fictional maintenance call");return Task.FromResult<string?>(ScriptedHandoff.Receipt(noticeId));}
    }
    private sealed class ScriptedHandoff(string known,string unknown):ISessionNoticeHandoff
    {
        public int Known{get;private set;}public int Unknown{get;private set;}
        public static string Receipt(string id)=>Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(System.Text.Encoding.UTF8.GetBytes("fictional-receipt-"+id)));
        public Task<string?> HandoffAsync(SessionNotice claim,CancellationToken token){if(claim.NoticeId==known){Known++;if(Known==1)throw new NoticeNotSubmittedException();if(Known==2)return Task.FromResult<string?>(Receipt(known));}else if(claim.NoticeId==unknown&&++Unknown==1)throw new IOException("fictional ambiguous result");throw new InvalidOperationException("Unexpected scripted handoff");}
    }
}
