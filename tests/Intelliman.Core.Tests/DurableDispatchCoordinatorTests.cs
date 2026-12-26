using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Recovery;
using Intelliman.Core.Direct;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class DurableDispatchCoordinatorTests
{
    private static readonly DateTimeOffset Start = new(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);
    private static readonly string Receipt = new('e',64);
    private static readonly DeadLetterScope Scope = new(DeploymentEnvironment.Test,"intelliman-sb-test",RelayQueue.Dispatch);
    private static readonly Guid Tenant = Guid.NewGuid(), Subject = Guid.NewGuid();

    private sealed class Clock : TimeProvider
    {
        public DateTimeOffset Now = Start;
        public override DateTimeOffset GetUtcNow() => Now;
    }

    private sealed class Fixture : IPublicationIntentStore, IPublicationPayloadStore, ITargetDeliveryStore,
        IDispatchBindingResolver, IDurableDispatchTransport, ITargetHistory,
        IDispatchAdmissionGate, IDeadLetterRepairIntentStore, IDeadLetterPeekTransport,
        IDeadLetterReceiptVerifier, IConfirmedDeadLetterRepairVerifier
    {
        public readonly Clock Clock = new();
        public readonly DispatchPostCommand Command;
        public readonly byte[] Payload;
        public readonly PublicationIntent Intent;
        public FrozenDispatchPlan? Plan;
        public readonly Dictionary<string, TargetDeliveryState> Rows = [];
        public readonly List<(string Group, int Index)> Calls = [];
        public int HistoryCalls, GateCalls, RepairReads;
        internal readonly DeadLetterScope OwningScope;
        public bool GatePaused, ExpirePermitAtClaim;
        public TaskCompletionSource? TwoGateBarrier;
        private int gateArrivals;
        public readonly Dictionary<string,DeadLetterRepairIntent> Grants = [];
        public DeadLetterRepairRequest? ApprovedPreview;
        public ConfirmedDeadLetterRepair? ApprovedRepair;
        public string Revision = "revision";
        public string Binding = new('a',64);
        public bool Verified = true;
        public bool FailSecondCreate;
        public bool LoseClaimResponse;
        public bool LoseAckResponse;
        public bool RefuseAckWrite;
        public bool ReplaceWithForeignClaim;
        public Func<DispatchSubmissionRequest, DispatchSubmissionResult>? Submit;
        public TargetHistoryEvidence Evidence = new(HistoryStrength.Absent, 0, null);

        public Fixture(bool album = false, DeadLetterScope? owningScope = null)
        {
            OwningScope = owningScope ?? Scope;
            Command = DispatchPostCommand.Create("route", Revision,
                new(new(SourceKind.WhatsApp, "source"), "post", Start, Start, "fixture",
                    album ? [new(new string('c',64), "image/jpeg"), new(new string('d',64), "image/png")] : []),
                [new("one", "sender"), new("two", "sender")]);
            Payload = JsonSerializer.SerializeToUtf8Bytes(Command, JsonSerializerOptions.Web);
            Intent = PublicationIntentTransitions.Claim(PublicationIntentTransitions.Create(Command, Payload, Start), Start, TimeSpan.FromMinutes(1))!;
        }

        public DurableDispatchCoordinator Coordinator(bool withGate = false, TargetRetryPolicy? policy = null, bool withRepairAuthority = true) => new(this, this, this, this, this, this, Clock,
            withGate ? this : null,withGate ? this : null, policy, withGate && withRepairAuthority ? new(OwningScope,Tenant,Subject) : null);
        public async Task<DispatchAdmissionPermit?> TryGrantAsync(DispatchPostCommand command,StoredPublicationIntent publication,
            FrozenDispatchPlan plan,TargetDeliveryState target,string claimId,Guid? repairId,CancellationToken token)
        {
            Interlocked.Increment(ref GateCalls);
            if (GatePaused) return null;
            if (TwoGateBarrier is { } barrier)
            {
                if (Interlocked.Increment(ref gateArrivals)==2) barrier.TrySetResult();
                await barrier.Task.WaitAsync(TimeSpan.FromSeconds(5),token);
            }
            return new(target.Target.JobId,target.Target.TargetKey,target.Version,target.StoreETag!,claimId,Clock.Now.AddSeconds(20));
        }
        public Task<IReadOnlyList<PeekedDeadLetter>> PeekAsync(DeadLetterScope scope,long sequence,int maximum,CancellationToken token)
        {
            byte[] body = JsonSerializer.SerializeToUtf8Bytes(new { specversion="1.0",type="com.dapr.event.sent",id="fixture",source="edge",
                pubsubname="producer",topic="dispatchpostcommand",datacontenttype="application/json",data=Command },JsonSerializerOptions.Web);
            return Task.FromResult<IReadOnlyList<PeekedDeadLetter>>(sequence<=20 ? [new(20,body,"MaxDeliveryCountExceeded",10,new string('b',64))] : []);
        }
        public Task<bool> AuthorizesAsync(DeadLetterRepairRequest request,CancellationToken token) => Task.FromResult(request==ApprovedPreview);
        public Task<bool> AuthorizesAsync(ConfirmedDeadLetterRepair repair,CancellationToken token) => Task.FromResult(repair==ApprovedRepair);
        Task<DeadLetterRepairIntent?> IDeadLetterRepairIntentStore.ReadAsync(string scope,string key,CancellationToken token)
        { RepairReads++; return Task.FromResult(Grants.GetValueOrDefault(key)); }
        public Task<bool> TryCreateAsync(DeadLetterRepairIntent intent,CancellationToken token)
            => Task.FromResult(Grants.TryAdd(intent.OwnershipKey,intent with { ETag="repair-etag-"+intent.RepairId }));
        public async Task<DeadLetterRepairIntent> AdmitRepairAsync()
        {
            var decoder = new DaprDispatchDeadLetterDecoder("edge","producer");
            var actual = new DurableDeadLetterRecoveryState(OwningScope,decoder,this,this,this,
                (command,plan) => Verified && Revision == command.ConfigurationVersion && plan.Targets[0].BindingSha256==Binding,Clock);
            var inspection = new DeadLetterInspection(OwningScope,this,decoder,actual,this);
            var evidence=(await inspection.InspectAsync(0,1,default)).Items.Single();
            var selection=Rows.Values.Single(r=>r.Target.GroupAlias=="one").Target.TargetKey;
            var request=ApprovedPreview=new(evidence,RepairAction.ResumeExhausted,"fixture-approval",selection);
            var preview=await inspection.PreviewRepairAsync(request,default);
            var repair=ApprovedRepair=new(Guid.NewGuid(),Tenant,Subject,"fixture explicit retry",request,preview.OwnershipSha256!);
            return await new DeadLetterRepairAdmission(inspection,this,this,Clock).RecordAsync(repair,default);
        }
        public Task<DurableDispatchRepairResult> Execute(DeadLetterRepairIntent grant)
            => Coordinator(true).RunRepairAsync(OwningScope,grant.OwnershipKey,Guid.ParseExact(grant.RepairId,"N"),Tenant,Subject,default);
        public Task<StoredPublicationIntent?> ReadAsync(string source, string post, CancellationToken token)
            => Task.FromResult<StoredPublicationIntent?>(Intent.Source == source && Intent.Post == post ? new(Intent, "publication-etag") : null);
        public Task<bool> TryCreateAsync(PublicationIntent intent, CancellationToken token) => throw new NotSupportedException();
        public Task<bool> TryReplaceAsync(string expectedETag, PublicationIntent replacement, CancellationToken token) => throw new NotSupportedException();
        public Task PutAsync(string sha256, ReadOnlyMemory<byte> bytes, CancellationToken token) => throw new NotSupportedException();
        public Task<byte[]> ReadAsync(string sha256, int maximumBytes, CancellationToken token) => Task.FromResult(Payload);
        public Task<FrozenDispatchPlan?> ReadPlanAsync(string jobId, CancellationToken token) => Task.FromResult(Plan);
        public Task<bool> TryCreatePlanAsync(FrozenDispatchPlan plan, CancellationToken token)
        {
            if (Plan != null) return Task.FromResult(false);
            Plan = plan;
            return Task.FromResult(true);
        }
        Task<TargetDeliveryState?> ITargetDeliveryStore.ReadAsync(string jobId, string targetKey, CancellationToken token)
            => Task.FromResult(Rows.GetValueOrDefault(targetKey));
        public Task<bool> TryCreateAsync(TargetDeliveryState initial, CancellationToken token)
        {
            if (FailSecondCreate && initial.Target.GroupAlias == "two") return Task.FromResult(false);
            return Task.FromResult(Rows.TryAdd(initial.Target.TargetKey, initial with { StoreETag = Guid.NewGuid().ToString("N") }));
        }
        public Task<bool> TryReplaceAsync(TargetDeliveryState old, TargetDeliveryState next, CancellationToken token)
        {
            lock (Rows)
            {
            var saved = Rows[old.Target.TargetKey];
            if (saved.StoreETag != old.StoreETag || saved.Version != old.Version) return Task.FromResult(false);
            _ = TargetDeliveryLedger.RequireTransition(old, next);
            if (next.State == TargetState.Claimed && ReplaceWithForeignClaim)
            {
                next = TargetDeliveryLedger.Admit(old, Clock.Now, "foreign-claim").State;
                Rows[old.Target.TargetKey] = next with { StoreETag = Guid.NewGuid().ToString("N") };
                return Task.FromResult(false);
            }
            if (next.Index > old.Index && RefuseAckWrite) return Task.FromResult(false);
            Rows[old.Target.TargetKey] = next with { StoreETag = Guid.NewGuid().ToString("N") };
            if (next.State == TargetState.Claimed && ExpirePermitAtClaim) Clock.Now = Clock.Now.AddSeconds(20);
            if ((next.State == TargetState.Claimed && LoseClaimResponse) || (next.Index > old.Index && LoseAckResponse))
                throw new IOException("fixture lost response");
            return Task.FromResult(true);
            }
        }
        public Task<VerifiedDispatchRoute> ResolveAsync(DispatchPostCommand command, CancellationToken token)
            => Task.FromResult(new VerifiedDispatchRoute(Revision, "route", command.Post.Source,
                [new("sender", "one", Binding, Verified), new("sender", "two", new string('b',64), Verified)]));
        public Task<DispatchSubmissionResult> SubmitAsync(DispatchSubmissionRequest request, CancellationToken token)
        {
            Assert.AreEqual(2, Rows.Count);
            Assert.AreEqual(request.ClaimId, Rows[request.Target.TargetKey].ClaimId);
            Assert.IsTrue(request.SubmitDeadline < Rows[request.Target.TargetKey].ClaimExpiresAt);
            Calls.Add((request.Target.GroupAlias, request.OperationIndex));
            return Task.FromResult(Submit?.Invoke(request)
                ?? new(DispatchSubmissionOutcome.ProviderAccepted, request.Target.BindingSha256, Receipt));
        }
        public Task<TargetHistoryEvidence> ReadAsync(TargetHistoryRequest request, CancellationToken token)
        {
            HistoryCalls++;
            Assert.AreEqual(50, request.MaximumEntries);
            return Task.FromResult(Evidence);
        }
    }

    private static async Task<Fixture> ExhaustedAlbum(DeadLetterScope? owningScope=null)
    {
        var f = new Fixture(album:true,owningScope:owningScope);
        f.Submit = r => r.Target.GroupAlias == "one" && r.OperationIndex == 1
            ? new(DispatchSubmissionOutcome.ProvenBeforeSubmitFailure)
            : new(DispatchSubmissionOutcome.ProviderAccepted,r.Target.BindingSha256,Receipt);
        for (int i=0;i<3;i++)
        {
            _=await f.Coordinator().RunAsync(f.Command,default);
            if (f.Rows.Values.Single(r=>r.Target.GroupAlias=="one").RetryNotBefore is { } due) f.Clock.Now=due;
        }
        Assert.AreEqual(3,f.Rows.Values.Single(r=>r.Target.GroupAlias=="one").Attempts);
        Assert.HasCount(6,f.Calls);
        return f;
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test)]
    [DataRow(DeploymentEnvironment.Prod)]
    public async Task ExplicitConfiguredOwnerAndActorAreRequiredBeforeRepairGrantRead(DeploymentEnvironment stage)
    {
        var owner=new DeadLetterScope(stage,"fixture-"+stage.ToString().ToLowerInvariant()+"-bus",RelayQueue.Dispatch);
        var other=stage==DeploymentEnvironment.Test?DeploymentEnvironment.Prod:DeploymentEnvironment.Test;
        var f=await ExhaustedAlbum(owner);
        var grant=await f.AdmitRepairAsync();
        var id=Guid.ParseExact(grant.RepairId,"N");
        int reads=f.RepairReads;
        foreach(var wrong in new[]{new DeadLetterScope(other,owner.NamespaceAlias,RelayQueue.Dispatch),
            new DeadLetterScope(stage,"foreign-fixture-bus",RelayQueue.Dispatch),new DeadLetterScope(stage,owner.NamespaceAlias,RelayQueue.Preprocess)})
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Coordinator(true).RunRepairAsync(wrong,grant.OwnershipKey,id,Tenant,Subject,default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Coordinator(true,withRepairAuthority:false)
            .RunRepairAsync(owner,grant.OwnershipKey,id,Tenant,Subject,default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Coordinator(true)
            .RunRepairAsync(owner,grant.OwnershipKey,id,Tenant,Guid.NewGuid(),default));
        Assert.AreEqual(reads,f.RepairReads);
        Assert.HasCount(6,f.Calls);
        f.Submit=null;
        Assert.IsTrue((await f.Execute(grant)).OperationAccepted);
        Assert.HasCount(7,f.Calls);
    }

    [TestMethod]
    public async Task OneUseRepairConsumesActualApprovedGrantAndPreservesAlbumAcrossLostWrites()
    {
        var f=await ExhaustedAlbum();
        var grant=await f.AdmitRepairAsync();
        Assert.AreEqual(4,grant.GrantedAttempt);
        Assert.AreEqual(1,grant.OperationIndex);
        f.Submit=null; f.LoseClaimResponse=f.LoseAckResponse=true;
        var result=await f.Execute(grant);
        Assert.IsTrue(result.GrantConsumed);
        Assert.IsTrue(result.OperationAccepted);
        Assert.HasCount(7,f.Calls);
        var completed=f.Rows.Values.Single(r=>r.Target.GroupAlias=="one");
        Assert.AreEqual(TargetState.Complete,completed.State);
        Assert.AreEqual(1,completed.Receipts[0].Attempt);
        Assert.AreEqual(4,completed.Receipts[1].Attempt);
        Assert.AreEqual(Guid.ParseExact(grant.RepairId,"N"),completed.Receipts[1].RepairId);
        Assert.AreEqual(Guid.ParseExact(grant.RepairId,"N"),completed.LastRepairClaim!.RepairId);
        Assert.IsTrue((await f.Execute(grant)).OperationAccepted);
        Assert.HasCount(7,f.Calls);
        Assert.IsTrue((await f.Coordinator().RunAsync(f.Command,default)).AllProviderAccepted);
        Assert.HasCount(7,f.Calls);
    }

    [TestMethod]
    public async Task RepairUnknownCannotReuseGrantOrOrdinaryCapAndRequiresExplicitReconciliation()
    {
        var f=await ExhaustedAlbum();
        var grant=await f.AdmitRepairAsync();
        f.Submit=_=>new(DispatchSubmissionOutcome.Unknown);
        var result=await f.Execute(grant);
        Assert.AreEqual(DurableDispatchOutcome.Uncertain,result.Outcome);
        Assert.IsTrue(result.GrantConsumed);
        Assert.HasCount(7,f.Calls);
        Assert.AreEqual(DurableDispatchOutcome.Uncertain,(await f.Execute(grant)).Outcome);
        f.Clock.Now=f.Rows.Values.Single(r=>r.Target.GroupAlias=="one").ReconcileUntil!.Value;
        Assert.AreEqual(DurableDispatchOutcome.Uncertain,(await f.Execute(grant)).Outcome);
        Assert.AreEqual(DurableDispatchOutcome.ActionRequired,(await f.Coordinator().RunAsync(f.Command,default)).Targets[0].Outcome);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.AdmitRepairAsync());
        Assert.HasCount(7,f.Calls);
    }

    [TestMethod]
    public async Task RepairActorRouteOwnershipAndPauseAreVerifiedBeforeClaim()
    {
        var f=await ExhaustedAlbum();
        var grant=await f.AdmitRepairAsync();
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Coordinator(true).RunRepairAsync(Scope,grant.OwnershipKey,
            Guid.ParseExact(grant.RepairId,"N"),Tenant,Guid.NewGuid(),default));
        f.Revision="changed";
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Execute(grant));
        f.Revision="revision"; f.Binding=new string('f',64);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Execute(grant));
        f.Binding=new string('a',64);
        f.GatePaused=true;
        Assert.IsFalse((await f.Execute(grant)).GrantConsumed);
        Assert.HasCount(6,f.Calls);
        f.GatePaused=false;
        f.ExpirePermitAtClaim=true;
        Assert.IsTrue((await f.Execute(grant)).GrantConsumed);
        Assert.HasCount(6,f.Calls);
        Assert.IsTrue((await f.Execute(grant)).GrantConsumed);
        Assert.HasCount(6,f.Calls);
    }

    [TestMethod]
    public async Task IndividuallyApprovedNewRepairAfterProvenRefusalIsOneMoreAttempt()
    {
        var f=await ExhaustedAlbum();
        var first=await f.AdmitRepairAsync();
        Assert.AreEqual(DurableDispatchOutcome.ActionRequired,(await f.Execute(first)).Outcome);
        Assert.HasCount(7,f.Calls);
        Assert.AreEqual(DurableDispatchOutcome.ActionRequired,(await f.Execute(first)).Outcome);
        var second=await f.AdmitRepairAsync();
        Assert.AreEqual(5,second.GrantedAttempt);
        f.Submit=null;
        Assert.IsTrue((await f.Execute(second)).OperationAccepted);
        Assert.HasCount(8,f.Calls);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Execute(first));
        Assert.HasCount(8,f.Calls);
    }

    [TestMethod]
    public async Task CompetingExecutionCallsCanConsumeSameGrantOnlyOnce()
    {
        var f=await ExhaustedAlbum();
        var grant=await f.AdmitRepairAsync();
        f.Submit=null; f.TwoGateBarrier=new(TaskCreationOptions.RunContinuationsAsynchronously);
        var results=await Task.WhenAll(f.Execute(grant),f.Execute(grant));
        Assert.IsTrue(results.All(r=>r.GrantConsumed));
        Assert.IsTrue(results.Any(r=>r.OperationAccepted));
        Assert.HasCount(7,f.Calls);
    }

    [TestMethod]
    public async Task OrdinaryAdmissionAlsoRespectsPauseAndPermitExpiry()
    {
        var f = new Fixture { GatePaused=true };
        var denied=await f.Coordinator(true).RunAsync(f.Command,default);
        Assert.IsTrue(denied.Targets.All(t=>t.Outcome==DurableDispatchOutcome.Retryable));
        Assert.IsEmpty(f.Calls);
        Assert.IsTrue(f.Rows.Values.All(t=>t.Attempts==0));
        f.GatePaused=false; f.ExpirePermitAtClaim=true;
        var expired=await f.Coordinator(true).RunAsync(f.Command,default);
        Assert.IsTrue(expired.Targets.All(t=>t.Outcome==DurableDispatchOutcome.Uncertain));
        Assert.IsEmpty(f.Calls);
    }

    [TestMethod]
    public async Task EntireFanoutIsDurablyCreatedBeforeFirstSubmitAndLostResponsesReadBack()
    {
        var f = new Fixture { FailSecondCreate = true };
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => f.Coordinator().RunAsync(f.Command, default));
        Assert.IsEmpty(f.Calls);
        f.FailSecondCreate = false;
        f.LoseClaimResponse = f.LoseAckResponse = true;
        var result = await f.Coordinator().RunAsync(f.Command, default);
        Assert.IsTrue(result.AllProviderAccepted);
        CollectionAssert.AreEqual(new[] { ("one", 0), ("two", 0) }, f.Calls);
        Assert.IsTrue((await f.Coordinator().RunAsync(f.Command, default)).AllProviderAccepted);
        Assert.HasCount(2, f.Calls);
    }

    [TestMethod]
    public async Task AlbumResumesUnfinishedOperationAndTargetOnly()
    {
        var f = new Fixture(album: true);
        f.Submit = r => r.Target.GroupAlias == "one" && r.OperationIndex == 1
            ? new(DispatchSubmissionOutcome.ProvenBeforeSubmitFailure)
            : new(DispatchSubmissionOutcome.ProviderAccepted, r.Target.BindingSha256, Receipt);
        var first = await f.Coordinator().RunAsync(f.Command, default);
        Assert.AreEqual(DurableDispatchOutcome.Retryable, first.Targets[0].Outcome);
        Assert.AreEqual(1, first.Targets[0].AcceptedOperations);
        Assert.AreEqual(DurableDispatchOutcome.ProviderAccepted, first.Targets[1].Outcome);
        f.Submit = null;
        f.Clock.Now = Start.AddSeconds(29);
        Assert.IsFalse((await f.Coordinator().RunAsync(f.Command, default)).AllProviderAccepted);
        Assert.HasCount(4,f.Calls);
        f.Clock.Now = Start.AddSeconds(30);
        Assert.IsTrue((await f.Coordinator().RunAsync(f.Command, default)).AllProviderAccepted);
        CollectionAssert.AreEqual(new[] { ("one",0),("one",1),("two",0),("two",1),("one",1) }, f.Calls);
    }

    [TestMethod]
    public async Task FrozenConfiguredPolicyDefersConcurrentRedeliveriesAndPreservesAlbumAcrossChangedPolicyAndRepair()
    {
        var f = new Fixture(album: true);
        var policy = new TargetRetryPolicy(2,7,14);
        f.Submit = r => r.Target.GroupAlias == "one" && r.OperationIndex == 1
            ? new(DispatchSubmissionOutcome.ProvenBeforeSubmitFailure)
            : new(DispatchSubmissionOutcome.ProviderAccepted,r.Target.BindingSha256,Receipt);
        var first = await f.Coordinator(true,policy).RunAsync(f.Command,default);
        var row = f.Rows.Values.Single(r=>r.Target.GroupAlias=="one");
        Assert.AreEqual(DurableDispatchOutcome.Retryable,first.Targets[0].Outcome);
        Assert.AreEqual(Start.AddSeconds(7),row.RetryNotBefore);
        Assert.AreEqual(policy,row.RetryPolicy);
        Assert.AreEqual(1,row.Index);
        Assert.HasCount(4,f.Calls);
        int gateCalls=f.GateCalls;
        f.Clock.Now=Start.AddSeconds(6);
        var changed=new TargetRetryPolicy(5,1,2);
        var retries=await Task.WhenAll(f.Coordinator(true,changed).RunAsync(f.Command,default),
            f.Coordinator(true,changed).RunAsync(f.Command,default));
        Assert.IsTrue(retries.All(r=>r.Targets[0].Outcome==DurableDispatchOutcome.Retryable));
        Assert.HasCount(4,f.Calls);
        Assert.AreEqual(gateCalls,f.GateCalls); // not even a new pause-gate permit before due
        Assert.AreEqual(row,f.Rows[row.Target.TargetKey]);
        f.Clock.Now=Start.AddSeconds(7);
        var exhausted=(await f.Coordinator(true,changed).RunAsync(f.Command,default)).Targets[0];
        Assert.AreEqual(DurableDispatchOutcome.ActionRequired,exhausted.Outcome);
        var saved=f.Rows[row.Target.TargetKey];
        Assert.AreEqual(policy,saved.RetryPolicy);
        Assert.AreEqual(2,saved.Attempts);
        Assert.IsNull(saved.RetryNotBefore);
        Assert.AreEqual(row.Receipts.Single(),saved.Receipts.Single());
        Assert.IsFalse(TargetRecoveryIndex.From(saved).Due(f.Clock.Now));
        Assert.IsTrue(OperatorRecovery.TargetRequiresAction(saved,f.Clock.Now));
        Assert.HasCount(5,f.Calls);
        var grant=await f.AdmitRepairAsync();
        Assert.AreEqual(3,grant.GrantedAttempt);
        f.Submit=null;
        Assert.IsTrue((await f.Execute(grant)).OperationAccepted);
        Assert.IsTrue((await f.Execute(grant)).OperationAccepted);
        Assert.HasCount(6,f.Calls);
        var completed=f.Rows[row.Target.TargetKey];
        Assert.AreEqual(3,completed.Receipts[1].Attempt);
        Assert.AreEqual(row.Receipts[0],completed.Receipts[0]);
        Assert.AreEqual(policy,completed.RetryPolicy);
    }

    [TestMethod]
    public async Task OneAttemptPolicyAllowsExactlyOneExplicitRepairAtAttemptTwo()
    {
        var f=new Fixture();
        f.Submit=r=>r.Target.GroupAlias=="one"
            ? new(DispatchSubmissionOutcome.ProvenBeforeSubmitFailure)
            : new(DispatchSubmissionOutcome.ProviderAccepted,r.Target.BindingSha256,Receipt);
        var result=await f.Coordinator(true,new TargetRetryPolicy(1,2,3)).RunAsync(f.Command,default);
        Assert.AreEqual(DurableDispatchOutcome.ActionRequired,result.Targets[0].Outcome);
        var grant=await f.AdmitRepairAsync();
        Assert.AreEqual(2,grant.GrantedAttempt);
        f.Submit=null;
        Assert.IsTrue((await f.Execute(grant)).OperationAccepted);
        Assert.IsTrue((await f.Execute(grant)).OperationAccepted);
        Assert.HasCount(3,f.Calls);
        Assert.AreEqual(2,f.Rows.Values.Single(r=>r.Target.GroupAlias=="one").Receipts.Single().Attempt);
    }

    [TestMethod]
    public async Task UnknownRetriesOnlyAfterDeadlineWithFreshHistoryAndDurableAttemptCap()
    {
        var f = new Fixture();
        f.Submit = r => r.Target.GroupAlias == "one"
            ? new(DispatchSubmissionOutcome.Unknown)
            : new(DispatchSubmissionOutcome.ProviderAccepted, r.Target.BindingSha256, Receipt);
        var first = await f.Coordinator().RunAsync(f.Command, default);
        Assert.AreEqual(DurableDispatchOutcome.Uncertain, first.Targets[0].Outcome);
        f.Evidence = new(HistoryStrength.ExactVerifiedIdentity, 1, Receipt); // no known receipt on first target
        _ = await f.Coordinator().RunAsync(f.Command, default);
        _ = await f.Coordinator().RunAsync(f.Command, default);
        Assert.AreEqual(1, f.HistoryCalls);
        f.Clock.Now = Start.AddMinutes(6).AddTicks(-1);
        Assert.AreEqual(DurableDispatchOutcome.Uncertain, (await f.Coordinator().RunAsync(f.Command, default)).Targets[0].Outcome);
        Assert.HasCount(2, f.Calls);
        f.Clock.Now = Start.AddMinutes(6);
        var second = await f.Coordinator().RunAsync(f.Command, default);
        Assert.AreEqual(DurableDispatchOutcome.Uncertain, second.Targets[0].Outcome);
        Assert.HasCount(3, f.Calls);
        Assert.AreEqual(2, f.Rows.Values.Single(r => r.Target.GroupAlias == "one").Attempts);
        Assert.IsNull(f.Rows.Values.Single(r => r.Target.GroupAlias == "one").LastHistory);
        _ = await f.Coordinator().RunAsync(f.Command, default);
        _ = await f.Coordinator().RunAsync(f.Command, default);
        Assert.AreEqual(2, f.HistoryCalls);
        f.Clock.Now = Start.AddMinutes(12);
        _ = await f.Coordinator().RunAsync(f.Command, default);
        Assert.HasCount(4, f.Calls);
        _ = await f.Coordinator().RunAsync(f.Command, default);
        Assert.AreEqual(3, f.HistoryCalls);
        f.Clock.Now = Start.AddMinutes(18);
        var exhausted = await f.Coordinator().RunAsync(f.Command, default);
        Assert.AreEqual(DurableDispatchOutcome.ActionRequired, exhausted.Targets[0].Outcome);
        Assert.AreEqual(DurableDispatchOutcome.ProviderAccepted, exhausted.Targets[1].Outcome);
        Assert.HasCount(4, f.Calls);
        Assert.AreEqual(3, f.Rows.Values.Single(r => r.Target.GroupAlias == "one").Attempts);
    }

    [TestMethod]
    public async Task KnownIdentityCanBeReconciledOnlyByExactProviderHistory()
    {
        var f = new Fixture();
        f.Submit = r => r.Target.GroupAlias == "one"
            ? new(DispatchSubmissionOutcome.Unknown, r.Target.BindingSha256, Receipt)
            : new(DispatchSubmissionOutcome.ProviderAccepted, r.Target.BindingSha256, Receipt);
        _ = await f.Coordinator().RunAsync(f.Command, default);
        f.Evidence = new(HistoryStrength.ExactVerifiedIdentity, 1, Receipt);
        Assert.IsTrue((await f.Coordinator().RunAsync(f.Command, default)).AllProviderAccepted);
        Assert.IsTrue(f.Rows.Values.Single(r => r.Target.GroupAlias == "one").Receipts.Single().FromHistory);
        f.Clock.Now = Start.AddMinutes(7);
        Assert.IsTrue((await f.Coordinator().RunAsync(f.Command, default)).AllProviderAccepted);
        Assert.HasCount(2, f.Calls);
    }

    [TestMethod]
    public async Task ForeignClaimAndExpiredLeaseNeverAuthorizeTransport()
    {
        var f = new Fixture { ReplaceWithForeignClaim = true };
        var first = await f.Coordinator().RunAsync(f.Command, default);
        Assert.IsTrue(first.Targets.All(t => t.Outcome == DurableDispatchOutcome.InFlight));
        Assert.IsEmpty(f.Calls);
        f.ReplaceWithForeignClaim = false;
        f.Clock.Now = Start.AddMinutes(2);
        var second = await f.Coordinator().RunAsync(f.Command, default);
        Assert.IsTrue(second.Targets.All(t => t.Outcome == DurableDispatchOutcome.Uncertain));
        Assert.IsEmpty(f.Calls);
        Assert.AreEqual(2, f.HistoryCalls);
        f.Clock.Now = Start.AddMinutes(6);
        Assert.IsTrue((await f.Coordinator().RunAsync(f.Command, default)).AllProviderAccepted);
        Assert.HasCount(2, f.Calls);
    }

    [TestMethod]
    public async Task RevisionOrBindingChangeAndWrongPublicationFailClosed()
    {
        var f = new Fixture { Revision = "other" };
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => f.Coordinator().RunAsync(f.Command, default));
        Assert.IsNull(f.Plan);
        f.Revision = "revision";
        f.Verified = false;
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => f.Coordinator().RunAsync(f.Command, default));
        f.Verified = true;
        f.FailSecondCreate = true;
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => f.Coordinator().RunAsync(f.Command, default));
        f.FailSecondCreate = false;
        f.Binding = new string('f',64);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => f.Coordinator().RunAsync(f.Command, default));
        var altered = DispatchPostCommand.Create("route", "revision",
            new(f.Command.Post.Source, f.Command.Post.ProviderPostId, Start, Start, "different", []), f.Command.Destinations);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => f.Coordinator().RunAsync(altered, default));
        Assert.IsEmpty(f.Calls);
    }

    [TestMethod]
    public async Task ExpiredAlbumOperationRequiresUnchangedRouteAndBindingBeforeRetry()
    {
        var f = new Fixture(album: true);
        f.Submit = r => r.Target.GroupAlias == "one" && r.OperationIndex == 1
            ? new(DispatchSubmissionOutcome.Unknown)
            : new(DispatchSubmissionOutcome.ProviderAccepted, r.Target.BindingSha256, Receipt);
        var initial = await f.Coordinator().RunAsync(f.Command, default);
        Assert.AreEqual(1, initial.Targets[0].AcceptedOperations);
        Assert.AreEqual(DurableDispatchOutcome.ProviderAccepted, initial.Targets[1].Outcome);
        f.Clock.Now = Start.AddMinutes(6);
        f.Revision = "other";
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => f.Coordinator().RunAsync(f.Command, default));
        f.Revision = "revision";
        f.Binding = new string('f',64);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => f.Coordinator().RunAsync(f.Command, default));
        Assert.HasCount(4, f.Calls);
        f.Binding = new string('a',64);
        f.Submit = null;
        Assert.IsTrue((await f.Coordinator().RunAsync(f.Command, default)).AllProviderAccepted);
        CollectionAssert.AreEqual(new[] { ("one",0),("one",1),("two",0),("two",1),("one",1) }, f.Calls);
    }

    [TestMethod]
    public async Task ExactAcceptedReceiptAfterClaimWindowIsPreservedWithoutAnotherProviderCall()
    {
        var f=new Fixture();
        f.Submit=r=>
        {
            f.Clock.Now=f.Clock.Now.AddMinutes(2);
            return new(DispatchSubmissionOutcome.ProviderAccepted,r.Target.BindingSha256,Receipt);
        };
        var first=await f.Coordinator().RunAsync(f.Command,default);
        Assert.IsFalse(first.AllProviderAccepted);
        Assert.HasCount(2,f.Calls);
        Assert.IsTrue(f.Rows.Values.All(x=>x.PendingAcceptedReceipt));
        f.Clock.Now=f.Clock.Now.AddMinutes(12);
        f.Submit=null;
        Assert.IsTrue((await f.Coordinator().RunAsync(f.Command,default)).AllProviderAccepted);
        Assert.HasCount(2,f.Calls);
        Assert.AreEqual(0,f.HistoryCalls);
    }

    [TestMethod]
    public async Task VerifiedAcceptanceWriteFailureFinalizesWithoutResubmissionAndPreSubmitFailureStopsAtCap()
    {
        var f = new Fixture { RefuseAckWrite = true };
        _ = await f.Coordinator().RunAsync(f.Command, default);
        Assert.HasCount(2, f.Calls);
        Assert.IsTrue(f.Rows.Values.All(t => t.State == TargetState.Uncertain && t.PendingProviderIdentity == Receipt && t.PendingAcceptedReceipt));
        f.RefuseAckWrite = false;
        f.Clock.Now = Start.AddMinutes(7);
        Assert.IsTrue((await f.Coordinator().RunAsync(f.Command, default)).AllProviderAccepted);
        Assert.HasCount(2, f.Calls); // direct known receipt is completed, not delivered again
        Assert.AreEqual(0,f.HistoryCalls);
        Assert.IsTrue(f.Rows.Values.All(t=>t.Receipts.Length==1&&!t.Receipts[0].FromHistory&&!t.PendingAcceptedReceipt));

        var blocked = new Fixture { Submit = _ => new(DispatchSubmissionOutcome.ProvenBeforeSubmitFailure) };
        for (int i = 0; i < DurableDispatchCoordinator.MaximumAttemptsPerOperation; i++)
        {
            _ = await blocked.Coordinator().RunAsync(blocked.Command, default);
            var next = blocked.Rows.Values.First().RetryNotBefore;
            if (next.HasValue) blocked.Clock.Now=next.Value;
        }
        Assert.IsTrue((await blocked.Coordinator().RunAsync(blocked.Command, default)).Targets.All(t => t.Outcome == DurableDispatchOutcome.ActionRequired));
        Assert.HasCount(6, blocked.Calls);
    }
}
