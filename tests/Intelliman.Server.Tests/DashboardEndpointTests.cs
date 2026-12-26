using System.Collections.Immutable;
using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Nodes;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Preprocessing;
using Intelliman.Core.Preprocessing;
using Intelliman.Server.Preprocessing;
using Intelliman.Core.Dashboard;
using Intelliman.Core.Direct;
using Intelliman.Core.Hosting;
using Intelliman.Core.Recovery;
using Intelliman.Server.Dashboard;
using Intelliman.Server.Direct;
using Intelliman.Server.Recovery;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging.Abstractions;
using Niobium;
using Niobium.Database.StorageTable;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class DashboardEndpointTests
{
    private static readonly DateTimeOffset Now=new(2026,12,25,0,0,0,TimeSpan.Zero);
    private static readonly RecoveryActor Actor=new(Guid.NewGuid(),Guid.NewGuid());
    private static readonly string Key=new('a',64);
    private static readonly SourceIdentity Source=new(SourceKind.WhatsApp,"source");
    private static readonly SourceIdentity Page=new(SourceKind.FacebookPage,"page");
    private static readonly RecoveryScope Sender=new("TEST",RecoveryRole.Sender,"sender",[Actor],["1-source","2-page"]);
    private static readonly RecoveryScope Reader=new("TEST",RecoveryRole.Reader,"reader",[Actor],["1-source"]);
    private static readonly DestinationReference[] Destinations=[new("one","sender"),new("two","sender")];
    private static readonly DirectRoute[] Routes=[DirectRoute.ForReferences(Source,"route",Destinations),DirectRoute.ForReferences(Page,"page-route",Destinations)];
    private static readonly SenderDestinations SenderGroups=new("sender",[KeyValuePair.Create("one","123@g.us"),KeyValuePair.Create("two","456@g.us")]);
    private sealed class Clock : TimeProvider { public override DateTimeOffset GetUtcNow()=>Now; }

    private sealed class Fixture : IPublicationIntentStore,IPublicationPayloadStore,ITargetDeliveryStore,IRewriteResults
    {
        internal readonly Dictionary<(string,string),StoredPublicationIntent> Publications=[];
        internal readonly Dictionary<string,byte[]> Blobs=[];
        internal readonly Dictionary<string,FrozenDispatchPlan> Plans=[];
        internal readonly Dictionary<(string,string),TargetDeliveryState> States=[];
        internal readonly Dictionary<string,DispatchPostCommand> Commands=[];
        internal readonly Dictionary<(string,string),PublicationIntent> Inputs=[];
        internal readonly Dictionary<string,SavedRewrite> Rewrites=[];
        internal int PayloadReads;
        public Task<SavedRewrite?> ReadAsync(string job,CancellationToken token)=>Task.FromResult(Rewrites.GetValueOrDefault(job));
        public Task<bool> TryCreateAsync(string job,SavedRewrite rewrite,CancellationToken token)=>Task.FromResult(Rewrites.TryAdd(job,rewrite));
        private sealed class SameText : IStructuredPostRewriter
        {
            public Task<RewriteText?> RewriteAsync(RelayPost source,RewriteProfile profile,CancellationToken token)
                =>Task.FromResult<RewriteText?>(new(source.Text));
        }
        internal async Task<DispatchPostCommand> AddInput(string id,int state,bool joined=false,string revision="rev",bool conflicting=false)
        {
            var command=joined ? Commands[id] : DispatchPostCommand.Create("route",revision,
                new(Source,id,Now.AddMinutes(-5),Now.AddMinutes(-4),"raw secret fixture text",[]),Destinations);
            var input=new PreprocessPostCommand(1,command,"profile","v1");
            byte[] bytes=PreprocessSourceOutbox.Encode(input);
            var key=SourceObservation.Identity(command.Post.Source,command.Post.ProviderPostId);
            var entry=new PublicationIntent{Source=key.Source,Post=key.Post,JobId=command.JobId,
                PayloadLength=bytes.Length,PayloadSha256=Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(bytes)),
                SchemaVersion=PublicationIntent.CurrentSchema,State=PublicationIntent.Ready,Version=1,
                CapturedAt=Now.AddMinutes(-3),NextAttemptAt=Now.AddMinutes(-3)};
            if(state!=PublicationIntent.Ready)
            {
                entry=PublicationIntentTransitions.Claim(entry,Now.AddSeconds(-10),TimeSpan.FromMinutes(1))!;
                if(state==PublicationIntent.ActionRequired) entry=PublicationIntentTransitions.RequireAction(entry,Now,PublicationIntent.InvalidPayload);
                if(state==PublicationIntent.Acknowledged) entry=PublicationIntentTransitions.Acknowledge(entry,Now);
            }
            Inputs.Add((key.Source,key.Post),entry);Blobs.Add(entry.PayloadSha256,bytes);
            if(joined&&!conflicting)
                await new VersionedRewrite(new SameText(),this).PrepareAsync(input,new RewriteProfile("profile","v1","fixture",1024,[]),default);
            return command;
        }
        public Fixture()
        {
            Add("pending",Source,"route",null);
            Add("publication-blocked",Source,"route",null);
            Add("exhausted",Source,"route",TargetState.Ready);
            Add("uncertain",Source,"route",TargetState.Uncertain);
            Add("accepted",Source,"route",TargetState.Complete);
            Add("missing",Source,"route",TargetState.Claimed);
            Add("other-route",Source,"other",TargetState.Complete);
            Add("page",Page,"page-route",null);
        }
        private void Add(string id,SourceIdentity source,string route,TargetState? status)
        {
            var command=DispatchPostCommand.Create(route,"rev",new(source,id,Now.AddMinutes(-5),Now.AddMinutes(-4),"private fixture body",[]),Destinations);
            byte[] payload=JsonSerializer.SerializeToUtf8Bytes(command,JsonSerializerOptions.Web);
            var publication=PublicationIntentTransitions.Create(command,payload,Now.AddMinutes(-3));
            if(id=="publication-blocked") publication=PublicationIntentTransitions.RequireAction(
                PublicationIntentTransitions.Claim(publication,Now.AddMinutes(-2),TimeSpan.FromMinutes(1))!,Now,PublicationIntent.RouteChanged);
            Publications[(publication.Source,publication.Post)]=new(publication,"fixture-publication-etag");
            Blobs[publication.PayloadSha256]=payload;Commands[id]=command;
            if(status==null)return;
            var plan=TargetDeliveryLedger.FreezePlan(command,"sender",[new string('b',64),new string('c',64)]);
            Plans[command.JobId]=plan;
            foreach(var target in plan.Targets)
            {
                var state=TargetDeliveryLedger.Initial(target) with {StoreETag="initial"};
                if(status==TargetState.Claimed && target.GroupAlias=="two") continue; // missing actual row
                if(status==TargetState.Ready)
                    for(int i=0;i<3;i++)
                    {
                        var claim=TargetDeliveryLedger.Admit(state,Now,"claim-"+i).State;
                        state=TargetDeliveryLedger.RefuseBeforeSubmit(claim,claim.Version,claim.ClaimId!,Now);
                    }
                if(status==TargetState.Uncertain)
                {
                    var claim=TargetDeliveryLedger.Admit(state,Now,"claim").State;
                    state=TargetDeliveryLedger.MarkUncertain(claim,claim.Version,"claim",Now);
                }
                if(status==TargetState.Complete)
                {
                    var claim=TargetDeliveryLedger.Admit(state,Now,"claim").State;
                    state=TargetDeliveryLedger.Acknowledge(claim,claim.Version,"claim",Now,new string('e',64));
                }
                States[(command.JobId,target.TargetKey)]=state with {StoreETag="fixture-target-etag"};
            }
        }
        public Task<StoredPublicationIntent?> ReadAsync(string source,string post,CancellationToken token)=>Task.FromResult(Publications.GetValueOrDefault((source,post)));
        public Task<bool> TryCreateAsync(PublicationIntent value,CancellationToken token)=>throw new AssertFailedException("Read only");
        public Task<bool> TryReplaceAsync(string etag,PublicationIntent value,CancellationToken token)=>throw new AssertFailedException("Read only");
        public Task PutAsync(string sha,ReadOnlyMemory<byte> bytes,CancellationToken token)=>throw new AssertFailedException("Read only");
        public Task<byte[]> ReadAsync(string sha,int size,CancellationToken token){PayloadReads++;return Task.FromResult(Blobs[sha]);}
        public Task<FrozenDispatchPlan?> ReadPlanAsync(string job,CancellationToken token)=>Task.FromResult(Plans.GetValueOrDefault(job));
        public Task<bool> TryCreatePlanAsync(FrozenDispatchPlan plan,CancellationToken token)=>throw new AssertFailedException("Read only");
        Task<TargetDeliveryState?> ITargetDeliveryStore.ReadAsync(string job,string key,CancellationToken token)=>Task.FromResult(States.GetValueOrDefault((job,key)));
        public Task<bool> TryCreateAsync(TargetDeliveryState value,CancellationToken token)=>throw new AssertFailedException("Read only");
        public Task<bool> TryReplaceAsync(TargetDeliveryState old,TargetDeliveryState value,CancellationToken token)=>throw new AssertFailedException("Read only");
    }

    private sealed class Wire(Fixture fixture,string environment="TEST") : HttpMessageHandler,IAzureTableClientFactory
    {
        internal bool PartialSource,ForeignPublication,PartialPublication,WrongInputJob,PartialInput;
        internal int Reads,SourcePages,PublicationPages,InputPages;
        internal List<string> Filters=[];
        internal List<string> MonitorPartitions=[];
        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,string table,string? partition=null,CancellationToken cancellationToken=default)
        {
            Assert.IsTrue(permissions.SequenceEqual([DatabasePermissions.Query]));
            return Task.FromResult(new TableServiceClient(new Uri("https://dashboard.fixture.invalid"),new TableSharedKeyCredential("fixture",Convert.ToBase64String(new byte[32])),
                new TableClientOptions{Transport=new HttpClientTransport(new HttpClient(this,false)),Retry={MaxRetries=0}}));
        }
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Reads++;
            Assert.AreEqual(HttpMethod.Get,request.Method);
            Assert.AreEqual("dashboard.fixture.invalid",request.RequestUri!.Host);
            string path=Uri.UnescapeDataString(request.RequestUri.AbsolutePath),query=Uri.UnescapeDataString(request.RequestUri.Query);
            string partition=query.Contains("PartitionKey eq '2-page'",StringComparison.Ordinal)?"2-page":"1-source";
            if(path.StartsWith("/"+SourceObservation.Table,StringComparison.Ordinal))
            {
                SourcePages++;Filters.Add(query);
                Assert.IsTrue(query.Contains("PartitionKey eq '"+partition+"'",StringComparison.Ordinal),query);
                Assert.IsTrue(query.Contains("$top=25",StringComparison.Ordinal),query);
                var rows=new JsonArray(Row(partition,new string('a',64),Now.AddMinutes(-10),false),
                    Row(partition,new string(SourcePages%2==0?'c':'b',64),Now.AddMinutes(-3),true));
                if(PartialSource)
                {
                    // Each page is unique; continuation remains after second page.
                    rows=new JsonArray(Row(partition,new string(SourcePages%2==0?'d':'c',64),Now.AddMinutes(-3),true));
                    var response=List(rows);response.Headers.TryAddWithoutValidation("x-ms-continuation-NextPartitionKey",partition);
                    response.Headers.TryAddWithoutValidation("x-ms-continuation-NextRowKey","continuation-"+SourcePages);
                    return Task.FromResult(response);
                }
                return Task.FromResult(List(rows));
            }
            if(path.StartsWith("/"+PreprocessInputRecord.Table,StringComparison.Ordinal))
            {
                if(path.Contains("RowKey=",StringComparison.Ordinal))
                {
                    var input=fixture.Inputs.Values.SingleOrDefault(i=>path.Contains("PartitionKey='"+i.Source+"',RowKey='"+i.Post+"'",StringComparison.Ordinal));
                    if(input==null) return Task.FromResult(new HttpResponseMessage(HttpStatusCode.NotFound));
                    return Task.FromResult(Entity(new JsonObject{["PartitionKey"]=input.Source,["RowKey"]=input.Post,
                        ["JobId"]=WrongInputJob?new string('f',64):input.JobId,["SchemaVersion"]=1,["State"]=input.State,
                        ["IntentJson"]=JsonSerializer.Serialize(input,JsonSerializerOptions.Web)}));
                }
                InputPages++; Filters.Add(query);
                Assert.IsTrue(query.Contains("PartitionKey eq '"+partition+"'",StringComparison.Ordinal),query);
                var rows=new JsonArray();
                foreach(var input in fixture.Inputs.Values.Where(x=>x.Source==partition))
                {
                    if(query.Contains("JobId eq '",StringComparison.Ordinal)&&!query.Contains(input.JobId,StringComparison.Ordinal)) continue;
                    rows.Add(new JsonObject{["PartitionKey"]=input.Source,["RowKey"]=input.Post,["JobId"]=input.JobId});
                }
                if(PartialInput && rows.Count>0)
                {
                    var subset=new JsonArray(rows[(InputPages-1)%rows.Count]!.DeepClone());
                    var response=List(subset);response.Headers.TryAddWithoutValidation("x-ms-continuation-NextPartitionKey",partition);
                    response.Headers.TryAddWithoutValidation("x-ms-continuation-NextRowKey","preprocess-continuation-"+InputPages);
                    return Task.FromResult(response);
                }
                return Task.FromResult(List(rows));
            }
            if(path.StartsWith("/"+PublicationIntent.Table,StringComparison.Ordinal))
            {
                PublicationPages++;Filters.Add(query);
                Assert.IsTrue(query.Contains("PartitionKey eq '"+partition+"'",StringComparison.Ordinal),query);
                var rows=new JsonArray();
                foreach(var pair in fixture.Publications.Where(x=>x.Key.Item1==partition))
                {
                    if(query.Contains("JobId eq '",StringComparison.Ordinal)&&!query.Contains(pair.Value.Intent.JobId,StringComparison.Ordinal))continue;
                    rows.Add(new JsonObject{["PartitionKey"]=ForeignPublication?"foreign":partition,["RowKey"]=pair.Key.Item2});
                }
                if(PartialPublication)
                {
                    var subset=new JsonArray(rows[(PublicationPages-1)%rows.Count]!.DeepClone());
                    var response=List(subset);response.Headers.TryAddWithoutValidation("x-ms-continuation-NextPartitionKey",partition);
                    response.Headers.TryAddWithoutValidation("x-ms-continuation-NextRowKey","publication-continuation-"+PublicationPages);
                    return Task.FromResult(response);
                }
                return Task.FromResult(List(rows));
            }
            if(path.StartsWith("/"+FacebookPollProgress.Table,StringComparison.Ordinal))
            {
                Assert.IsTrue(path.Contains("PartitionKey='2-page',RowKey='latest'",StringComparison.Ordinal),path);
                return Task.FromResult(Entity(new JsonObject{["PartitionKey"]="2-page",["RowKey"]="latest",
                    ["CompletedAt"]=Now.AddMinutes(-2).ToString("o"),["CompletedAt@odata.type"]="Edm.DateTime"}));
            }
            if(path.StartsWith("/"+TableSessionNoticeStore.Table,StringComparison.Ordinal))
            {
                bool reader=path.Contains(environment+"-reader-reader",StringComparison.Ordinal);
                string expected=environment+(reader?"-reader-reader":"-sender-sender");
                Assert.IsTrue(path.Contains("PartitionKey='"+expected+"',RowKey='monitor'",StringComparison.Ordinal),path);
                MonitorPartitions.Add(expected);
                var monitor=new SessionMonitor(environment,reader?RecoveryRole.Reader:RecoveryRole.Sender,reader?"reader":"sender",1,0,false,
                    reader?RecoveryObservedSession.AuthenticationNeeded:RecoveryObservedSession.Working,reader?Now.AddMinutes(-2):Now.AddSeconds(-10));
                return Task.FromResult(Entity(new JsonObject{["PartitionKey"]=expected,["RowKey"]="monitor",["SchemaVersion"]=1,
                    ["StateJson"]=JsonSerializer.Serialize(monitor,JsonSerializerOptions.Web)}));
            }
            throw new AssertFailedException("Unexpected table path "+path);
        }
        private static JsonObject Row(string partition,string id,DateTimeOffset at,bool skipped)=>new()
        {["PartitionKey"]=partition,["RowKey"]=id,["ObservedAt"]=at.ToString("o"),["ObservedAt@odata.type"]="Edm.DateTime",["SkippedUnsupported"]=skipped};
        private static HttpResponseMessage List(JsonArray rows)=>new(HttpStatusCode.OK)
        {Content=new StringContent(new JsonObject{["value"]=rows}.ToJsonString(),null,"application/json")};
        private static HttpResponseMessage Entity(JsonObject row)
        {
            const string etag="W/\"datetime'2026-12-25T00%3A00%3A00.0000000Z'\"";
            row["odata.etag"]=etag;row["Timestamp"]=Now.ToString("o");row["Timestamp@odata.type"]="Edm.DateTime";
            var response=new HttpResponseMessage(HttpStatusCode.OK){Content=new StringContent(row.ToJsonString(),null,"application/json")};
            response.Headers.TryAddWithoutValidation("ETag",etag);return response;
        }
    }

    private static TableDashboardEvidenceReader Evidence(Fixture f,Wire wire,bool preprocess=false,RecoveryScope? owner=null)
        => new(wire,f,f,f,new CloudTableRepository<FacebookPollProgress>(wire,NullLogger<CloudTableRepository<FacebookPollProgress>>.Instance)
        {TableName=FacebookPollProgress.Table},new DashboardRouteCatalog([..Routes],SenderGroups,ImmutableDictionary<SourceIdentity,string>.Empty.Add(Source,"reader")),
        new StoredDashboardStatusReader(new TableSessionNoticeStore(wire)),new Clock(),owner??Sender,
        preprocess?new PreprocessRoutes(new EdgeRoutes("rev",Routes),[new(Routes[0],"profile","v1")]):null,
        preprocess?new TablePreprocessInputStore(new CloudTableRepository<PreprocessInputRecord>(wire,NullLogger<CloudTableRepository<PreprocessInputRecord>>.Instance)
        {TableName=PreprocessInputRecord.Table}):null,preprocess?f:null);

    [TestMethod]
    [DataRow("TEST","PROD")]
    [DataRow("PROD","TEST")]
    public async Task OwnedDashboardAdapterRejectsForeignScopeAndGrantBeforeAnyStorageRead(string stage,string foreign)
    {
        var owner=Sender with {Environment=stage};
        var reader=Reader with {Environment=stage};
        var f=new Fixture();using var wire=new Wire(f,stage);
        var evidence=Evidence(f,wire,owner:owner);
        var grant=new DashboardGrant(owner,reader,Source,"route");
        var query=new DashboardQuery(stage,"1-source","route");
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>evidence.ReadAsync(grant,query with {Environment=foreign},10,default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>evidence.ReadAsync(grant with {Sender=owner with {Environment=foreign}},query,10,default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>evidence.ReadAsync(grant with {Sender=owner with {AccountAlias="foreign"}},query,10,default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>evidence.ReadAsync(grant with {Sender=owner with {}},query,10,default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>evidence.ReadAsync(grant with {EdgeReader=reader with {Environment=foreign}},query,10,default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>evidence.ReadAsync(grant with {EdgeReader=reader with {AccountAlias="foreign-reader"}},query,10,default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>evidence.ReadAsync(grant with {EdgeReader=reader with {Operators=[new RecoveryActor(Guid.NewGuid(),Guid.NewGuid())]}},query,10,default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>evidence.ReadAsync(grant with {RouteId="unknown"},query with {RouteId="unknown"},10,default));
        Assert.AreEqual(0,wire.Reads);
        Assert.AreEqual(0,f.PayloadReads);
        var result=await new OperatorDashboard(evidence).ReadAsync(Actor,[grant],query,Now,default);
        Assert.AreEqual(stage,result.Environment);
        Assert.AreEqual(RecoveryObservedSession.Working,result.Sender);
        CollectionAssert.AreEquivalent(new[]{stage+"-sender-sender",stage+"-reader-reader"},wire.MonitorPartitions);
        Assert.IsTrue(wire.Reads>0);
    }

    [TestMethod]
    public async Task ActualBoundedTableQueriesAndStoredMonitorsProjectDistinctOutcomes()
    {
        var f=new Fixture();using var wire=new Wire(f);
        var dashboard=new OperatorDashboard(Evidence(f,wire));
        var view=await dashboard.ReadAsync(Actor,[new(Sender,Reader,Source,"route")],new("TEST","1-source","route"),Now,default);
        Assert.IsTrue(view.SourceObservationListingComplete);
        Assert.AreEqual(Now.AddMinutes(-3),view.Source.LastObservedAt);
        Assert.AreEqual(RecoveryObservedSession.Working,view.Sender);
        Assert.AreEqual(RecoveryObservedSession.Unavailable,view.Reader); // stale independent reader
        Assert.AreEqual(DashboardHostState.Unavailable,view.CloudDispatcher);
        Assert.AreEqual(DashboardHostState.Unavailable,view.EdgeRoleSource);
        Assert.IsTrue(view.JobListingComplete);
        var states=view.Jobs.ToDictionary(j=>j.JobId,j=>j.Status.State);
        Assert.AreEqual(RecoveryJobState.Pending,states[f.Commands["pending"].JobId]);
        Assert.AreEqual(RecoveryJobState.ActionRequired,states[f.Commands["publication-blocked"].JobId]);
        Assert.AreEqual(RecoveryJobState.ActionRequired,states[f.Commands["exhausted"].JobId]);
        Assert.AreEqual(RecoveryJobState.Uncertain,states[f.Commands["uncertain"].JobId]);
        Assert.AreEqual(RecoveryJobState.ProviderAccepted,states[f.Commands["accepted"].JobId]);
        Assert.AreEqual(RecoveryJobState.Unavailable,states[f.Commands["missing"].JobId]);
        Assert.IsFalse(states.ContainsKey(f.Commands["other-route"].JobId));
        CollectionAssert.AreEquivalent(new[]{"TEST-sender-sender","TEST-reader-reader"},wire.MonitorPartitions);
        string wireResult=JsonSerializer.Serialize(view);
        Assert.IsFalse(wireResult.Contains("private fixture body",StringComparison.Ordinal));
        Assert.IsFalse(wireResult.Contains("123@g.us",StringComparison.Ordinal));
        Assert.IsFalse(wireResult.Contains("fixture-publication-etag",StringComparison.Ordinal));
        var job=f.Commands["accepted"].JobId;var target=f.Plans[job].Targets[0].TargetKey;
        var selected=await dashboard.ReadAsync(Actor,[new(Sender,Reader,Source,"route")],new("TEST","1-source","route",job,target),Now,default);
        Assert.AreEqual(target,selected.Jobs.Single().Targets.Single().TargetKey);
        Assert.IsTrue(wire.Filters.Any(x=>x.Contains("JobId eq '"+job+"'",StringComparison.Ordinal)));
    }

    [TestMethod]
    public async Task PartialSourceScanCannotClaimLatestAndFacebookKeepsExactCheckpointWithoutWahaReader()
    {
        var f=new Fixture();using var wire=new Wire(f){PartialSource=true};
        var view=await new OperatorDashboard(Evidence(f,wire)).ReadAsync(Actor,[new(Sender,null,Page,"page-route")],new("TEST","2-page","page-route"),Now,default);
        Assert.IsFalse(view.SourceObservationListingComplete);
        Assert.IsNull(view.Source.LastObservedAt);
        Assert.AreEqual(Now.AddMinutes(-2),view.Source.LastPagePollCompletedAt);
        Assert.IsNull(view.Reader);
        Assert.AreEqual(2,wire.SourcePages);
        CollectionAssert.AreEqual(new[]{"TEST-sender-sender"},wire.MonitorPartitions);
        using var foreign=new Wire(f){ForeignPublication=true};
        var rejected=await new OperatorDashboard(Evidence(f,foreign)).ReadAsync(Actor,[new(Sender,Reader,Source,"route")],new("TEST","1-source","route"),Now,default);
        Assert.IsEmpty(rejected.Jobs);Assert.IsFalse(rejected.JobListingComplete);
        using var partial=new Wire(f){PartialPublication=true};
        var limited=await new OperatorDashboard(Evidence(f,partial)).ReadAsync(Actor,[new(Sender,Reader,Source,"route")],new("TEST","1-source","route"),Now,default);
        Assert.IsFalse(limited.JobListingComplete);Assert.AreEqual(2,partial.PublicationPages);Assert.HasCount(2,limited.Jobs);
    }

    [TestMethod]
    public async Task PreprocessInputOnlyIsVisibleAndExactDispatchTakesPrecedence()
    {
        var f=new Fixture();
        var pending=await f.AddInput("raw-pending",PublicationIntent.Ready);
        var claimed=await f.AddInput("raw-claimed",PublicationIntent.Publishing);
        var blocked=await f.AddInput("raw-blocked",PublicationIntent.ActionRequired);
        var missingDispatch=await f.AddInput("ack-no-output",PublicationIntent.Acknowledged);
        var accepted=await f.AddInput("accepted",PublicationIntent.Publishing,joined:true);
        var conflict=await f.AddInput("uncertain",PublicationIntent.Publishing,joined:true,conflicting:true);
        var stale=await f.AddInput("stale-input",PublicationIntent.Ready,revision:"old");
        using var wire=new Wire(f);var dashboard=new OperatorDashboard(Evidence(f,wire,preprocess:true));
        var view=await dashboard.ReadAsync(Actor,[new(Sender,Reader,Source,"route")],new("TEST","1-source","route"),Now,default);
        var jobs=view.Jobs.ToDictionary(j=>j.JobId);
        Assert.AreEqual(DashboardJobStage.Preprocess,jobs[pending.JobId].Stage);
        Assert.AreEqual(RecoveryJobState.Pending,jobs[pending.JobId].Status.State);
        Assert.AreEqual(RecoveryJobState.InFlight,jobs[claimed.JobId].Status.State);
        Assert.AreEqual(RecoveryJobState.ActionRequired,jobs[blocked.JobId].Status.State);
        Assert.AreEqual(RecoveryJobState.Unavailable,jobs[missingDispatch.JobId].Status.State);
        Assert.AreEqual(DashboardJobStage.Dispatch,jobs[accepted.JobId].Stage);
        Assert.AreEqual(RecoveryJobState.ProviderAccepted,jobs[accepted.JobId].Status.State);
        Assert.IsFalse(jobs.ContainsKey(conflict.JobId));Assert.IsFalse(jobs.ContainsKey(stale.JobId));
        Assert.IsFalse(view.JobListingComplete);Assert.IsEmpty(jobs[pending.JobId].Targets);
        Assert.IsFalse(JsonSerializer.Serialize(view).Contains("raw secret fixture text",StringComparison.Ordinal));
        var selected=await dashboard.ReadAsync(Actor,[new(Sender,Reader,Source,"route")],
            new("TEST","1-source","route",pending.JobId),Now,default);
        Assert.AreEqual(pending.JobId,selected.Jobs.Single().JobId);Assert.IsTrue(selected.JobListingComplete);
        Assert.IsTrue(wire.Filters.Any(x=>x.Contains("JobId eq '"+pending.JobId+"'",StringComparison.Ordinal)));
        var target=await dashboard.ReadAsync(Actor,[new(Sender,Reader,Source,"route")],
            new("TEST","1-source","route",pending.JobId,new string('a',64)),Now,default);
        Assert.IsEmpty(target.Jobs);Assert.IsFalse(target.JobListingComplete);
    }

    [TestMethod]
    public async Task PreprocessIndexedJobMismatchAndIncompleteScanFailClosed()
    {
        var f=new Fixture();var pending=await f.AddInput("raw-pending",PublicationIntent.Ready);
        _=await f.AddInput("raw-blocked",PublicationIntent.ActionRequired);
        using var wrong=new Wire(f){WrongInputJob=true};
        var rejected=await new OperatorDashboard(Evidence(f,wrong,true)).ReadAsync(Actor,[new(Sender,Reader,Source,"route")],
            new("TEST","1-source","route",pending.JobId),Now,default);
        Assert.IsEmpty(rejected.Jobs);Assert.IsFalse(rejected.JobListingComplete);
        using var partial=new Wire(f){PartialInput=true};
        var limited=await new OperatorDashboard(Evidence(f,partial,true)).ReadAsync(Actor,[new(Sender,Reader,Source,"route")],
            new("TEST","1-source","route"),Now,default);
        Assert.AreEqual(2,partial.InputPages);Assert.IsFalse(limited.JobListingComplete);
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test,"PROD")]
    [DataRow(DeploymentEnvironment.Prod,"TEST")]
    public async Task WrongOwningRecoveryScopeCannotConstructDashboard(DeploymentEnvironment environment,string foreign)
    {
        var builder=WebApplication.CreateBuilder();builder.WebHost.UseTestServer();
        builder.Configuration.AddInMemoryCollection(new Dictionary<string,string?>
        {
            ["Intelliman:Relay:RecoveryControl:Enabled"]="true",["Intelliman:Relay:DurableDispatch:Enabled"]="true",
            ["WHATSAPP_SENDER_OPERATOR_KEY"]=Key,
            ["Intelliman:Routes:WhatsApp:route:SourceId"]="source",["Intelliman:Routes:WhatsApp:route:NextHop:Kind"]="Destination",
            ["Intelliman:Routes:WhatsApp:route:NextHop:Destinations:0:AccountAlias"]="sender",
            ["Intelliman:Routes:WhatsApp:route:NextHop:Destinations:0:GroupAlias"]="one"
        });
        builder.Services.AddSingleton(Sender with {Environment=foreign});
        builder.Services.AddSingleton(SenderGroups);
        var profile=HostProfile.Create(new IntellimanOptions{Environment=environment,Role=HostRole.Dispatcher});
        Assert.IsTrue(DashboardEndpoint.Register(builder,profile,true));
        await using var app=builder.Build();
        Assert.ThrowsExactly<InvalidOperationException>(()=>app.Services.GetRequiredService<DashboardEndpoint>());
    }

    [TestMethod]
    [DataRow(false)]
    [DataRow(true)]
    public async Task CatalogRejectsSameScopeWrongSenderOrUnmappedDestinationBeforeEndpointConstruction(bool wrongAccount)
    {
        var builder=WebApplication.CreateBuilder();builder.WebHost.UseTestServer();
        builder.Configuration.AddInMemoryCollection(new Dictionary<string,string?>
        {
            ["Intelliman:Relay:RecoveryControl:Enabled"]="true",["Intelliman:Relay:DurableDispatch:Enabled"]="true",
            ["WHATSAPP_SENDER_OPERATOR_KEY"]=Key,
            ["Intelliman:Routes:WhatsApp:route:SourceId"]="source",["Intelliman:Routes:WhatsApp:route:NextHop:Kind"]="Destination",
            ["Intelliman:Routes:WhatsApp:route:NextHop:Destinations:0:AccountAlias"]="sender",
            ["Intelliman:Routes:WhatsApp:route:NextHop:Destinations:0:GroupAlias"]=wrongAccount?"one":"not-configured"
        });
        builder.Services.AddSingleton(wrongAccount?Sender with {AccountAlias="foreign"}:Sender);
        builder.Services.AddSingleton(SenderGroups);
        var profile=HostProfile.Create(new IntellimanOptions{Environment=DeploymentEnvironment.Test,Role=HostRole.Dispatcher});
        Assert.IsTrue(DashboardEndpoint.Register(builder,profile,true));
        await using var app=builder.Build();
        Assert.ThrowsExactly<InvalidOperationException>(()=>app.Services.GetRequiredService<DashboardEndpoint>());
    }

    [TestMethod]
    public void DuplicateRecoveryAuthorityIsRejectedAtRegistration()
    {
        var builder=WebApplication.CreateBuilder();
        builder.Configuration.AddInMemoryCollection(new Dictionary<string,string?>
        {
            ["Intelliman:Relay:RecoveryControl:Enabled"]="true",["Intelliman:Relay:DurableDispatch:Enabled"]="true",
            ["WHATSAPP_SENDER_OPERATOR_KEY"]=Key
        });
        builder.Services.AddSingleton(Sender);
        builder.Services.AddSingleton(Sender with {});
        var profile=HostProfile.Create(new IntellimanOptions{Environment=DeploymentEnvironment.Test,Role=HostRole.Dispatcher});
        Assert.ThrowsExactly<InvalidOperationException>(()=>DashboardEndpoint.Register(builder,profile,true));
    }

    [TestMethod]
    [DataRow("TEST","PROD",DeploymentEnvironment.Test)]
    [DataRow("PROD","TEST",DeploymentEnvironment.Prod)]
    public async Task RealPrivateHttpSurfaceAuthenticatesBeforeScopedSdkReadsAndRendersReadOnlyShell(string stage,string foreign,DeploymentEnvironment environment)
    {
        var owner=Sender with {Environment=stage};
        var f=new Fixture();using var wire=new Wire(f,stage);
        var builder=WebApplication.CreateBuilder();builder.WebHost.UseTestServer();
        builder.Configuration.AddInMemoryCollection(new Dictionary<string,string?>
        {
            ["Intelliman:Relay:RecoveryControl:Enabled"]="true",["Intelliman:Relay:DurableDispatch:Enabled"]="true",
            ["WHATSAPP_SENDER_OPERATOR_KEY"]=Key,
            ["Intelliman:Routes:WhatsApp:route:SourceId"]="source",["Intelliman:Routes:WhatsApp:route:NextHop:Kind"]="Destination",
            ["Intelliman:Routes:WhatsApp:route:NextHop:Destinations:0:GroupAlias"]="one",
            ["Intelliman:Routes:WhatsApp:route:NextHop:Destinations:0:AccountAlias"]="sender",
            ["Intelliman:Routes:WhatsApp:route:NextHop:Destinations:1:GroupAlias"]="two",
            ["Intelliman:Routes:WhatsApp:route:NextHop:Destinations:1:AccountAlias"]="sender",
            ["Intelliman:Watchers:WhatsApp:Sources:source:AccountAlias"]="reader"
        });
        builder.Services.AddSingleton(owner);builder.Services.AddSingleton(SenderGroups);
        builder.Services.AddSingleton<TimeProvider>(new Clock());
        var profile=HostProfile.Create(new IntellimanOptions{Environment=environment,Role=HostRole.Dispatcher});
        Assert.IsTrue(DashboardEndpoint.Register(builder,profile,true));
        builder.Services.AddSingleton<IDashboardEvidenceReader>(Evidence(f,wire,owner:owner));
        await using var app=builder.Build();
        app.Use((context,next)=>{context.Connection.RemoteIpAddress=IPAddress.Loopback;return next(context);});
        app.Services.GetRequiredService<DashboardEndpoint>().Map(app);
        await app.StartAsync();using var client=app.GetTestClient();client.BaseAddress=new Uri("http://localhost");
        var shell=await client.GetAsync(DashboardEndpoint.Path);
        Assert.AreEqual(HttpStatusCode.OK,shell.StatusCode);Assert.IsTrue(shell.Headers.CacheControl!.NoStore);
        Assert.IsTrue((await shell.Content.ReadAsStringAsync()).Contains("Read-only",StringComparison.Ordinal));
        Assert.AreEqual(HttpStatusCode.NotFound,(await client.GetAsync(DashboardEndpoint.Path+"/api/catalog")).StatusCode);
        client.DefaultRequestHeaders.Authorization=new AuthenticationHeaderValue("Bearer",Key);
        client.DefaultRequestHeaders.Add("X-Intelliman-Operation","dashboard");
        var catalogResponse=await client.GetAsync(DashboardEndpoint.Path+"/api/catalog");
        Assert.AreEqual(HttpStatusCode.OK,catalogResponse.StatusCode);
        using var catalog=JsonDocument.Parse(await catalogResponse.Content.ReadAsStringAsync());
        var entry=catalog.RootElement.EnumerateArray().Single();
        Assert.AreEqual(stage,entry.GetProperty("environment").GetString());
        Assert.AreEqual("1-source",entry.GetProperty("sourceKey").GetString());
        Assert.AreEqual("WhatsApp",entry.GetProperty("sourceKind").GetString());
        Assert.AreEqual("route",entry.GetProperty("routeId").GetString());
        Assert.AreEqual(0,wire.Reads);
        Assert.AreEqual(HttpStatusCode.NotFound,(await client.PostAsJsonAsync(DashboardEndpoint.Path+"/api/status",new DashboardQuery(foreign,"1-source","route"))).StatusCode);
        Assert.AreEqual(0,wire.Reads);
        var valid=await client.PostAsJsonAsync(DashboardEndpoint.Path+"/api/status",new DashboardQuery(stage,"1-source","route"));
        Assert.AreEqual(HttpStatusCode.OK,valid.StatusCode);
        string status=await valid.Content.ReadAsStringAsync();
        Assert.IsTrue(status.Contains("ActionRequired",StringComparison.Ordinal));
        Assert.IsFalse(status.Contains("private fixture body",StringComparison.Ordinal));
        using var receipt=JsonDocument.Parse(status);
        var view=receipt.RootElement;
        Assert.AreEqual(stage,view.GetProperty("environment").GetString());
        Assert.AreEqual("1-source",view.GetProperty("sourceKey").GetString());
        Assert.AreEqual("WhatsApp",view.GetProperty("sourceKind").GetString());
        Assert.AreEqual("route",view.GetProperty("routeId").GetString());
        Assert.AreEqual(JsonValueKind.Object,view.GetProperty("source").ValueKind);
        Assert.AreEqual(JsonValueKind.Array,view.GetProperty("jobs").ValueKind);
        Assert.AreEqual("Working",view.GetProperty("sender").GetString());
        Assert.IsTrue(wire.Reads>0);
        Assert.AreEqual(HttpStatusCode.NotFound,(await client.PostAsJsonAsync(DashboardEndpoint.Path+"/api/replay",new {job="fixture"})).StatusCode);
    }
}
