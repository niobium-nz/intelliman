using System.Text.Json;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Direct;
using Intelliman.Core.Recovery;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class DurableDeadLetterRecoveryTests
{
    private static readonly DateTimeOffset Now = new(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);
    private static readonly DeadLetterScope Scope = new(DeploymentEnvironment.Test, "fixture-bus", RelayQueue.Dispatch);

    private sealed class Fixture : IPublicationIntentStore, IPublicationPayloadStore, ITargetDeliveryStore,
        IDeadLetterEvidenceTransport, IDeadLetterReceiptVerifier, IConfirmedDeadLetterRepairVerifier, IDeadLetterRepairIntentStore
    {
        internal readonly DispatchPostCommand Command;
        internal readonly PublicationIntent Publication;
        internal readonly byte[] Payload;
        internal readonly FrozenDispatchPlan Plan;
        internal TargetDeliveryState Target;
        internal byte[] Envelope;
        internal string BrokerId = new('e',64);
        internal bool RouteOwned = true;
        internal DeadLetterRepairRequest? ApprovedPreview;
        internal ConfirmedDeadLetterRepair? ApprovedRepair;
        internal DeadLetterRepairIntent? Intent;
        internal bool LoseCreate;
        internal int Creates;
        internal bool Removed;
        private const string ExactReference = "opaque-source-bound-fixture";
        private static readonly TimeProvider Clock = new FixtureClock();
        private sealed class FixtureClock : TimeProvider { public override DateTimeOffset GetUtcNow() => Now; }

        public Fixture()
        {
            Command = DispatchPostCommand.Create("route", "rev", new(new(SourceKind.WhatsApp,"source"),"post",Now,Now,"fixture",[]), [new("one","sender")]);
            Payload = JsonSerializer.SerializeToUtf8Bytes(Command, JsonSerializerOptions.Web);
            Publication = PublicationIntentTransitions.Claim(PublicationIntentTransitions.Create(Command, Payload, Now),Now,TimeSpan.FromMinutes(1))!;
            Plan = TargetDeliveryLedger.FreezePlan(Command,"sender",[new string('a',64)]);
            Target = TargetDeliveryLedger.Initial(Plan.Targets[0]) with { StoreETag = "target-0" };
            for (int i=0;i<3;i++)
            {
                var c = TargetDeliveryLedger.Admit(Target, Now, Guid.NewGuid().ToString("N")).State;
                Target = TargetDeliveryLedger.RefuseBeforeSubmit(c,c.Version,c.ClaimId!,Now) with { StoreETag = "target-" + i };
            }
            Envelope = Wrap(Command);
        }
        internal static byte[] Wrap(DispatchPostCommand command) => JsonSerializer.SerializeToUtf8Bytes(new
        { specversion = "1.0", type = "com.dapr.event.sent", id = "fictional-cloud-event", source = "edge", pubsubname = "producer",
            topic = Scope.QueueName, datacontenttype = "application/json", data = command }, JsonSerializerOptions.Web);
        private sealed class HistoricalPeek(Fixture fixture) : IDeadLetterPeekTransport
        {
            public Task<IReadOnlyList<PeekedDeadLetter>> PeekAsync(DeadLetterScope scope,long sequence,int count,CancellationToken token)
                => fixture.PeekAsync(scope,sequence,count,token);
        }
        public DeadLetterInspection Inspector(bool legacyMode = true)
        {
            var decoder = new DaprDispatchDeadLetterDecoder("edge","producer");
            return new(Scope,legacyMode ? new HistoricalPeek(this) : this,decoder,new DurableDeadLetterRecoveryState(Scope,decoder,this,this,this,
                (command,plan) => RouteOwned && command.ConfigurationVersion == "rev" && plan.PlanSha256 == Plan.PlanSha256,Clock),this);
        }
        public DeadLetterRepairAdmission Admission(bool legacyMode = true) => new(Inspector(legacyMode),this,this,Clock);
        public Task<StoredPublicationIntent?> ReadAsync(string source,string post,CancellationToken token)
            => Task.FromResult<StoredPublicationIntent?>(source == Publication.Source && post == Publication.Post ? new(Publication,"publication") : null);
        public Task<bool> TryCreateAsync(PublicationIntent intent,CancellationToken token) => throw new NotSupportedException();
        public Task<bool> TryReplaceAsync(string etag,PublicationIntent replacement,CancellationToken token) => throw new NotSupportedException();
        public Task PutAsync(string sha,ReadOnlyMemory<byte> bytes,CancellationToken token) => throw new NotSupportedException();
        public Task<byte[]> ReadAsync(string sha,int limit,CancellationToken token) => Task.FromResult(Payload);
        public Task<FrozenDispatchPlan?> ReadPlanAsync(string job,CancellationToken token) => Task.FromResult<FrozenDispatchPlan?>(job == Plan.JobId ? Plan : null);
        Task<TargetDeliveryState?> ITargetDeliveryStore.ReadAsync(string job,string key,CancellationToken token)
            => Task.FromResult<TargetDeliveryState?>(job == Plan.JobId && key == Target.Target.TargetKey ? Target : null);
        public Task<bool> TryCreatePlanAsync(FrozenDispatchPlan plan,CancellationToken token) => throw new NotSupportedException();
        public Task<bool> TryCreateAsync(TargetDeliveryState state,CancellationToken token) => throw new NotSupportedException();
        public Task<bool> TryReplaceAsync(TargetDeliveryState expected,TargetDeliveryState replacement,CancellationToken token) => throw new NotSupportedException();
        public Task<IReadOnlyList<PeekedDeadLetter>> PeekAsync(DeadLetterScope scope,long sequence,int count,CancellationToken token)
            => Task.FromResult<IReadOnlyList<PeekedDeadLetter>>(sequence <= 20 ? [new(20,Envelope,"MaxDeliveryCountExceeded",10,BrokerId)] : []);
        private OpaqueDeadLetterObservation Observation => new(new string('a',64),ExactReference,Envelope,
            Envelope.Length,false,"MaxDeliveryCountExceeded",10,BrokerId);
        public Task<OpaqueDeadLetterPage> InspectAsync(DeadLetterScope scope,string? continuation,int maximum,CancellationToken token)
            => Task.FromResult(new OpaqueDeadLetterPage(Removed || continuation != null ? [] : [Observation],
                Removed || continuation != null ? null : "opaque-continuation"));
        public Task<OpaqueDeadLetterObservation?> ReadEvidenceAsync(DeadLetterScope scope,string reference,CancellationToken token)
            => Task.FromResult<OpaqueDeadLetterObservation?>(scope == Scope && reference == ExactReference && !Removed ? Observation : null);
        public Task<PeekedDeadLetter?> ReadLegacyEvidenceAsync(DeadLetterScope scope,long sequence,CancellationToken token)
            => Task.FromResult<PeekedDeadLetter?>(scope == Scope && sequence == 20 && !Removed
                ? new(20,Envelope,"MaxDeliveryCountExceeded",10,BrokerId) : null);
        public long LegacyCustodySequence(DeadLetterScope scope,string reference)
            => scope == Scope && reference == ExactReference ? 20 : throw new ArgumentException("Foreign evidence.");
        public Task<bool> AuthorizesAsync(DeadLetterRepairRequest request,CancellationToken token) => Task.FromResult(ApprovedPreview == request);
        public Task<bool> AuthorizesAsync(ConfirmedDeadLetterRepair request,CancellationToken token) => Task.FromResult(ApprovedRepair == request);
        Task<DeadLetterRepairIntent?> IDeadLetterRepairIntentStore.ReadAsync(string scope,string id,CancellationToken token) => Task.FromResult(Intent?.ScopeKey == scope && Intent.OwnershipKey == id ? Intent : null);
        public Task<bool> TryCreateAsync(DeadLetterRepairIntent row,CancellationToken token)
        {
            if (Intent != null) return Task.FromResult(false);
            Creates++;
            Intent = row with { ETag = "intent-etag" };
            if (LoseCreate) throw new IOException("fixture lost response");
            return Task.FromResult(true);
        }
    }

    private static async Task<DeadLetterRepairRequest> Request(Fixture f)
    {
        var evidence = (await f.Inspector().InspectAsync(0,1,default)).Items.Single();
        return f.ApprovedPreview = new(evidence, RepairAction.ResumeExhausted,"fixture-receipt",f.Target.Target.TargetKey);
    }

    [TestMethod]
    public async Task OriginalBodyAndBrokerIdentityAndCurrentRouteAreRequired()
    {
        var f = new Fixture();
        var request = await Request(f);
        var preview = await f.Inspector().PreviewRepairAsync(request,default);
        Assert.AreEqual(64,preview.OwnershipSha256!.Length);
        f.RouteOwned = false;
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => f.Inspector().PreviewRepairAsync(request,default));
        f.RouteOwned = true;
        f.BrokerId = new string('d',64);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => f.Inspector().PreviewRepairAsync(request,default));
        f.BrokerId = new string('e',64);
        var altered = DispatchPostCommand.Create("route","rev",new(f.Command.Post.Source,"post",Now,Now,"other",[]),f.Command.Destinations);
        f.Envelope = Fixture.Wrap(altered);
        request = await Request(f);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => f.Inspector().PreviewRepairAsync(request,default));
    }

    [TestMethod]
    public async Task ExplicitActorBoundRepairIsConditionalOnCurrentOwnershipAndIdempotentAfterLostCreate()
    {
        var f = new Fixture { LoseCreate = true };
        var request = await Request(f);
        var preview = await f.Inspector().PreviewRepairAsync(request,default);
        var repair = new ConfirmedDeadLetterRepair(Guid.NewGuid(),Guid.NewGuid(),Guid.NewGuid(),"fixture reason",request,preview.OwnershipSha256!);
        await Assert.ThrowsExactlyAsync<UnauthorizedAccessException>(() => f.Admission().RecordAsync(repair,default));
        f.ApprovedRepair = repair;
        var first = await f.Admission().RecordAsync(repair,default);
        Assert.AreEqual(repair.ActorSubject,first.ActorSubject);
        Assert.AreEqual(first,await f.Admission().RecordAsync(repair,default));
        Assert.AreEqual(1,f.Creates);
        var competing = f.ApprovedRepair = repair with { RepairId = Guid.NewGuid() };
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => f.Admission().RecordAsync(competing,default));
        f.ApprovedRepair = repair;
        f.Target = f.Target with { StoreETag = "new-etag" };
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => f.Admission().RecordAsync(repair,default));
        Assert.AreEqual(1,f.Creates);
    }

    [TestMethod]
    [DataRow(false)]
    [DataRow(true)]
    public async Task LegacyAndOpaqueEvidenceShareOneDurableOwnershipKeyAndExactReadback(bool opaqueFirst)
    {
        var f = new Fixture();
        var legacy = await Request(f);
        var evidence = (await f.Inspector(false).InspectAsync((string?)null,1,default)).Items.Single();
        Assert.AreEqual(-1L,evidence.SequenceNumber);
        Assert.IsNotNull(evidence.EvidenceReference);
        Assert.AreEqual(legacy.Evidence.BodySha256,evidence.BodySha256);
        var opaque = legacy with { Evidence=evidence };
        var first = opaqueFirst ? opaque : legacy;
        f.ApprovedPreview=first;
        var preview=await f.Inspector(false).PreviewRepairAsync(first,default);
        var repair=f.ApprovedRepair=new(Guid.NewGuid(),Guid.NewGuid(),Guid.NewGuid(),"fixture",first,preview.OwnershipSha256!);
        var row=await f.Admission(!opaqueFirst).RecordAsync(repair,default);
        Assert.AreEqual(20L,row.SequenceNumber);
        Assert.AreEqual(first.Evidence.EvidenceReference,row.EvidenceReference);
        Assert.AreEqual(row,await f.Admission(false).ReadRecordedAsync(first.Evidence,preview.OwnershipSha256!,
            repair.RepairId,repair.ActorTenant,repair.ActorSubject,default));
        // The same exact delivered message and target snapshot must not get a
        // second intent under a new API representation, regardless of order.
        var competing=f.ApprovedPreview=opaqueFirst ? legacy : opaque;
        f.ApprovedRepair=repair with { RepairId=Guid.NewGuid(),Request=competing };
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Admission(false).RecordAsync(f.ApprovedRepair!,default));
        Assert.AreEqual(1,f.Creates);
        // A vanished native row cannot authorize a new action; an already
        // recorded intent is still independently readable after loss/expiry.
        f.Removed=true; f.ApprovedPreview=first;
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Inspector(false).PreviewRepairAsync(first,default));
        Assert.AreEqual(row,await f.Admission(false).ReadRecordedAsync(first.Evidence,preview.OwnershipSha256!,
            repair.RepairId,repair.ActorTenant,repair.ActorSubject,default));
    }

    [TestMethod]
    public async Task CurrentAdapterRefusesNewNativeOnlyIntent()
    {
        var f = new Fixture();
        var legacy = await Request(f);
        var preview = await f.Inspector(false).PreviewRepairAsync(legacy,default);
        f.ApprovedRepair = new(Guid.NewGuid(),Guid.NewGuid(),Guid.NewGuid(),"fixture",legacy,preview.OwnershipSha256!);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Admission(false).RecordAsync(f.ApprovedRepair,default));
        Assert.AreEqual(0,f.Creates);
    }

    [TestMethod]
    public async Task ActiveClaimCannotAuthorizeRepairAndUncertainRequiresExplicitReconciliation()
    {
        var f = new Fixture();
        var request = await Request(f);
        var claim = TargetDeliveryLedger.AdmitRepair(f.Target,Now,"fixture-claim",
            new(Guid.NewGuid(),new string('a',64),f.Target.Index,f.Target.Attempts+1,f.Target.Version));
        f.Target = claim with { StoreETag = "claim" };
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => f.Inspector().PreviewRepairAsync(request,default));
        var uncertain = TargetDeliveryLedger.MarkUncertain(claim,claim.Version,"fixture-claim",Now);
        f.Target = uncertain with { StoreETag = "uncertain" };
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => f.Inspector().PreviewRepairAsync(request,default));
        request = f.ApprovedPreview = request with { Action = RepairAction.ReconcileUncertain, TargetKey = null };
        Assert.AreEqual(RepairAction.ReconcileUncertain,(await f.Inspector().PreviewRepairAsync(request,default)).Action);
    }
}
