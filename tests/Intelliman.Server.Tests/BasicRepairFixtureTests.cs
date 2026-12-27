using System.Net;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Azure.Storage.Blobs;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Direct;
using Intelliman.Core.Recovery;
using Intelliman.Server.Direct;
using Intelliman.Server.Recovery;
using Microsoft.Extensions.Logging.Abstractions;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.File;

namespace Intelliman.Server.Tests;

// Private IM-116 fixture: no host composition, no WAHA, no real SDK transport.
// Actual application stores/coordinator over synthetic Azure SDK HTTP responses.
[TestClass]
public sealed class BasicRepairFixtureTests
{
    private const string Nonce = "0123456789abcdef";
    private const string Queue = "im116-" + Nonce;
    private const string Container = Queue;
    private static readonly DeadLetterScope DefaultScope = new(DeploymentEnvironment.Test,"intelliman-sb-test",RelayQueue.Dispatch);
    private static readonly DateTimeOffset Now = new(2026,12,25,0,0,0,TimeSpan.Zero);
    private static readonly string Binding = new('a',64), Receipt = new('f',64);
    private static readonly CancellationToken Token = CancellationToken.None;
    private static string Hash(ReadOnlySpan<byte> bytes) => Convert.ToHexStringLower(SHA256.HashData(bytes));

    private static string PhysicalTable(string logical) => logical switch
    {
        PublicationIntent.Table => "Im116Pub" + Nonce,
        TargetDeliveryRecord.Table => "Im116Target" + Nonce,
        DeadLetterRepairIntent.Table => "Im116Repair" + Nonce,
        _ => throw new InvalidOperationException("Fixture table is not mapped.")
    };

    private sealed class Clock : TimeProvider { internal DateTimeOffset Current=Now; public override DateTimeOffset GetUtcNow() => Current; }

    private sealed class TableWire : HttpMessageHandler, IAzureTableClientFactory
    {
        private readonly Dictionary<(string,string,string),(JsonObject Row,string Tag)> rows = [];
        private readonly object gate = new();
        private readonly HashSet<string> tables = [PhysicalTable(PublicationIntent.Table),PhysicalTable(TargetDeliveryRecord.Table),PhysicalTable(DeadLetterRepairIntent.Table)];
        internal int RepairCreates, RepairConflicts, ConditionalConflicts, TargetChanges;
        internal bool LoseRepairCreate;
        internal int LostTargetWrites;
        internal TaskCompletionSource? RepairBarrier, TargetBarrier;
        private int repairArrivals,targetArrivals;
        private int revision;

        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,string table,string? partition=null,CancellationToken cancellationToken=default)
        {
            Assert.IsTrue(tables.Contains(table));
            return Task.FromResult(new TableServiceClient(new Uri("https://im116-table.fixture.invalid"),
                new TableSharedKeyCredential("fixture",Convert.ToBase64String(new byte[32])),
                new TableClientOptions { Transport = new HttpClientTransport(new HttpClient(this,false)), Retry={MaxRetries=0} }));
        }
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Assert.AreEqual("im116-table.fixture.invalid",request.RequestUri!.Host);
            string path=Uri.UnescapeDataString(request.RequestUri.AbsolutePath);
            var match=Regex.Match(path,@"^/([A-Za-z0-9]+)(?:\(PartitionKey='([^']+)',RowKey='([^']+)'\))?$");
            Assert.IsTrue(match.Success);
            string table=match.Groups[1].Value;
            Assert.IsTrue(tables.Contains(table),"Unexpected physical table.");
            bool repair=table==PhysicalTable(DeadLetterRepairIntent.Table), target=table==PhysicalTable(TargetDeliveryRecord.Table);
            JsonObject? body=request.Content==null?null:JsonNode.Parse(await request.Content.ReadAsStringAsync(token))!.AsObject();
            if(repair&&request.Method==HttpMethod.Post&&RepairBarrier is { } rb)
            {
                if(Interlocked.Increment(ref repairArrivals)==2) rb.TrySetResult();
                await rb.Task.WaitAsync(TimeSpan.FromSeconds(5),token);
            }
            if(target&&request.Method==HttpMethod.Put&&TargetBarrier is { } tb)
            {
                if(Interlocked.Increment(ref targetArrivals)==2) tb.TrySetResult();
                await tb.Task.WaitAsync(TimeSpan.FromSeconds(5),token);
            }
            lock(gate)
            {
                if(request.Method==HttpMethod.Post)
                {
                    Assert.IsFalse(match.Groups[2].Success);
                    var key=(table,body!["PartitionKey"]!.GetValue<string>(),body["RowKey"]!.GetValue<string>());
                    if(rows.ContainsKey(key)) { if(repair)RepairConflicts++;return Error(HttpStatusCode.Conflict,"EntityAlreadyExists"); }
                    rows[key]=(body,Tag());
                    if(repair) { RepairCreates++; if(LoseRepairCreate){LoseRepairCreate=false;throw new IOException("Synthetic committed repair response lost.");} }
                    return Success(rows[key].Tag);
                }
                Assert.IsTrue(match.Groups[2].Success);
                var rowKey=(table,match.Groups[2].Value,match.Groups[3].Value);
                if(!rows.TryGetValue(rowKey,out var existing))return Error(HttpStatusCode.NotFound,"ResourceNotFound");
                if(request.Method==HttpMethod.Get)
                {
                    var data=existing.Row.DeepClone().AsObject();
                    data["odata.etag"]=existing.Tag;data["Timestamp"]="2026-12-25T00:00:00Z";data["Timestamp@odata.type"]="Edm.DateTime";
                    var response=new HttpResponseMessage(HttpStatusCode.OK){Content=new StringContent(data.ToJsonString(),null,"application/json")};
                    response.Headers.TryAddWithoutValidation("ETag",existing.Tag);return response;
                }
                Assert.AreEqual(HttpMethod.Put,request.Method);
                Assert.IsFalse(repair,"Repair grant cannot be replaced.");
                Assert.IsTrue(request.Headers.TryGetValues("If-Match",out var tags));
                if(tags.Single()!=existing.Tag){ConditionalConflicts++;return Error(HttpStatusCode.PreconditionFailed,"UpdateConditionNotSatisfied");}
                rows[rowKey]=(body!,Tag());
                if(target){TargetChanges++;if(LostTargetWrites>0){LostTargetWrites--;throw new IOException("Synthetic committed target response lost.");}}
                return Success(rows[rowKey].Tag);
            }
        }
        private string Tag() => $"W/\"datetime'2026-12-25T00%3A00%3A{++revision:D2}.0000000Z'\"";
        private static HttpResponseMessage Success(string tag)
        {
            var response=new HttpResponseMessage(HttpStatusCode.NoContent);
            response.Headers.TryAddWithoutValidation("ETag",tag);return response;
        }
        private static HttpResponseMessage Error(HttpStatusCode status,string code)
        {
            var response=new HttpResponseMessage(status){Content=new StringContent("{\"odata.error\":{\"code\":\""+code+"\",\"message\":{\"lang\":\"en-US\",\"value\":\"synthetic\"}}}",null,"application/json")};
            response.Headers.TryAddWithoutValidation("x-ms-error-code",code);return response;
        }
    }

    // Fixture-only logical->physical mapping, read only. Actual Azure Blob SDK exercises
    // its HTTP path via fake transport; the application store verifies content address.
    private sealed class BlobWire(byte[] bytes) : HttpMessageHandler,IFileService
    {
        internal bool Corrupt;
        internal int Reads;
        public async Task<Stream?> GetAsync(string partition,string filename,bool createIfNotExist=true,CancellationToken cancellationToken=default)
        {
            if(partition!=MediaReference.Container||createIfNotExist||filename!="/publication/v1/"+Hash(bytes))
                throw new InvalidOperationException("Unexpected fixture Blob mapping.");
            var client=new BlobServiceClient(new Uri("https://im116-blob.fixture.invalid"),
                new BlobClientOptions{Transport=new HttpClientTransport(new HttpClient(this,false)),Retry={MaxRetries=0}});
            return (await client.GetBlobContainerClient(Container).GetBlobClient(filename.TrimStart('/'))
                .DownloadStreamingAsync(cancellationToken:cancellationToken)).Value.Content;
        }
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Assert.AreEqual("im116-blob.fixture.invalid",request.RequestUri!.Host);
            Assert.AreEqual(HttpMethod.Get,request.Method);
            Assert.AreEqual("/"+Container+"/publication/v1/"+Hash(bytes),request.RequestUri.AbsolutePath);
            Interlocked.Increment(ref Reads);
            var result=bytes.ToArray();if(Corrupt)result[0]^=1;
            var response=new HttpResponseMessage(HttpStatusCode.OK){Content=new ByteArrayContent(result)};
            response.Content.Headers.ContentLength=result.Length;
            response.Content.Headers.LastModified=Now;
            response.Headers.TryAddWithoutValidation("ETag","\"fixture\"");
            response.Headers.TryAddWithoutValidation("x-ms-blob-type","BlockBlob");
            return Task.FromResult(response);
        }
        public IAsyncEnumerable<string> GetPartitionsAsync(string? prefix=null,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
        public IAsyncEnumerable<string> ListAsync(string partition,string? prefix=null,bool createIfNotExist=true,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
        public Task PutAsync(string partition,string filename,Stream stream,bool replaceIfExist=false,IDictionary<string,string>? tags=null,bool createIfNotExist=true,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
        public Task TagAsync(string partition,string filename,IDictionary<string,string> tags,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
        public Task DeleteAsync(string partition,IEnumerable<string> filename,bool ignoreIfNotExist=true,bool createIfNotExist=true,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
    }

    private sealed class Fixture : IDisposable, IDeadLetterPeekTransport,IDeadLetterReceiptVerifier,IConfirmedDeadLetterRepairVerifier,
        IDispatchBindingResolver,IDurableDispatchTransport,ITargetHistory,IDispatchAdmissionGate
    {
        internal readonly TableWire Wire=new();
        internal readonly BlobWire Blob;
        internal readonly DispatchPostCommand Command;
        internal readonly byte[] Bytes;
        internal readonly FrozenDispatchPlan Plan;
        internal readonly byte[] Envelope;
        internal readonly Clock Clock=new();
        internal readonly Guid Tenant=Guid.NewGuid(), Subject=Guid.NewGuid();
        internal DeadLetterRepairRequest? ApprovedPreview;
        internal ConfirmedDeadLetterRepair? ApprovedRepair;
        internal int Submissions,Peeks;
        internal bool Unknown,RefuseOrdinary;
        internal CancellationTokenSource? CancelDuringSubmit;
        private readonly DeadLetterScope Scope;
        internal IDeadLetterPeekTransport? Broker;
        internal TaskCompletionSource? GateBarrier;
        private int gateArrivals;
        // Logical product decoder remains unchanged. Unlike Phase A real wire, these
        // synthetic envelopes deliberately use the contract topic, not fixture physical topic.
        internal Fixture(DeadLetterScope? scope = null)
        {
            Scope = scope ?? DefaultScope;
            Command=DispatchPostCommand.Create("fixture-route","fixture-rev",
                new(new(SourceKind.FacebookPage,"fictional-source"),"fixture-post",Now,Now,"synthetic",[]),[new("fictional-target","fixture-account")]);
            Bytes=JsonSerializer.SerializeToUtf8Bytes(Command,JsonSerializerOptions.Web);
            Blob=new(Bytes);
            Plan=TargetDeliveryLedger.FreezePlan(Command,"fixture-account",[Binding]);
            Envelope=Wrap(Scope.QueueName);
        }
        internal byte[] Wrap(string topic)=>JsonSerializer.SerializeToUtf8Bytes(new {specversion="1.0",type="com.dapr.event.sent",id="fictional-event",
            source=Queue,pubsubname="im116-fixture-bus",topic,datacontenttype="application/json",data=Command},JsonSerializerOptions.Web);
        private CloudTableRepository<T> Repo<T>(string logical) where T:class,new()=>new(Wire,NullLogger<CloudTableRepository<T>>.Instance){TableName=PhysicalTable(logical)};
        internal TablePublicationIntentStore Publications()=>new(Repo<PublicationIntent>(PublicationIntent.Table));
        internal TableTargetDeliveryStore Targets()=>new(Repo<DispatchTargetManifest>(TargetDeliveryRecord.Table),Repo<TargetDeliveryRecord>(TargetDeliveryRecord.Table));
        internal TableDeadLetterRepairIntentStore Intents()=>new(Repo<DeadLetterRepairIntent>(DeadLetterRepairIntent.Table));
        internal BlobPublicationPayloadStore Payloads()=>new(Blob);
        internal DeadLetterInspection Inspection()
        {
            var decoder=new DaprDispatchDeadLetterDecoder(Queue,"im116-fixture-bus");
            return new(Scope,Broker ?? this,decoder,new DurableDeadLetterRecoveryState(Scope,decoder,Publications(),Payloads(),Targets(),
                (command,plan)=>command.JobId==Command.JobId&&plan.PlanSha256==Plan.PlanSha256,Clock),this);
        }
        internal DeadLetterRepairAdmission Admission()=>new(Inspection(),this,Intents(),Clock);
        internal DurableDispatchCoordinator Coordinator()=>new(Publications(),Payloads(),Targets(),this,this,this,Clock,this,Intents(),repairAuthority:new(Scope,Tenant,Subject));
        internal async Task Seed(bool exhaust=true)
        {
            var ready=PublicationIntentTransitions.Create(Command,Bytes,Now);
            Assert.IsTrue(await Publications().TryCreateAsync(ready,Token));
            var stored=(await Publications().ReadAsync(ready.Source,ready.Post,Token))!;
            Assert.IsTrue(await Publications().TryReplaceAsync(stored.ETag,PublicationIntentTransitions.Claim(ready,Now,TimeSpan.FromMinutes(1))!,Token));
            Assert.IsTrue(await Targets().TryCreatePlanAsync(Plan,Token));
            Assert.IsTrue(await Targets().TryCreateAsync(TargetDeliveryLedger.Initial(Plan.Targets.Single()),Token));
            for(int i=0;exhaust&&i<3;i++)
            {
                var state=await State();
                var claim=TargetDeliveryLedger.Admit(state,Now,Guid.NewGuid().ToString("N")).State;
                Assert.IsTrue(await Targets().TryReplaceAsync(state,claim,Token));
                var saved=await State();
                Assert.IsTrue(await Targets().TryReplaceAsync(saved,TargetDeliveryLedger.RefuseBeforeSubmit(saved,saved.Version,saved.ClaimId!,Now),Token));
            }
        }
        internal async Task<TargetDeliveryState> State()=>(await Targets().ReadAsync(Plan.JobId,Plan.Targets.Single().TargetKey,Token))!;
        internal async Task<ConfirmedDeadLetterRepair> Approve()
        {
            var page = Broker is IDeadLetterEvidenceTransport
                ? await Inspection().InspectAsync(null, 1, Token)
                : await Inspection().InspectAsync(0, 1, Token);
            var evidence = page.Items.Single();
            Assert.AreEqual(Hash(Envelope),evidence.BodySha256);
            var request=ApprovedPreview=new(evidence,RepairAction.ResumeExhausted,"fixture-authorized",Plan.Targets.Single().TargetKey);
            var preview=await Inspection().PreviewRepairAsync(request,Token);
            return ApprovedRepair=new(Guid.NewGuid(),Tenant,Subject,"fictional repair",request,preview.OwnershipSha256!);
        }
        internal Task<DurableDispatchRepairResult> Execute(DeadLetterRepairIntent grant, CancellationToken token = default)
            => Coordinator().RunRepairAsync(Scope, grant.OwnershipKey, Guid.ParseExact(grant.RepairId, "N"), Tenant, Subject, token);
        public Task<IReadOnlyList<PeekedDeadLetter>> PeekAsync(DeadLetterScope scope,long sequence,int count,CancellationToken token)
        {
            Assert.AreEqual(Scope,scope);Interlocked.Increment(ref Peeks);
            return Task.FromResult<IReadOnlyList<PeekedDeadLetter>>(sequence<=20?[new(20,Envelope,"MaxDeliveryCountExceeded",3,new string('e',64))]:[]);
        }
        public Task<bool> AuthorizesAsync(DeadLetterRepairRequest r,CancellationToken token)=>Task.FromResult(ApprovedPreview==r);
        public Task<bool> AuthorizesAsync(ConfirmedDeadLetterRepair r,CancellationToken token)=>Task.FromResult(ApprovedRepair==r);
        public Task<VerifiedDispatchRoute> ResolveAsync(DispatchPostCommand command,CancellationToken token)=>Task.FromResult(
            new VerifiedDispatchRoute(Command.ConfigurationVersion,Command.RouteId,Command.Post.Source,[new("fixture-account","fictional-target",Binding,true)]));
        public async Task<DispatchSubmissionResult> SubmitAsync(DispatchSubmissionRequest request,CancellationToken token)
        {
            var state=await State();Assert.AreEqual(state.ClaimId,request.ClaimId);
            Assert.AreEqual(0,request.OperationIndex);
            Interlocked.Increment(ref Submissions);
            if(RefuseOrdinary){Assert.IsTrue(state.Attempts is >=1 and <=3);return new(DispatchSubmissionOutcome.ProvenBeforeSubmitFailure);}
            Assert.AreEqual(4,state.Attempts);
            if (CancelDuringSubmit != null)
            {
                Wire.LostTargetWrites = 1;
                CancelDuringSubmit.Cancel();
                token.ThrowIfCancellationRequested();
            }
            return Unknown?new(DispatchSubmissionOutcome.Unknown):new(DispatchSubmissionOutcome.ProviderAccepted,Binding,Receipt);
        }
        public Task<TargetHistoryEvidence> ReadAsync(TargetHistoryRequest request,CancellationToken token)=>throw new AssertFailedException("No history/provider call expected.");
        public async Task<DispatchAdmissionPermit?> TryGrantAsync(DispatchPostCommand command,StoredPublicationIntent publication,FrozenDispatchPlan plan,TargetDeliveryState target,string claimId,Guid? repairId,CancellationToken token)
        {
            if(GateBarrier is { } b){if(Interlocked.Increment(ref gateArrivals)==2)b.TrySetResult();await b.Task.WaitAsync(TimeSpan.FromSeconds(5),token);}
            return new(target.Target.JobId,target.Target.TargetKey,target.Version,target.StoreETag!,claimId,Clock.Current.AddSeconds(20));
        }
        public void Dispose(){Blob.Dispose();Wire.Dispose();}
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test, "fixture-qa")]
    [DataRow(DeploymentEnvironment.Prod, "fixture-live")]
    public async Task CancelledOpaqueRepairPreservesUncertainResultAfterLostCommit(DeploymentEnvironment environment, string alias)
    {
        var scope = new DeadLetterScope(environment, alias, RelayQueue.Dispatch);
        using var f = new Fixture(scope);
        var broker = new DeadLetterAdapterTests.OpaqueFixture(f.Envelope, "MaxDeliveryCountExceeded")
        {
            FullyQualifiedNamespace = alias + ".servicebus.windows.net"
        };
        f.Broker = new ServiceBusDeadLetterTransport(scope, broker.FullyQualifiedNamespace, broker, broker, broker.Legacy);
        await f.Seed();
        var approval = await f.Approve();
        var evidence = approval.Request.Evidence;
        Assert.AreEqual(-1L, evidence.SequenceNumber);
        Assert.IsNotNull(evidence.EvidenceReference);
        broker.WrongReference = true;
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => f.Admission().RecordAsync(approval, Token));
        Assert.AreEqual(0, f.Wire.RepairCreates);
        broker.WrongReference = false;
        var grant = await f.Admission().RecordAsync(approval, Token);
        Assert.AreEqual(DeadLetterRepairAdmission.ScopeKey(scope), grant.ScopeKey);
        Assert.AreEqual(evidence.EvidenceReference, grant.EvidenceReference);
        Assert.AreEqual(20L, grant.SequenceNumber);
        int reads = broker.ReferenceCalls + broker.ExactCalls + broker.NativeCalls;

        using var cancellation = new CancellationTokenSource();
        f.CancelDuringSubmit = cancellation;
        var result = await f.Execute(grant, cancellation.Token);
        Assert.IsTrue(cancellation.IsCancellationRequested);
        Assert.IsTrue(result.GrantConsumed);
        Assert.IsFalse(result.OperationAccepted);
        Assert.AreEqual(DurableDispatchOutcome.Uncertain, result.Outcome);
        Assert.AreEqual(0, f.Wire.LostTargetWrites);
        var saved = await f.State();
        Assert.AreEqual(TargetState.Uncertain, saved.State);
        Assert.AreEqual(approval.RepairId, saved.LastRepairClaim!.RepairId);
        Assert.AreEqual(4, saved.Attempts);
        Assert.HasCount(0, saved.Receipts);

        // Independently reopen the stores and coordinator after the caller
        // disappeared. Only readback is allowed for this spent grant.
        f.CancelDuringSubmit = null;
        var recorded = await f.Admission().ReadRecordedAsync(evidence, approval.ExpectedOwnershipSha256,
            approval.RepairId, f.Tenant, f.Subject, Token);
        Assert.AreEqual(grant, recorded);
        Assert.AreEqual(result, await f.Execute(recorded!));
        Assert.AreEqual(saved.StoreETag, (await f.State()).StoreETag);
        Assert.AreEqual(1, f.Wire.RepairCreates);
        Assert.AreEqual(1, f.Submissions);
        Assert.AreEqual(reads, broker.ReferenceCalls + broker.ExactCalls + broker.NativeCalls);
        Assert.AreEqual(evidence, (await f.Inspection().InspectAsync(null, 1, Token)).Items.Single());
    }

    [TestMethod]
    public async Task ConcurrentRepairAdmissionAndExecutionLoseCommittedSdkResponsesButPreserveOriginalAndSubmitOnce()
    {
        using var f=new Fixture();
        await f.Seed();
        var repair=await f.Approve();
        f.Wire.RepairBarrier=new(TaskCreationOptions.RunContinuationsAsynchronously);
        f.Wire.LoseRepairCreate=true;
        var grants=await Task.WhenAll(f.Admission().RecordAsync(repair,Token),f.Admission().RecordAsync(repair,Token));
        Assert.AreEqual(grants[0],grants[1]);Assert.AreEqual(1,f.Wire.RepairCreates);Assert.AreEqual(1,f.Wire.RepairConflicts);
        Assert.IsNotNull(grants[0].ETag);
        var found=await f.Admission().ReadRecordedAsync(repair.Request.Evidence,repair.ExpectedOwnershipSha256,repair.RepairId,f.Tenant,f.Subject,Token);
        Assert.AreEqual(grants[0],found);
        Assert.IsNull(await f.Admission().ReadRecordedAsync(repair.Request.Evidence,repair.ExpectedOwnershipSha256,repair.RepairId,f.Tenant,Guid.NewGuid(),Token));
        f.GateBarrier=new(TaskCreationOptions.RunContinuationsAsynchronously);
        f.Wire.TargetBarrier=new(TaskCreationOptions.RunContinuationsAsynchronously);
        f.Wire.LostTargetWrites=2;
        var results=await Task.WhenAll(f.Execute(grants[0]),f.Execute(grants[1]));
        Assert.IsTrue(results.Any(x=>x.OperationAccepted));Assert.AreEqual(1,f.Submissions);
        Assert.IsTrue(f.Wire.ConditionalConflicts>=1);
        Assert.IsTrue((await f.Execute(grants[0])).OperationAccepted);
        Assert.AreEqual(1,f.Submissions);
        var final=await f.State();Assert.AreEqual(TargetState.Complete,final.State);
        Assert.AreEqual(4,final.Receipts.Single().Attempt);
        Assert.AreEqual(repair.RepairId,final.Receipts.Single().RepairId);
        var original=(await f.Inspection().InspectAsync(20,1,Token)).Items.Single();
        Assert.AreEqual(repair.Request.Evidence,original);
        Assert.IsTrue(f.Blob.Reads>0);
    }

    [TestMethod]
    public async Task StaleOwnershipAndCorruptBlobRefuseAdmissionAndUnknownCannotRepeatGrant()
    {
        using var f=new Fixture();await f.Seed();
        var repair=await f.Approve();
        f.Blob.Corrupt=true;
        await Assert.ThrowsExactlyAsync<InvalidDataException>(()=>f.Admission().RecordAsync(repair,Token));
        Assert.AreEqual(0,f.Wire.RepairCreates);f.Blob.Corrupt=false;
        var grant=await f.Admission().RecordAsync(repair,Token);
        f.Unknown=true;
        var result=await f.Execute(grant);
        Assert.AreEqual(DurableDispatchOutcome.Uncertain,result.Outcome);Assert.IsTrue(result.GrantConsumed);
        Assert.AreEqual(1,f.Submissions);
        Assert.AreEqual(DurableDispatchOutcome.Uncertain,(await f.Execute(grant)).Outcome);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Admission().RecordAsync(repair,Token));
        Assert.AreEqual(1,f.Submissions);Assert.AreEqual(1,f.Wire.RepairCreates);
        Assert.AreEqual(repair.Request.Evidence,(await f.Inspection().InspectAsync(20,1,Token)).Items.Single());
    }

    [TestMethod]
    public async Task DifferentRepairIdCannotReplaceGrantAndStaleSdkETagRefusesBeforeAnySubmission()
    {
        using var f=new Fixture();await f.Seed();
        var repair=await f.Approve();
        var grant=await f.Admission().RecordAsync(repair,Token);
        var other=f.ApprovedRepair=repair with {RepairId=Guid.NewGuid()};
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Admission().RecordAsync(other,Token));
        Assert.AreEqual(1,f.Wire.RepairCreates);
        f.ApprovedRepair=repair;
        var old=await f.State();
        var competing=TargetDeliveryLedger.AdmitRepair(old,Now,"fictional-competitor",new(Guid.NewGuid(),new string('c',64),old.Index,4,old.Version));
        Assert.IsTrue(await f.Targets().TryReplaceAsync(old,competing,Token));
        var current=await f.State();Assert.AreNotEqual(old.StoreETag,current.StoreETag);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Execute(grant));
        Assert.AreEqual(0,f.Submissions);
        var unchanged=await f.State();Assert.AreEqual(current.StoreETag,unchanged.StoreETag);Assert.AreEqual(current.ClaimId,unchanged.ClaimId);Assert.AreEqual(current.Version,unchanged.Version);
        Assert.AreEqual(repair.Request.Evidence,(await f.Inspection().InspectAsync(20,1,Token)).Items.Single());
    }

    [TestMethod]
    public async Task OrdinaryCoordinatorPersistsThreeFailuresAndNeedsExplicitGrantForFourthAttempt()
    {
        using var f=new Fixture();await f.Seed(exhaust:false);f.RefuseOrdinary=true;
        for(int i=0;i<3;i++)
        {
            var result=await f.Coordinator().RunAsync(f.Command,Token);
            Assert.IsFalse(result.AllProviderAccepted);
            var stored=await f.State();
            Assert.AreEqual(i+1,stored.Attempts);
            if(stored.RetryNotBefore.HasValue)f.Clock.Current=stored.RetryNotBefore.Value;
        }
        Assert.AreEqual(DurableDispatchOutcome.ActionRequired,(await f.Coordinator().RunAsync(f.Command,Token)).Targets.Single().Outcome);
        Assert.AreEqual(3,f.Submissions);
        var repair=await f.Approve();
        var grant=await f.Admission().RecordAsync(repair,Token);
        Assert.AreEqual(4,grant.GrantedAttempt);
        f.RefuseOrdinary=false;
        Assert.IsTrue((await f.Execute(grant)).OperationAccepted);
        Assert.AreEqual(4,f.Submissions);
        Assert.AreEqual(repair.RepairId,(await f.State()).Receipts.Single().RepairId);
        Assert.AreEqual(repair.Request.Evidence,(await f.Inspection().InspectAsync(20,1,Token)).Items.Single());
    }

    [TestMethod]
    public void PhysicalTopicAndUnmappedTableAreNotAcceptedByReleaseMapping()
    {
        using var f=new Fixture();
        var decoder=new DaprDispatchDeadLetterDecoder(Queue,"im116-fixture-bus");
        Assert.AreEqual(f.Command.JobId,decoder.DecodeJobId(DefaultScope,f.Envelope));
        Assert.IsNull(decoder.DecodeJobId(DefaultScope,f.Wrap(Queue)));
        Assert.ThrowsExactly<InvalidOperationException>(()=>PhysicalTable("SourceObservations"));
        Assert.AreNotEqual(PublicationIntent.Table,PhysicalTable(PublicationIntent.Table));
    }
}
