using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Recovery;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class ReplayExecutionTests
{
    private static readonly DateTimeOffset Start=new(2026,12,25,0,0,0,TimeSpan.Zero);
    private static readonly RecoveryActor Actor=new(Guid.NewGuid(),Guid.NewGuid());
    private static readonly RecoveryScope Scope=new("TEST",RecoveryRole.Sender,"sender",[Actor],["1-source"]);
    private static readonly string Receipt=new('e',64);
    private sealed class Clock:TimeProvider{public DateTimeOffset Now=Start;public override DateTimeOffset GetUtcNow()=>Now;}

    private sealed class Fixture:IReplayOriginalLocator,IPublicationIntentStore,IPublicationPayloadStore,ITargetDeliveryStore,
        IReplayAuditStore,IReplayExecutionStore,IReplayAdmissionGate,IDispatchAdmissionGate,IDispatchBindingResolver,IDurableDispatchTransport,ITargetHistory
    {
        public Clock Clock {get;}=new();
        public DispatchPostCommand Command {get;}
        public StoredPublicationIntent Publication {get;}
        public byte[] Payload {get;}
        public FrozenDispatchPlan Plan {get;}
        public Dictionary<string,TargetDeliveryState> OriginalRows=[];
        public Dictionary<Guid,ReplayExecutionState> Replays=[];
        public Dictionary<Guid,RecoveryActionAudit> Audits=[];
        public RecoveryScope Owner {get;}
        public RecoveryGate Gate;
        public int OriginalLookups,ReplayReads,AuditReads;
        public List<(string Job,string Target,int Index,string Claim)> Sends=[];
        public int OriginalWrites,BindingReads,ReplayCreates;
        public bool CurrentRoute=true,Paused,ExpirePermitAtClaim,LoseAudit,LoseReplayCreate,LoseClaim,LoseAck,RefuseAck,RefuseReplayCreate;
        public Func<DispatchSubmissionRequest,DispatchSubmissionResult>? Submit;
        public TaskCompletionSource? TwoGrantBarrier;
        private int grantArrivals;

        public Fixture(int operations=1,bool completed=true,RecoveryScope? owner=null)
        {
            Owner=owner??Scope;
            Gate=new(Owner.Environment,Owner.AccountAlias,0,false){StoreETag="gate-0"};
            var media=operations==1?Array.Empty<MediaReference>():Enumerable.Range(0,operations).Select(i=>new MediaReference(i.ToString("x64"),"image/jpeg")).ToArray();
            Command=DispatchPostCommand.Create("route","revision",new(new(SourceKind.WhatsApp,"source"),"opaque-original-post",Start,Start,"fixture",media),
                [new("one","sender"),new("two","sender")]);
            Payload=JsonSerializer.SerializeToUtf8Bytes(Command,JsonSerializerOptions.Web);
            var intent=PublicationIntentTransitions.Create(Command,Payload,Start);
            Publication=new(PublicationIntentTransitions.Acknowledge(PublicationIntentTransitions.Claim(intent,Start,TimeSpan.FromMinutes(1))!,Start),"publication");
            Plan=TargetDeliveryLedger.FreezePlan(Command,"sender",[new string('a',64),new string('b',64)]);
            foreach(var target in Plan.Targets)
            {
                var state=TargetDeliveryLedger.Initial(target);
                if(completed||target.GroupAlias=="two")
                    for(int i=0;i<target.Operations.Length;i++)
                    {
                        var claim=TargetDeliveryLedger.Admit(state,Start,"original-"+i).State;
                        state=TargetDeliveryLedger.Acknowledge(claim,claim.Version,claim.ClaimId!,Start,Receipt);
                    }
                OriginalRows[target.TargetKey]=state with {StoreETag="original-"+target.GroupAlias};
            }
        }
        public ReplayOriginalReader Originals()=>new(this,this,this,this,(_,plan)=>CurrentRoute&&plan.PlanSha256==Plan.PlanSha256,Clock,Owner);
        public ReplayAdmission Admission()=>new(Originals(),this,this,Clock);
        public ReplayExecutionCoordinator Coordinator()=>new(Originals(),this,this,this,this,this,Clock);
        public async Task<ReplayPreview> Admit(Guid id)
        {
            var p=await Admission().PreviewAsync(Owner,Actor,id,"deliberate fixture replay","1-source",Command.JobId,Plan.Targets[0].TargetKey,default);
            await Admission().AdmitAsync(Owner,Actor,id,"deliberate fixture replay","1-source",Command.JobId,Plan.Targets[0].TargetKey,p.EvidenceSha256,default);
            return p;
        }
        public Task<string?> FindPostAsync(RecoveryScope scope,string source,string job,CancellationToken token)
        {OriginalLookups++;return Task.FromResult<string?>(source==Publication.Intent.Source&&job==Command.JobId?Publication.Intent.Post:null);}
        public Task<StoredPublicationIntent?> ReadAsync(string source,string post,CancellationToken token)
            =>Task.FromResult<StoredPublicationIntent?>(source==Publication.Intent.Source&&post==Publication.Intent.Post?Publication:null);
        public Task<bool> TryCreateAsync(PublicationIntent intent,CancellationToken token)=>throw new AssertFailedException("Original immutable");
        public Task<bool> TryReplaceAsync(string etag,PublicationIntent next,CancellationToken token)=>throw new AssertFailedException("Original immutable");
        public Task PutAsync(string sha,ReadOnlyMemory<byte> bytes,CancellationToken token)=>throw new AssertFailedException("Original immutable");
        public Task<byte[]> ReadAsync(string sha,int length,CancellationToken token)=>Task.FromResult(Payload);
        public Task<FrozenDispatchPlan?> ReadPlanAsync(string job,CancellationToken token)=>Task.FromResult<FrozenDispatchPlan?>(job==Plan.JobId?Plan:null);
        Task<TargetDeliveryState?> ITargetDeliveryStore.ReadAsync(string job,string key,CancellationToken token)=>Task.FromResult(OriginalRows.GetValueOrDefault(key));
        public Task<bool> TryCreatePlanAsync(FrozenDispatchPlan plan,CancellationToken token)=>throw new AssertFailedException("Original immutable");
        public Task<bool> TryCreateAsync(TargetDeliveryState initial,CancellationToken token)=>throw new AssertFailedException("Original immutable");
        public Task<bool> TryReplaceAsync(TargetDeliveryState expected,TargetDeliveryState next,CancellationToken token)
        {
            if(OriginalRows[expected.Target.TargetKey].StoreETag!=expected.StoreETag)return Task.FromResult(false);
            _=TargetDeliveryLedger.RequireTransition(expected,next);OriginalWrites++;
            OriginalRows[expected.Target.TargetKey]=next with {StoreETag=Guid.NewGuid().ToString("N")};return Task.FromResult(true);
        }
        public Task<RecoveryGate?> ReadGateAsync(RecoveryScope scope,CancellationToken token)=>Task.FromResult<RecoveryGate?>(Gate);
        public Task<RecoveryActionAudit?> ReadAuditAsync(RecoveryScope scope,Guid id,CancellationToken token){AuditReads++;return Task.FromResult(Audits.GetValueOrDefault(id));}
        public Task<bool> TryApplyAsync(RecoveryGate expected,RecoveryGate next,RecoveryActionAudit audit,CancellationToken token)
        {
            if(Gate.StoreETag!=expected.StoreETag||Audits.ContainsKey(audit.Action.ActionId))return Task.FromResult(false);
            Gate=next with {StoreETag=Guid.NewGuid().ToString("N")};Audits.Add(audit.Action.ActionId,audit);
            if(LoseAudit)throw new IOException("lost audit response");
            return Task.FromResult(true);
        }
        public Task<ReplayExecutionState?> ReadAsync(RecoveryScope scope,Guid id,CancellationToken token)
        {lock(Replays){ReplayReads++;return Task.FromResult(Replays.GetValueOrDefault(id));}}
        public Task<bool> TryCreateAsync(ReplayExecutionState state,CancellationToken token)
        {
            lock(Replays)
            {
                if(RefuseReplayCreate)return Task.FromResult(false);
                if(!Replays.TryAdd(state.ReplayId,state with {StoreETag=Guid.NewGuid().ToString("N")}))return Task.FromResult(false);
                ReplayCreates++;
                if(LoseReplayCreate)throw new IOException("lost create response");return Task.FromResult(true);
            }
        }
        public Task<bool> TryReplaceAsync(ReplayExecutionState expected,ReplayExecutionState next,CancellationToken token)
        {
            lock(Replays)
            {
                if(Replays[expected.ReplayId].StoreETag!=expected.StoreETag)return Task.FromResult(false);
                ReplayLedger.RequireTransition(expected,next);
                if(RefuseAck&&next.NextOperation>expected.NextOperation)return Task.FromResult(false);
                Replays[expected.ReplayId]=next with {StoreETag=Guid.NewGuid().ToString("N")};
                if(next.State==ReplayExecutionPhase.Claimed&&ExpirePermitAtClaim)Clock.Now=Clock.Now.AddSeconds(20);
                if(next.State==ReplayExecutionPhase.Claimed&&LoseClaim||next.NextOperation>expected.NextOperation&&LoseAck)
                    throw new IOException("lost CAS response");
                return Task.FromResult(true);
            }
        }
        public async Task<ReplayAdmissionPermit?> TryGrantAsync(DispatchPostCommand command,StoredPublicationIntent publication,
            FrozenDispatchPlan plan,TargetDeliveryState original,ReplayExecutionState replay,string claimId,CancellationToken token)
        {
            Assert.AreEqual(original.StoreETag,replay.Request.OriginalTargetETag);Assert.AreEqual(ReplayExecutionPhase.Ready,replay.State);
            if(Paused)return null;
            if(TwoGrantBarrier is { } barrier){if(Interlocked.Increment(ref grantArrivals)==2)barrier.TrySetResult();await barrier.Task.WaitAsync(TimeSpan.FromSeconds(5),token);}
            return new(replay.ReplayId,replay.JobId,replay.TargetKey,replay.Version,replay.StoreETag!,claimId,Clock.Now.AddSeconds(20));
        }
        public Task<DispatchAdmissionPermit?> TryGrantAsync(DispatchPostCommand command,StoredPublicationIntent publication,FrozenDispatchPlan plan,
            TargetDeliveryState target,string claimId,Guid? repairId,CancellationToken token)
            =>Task.FromResult<DispatchAdmissionPermit?>(Paused?null:new(command.JobId,target.Target.TargetKey,target.Version,target.StoreETag!,claimId,Clock.Now.AddSeconds(20)));
        public Task<VerifiedDispatchRoute> ResolveAsync(DispatchPostCommand command,CancellationToken token)
        {
            BindingReads++;return Task.FromResult(new VerifiedDispatchRoute(CurrentRoute?"revision":"changed","route",command.Post.Source,
                [new("sender","one",new string('a',64),true),new("sender","two",new string('b',64),true)]));
        }
        public Task<DispatchSubmissionResult> SubmitAsync(DispatchSubmissionRequest r,CancellationToken token)
        {
            Assert.AreEqual(Command.JobId,r.Command.JobId);Assert.AreEqual("opaque-original-post",r.Command.Post.ProviderPostId);
            lock(Sends)Sends.Add((r.Command.JobId,r.Target.TargetKey,r.OperationIndex,r.ClaimId));
            return Task.FromResult(Submit?.Invoke(r)??new(DispatchSubmissionOutcome.ProviderAccepted,r.Target.BindingSha256,Receipt));
        }
        public Task<TargetHistoryEvidence> ReadAsync(TargetHistoryRequest request,CancellationToken token)=>Task.FromResult(new TargetHistoryEvidence(HistoryStrength.Absent,0,null));
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task SameOwnerCannotReadReplayCustodyForForeignSourceOrMalformedSelection(string stage)
    {
        var owner=Scope with {Environment=stage};var f=new Fixture(owner:owner);
        var target=f.Plan.Targets[0].TargetKey;Guid id=Guid.NewGuid();string evidence=new string('a',64);
        async Task Denials()
        {
            var before=(f.OriginalLookups,f.ReplayReads,f.AuditReads,f.ReplayCreates);
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Admission().AdmitAsync(owner,Actor,id,"fixture","1-foreign",f.Command.JobId,target,evidence,default));
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Admission().AdmitAsync(owner,Actor,id,"fixture","1-source","bad-job",target,evidence,default));
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Admission().AdmitAsync(owner,Actor,id,"fixture","1-source",f.Command.JobId,"bad-target",evidence,default));
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Admission().AdmitAsync(owner,Actor,id,"fixture","1-source",f.Command.JobId,target,"unverified",default));
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Admission().AdmitAsync(owner,Actor,Guid.Empty,"fixture","1-source",f.Command.JobId,target,evidence,default));
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Admission().PreviewAsync(owner,Actor,id,"","1-source",f.Command.JobId,target,default));
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Admission().ReadStatusAsync(owner,Actor,Guid.Empty,default));
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Coordinator().RunAsync(owner,Actor,Guid.Empty,default));
            Assert.AreEqual(before,(f.OriginalLookups,f.ReplayReads,f.AuditReads,f.ReplayCreates));
            Assert.IsEmpty(f.Sends);
        }
        await Denials();
        evidence=(await f.Admit(id)).EvidenceSha256;
        // Even an existing replay receipt cannot cause a read for a foreign query.
        await Denials();
    }

    [TestMethod]
    [DataRow("TEST","PROD")]
    [DataRow("PROD","TEST")]
    public async Task KnownOwningCustodyLabelIsPartOfEvidenceAndForeignScopeCannotReadOrAdmit(string stage,string other)
    {
        var owner=Scope with {Environment=stage};
        var foreign=owner with {Environment=other};
        var f=new Fixture(owner:owner);Guid id=Guid.NewGuid();
        var target=f.Plan.Targets[0].TargetKey;
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Admission().PreviewAsync(foreign,Actor,id,"fixture","1-source",f.Command.JobId,target,default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Admission().AdmitAsync(foreign,Actor,id,"fixture","1-source",f.Command.JobId,target,new string('a',64),default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Admission().ReadStatusAsync(foreign,Actor,id,default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Coordinator().RunAsync(foreign,Actor,id,default));
        Assert.AreEqual(0,f.OriginalLookups);Assert.AreEqual(0,f.ReplayReads);Assert.AreEqual(0,f.AuditReads);Assert.IsEmpty(f.Sends);
        var preview=await f.Admit(id);
        var request=f.Replays[id].Request;Assert.AreEqual(stage,request.Environment);
        Assert.AreEqual(preview.EvidenceSha256,request.EvidenceSha256);
        var changed=request with {Environment=other};
        Assert.ThrowsExactly<InvalidDataException>(()=>ReplayLedger.ValidateRequest(changed));
        Assert.AreNotEqual(request.EvidenceSha256,ReplayLedger.Evidence(changed));
        var status=await f.Admission().ReadStatusAsync(owner,Actor,id,default);
        Assert.AreEqual(ReplayExecutionPhase.Ready,status!.State);Assert.IsEmpty(f.Sends);
    }

    [TestMethod]
    public async Task DeliberateAlbumReplayKeepsOriginalAndDistinctRequestCustodyAfterLostResponses()
    {
        var f=new Fixture(4){LoseAudit=true,LoseReplayCreate=true,LoseClaim=true,LoseAck=true};
        Guid id=Guid.NewGuid();var original=f.OriginalRows.Values.ToArray();var preview=await f.Admit(id);
        Assert.AreEqual(id,f.Audits[id].NewReplayRequestId);Assert.AreEqual(preview.EvidenceSha256,f.Audits[id].Action.ReplayEvidenceSha256);
        Assert.AreEqual(1,f.ReplayCreates);
        var status=await f.Admission().ReadStatusAsync(Scope,Actor,id,default);
        Assert.AreEqual(ReplayExecutionPhase.Ready,status!.State);
        var first=await f.Coordinator().RunAsync(Scope,Actor,id,default);
        Assert.AreEqual(3,first.AcceptedOperations);Assert.AreEqual(ReplayExecutionPhase.Ready,first.State);
        var complete=await f.Coordinator().RunAsync(Scope,Actor,id,default);
        Assert.AreEqual(ReplayExecutionPhase.Complete,complete.State);
        Assert.AreEqual(4,complete.AcceptedOperations);
        int bindings=f.BindingReads;
        Assert.AreEqual(complete,await f.Coordinator().RunAsync(Scope,Actor,id,default));
        Assert.AreEqual(bindings,f.BindingReads);Assert.HasCount(4,f.Sends);
        Assert.IsTrue(f.Sends.All(x=>x.Target==f.Plan.Targets[0].TargetKey&&x.Job==f.Command.JobId));
        Assert.AreEqual(4,f.Sends.Select(x=>x.Claim).Distinct().Count());
        CollectionAssert.AreEqual(original,f.OriginalRows.Values.ToArray());Assert.AreEqual(0,f.OriginalWrites);
        var replayAgain=await f.Admission().AdmitAsync(Scope,Actor,id,"deliberate fixture replay","1-source",f.Command.JobId,f.Plan.Targets[0].TargetKey,preview.EvidenceSha256,default);
        Assert.AreEqual(complete,replayAgain);
    }

    [TestMethod]
    public async Task AuditOnlyCrashStatusIsReadOnlyAndExactRetryCompletesCustody()
    {
        var f=new Fixture(){RefuseReplayCreate=true};Guid id=Guid.NewGuid();
        var preview=await f.Admission().PreviewAsync(Scope,Actor,id,"fixture","1-source",f.Command.JobId,f.Plan.Targets[0].TargetKey,default);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Admission().AdmitAsync(Scope,Actor,id,"fixture","1-source",f.Command.JobId,
            f.Plan.Targets[0].TargetKey,preview.EvidenceSha256,default));
        var status=await f.Admission().ReadStatusAsync(Scope,Actor,id,default);
        Assert.AreEqual(ReplayExecutionPhase.AwaitingCustody,status!.State);
        Assert.IsFalse(status.CustodyRecorded);Assert.IsNull(status.AcceptedOperations);
        Assert.IsNull(status.TotalOperations);Assert.IsNull(status.OriginalJobId);Assert.IsNull(status.TargetKey);
        Assert.IsEmpty(f.Replays);Assert.HasCount(1,f.Audits);Assert.IsEmpty(f.Sends);
        f.RefuseReplayCreate=false;
        var saved=await f.Admission().AdmitAsync(Scope,Actor,id,"fixture","1-source",f.Command.JobId,f.Plan.Targets[0].TargetKey,preview.EvidenceSha256,default);
        Assert.IsTrue(saved.CustodyRecorded);Assert.AreEqual(ReplayExecutionPhase.Ready,saved.State);
        Assert.HasCount(1,f.Audits);Assert.HasCount(1,f.Replays);
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task AuditOnlyStatusRedactsUnverifiedSourceAndRequestedCustodyIdentityMustMatch(string stage)
    {
        var owner=Scope with {Environment=stage};var f=new Fixture(owner:owner);
        var id=Guid.NewGuid();await f.Admit(id);
        var row=f.Replays[id];var audit=f.Audits[id];
        var mismatched=Guid.NewGuid();f.Replays[mismatched]=row;
        var auditReads=f.AuditReads;
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Admission().ReadStatusAsync(owner,Actor,mismatched,default));
        Assert.AreEqual(auditReads,f.AuditReads);f.Replays.Remove(mismatched);
        f.Replays.Remove(id);
        f.Audits[mismatched]=audit with {NewReplayRequestId=mismatched};
        Assert.IsNull(await f.Admission().ReadStatusAsync(owner,Actor,mismatched,default));
        f.Audits[id]=audit with {OriginalJobId=new string('d',64)};
        Assert.IsNull(await f.Admission().ReadStatusAsync(owner,Actor,id,default));
        f.Audits[id]=audit;
        var changed=owner with {SourceKeys=["1-different"]};var newHost=new Fixture(owner:changed);
        newHost.Audits[id]=audit;
        var status=await newHost.Admission().ReadStatusAsync(changed,Actor,id,default);
        Assert.IsNotNull(status);Assert.AreEqual(id,status.ReplayId);
        Assert.AreEqual(ReplayExecutionPhase.AwaitingCustody,status.State);
        Assert.IsFalse(status.CustodyRecorded);Assert.IsNull(status.OriginalJobId);Assert.IsNull(status.TargetKey);
        Assert.IsNull(status.AcceptedOperations);Assert.IsNull(status.TotalOperations);Assert.IsNull(status.ClaimExpiresAt);
        Assert.AreEqual(0,newHost.OriginalLookups);Assert.AreEqual(1,newHost.ReplayReads);Assert.AreEqual(1,newHost.AuditReads);
        Assert.IsEmpty(newHost.Replays);Assert.IsEmpty(newHost.Sends);
        newHost.Replays[id]=row;
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>newHost.Admission().ReadStatusAsync(changed,Actor,id,default));
        Assert.AreEqual(1,newHost.AuditReads);Assert.IsEmpty(newHost.Sends);
    }

    [TestMethod]
    public async Task AmbiguousReplayNeverRepeatsAndStatusReadbackDoesNotInvokeTransport()
    {
        var f=new Fixture(3);Guid id=Guid.NewGuid();await f.Admit(id);
        f.Submit=r=>r.OperationIndex==1?new(DispatchSubmissionOutcome.Unknown):new(DispatchSubmissionOutcome.ProviderAccepted,r.Target.BindingSha256,Receipt);
        var first=await f.Coordinator().RunAsync(Scope,Actor,id,default);
        Assert.AreEqual(ReplayExecutionPhase.Uncertain,first.State);Assert.AreEqual(1,first.AcceptedOperations);
        f.Clock.Now=Start.AddHours(1);
        Assert.AreEqual(first,await f.Coordinator().RunAsync(Scope,Actor,id,default));
        Assert.AreEqual(first,await f.Admission().ReadStatusAsync(Scope,Actor,id,default));Assert.HasCount(2,f.Sends);
        Assert.AreEqual(0,f.OriginalWrites);
    }

    [TestMethod]
    public async Task PausedStaleAndWrongActorAreDeniedBeforeReplayClaim()
    {
        var f=new Fixture();Guid id=Guid.NewGuid();await f.Admit(id);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Coordinator().RunAsync(Scope,Actor with{SubjectId=Guid.NewGuid()},id,default));
        f.Paused=true;Assert.AreEqual(ReplayExecutionPhase.Ready,(await f.Coordinator().RunAsync(Scope,Actor,id,default)).State);Assert.IsEmpty(f.Sends);
        f.Paused=false;f.CurrentRoute=false;
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Coordinator().RunAsync(Scope,Actor,id,default));
        f.CurrentRoute=true;
        var target=f.Plan.Targets[0].TargetKey;f.OriginalRows[target]=f.OriginalRows[target] with{StoreETag="changed"};
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Coordinator().RunAsync(Scope,Actor,id,default));
        Assert.IsEmpty(f.Sends);Assert.AreEqual(0,f.OriginalWrites);
    }

    [TestMethod]
    public async Task ConcurrentReplayOnlyOneUniqueClaimAndExpiredPermitNeverStarts()
    {
        var f=new Fixture();Guid id=Guid.NewGuid();await f.Admit(id);f.TwoGrantBarrier=new(TaskCreationOptions.RunContinuationsAsynchronously);
        var results=await Task.WhenAll(f.Coordinator().RunAsync(Scope,Actor,id,default),f.Coordinator().RunAsync(Scope,Actor,id,default));
        Assert.IsTrue(results.Any(r=>r.State==ReplayExecutionPhase.Complete));Assert.HasCount(1,f.Sends);
        var delayed=new Fixture();Guid delayedId=Guid.NewGuid();await delayed.Admit(delayedId);delayed.ExpirePermitAtClaim=true;
        Assert.AreEqual(ReplayExecutionPhase.ActionRequired,(await delayed.Coordinator().RunAsync(Scope,Actor,delayedId,default)).State);
        Assert.IsEmpty(delayed.Sends);Assert.AreEqual(ReplayExecutionPhase.ActionRequired,(await delayed.Coordinator().RunAsync(Scope,Actor,delayedId,default)).State);
    }

    [TestMethod]
    public async Task LostAckPreservesKnownIdentityButNeverSubmitsAgain()
    {
        var f=new Fixture(){RefuseAck=true};Guid id=Guid.NewGuid();await f.Admit(id);
        var status=await f.Coordinator().RunAsync(Scope,Actor,id,default);
        Assert.AreEqual(ReplayExecutionPhase.Uncertain,status.State);
        Assert.AreEqual(Receipt,f.Replays[id].PendingProviderIdentity);
        f.Clock.Now=Start.AddMinutes(10);_=await f.Coordinator().RunAsync(Scope,Actor,id,default);
        Assert.HasCount(1,f.Sends);Assert.AreEqual(0,f.OriginalWrites);
    }

    [TestMethod]
    public async Task OrdinaryResumeUsesExistingJobAndTargetWithGateWithoutNewReplayRecord()
    {
        var f=new Fixture(completed:false);
        var normal=new DurableDispatchCoordinator(f,f,f,f,f,f,f.Clock,f);
        var result=await new OperatorJobResume(f.Originals(),f,normal,f.Clock).ResumeAsync(Scope,Actor,Guid.NewGuid(),
            "fixture same-job resume","1-source",f.Command.JobId,f.Plan.Targets[0].TargetKey,default);
        Assert.AreEqual(DurableDispatchOutcome.ProviderAccepted,result.Outcome);
        Assert.HasCount(1,f.Sends);Assert.AreEqual(f.Command.JobId,f.Sends.Single().Job);Assert.AreEqual(f.Plan.Targets[0].TargetKey,f.Sends.Single().Target);
        Assert.IsEmpty(f.Replays);Assert.IsNull(f.Audits.Values.Single().NewReplayRequestId);Assert.AreEqual(2,f.OriginalWrites);
    }
}
