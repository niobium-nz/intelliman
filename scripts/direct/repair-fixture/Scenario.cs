using System.Collections.Concurrent;
using System.Security.Cryptography;
using System.Text.Json;
using Azure.Messaging.ServiceBus;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Direct;
using Intelliman.Core.Recovery;
using Intelliman.Server.Recovery;
using Niobium.Messaging.Dapr;
using Niobium.Messaging.ServiceBus;

internal sealed class Scenario(FixtureStorage store, Manifest manifest, ServiceBusReceiver receiver, ServiceBusSender sender,
    ServiceBusDeadLetterInspector inspector, IDaprQueuePublisher<DispatchPostCommand> publisher) :
    IDispatchBindingResolver, IDurableDispatchTransport, ITargetHistory, IDispatchAdmissionGate, IDeadLetterReceiptVerifier,
    IConfirmedDeadLetterRepairVerifier
{
    internal const string Component="im116b-fixture-bus";
    private const string Account="fictional-fixture-account", Group="fictional-fixture-target";
    private static readonly SourceIdentity Source=new(SourceKind.FacebookPage,"fictional-phaseb-source");
    private static readonly string Binding=Hash("fixture-only-binding"u8);
    private static readonly TimeProvider Clock=TimeProvider.System;
    // Logical product alias only. Actual transport is permanently bound to the
    // nonce-owned separate fixture namespace with canonical queue name.
    internal static readonly DeadLetterScope Scope=new(DeploymentEnvironment.Test,"intelliman-sb-test",RelayQueue.Dispatch);
    private readonly Dictionary<string,DispatchPostCommand> commands=new(StringComparer.Ordinal);
    private readonly ConcurrentDictionary<string,int> submits=new(StringComparer.Ordinal);
    private readonly Guid actorTenant=Guid.NewGuid(), actorSubject=Guid.NewGuid();
    private DeadLetterRepairRequest? approved;
    private ConfirmedDeadLetterRepair? confirmed;

    internal static string Hash(ReadOnlySpan<byte> value)=>Convert.ToHexStringLower(SHA256.HashData(value));
    internal static void Require(bool ok){if(!ok)throw new InvalidOperationException("Phase B fixture assertion failed.");}
    private static byte[] Bytes(DispatchPostCommand c)=>JsonSerializer.SerializeToUtf8Bytes(c,JsonSerializerOptions.Web);
    private DispatchPostCommand NewCommand(string label)
    {
        var t=DateTimeOffset.UnixEpoch.AddDays(1);
        var c=DispatchPostCommand.Create("fixture-route",manifest.NamespaceName,
            new(Source,label,t,t,"synthetic-only",[]),[new(Group,Account)]);
        commands.Add(c.JobId,c);return c;
    }
    private bool Owns(DispatchPostCommand command)=>commands.TryGetValue(command.JobId,out var expected)&&Bytes(command).AsSpan().SequenceEqual(Bytes(expected));
    private FrozenDispatchPlan ExpectedPlan(DispatchPostCommand command)=>TargetDeliveryLedger.FreezePlan(command,Account,[Binding]);
    private bool Owns(DispatchPostCommand command,FrozenDispatchPlan plan)
    {
        if(!Owns(command))return false;
        try{TargetDeliveryLedger.RequireSamePlan(plan,ExpectedPlan(command));return true;}
        catch(InvalidOperationException){return false;}
    }
    private DaprDispatchDeadLetterDecoder Decoder()=>new(manifest.AppId,Component);
    private DeadLetterInspection Inspection()
    {
        var decoder=Decoder();
        var native=new ServiceBusDeadLetterTransport(Scope,manifest.FullyQualifiedNamespace,inspector);
        return new(Scope,native,decoder,new DurableDeadLetterRecoveryState(Scope,decoder,store.Publications(),
            store.Payloads(),store.Targets(),Owns,Clock),this);
    }
    private DeadLetterRepairAdmission Admission()=>new(Inspection(),this,store.Repairs(),Clock);
    private DurableDispatchCoordinator Coordinator()=>new(store.Publications(),store.Payloads(),store.Targets(),
        this,this,this,Clock,this,store.Repairs());
    private async Task<TargetDeliveryState> State(DispatchPostCommand command,CancellationToken token)
    {
        Require(Owns(command));
        var plan=ExpectedPlan(command);
        var state=await store.Targets().ReadAsync(command.JobId,plan.Targets.Single().TargetKey,token)
            ?? throw new InvalidOperationException("Fixture target missing.");
        TargetDeliveryLedger.ValidateState(state);
        TargetDeliveryLedger.RequireSameSnapshot(state,plan.Targets.Single());
        Require(state.StoreETag is { Length:>0 }&&state.StoreETag!="*");
        return state;
    }
    private sealed class KnownBeforePublishException : Exception { }
    private async Task Publish(DispatchPostCommand command,CancellationToken token,bool demonstrateRestart=false)
    {
        Require(Owns(command)&&command.Post.Media.Count==0);
        Task VerifyNoMedia(MediaReference _,CancellationToken __)=>throw new InvalidOperationException("Fixture media denied.");
        var retry=new PublicationRetryPolicy(5,TimeSpan.FromSeconds(1),TimeSpan.FromSeconds(5));
        PublicationOutbox Build(Func<DispatchPostCommand,CancellationToken,Task> publish)=>new(
            store.Publications(),store.Payloads(),VerifyNoMedia,publish,Clock,retry);
        var outbox=Build(publisher.PublishAsync);
        var intent=await outbox.CaptureAsync(command,token);
        var payload=await store.Payloads().ReadAsync(intent.PayloadSha256,intent.PayloadLength,token);
        Require(payload.AsSpan().SequenceEqual(Bytes(command))&&Hash(payload)==intent.PayloadSha256);
        if(demonstrateRestart)
        {
            // Inject exactly one known failure before calling Dapr. Actual Table
            // and immutable Blob are persisted. No fake broker acknowledgment.
            int injected=0;
            var failing=Build((_,_)=>{injected++;throw new KnownBeforePublishException();});
            try
            {
                _=await failing.TryPublishAsync(intent.Source,intent.Post,TimeSpan.FromSeconds(15),token,Owns);
                throw new InvalidOperationException("Fixture expected known pre-publish failure.");
            }
            catch(KnownBeforePublishException){Require(injected==1);}
            var pending=await store.Publications().ReadAsync(intent.Source,intent.Post,token)
                ??throw new InvalidOperationException("Fixture pending publication missing.");
            var i=pending.Intent;
            Require(i.State==PublicationIntent.Publishing&&i.Attempts==1&&i.CapturedAt==intent.CapturedAt&&i.JobId==intent.JobId
                &&i.PayloadSha256==intent.PayloadSha256&&i.PayloadLength==intent.PayloadLength&&i.ClaimExpiresAt!=null);
            Require((await receiver.PeekMessagesAsync(1,0,token)).Count==0); // fixture queue only
            var due=i.ClaimExpiresAt!.Value>i.NextAttemptAt?i.ClaimExpiresAt.Value:i.NextAttemptAt;
            var wait=due-Clock.GetUtcNow();
            Require(wait<=TimeSpan.FromSeconds(16));
            if(wait>TimeSpan.Zero)await Task.Delay(wait+TimeSpan.FromMilliseconds(250),token);
            // New instances reopen the exact same source singleton and bytes.
            outbox=Build(publisher.PublishAsync);
            Require(await outbox.CaptureAsync(command,token)==i);
            var readback=await store.Publications().ReadAsync(intent.Source,intent.Post,token);
            Require(readback==pending&&(await store.Payloads().ReadAsync(i.PayloadSha256,i.PayloadLength,token)).AsSpan().SequenceEqual(payload));
            Console.WriteLine("PASS phase B: actual pending Table/immutable Blob reopened after simulated proven pre-Dapr failure; no broker send before restart.");
        }
        Require(await outbox.TryPublishAsync(intent.Source,intent.Post,TimeSpan.FromMinutes(2),token,Owns));
        var saved=await store.Publications().ReadAsync(intent.Source,intent.Post,token);
        Require(saved?.Intent.State==PublicationIntent.Acknowledged&&saved.Intent.JobId==command.JobId&&saved.ETag!="*"&&saved.Intent.Attempts==(demonstrateRestart?2:1));
    }
    private async Task<ServiceBusReceivedMessage> Receive(DispatchPostCommand command,int expected,CancellationToken token)
    {
        var msg=await receiver.ReceiveMessageAsync(TimeSpan.FromSeconds(15),token)
            ?? throw new InvalidOperationException("Fixture queue receive timed out.");
        var decoded=Decoder().DecodeCommand(Scope,msg.Body.ToMemory());
        Require(decoded!=null&&Owns(decoded)&&decoded.JobId==command.JobId&&msg.DeliveryCount==expected);
        return msg;
    }
    private int Count(DispatchPostCommand command)=>submits.GetValueOrDefault(command.JobId);

    internal async Task Run(CancellationToken token)
    {
        // Actual immutable Blob payload + conditional Table publication handoff,
        // actual native transient broker delivery. Provider result is scripted.
        var transient=NewCommand("transient");
        await Publish(transient,token,demonstrateRestart:true);
        var msg=await Receive(transient,1,token);
        var failed=await Coordinator().RunAsync(transient,token);
        Require(!failed.AllProviderAccepted&&Count(transient)==1&&(await State(transient,token)).Attempts==1);
        await receiver.AbandonMessageAsync(msg,cancellationToken:token);
        var next=await Receive(transient,2,token);
        Require(next.SequenceNumber==msg.SequenceNumber);
        Require((await Coordinator().RunAsync(transient,token)).AllProviderAccepted);
        var transientState=await State(transient,token);
        Require(transientState.State==TargetState.Complete&&transientState.Receipts.Single().Attempt==2&&Count(transient)==2);
        await receiver.CompleteMessageAsync(next,token);

        byte[] malformed=JsonSerializer.SerializeToUtf8Bytes(new { fixture=manifest.NamespaceName });
        await sender.SendMessageAsync(new ServiceBusMessage(malformed){MessageId="malformed-"+manifest.Nonce},token);
        var invalid=await receiver.ReceiveMessageAsync(TimeSpan.FromSeconds(15),token)
            ??throw new InvalidOperationException("Fixture malformed absent.");
        Require(invalid.Body.ToMemory().Span.SequenceEqual(malformed));
        await receiver.DeadLetterMessageAsync(invalid,"FixtureMalformed","Synthetic malformed fixture only",token);

        var exhausted=NewCommand("exhausted");
        await Publish(exhausted,token);
        long sequence=-1;
        for(int i=1;i<=3;i++)
        {
            var delivery=await Receive(exhausted,i,token);
            Require(sequence<0||sequence==delivery.SequenceNumber);sequence=delivery.SequenceNumber;
            var result=await Coordinator().RunAsync(exhausted,token);
            Require(!result.AllProviderAccepted&&Count(exhausted)==i&&(await State(exhausted,token)).Attempts==i);
            await receiver.AbandonMessageAsync(delivery,cancellationToken:token);
        }
        Require((await Coordinator().RunAsync(exhausted,token)).Targets.Single().Outcome==DurableDispatchOutcome.ActionRequired&&Count(exhausted)==3);

        DeadLetterPage page=new([],null);
        for(int i=0;i<20&&page.Items.Count!=2;i++)
        {
            page=await Inspection().InspectAsync(0,3,token);
            Require(page.Items.Count<=2);
            if(page.Items.Count!=2)await Task.Delay(500,token);
        }
        Require(page.Items.Count==2);
        var malformedEvidence=page.Items.Single(e=>e.Kind==DeadLetterKind.Malformed);
        Require(malformedEvidence.JobId==null&&malformedEvidence.BodySha256==Hash(malformed)&&malformedEvidence.SequenceNumber==invalid.SequenceNumber);
        approved=new(malformedEvidence,RepairAction.InspectMalformed,"fixture-only-inspection");
        Require((await Inspection().PreviewRepairAsync(approved,token)).FrozenJobId==null);
        var refuse=approved=new(malformedEvidence,RepairAction.ResumeExhausted,"fixture-only-refusal");
        await MustReject(()=>Inspection().PreviewRepairAsync(refuse,token));
        var evidence=page.Items.Single(e=>e.Kind==DeadLetterKind.DeliveryLimit);
        Require(evidence.JobId==exhausted.JobId&&evidence.SequenceNumber==sequence&&evidence.DeliveryCount==3);
        var original=(await inspector.PeekAsync(sequence,1,token)).Single();
        Require(original.MessageIdSha256==evidence.BrokerMessageIdSha256&&Hash(original.Body.Span)==evidence.BodySha256);
        var target=ExpectedPlan(exhausted).Targets.Single();
        var request=approved=new(evidence,RepairAction.ResumeExhausted,"fixture-only-explicit-repair",target.TargetKey);
        var preview=await Inspection().PreviewRepairAsync(request,token);
        Require(preview.ExecutionSnapshot!=null&&preview.FrozenJobId==exhausted.JobId&&preview.OwnershipSha256!=null);
        var repair=confirmed=new(Guid.NewGuid(),actorTenant,actorSubject,"fictional one-use repair",request,preview.OwnershipSha256!);
        // Real provider ETags: duplicate admission competes on the same create-only
        // ownership row; exact readback must converge on the same single grant.
        var grants=await Task.WhenAll(Admission().RecordAsync(repair,token),Admission().RecordAsync(repair,token));
        Require(grants[0]==grants[1]&&grants[0].GrantedAttempt==4&&grants[0].ETag!=null);
        var stored=await Admission().ReadRecordedAsync(evidence,repair.ExpectedOwnershipSha256,repair.RepairId,actorTenant,actorSubject,token);
        Require(stored==grants[0]);
        var other=confirmed=repair with { RepairId=Guid.NewGuid() };
        await MustReject(()=>Admission().RecordAsync(other,token));
        confirmed=repair;
        var grant=grants[0];
        var result2=await Task.WhenAll(Execute(grant,token),Execute(grant,token));
        Require(result2.Any(r=>r.OperationAccepted)&&Count(exhausted)==4);
        Require((await Execute(grant,token)).OperationAccepted&&Count(exhausted)==4);
        var completed=await State(exhausted,token);
        Require(completed.State==TargetState.Complete&&completed.Receipts.Single().Attempt==4&&completed.Receipts.Single().RepairId==repair.RepairId);
        await MustReject(()=>Admission().RecordAsync(repair,token));

        // Native re-peek the same exact physical records, never rewrite/requeue,
        // settle or remove a DLQ message. Actual app decoder accepted original bytes.
        var again=await Inspection().InspectAsync(0,3,token);
        Require(again.Items.SequenceEqual(page.Items));
        var rawAgain=(await inspector.PeekAsync(sequence,1,token)).Single();
        Require(rawAgain.SequenceNumber==original.SequenceNumber&&rawAgain.MessageIdSha256==original.MessageIdSha256&&rawAgain.Body.Span.SequenceEqual(original.Body.Span));
        Require((await receiver.PeekMessagesAsync(1,0,token)).Count==0);
        var publications=new HashSet<(string,string)>();
        var targetRows=new HashSet<(string,string)>();
        var payloadHashes=new HashSet<string>(StringComparer.Ordinal);
        foreach(var cmd in new[]{transient,exhausted})
        {
            var key=SourceObservation.Identity(cmd.Post.Source,cmd.Post.ProviderPostId);
            var saved=await store.Publications().ReadAsync(key.Source,key.Post,token)??throw new InvalidDataException("Fixture publication vanished.");
            Require(saved.Intent.State==PublicationIntent.Acknowledged&&saved.Intent.JobId==cmd.JobId);
            var data=await store.Payloads().ReadAsync(saved.Intent.PayloadSha256,saved.Intent.PayloadLength,token);
            Require(data.AsSpan().SequenceEqual(Bytes(cmd)));
            publications.Add((key.Source,key.Post));payloadHashes.Add(saved.Intent.PayloadSha256);
            targetRows.Add((cmd.JobId,DispatchTargetManifest.Row));targetRows.Add((cmd.JobId,ExpectedPlan(cmd).Targets.Single().TargetKey));
        }
        await store.RequireExactRetainedAsync(new()
        {
            [PublicationIntent.Table]=publications,[TargetDeliveryRecord.Table]=targetRows,
            [DeadLetterRepairIntent.Table]=[(grant.ScopeKey,grant.OwnershipKey)]
        },payloadHashes,token);
        foreach(var row in again.Items)
            Console.WriteLine(JsonSerializer.Serialize(new { row.SequenceNumber,row.BrokerMessageIdSha256,row.BodySha256,row.BodyLength,row.DeliveryCount,Kind=row.Kind.ToString() }));
        Console.WriteLine("PASS phase B: actual Blob/Table ETags, Dapr canonical original DLQ, conditional one-use repair; scripted transport only; DLQ preserved.");
    }
    private Task<DurableDispatchRepairResult> Execute(DeadLetterRepairIntent grant,CancellationToken token)=>
        Coordinator().RunRepairAsync(Scope,grant.OwnershipKey,Guid.ParseExact(grant.RepairId,"N"),actorTenant,actorSubject,token);
    private static async Task MustReject<T>(Func<Task<T>> f)
    {
        try{_=await f();}catch(InvalidOperationException){return;}
        throw new InvalidOperationException("Fixture unexpected admitted operation.");
    }
    public Task<VerifiedDispatchRoute> ResolveAsync(DispatchPostCommand command,CancellationToken token)
    {
        Require(Owns(command));
        return Task.FromResult(new VerifiedDispatchRoute(command.ConfigurationVersion,command.RouteId,command.Post.Source,
            [new(Account,Group,Binding,true)]));
    }
    public async Task<DispatchSubmissionResult> SubmitAsync(DispatchSubmissionRequest request,CancellationToken token)
    {
        Require(Owns(request.Command)&&request.OperationIndex==0&&Clock.GetUtcNow()<request.SubmitDeadline);
        var current=await State(request.Command,token);
        Require(current.State==TargetState.Claimed&&current.ClaimId==request.ClaimId&&current.Target.TargetKey==request.Target.TargetKey);
        int count=submits.AddOrUpdate(request.Command.JobId,1,(_,n)=>checked(n+1));
        Require(count==current.Attempts);
        bool accept=request.Command.Post.ProviderPostId switch
        {
            "transient"=>count==2,
            "exhausted"=>count==4,
            _=>throw new InvalidOperationException("Unknown fixture transport command.")
        };
        Require(count<=(request.Command.Post.ProviderPostId=="transient"?2:4));
        return accept?new(DispatchSubmissionOutcome.ProviderAccepted,Binding,Hash(System.Text.Encoding.UTF8.GetBytes("synthetic-provider-accepted:"+request.Command.JobId+":"+count))):new(DispatchSubmissionOutcome.ProvenBeforeSubmitFailure);
    }
    public Task<TargetHistoryEvidence> ReadAsync(TargetHistoryRequest request,CancellationToken token)=>throw new InvalidOperationException("Fixture provider history denied.");
    public async Task<DispatchAdmissionPermit?> TryGrantAsync(DispatchPostCommand command,StoredPublicationIntent publication,FrozenDispatchPlan plan,
        TargetDeliveryState target,string claimId,Guid? repairId,CancellationToken token)
    {
        Require(Owns(command,plan)&&publication.Intent.JobId==command.JobId&&target.Target.JobId==command.JobId);
        var actual=await State(command,token);
        if(actual.Version!=target.Version||actual.StoreETag!=target.StoreETag)return null;
        return new DispatchAdmissionPermit(command.JobId,target.Target.TargetKey,target.Version,target.StoreETag!,claimId,Clock.GetUtcNow().AddSeconds(20));
    }
    public Task<bool> AuthorizesAsync(DeadLetterRepairRequest request,CancellationToken token)=>Task.FromResult(approved==request);
    public Task<bool> AuthorizesAsync(ConfirmedDeadLetterRepair repair,CancellationToken token)=>Task.FromResult(confirmed==repair);
}
