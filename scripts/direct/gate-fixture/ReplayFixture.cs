using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Recovery;

internal sealed class ReplayFixture:IPublicationIntentStore,IPublicationPayloadStore,ITargetDeliveryStore,
        IReplayExecutionStore
    {
        internal EdgeRoutes Routes {get;}
        internal DispatchPostCommand Command {get;}
        internal StoredPublicationIntent Publication {get;}
        internal FrozenDispatchPlan Plan {get;}
        internal TargetDeliveryState Original {get;set;}
        internal ReplayExecutionState Replay {get;set;}
        internal DateTimeOffset Now {get;}

        private readonly byte[] payload;
        internal ReplayFixture(DateTimeOffset now)
        {
            Now=now;
            var source=new SourceIdentity(SourceKind.WhatsApp,"fixture-source");
            Routes=new("rev",[new DirectRoute(source,"route",["group"])]);
            Command=Routes.Route(new(source,"post",Now,Now,"replay fixture",[]));
            payload=JsonSerializer.SerializeToUtf8Bytes(Command,JsonSerializerOptions.Web);
            var ready=PublicationIntentTransitions.Create(Command,payload,Now);
            Publication=new(PublicationIntentTransitions.Acknowledge(PublicationIntentTransitions.Claim(ready,Now,TimeSpan.FromMinutes(2))!,Now),"publication-tag");
            Plan=TargetDeliveryLedger.FreezePlan(Command,Program.Scope.AccountAlias,[new string('a',64)]);
            var initial=TargetDeliveryLedger.Initial(Plan.Targets[0]);
            var claimed=TargetDeliveryLedger.Admit(initial,Now,"original").State;
            Original=TargetDeliveryLedger.Acknowledge(claimed,claimed.Version,"original",Now,new string('e',64)) with {StoreETag="original-tag"};
            var request=new ReplayRequest(Guid.NewGuid(),"TEST",Program.Scope.AccountAlias,Program.Actor,"fixture deliberate replay",
                Publication.Intent.Source,Publication.Intent.Post,Command.JobId,Original.Target.TargetKey,Publication.ETag,
                Plan.PlanSha256,Original.Target.SnapshotSha256,Original.Version,Original.StoreETag!,Original.Target.Operations.Length,"");
            request=request with {EvidenceSha256=ReplayLedger.Evidence(request)};
            Replay=ReplayLedger.Initial(request) with {StoreETag="replay-etag"};
        }
        public Task<StoredPublicationIntent?> ReadAsync(string source,string post,CancellationToken token)
            =>Task.FromResult<StoredPublicationIntent?>(source==Publication.Intent.Source&&post==Publication.Intent.Post?Publication:null);
        public Task<bool> TryCreateAsync(PublicationIntent state,CancellationToken token)=>throw new InvalidOperationException("No write");
        public Task<bool> TryReplaceAsync(string etag,PublicationIntent state,CancellationToken token)=>throw new InvalidOperationException("No write");
        public Task PutAsync(string hash,ReadOnlyMemory<byte> bytes,CancellationToken token)=>throw new InvalidOperationException("No write");
        public Task<byte[]> ReadAsync(string hash,int count,CancellationToken token)=>Task.FromResult(hash==Publication.Intent.PayloadSha256&&count==payload.Length?payload.ToArray():throw new InvalidDataException("fixture payload ownership"));
        public Task<FrozenDispatchPlan?> ReadPlanAsync(string job,CancellationToken token)=>Task.FromResult<FrozenDispatchPlan?>(job==Command.JobId?Plan:null);
        Task<TargetDeliveryState?> ITargetDeliveryStore.ReadAsync(string job,string target,CancellationToken token)=>Task.FromResult<TargetDeliveryState?>(job==Command.JobId&&target==Original.Target.TargetKey?Original:null);
        public Task<bool> TryCreatePlanAsync(FrozenDispatchPlan plan,CancellationToken token)=>throw new InvalidOperationException("No write");
        public Task<bool> TryCreateAsync(TargetDeliveryState state,CancellationToken token)=>throw new InvalidOperationException("No write");
        public Task<bool> TryReplaceAsync(TargetDeliveryState old,TargetDeliveryState next,CancellationToken token)=>throw new InvalidOperationException("No write");
        public Task<ReplayExecutionState?> ReadAsync(RecoveryScope scope,Guid id,CancellationToken token)=>Task.FromResult<ReplayExecutionState?>(scope==Program.Scope&&id==Replay.ReplayId?Replay:null);
        public Task<bool> TryCreateAsync(ReplayExecutionState state,CancellationToken token)=>throw new InvalidOperationException("No write");
        public Task<bool> TryReplaceAsync(ReplayExecutionState old,ReplayExecutionState state,CancellationToken token)=>throw new InvalidOperationException("No write");
    }
