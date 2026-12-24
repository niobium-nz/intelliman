using System.Net;
using System.Text.Json;
using Azure;
using Azure.Data.Tables;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Recovery;
using Intelliman.Server.Recovery;
using Niobium;
using Niobium.Database.StorageTable;

internal static class Program
{
    internal static readonly RecoveryActor Actor = new(Guid.Parse("11111111-1111-1111-1111-111111111111"), Guid.Parse("22222222-2222-2222-2222-222222222222"));
    internal static readonly RecoveryScope Scope = new("TEST",RecoveryRole.Sender,"fixture-sender",[Actor],["1-fixture-source"]);
    private static readonly string Partition = TableRecoveryControlStore.Partition(Scope);
    internal static void Check(bool condition, string label) { if(!condition) throw new InvalidDataException(label); }
    internal static void Reject(Action action,string label) { try{action();}catch(InvalidOperationException){return;} throw new InvalidDataException(label); }
    private static RecoveryAction Action(RecoveryActionKind kind,Guid? id=null,string reason="fictional gate fixture")=>new(id??Guid.NewGuid(),Scope.Environment,Scope.AccountAlias,Actor,kind,reason);
    public static async Task<int> Main(string[] args)
    {
        try
        {
            if(args is ["--self-test"])
            {
                var fixture=new ReplayFixture(DateTimeOffset.UtcNow);
                var gate=new RecoveryGate("TEST",Scope.AccountAlias,0,false){StoreETag="fixture-etag"};
                var action=Action(RecoveryActionKind.PauseAdmission);
                var (next,audit)=OperatorRecovery.Apply(Scope,Actor,gate,action,null,fixture.Now);
                Check(next.Paused&&next.Version==1,"pause projection");
                OperatorRecovery.RequireSameAction(audit,action,Scope,Actor);
                Reject(()=>OperatorRecovery.RequireSameAction(audit,action with{Reason="changed"},Scope,Actor),"conflicting audit");
                ReplayLedger.Validate(fixture.Replay);
                Check(fixture.Publication.Intent.Source==Scope.SourceKeys[0]&&fixture.Original.State==TargetState.Complete,"fictional ownership");
                Check(FixtureManifest.TableName("0123456789abcdef") == "im1240123456789abcdef", "nonce mapping");
                Reject(()=>FixtureManifest.TableName("RecoveryControl"),"nonfixture name");
                Console.WriteLine("PASS offline self-test: fixture inputs and actual contract transitions; NO Azure calls");return 0;
            }
#if FIXTURE_OFFLINE
            throw new InvalidOperationException("Offline build supports only --self-test");
#else
            if(args is not ["--execute",var account,var nonce,var clientId]) throw new InvalidOperationException("Explicit fixture manifest required");
            var manifest=FixtureManifest.Parse(account,nonce,clientId);
            using var deadline=new CancellationTokenSource(TimeSpan.FromMinutes(5));
            await RealRun.RunAsync(manifest,deadline.Token);
            Console.WriteLine("PASS actual isolated Table gate/permit fixture; fictional ownership only; no dispatch");return 0;
#endif
        }
        catch(Exception e){Console.Error.WriteLine($"FAIL {e.GetType().Name}: fixture not verified");return 1;}
    }

    internal static async Task RunAsync(TableRecoveryControlStore store,TableClient physical,CancellationToken token)
    {
        // Require newly created, empty, fixture-owned table. No create/delete permission/runtime fallback.
        await foreach(var unused in physical.QueryAsync<TableEntity>(maxPerPage:1,cancellationToken:token)) throw new InvalidOperationException("Fixture is not empty");
        Check(await store.TryInitializeAsync(Scope,false,token),"initial gate");
        Check(!await store.TryInitializeAsync(Scope,true,token),"initializer cannot overwrite");
        async Task<RecoveryGate> Gate()=>await store.ReadGateAsync(Scope,token)??throw new InvalidDataException("missing gate");
        async Task VerifySame(RecoveryAction action){var audit=await store.ReadAuditAsync(Scope,action.ActionId,token)??throw new InvalidDataException("missing audit");OperatorRecovery.RequireSameAction(audit,action,Scope,Actor);}
        var initial=await Gate();Check(initial.Version==0&&!initial.Paused,"initial readback");
        var pause=Action(RecoveryActionKind.PauseAdmission);var (paused,pauseAudit)=OperatorRecovery.Apply(Scope,Actor,initial,pause,null,DateTimeOffset.UtcNow);
        Check(await store.TryApplyAsync(initial,paused,pauseAudit,token),"pause transaction");await VerifySame(pause);
        var afterPause=await Gate();Check(afterPause.Paused&&afterPause.Version==1&&afterPause.StoreETag!=initial.StoreETag,"pause readback");
        var staleAction=Action(RecoveryActionKind.ResumeAdmission);var (staleNext,staleAudit)=OperatorRecovery.Apply(Scope,Actor,initial,staleAction,null,DateTimeOffset.UtcNow);
        Check(!await store.TryApplyAsync(initial,staleNext,staleAudit,token),"stale ETag must reject");
        Check(await store.ReadAuditAsync(Scope,staleAction.ActionId,token)==null,"stale transaction no orphan audit");
        var dup=OperatorRecovery.Apply(Scope,Actor,afterPause,pause,null,DateTimeOffset.UtcNow);
        Check(!await store.TryApplyAsync(afterPause,dup.Gate,dup.Audit,token),"duplicate ID rejects new batch");await VerifySame(pause);
        Check((await Gate())==afterPause,"duplicate rollback gate");
        var prior=await store.ReadAuditAsync(Scope,pause.ActionId,token);Reject(()=>OperatorRecovery.RequireSameAction(prior!,pause with{Reason="different"},Scope,Actor),"same ID conflict");
        var fixture=new ReplayFixture(DateTimeOffset.UtcNow);var clock=TimeProvider.System;
        var dispatch=new TableDispatchAdmissionGate(store,Scope,fixture.Routes,clock);
        var normal=TargetDeliveryLedger.Initial(fixture.Plan.Targets[0]) with{StoreETag="fictional-normal-tag"};
        Check(await dispatch.TryGrantAsync(fixture.Command,fixture.Publication,fixture.Plan,normal,"paused",null,token)==null,"paused dispatch denies");
        var resume=Action(RecoveryActionKind.ResumeAdmission);var (resumed,resumeAudit)=OperatorRecovery.Apply(Scope,Actor,afterPause,resume,null,DateTimeOffset.UtcNow);
        Check(await store.TryApplyAsync(afterPause,resumed,resumeAudit,token),"resume");await VerifySame(resume);
        var beforeDenied=await Gate();
        var wrongSource=new TableDispatchAdmissionGate(store,Scope with{SourceKeys=["1-unowned"]},fixture.Routes,clock);
        Check(await wrongSource.TryGrantAsync(fixture.Command,fixture.Publication,fixture.Plan,normal,"wrong-source",null,token)==null,"source ownership");
        var wrongTarget=new TableDispatchAdmissionGate(store,Scope with{AccountAlias="other-fixture"},fixture.Routes,clock);
        Check(await wrongTarget.TryGrantAsync(fixture.Command,fixture.Publication,fixture.Plan,normal,"wrong-target",null,token)==null,"target ownership");
        Check((await Gate())==beforeDenied,"wrong scope no change");
        var normalPermit=await dispatch.TryGrantAsync(fixture.Command,fixture.Publication,fixture.Plan,normal,"normal-fixture",null,token);
        Check(normalPermit!=null&&normalPermit.TargetETag==normal.StoreETag&&normalPermit.TargetVersion==normal.Version,"normal grant");
        var replayRequest=fixture.Replay.Request;
        var replayAction=new RecoveryAction(replayRequest.ReplayId,Scope.Environment,Scope.AccountAlias,Actor,RecoveryActionKind.RequestReplay,replayRequest.Reason,fixture.Command.JobId,replayRequest.TargetKey,replayRequest.EvidenceSha256);
        var beforeReplay=await Gate();var (replayNext,replayAudit)=OperatorRecovery.Apply(Scope,Actor,beforeReplay,replayAction,new("TEST",fixture.Publication.Intent,fixture.Plan,[fixture.Original],DateTimeOffset.UtcNow),DateTimeOffset.UtcNow);
        Check(await store.TryApplyAsync(beforeReplay,replayNext,replayAudit,token),"actual replay audit transaction");await VerifySame(replayAction);
        var replayAdapter=new TableReplayAdmissionGate(store,Scope,fixture.Routes,fixture,fixture,fixture,fixture,new AuditAdapter(store),clock);
        var beforeReplayGrant=await Gate();var original=fixture.Original;fixture.Original=original with{StoreETag="changed-fixture-original"};
        Check(await replayAdapter.TryGrantAsync(fixture.Command,fixture.Publication,fixture.Plan,original,fixture.Replay,"stale-target",token)==null,"replay target stale");fixture.Original=original;
        var replay=fixture.Replay;fixture.Replay=replay with{StoreETag="changed-fixture-replay"};
        Check(await replayAdapter.TryGrantAsync(fixture.Command,fixture.Publication,fixture.Plan,original,replay,"stale-replay",token)==null,"replay custody stale");fixture.Replay=replay;
        Check((await Gate())==beforeReplayGrant,"denied replay unchanged gate");
        var replayPermit=await replayAdapter.TryGrantAsync(fixture.Command,fixture.Publication,fixture.Plan,original,replay,"replay-fixture",token);
        Check(replayPermit!=null&&replayPermit.ReplayETag==replay.StoreETag&&replayPermit.ReplayId==replay.ReplayId,"replay grant");
        // Two actual concurrent ETag CAS operations, both derived from exactly the same gate version.
        var race=await Gate();var raceA=Action(RecoveryActionKind.PauseAdmission);var raceB=Action(RecoveryActionKind.ResumeAdmission);
        var a=OperatorRecovery.Apply(Scope,Actor,race,raceA,null,DateTimeOffset.UtcNow);var b=OperatorRecovery.Apply(Scope,Actor,race,raceB,null,DateTimeOffset.UtcNow);
        var outcomes=await Task.WhenAll(store.TryApplyAsync(race,a.Gate,a.Audit,token),store.TryApplyAsync(race,b.Gate,b.Audit,token));
        Check(outcomes.Count(x=>x)==1,"exactly one competing CAS");await VerifySame(outcomes[0]?raceA:raceB);
        Check(await store.ReadAuditAsync(Scope,(outcomes[0]?raceB:raceA).ActionId,token)==null,"loser audit absent");
        var final=await Gate();Check(final.Version==race.Version+1&&final.Paused==outcomes[0],"race final gate");
        var rows=new List<TableEntity>();await foreach(var row in physical.QueryAsync<TableEntity>(cancellationToken:token)) {Check(row.PartitionKey==Partition&&rows.Count<7,"exact fixture row bound");rows.Add(row);}
        Check(rows.Count==7&&rows.Count(r=>r.RowKey.StartsWith("action-",StringComparison.Ordinal))==4&&rows.Count(r=>r.RowKey=="gate")==1,"exact final rows");
        var dispatchRow=rows.Single(r=>r.RowKey.StartsWith("dispatch-",StringComparison.Ordinal));var replayRow=rows.Single(r=>r.RowKey.StartsWith("replay-",StringComparison.Ordinal));
        using var dispatchJson=JsonDocument.Parse(dispatchRow.GetString("StateJson")!);using var replayJson=JsonDocument.Parse(replayRow.GetString("StateJson")!);
        Check(dispatchJson.RootElement.GetProperty("permit").GetProperty("claimId").GetString()==normalPermit!.ClaimId,"normal grant physical row");
        Check(replayJson.RootElement.GetProperty("permit").GetProperty("replayId").GetGuid()==replayPermit!.ReplayId&&replayJson.RootElement.GetProperty("evidenceSha256").GetString()==replayRequest.EvidenceSha256,"replay grant physical row");
        Console.WriteLine($"EVIDENCE gateVersion={final.Version} rows={rows.Count} action=4 dispatch=1 replay=1 raceWinner={(outcomes[0]?"pause":"resume")} staleAbsent=true duplicateRolledBack=true");
    }
    private sealed class AuditAdapter(TableRecoveryControlStore store):IReplayAuditStore
    {
        public Task<RecoveryGate?> ReadGateAsync(RecoveryScope s,CancellationToken t)=>store.ReadGateAsync(s,t);
        public Task<RecoveryActionAudit?> ReadAuditAsync(RecoveryScope s,Guid id,CancellationToken t)=>store.ReadAuditAsync(s,id,t);
        public Task<bool> TryApplyAsync(RecoveryGate o,RecoveryGate n,RecoveryActionAudit a,CancellationToken t)=>store.TryApplyAsync(o,n,a,t);
    }
}
