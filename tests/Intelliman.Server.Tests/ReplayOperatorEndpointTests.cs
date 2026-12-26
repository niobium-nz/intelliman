using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Nodes;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Direct;
using Intelliman.Core.Hosting;
using Intelliman.Core.Recovery;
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
public sealed class ReplayOperatorEndpointTests
{
    private static readonly DateTimeOffset Now=new(2026,12,25,0,0,0,TimeSpan.Zero);
    private static readonly RecoveryActor Actor=new(Guid.NewGuid(),Guid.NewGuid());
    private static readonly RecoveryScope Scope=new("TEST",RecoveryRole.Sender,"sender",[Actor],["1-source"]);
    private static readonly string Key=new('a',64);
    private sealed class Clock:TimeProvider{public override DateTimeOffset GetUtcNow()=>Now;}

    private sealed class Fixture:IPublicationIntentStore,IPublicationPayloadStore,ITargetDeliveryStore,IReplayAuditStore,
        IReplayAdmissionGate,IDispatchBindingResolver,IDurableDispatchTransport,IDispatchAdmissionGate,ITargetHistory
    {
        internal readonly DispatchPostCommand Command;
        internal readonly StoredPublicationIntent Publication;
        internal readonly FrozenDispatchPlan Plan;
        internal readonly TargetDeliveryState Original;
        internal readonly byte[] Payload;
        internal readonly Dictionary<Guid,RecoveryActionAudit> Audits=[];
        internal RecoveryGate Gate;
        internal int Sends;
        public Fixture(bool pending=false,string environment="TEST")
        {
            Gate=new(environment,"sender",0,false){StoreETag="gate"};
            Command=DispatchPostCommand.Create("route","revision",new(new(SourceKind.WhatsApp,"source"),"fictional-provider-post",Now,Now,"fixture content",[]),[new("one","sender")]);
            Payload=JsonSerializer.SerializeToUtf8Bytes(Command,JsonSerializerOptions.Web);
            var intent=PublicationIntentTransitions.Create(Command,Payload,Now);
            Publication=new(PublicationIntentTransitions.Acknowledge(PublicationIntentTransitions.Claim(intent,Now,TimeSpan.FromMinutes(1))!,Now),"publication-etag");
            Plan=TargetDeliveryLedger.FreezePlan(Command,"sender",[new string('b',64)]);
            var claim=TargetDeliveryLedger.Admit(TargetDeliveryLedger.Initial(Plan.Targets[0]),Now,"original").State;
            Original=(pending?TargetDeliveryLedger.Initial(Plan.Targets[0]):TargetDeliveryLedger.Acknowledge(claim,claim.Version,"original",Now,new string('e',64))) with {StoreETag="original-etag"};
        }
        public Task<StoredPublicationIntent?> ReadAsync(string source,string post,CancellationToken token)
            =>Task.FromResult<StoredPublicationIntent?>(source==Publication.Intent.Source&&post==Publication.Intent.Post?Publication:null);
        public Task<bool> TryCreateAsync(PublicationIntent row,CancellationToken token)=>throw new AssertFailedException("No original writes");
        public Task<bool> TryReplaceAsync(string etag,PublicationIntent row,CancellationToken token)=>throw new AssertFailedException("No original writes");
        public Task PutAsync(string sha,ReadOnlyMemory<byte> bytes,CancellationToken token)=>throw new AssertFailedException("No original writes");
        public Task<byte[]> ReadAsync(string sha,int size,CancellationToken token)=>Task.FromResult(Payload);
        public Task<FrozenDispatchPlan?> ReadPlanAsync(string job,CancellationToken token)=>Task.FromResult<FrozenDispatchPlan?>(job==Command.JobId?Plan:null);
        public Task<bool> TryCreatePlanAsync(FrozenDispatchPlan plan,CancellationToken token)=>throw new AssertFailedException("No original writes");
        Task<TargetDeliveryState?> ITargetDeliveryStore.ReadAsync(string job,string target,CancellationToken token)
            =>Task.FromResult<TargetDeliveryState?>(job==Command.JobId&&target==Original.Target.TargetKey?Original:null);
        public Task<bool> TryCreateAsync(TargetDeliveryState row,CancellationToken token)=>throw new AssertFailedException("No original writes");
        public Task<bool> TryReplaceAsync(TargetDeliveryState old,TargetDeliveryState row,CancellationToken token)=>throw new AssertFailedException("No original writes");
        public Task<RecoveryGate?> ReadGateAsync(RecoveryScope scope,CancellationToken token)=>Task.FromResult<RecoveryGate?>(Gate);
        public Task<RecoveryActionAudit?> ReadAuditAsync(RecoveryScope scope,Guid id,CancellationToken token)=>Task.FromResult(Audits.GetValueOrDefault(id));
        public Task<bool> TryApplyAsync(RecoveryGate expected,RecoveryGate next,RecoveryActionAudit audit,CancellationToken token)
        {if(Gate.StoreETag!=expected.StoreETag||!Audits.TryAdd(audit.Action.ActionId,audit))return Task.FromResult(false);Gate=next with{StoreETag="gate-"+next.Version};return Task.FromResult(true);}
        public Task<ReplayAdmissionPermit?> TryGrantAsync(DispatchPostCommand command,StoredPublicationIntent publication,FrozenDispatchPlan plan,
            TargetDeliveryState original,ReplayExecutionState replay,string claimId,CancellationToken token)
            =>Task.FromResult<ReplayAdmissionPermit?>(new(replay.ReplayId,replay.JobId,replay.TargetKey,replay.Version,replay.StoreETag!,claimId,Now.AddSeconds(20)));
        public Task<DispatchAdmissionPermit?> TryGrantAsync(DispatchPostCommand command,StoredPublicationIntent publication,FrozenDispatchPlan plan,
            TargetDeliveryState target,string claimId,Guid? repairId,CancellationToken token)=>Gate.Paused?Task.FromResult<DispatchAdmissionPermit?>(null):throw new AssertFailedException("No original claim");
        public Task<TargetHistoryEvidence> ReadAsync(TargetHistoryRequest request,CancellationToken token)=>throw new AssertFailedException("No provider history");
        public Task<VerifiedDispatchRoute> ResolveAsync(DispatchPostCommand command,CancellationToken token)
            =>Task.FromResult(new VerifiedDispatchRoute("revision","route",command.Post.Source,[new("sender","one",new string('b',64),true)]));
        public Task<DispatchSubmissionResult> SubmitAsync(DispatchSubmissionRequest request,CancellationToken token)
        {
            Sends++;Assert.AreEqual(Command.JobId,request.Command.JobId);Assert.AreEqual("fictional-provider-post",request.Command.Post.ProviderPostId);
            return Task.FromResult(new DispatchSubmissionResult(DispatchSubmissionOutcome.ProviderAccepted,request.Target.BindingSha256,new string('f',64)));
        }
    }

    private sealed class Wire(Fixture f,string environment="TEST"):HttpMessageHandler,IAzureTableClientFactory
    {
        internal JsonObject? Row;internal int Inserts,Updates,Queries,Requests;internal bool AmbiguousLookup;
        private string Tag=>$"W/\"datetime'2026-12-25T00%3A00%3A{Inserts+Updates:D2}.0000000Z'\"";
        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,string table,string? partition=null,CancellationToken cancellationToken=default)
            =>Task.FromResult(new TableServiceClient(new Uri("https://replay.fixture.invalid"),new TableSharedKeyCredential("fixture",Convert.ToBase64String(new byte[32])),
                new TableClientOptions{Transport=new HttpClientTransport(new HttpClient(this,false)),Retry={MaxRetries=0}}));
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Requests++;
            string path=Uri.UnescapeDataString(request.RequestUri!.AbsolutePath),query=Uri.UnescapeDataString(request.RequestUri.Query);
            Assert.AreEqual("replay.fixture.invalid",request.RequestUri.Host);
            if(path.StartsWith("/"+PublicationIntent.Table,StringComparison.Ordinal))
            {
                Queries++;Assert.AreEqual(HttpMethod.Get,request.Method);
                Assert.IsTrue(query.Contains("PartitionKey eq '1-source'",StringComparison.Ordinal));
                Assert.IsTrue(query.Contains("JobId eq '"+f.Command.JobId+"'",StringComparison.Ordinal));
                var response=new HttpResponseMessage(HttpStatusCode.OK){Content=new StringContent(new JsonObject{["value"]=new JsonArray(
                    new JsonObject{["PartitionKey"]="1-source",["RowKey"]=f.Publication.Intent.Post,["JobId"]=f.Command.JobId})}.ToJsonString(),null,"application/json")};
                if(AmbiguousLookup)response.Headers.TryAddWithoutValidation("x-ms-continuation-NextPartitionKey","1-source");
                return response;
            }
            if(request.Method==HttpMethod.Post)
            {
                Assert.AreEqual("/"+ReplayExecutionRecord.Table,path);
                if(Row!=null)return Error(HttpStatusCode.Conflict,"EntityAlreadyExists");
                Row=JsonNode.Parse(await request.Content!.ReadAsStringAsync(token))!.AsObject();Inserts++;
                return Accepted();
            }
            if(Row==null)return Error(HttpStatusCode.NotFound,"ResourceNotFound");
            Assert.IsTrue(path.Contains("PartitionKey='"+environment+"-sender-sender'",StringComparison.Ordinal));
            Assert.IsTrue(path.Contains("RowKey='"+Row["RowKey"]!.GetValue<string>()+"'",StringComparison.Ordinal));
            if(request.Method==HttpMethod.Get)
            {
                var json=Row.DeepClone().AsObject();json["odata.etag"]=Tag;json["Timestamp"]=Now.ToString("o");json["Timestamp@odata.type"]="Edm.DateTime";
                var response=new HttpResponseMessage(HttpStatusCode.OK){Content=new StringContent(json.ToJsonString(),null,"application/json")};
                response.Headers.TryAddWithoutValidation("ETag",Tag);return response;
            }
            Assert.AreEqual(HttpMethod.Put,request.Method);
            Assert.IsTrue(request.Headers.TryGetValues("If-Match",out var tags));
            if(tags.Single()!=Tag)return Error(HttpStatusCode.PreconditionFailed,"UpdateConditionNotSatisfied");
            Row=JsonNode.Parse(await request.Content!.ReadAsStringAsync(token))!.AsObject();Updates++;return Accepted();
        }
        private HttpResponseMessage Accepted()
        {var response=new HttpResponseMessage(HttpStatusCode.NoContent);response.Headers.TryAddWithoutValidation("ETag",Tag);return response;}
        private static HttpResponseMessage Error(HttpStatusCode status,string code)
        {var r=new HttpResponseMessage(status){Content=new StringContent("{\"odata.error\":{\"code\":\""+code+"\",\"message\":{\"lang\":\"en-US\",\"value\":\"fixture\"}}}",null,"application/json")};r.Headers.TryAddWithoutValidation("x-ms-error-code",code);return r;}
    }

    [TestMethod]
    [DataRow("TEST","PROD")]
    [DataRow("PROD","TEST")]
    public async Task OwnedSdkCustodyUsesExactScopeAndRejectsForeignStateBeforeIo(string stage,string other)
    {
        var owner=Scope with {Environment=stage};var foreign=owner with {Environment=other};
        var f=new Fixture(environment:stage);using var wire=new Wire(f,stage);
        var store=new TableReplayExecutionStore(new CloudTableRepository<ReplayExecutionRecord>(wire,
            NullLogger<CloudTableRepository<ReplayExecutionRecord>>.Instance){TableName=ReplayExecutionRecord.Table},owner);
        var locator=new TableReplayOriginalLocator(wire,owner);
        var originals=new ReplayOriginalReader(locator,f,f,f,(_,plan)=>plan.PlanSha256==f.Plan.PlanSha256,new Clock(),owner);
        var admission=new ReplayAdmission(originals,f,store,new Clock());
        Guid id=Guid.NewGuid();var target=f.Original.Target.TargetKey;
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.ReadAsync(foreign,id,default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>locator.FindPostAsync(foreign,"1-source",f.Command.JobId,default));
        Assert.AreEqual(0,wire.Requests);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>admission.AdmitAsync(owner,Actor,id,"fixture","1-foreign",f.Command.JobId,target,new string('a',64),default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>admission.AdmitAsync(owner,Actor,id,"fixture","1-source","bad-job",target,new string('a',64),default));
        Assert.AreEqual(0,wire.Requests);
        var preview=await admission.PreviewAsync(owner,Actor,id,"fixture","1-source",f.Command.JobId,target,default);
        _=await admission.AdmitAsync(owner,Actor,id,"fixture","1-source",f.Command.JobId,target,preview.EvidenceSha256,default);
        var saved=await store.ReadAsync(owner,id,default);Assert.IsNotNull(saved);
        Assert.AreEqual(stage,saved.Environment);Assert.AreEqual(stage+"-sender-sender",wire.Row!["PartitionKey"]!.GetValue<string>());
        Assert.AreEqual(1,wire.Inserts);Assert.AreEqual(0,f.Sends);
        var changed=saved.Request with {Environment=other,ReplayId=Guid.NewGuid(),EvidenceSha256=""};
        changed=changed with {EvidenceSha256=ReplayLedger.Evidence(changed)};
        int before=wire.Requests;
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>admission.AdmitAsync(owner,Actor,id,"fixture","1-foreign",f.Command.JobId,target,preview.EvidenceSha256,default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>admission.AdmitAsync(owner,Actor,id,"fixture","1-source",f.Command.JobId,"bad-target",preview.EvidenceSha256,default));
        Assert.AreEqual(before,wire.Requests);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryCreateAsync(ReplayLedger.Initial(changed),default));
        Assert.AreEqual(before,wire.Requests);Assert.AreEqual(0,f.Sends);
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test,"TEST")]
    [DataRow(DeploymentEnvironment.Prod,"PROD")]
    public void ReplayRegistrationRefusesPreexistingOrDuplicateConditionalGate(DeploymentEnvironment environment,string stage)
    {
        var owner=Scope with {Environment=stage};
        foreach(int count in new[]{1,2})
        {
            var f=new Fixture(environment:stage);
            var builder=WebApplication.CreateSlimBuilder();
            builder.Configuration.AddInMemoryCollection(new Dictionary<string,string?>
            {
                ["Intelliman:Relay:RecoveryControl:Enabled"]="true",["Intelliman:Relay:DurableDispatch:Enabled"]="true",
                ["WHATSAPP_SENDER_OPERATOR_KEY"]=Key
            });
            builder.Services.AddSingleton(owner);
            builder.Services.AddSingleton<IDispatchAdmissionGate>(f);
            for(int index=0;index<count;index++)builder.Services.AddSingleton<IReplayAdmissionGate>(f);
            var profile=HostProfile.Create(new IntellimanOptions{Environment=environment,Role=HostRole.Dispatcher});
            Assert.ThrowsExactly<InvalidOperationException>(()=>RecoveryReplayEndpoint.Register(builder,profile,true));
            Assert.HasCount(count,builder.Services.Where(x=>x.ServiceType==typeof(IReplayAdmissionGate)).ToArray());
            Assert.IsFalse(builder.Services.Any(x=>x.ServiceType==typeof(RecoveryReplayEndpoint)
                ||x.ServiceType==typeof(IReplayExecutionStore)));
            Assert.AreEqual(0,f.Sends);Assert.IsEmpty(f.Audits);
        }
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test,"TEST")]
    [DataRow(DeploymentEnvironment.Prod,"PROD")]
    public async Task ActualPrivateHttpAndNiobiumSdkReplayCustodyAndConditionalClaim(DeploymentEnvironment environment,string stage)
    {
        var owner=Scope with {Environment=stage};
        var f=new Fixture(environment:stage);using var wire=new Wire(f,stage);
        var store=new TableReplayExecutionStore(new CloudTableRepository<ReplayExecutionRecord>(wire,
            NullLogger<CloudTableRepository<ReplayExecutionRecord>>.Instance){TableName=ReplayExecutionRecord.Table},owner);
        var originals=new ReplayOriginalReader(new TableReplayOriginalLocator(wire,owner),f,f,f,(_,plan)=>plan.PlanSha256==f.Plan.PlanSha256,new Clock(),owner);
        var admission=new ReplayAdmission(originals,f,store,new Clock());
        var execution=new ReplayExecutionCoordinator(originals,f,store,f,f,f,new Clock());
        var builder=WebApplication.CreateBuilder();builder.WebHost.UseTestServer();
        builder.Configuration.AddInMemoryCollection(new Dictionary<string,string?>
        {
            ["Intelliman:Relay:RecoveryControl:Enabled"]="true",["Intelliman:Relay:DurableDispatch:Enabled"]="true",
            ["WHATSAPP_SENDER_OPERATOR_KEY"]=Key
        });
        builder.Services.AddSingleton(owner);builder.Services.AddSingleton<IDispatchAdmissionGate>(f);
        var profile=HostProfile.Create(new IntellimanOptions{Environment=environment,Role=HostRole.Dispatcher});
        Assert.IsTrue(RecoveryReplayEndpoint.Register(builder,profile,true));
        // This isolated HTTP test explicitly replaces the just-verified real
        // conditional gate with its fictional transport; production registration
        // cannot silently accept any preexisting alternative.
        var conditional=builder.Services.Single(x=>x.ServiceType==typeof(IReplayAdmissionGate));
        Assert.AreEqual(typeof(TableReplayAdmissionGate),conditional.ImplementationType);
        Assert.IsTrue(builder.Services.Remove(conditional));
        builder.Services.AddSingleton<IReplayAdmissionGate>(f);
        builder.Services.AddSingleton(admission);builder.Services.AddSingleton(execution);
        await using var app=builder.Build();
        app.Use((context,next)=>{context.Connection.RemoteIpAddress=IPAddress.Loopback;return next(context);});
        app.Services.GetRequiredService<RecoveryReplayEndpoint>().Map(app);
        await app.StartAsync();using var client=app.GetTestClient();client.BaseAddress=new Uri("http://localhost");
        client.DefaultRequestHeaders.Add("X-Intelliman-Operation","recovery");
        Guid id=Guid.NewGuid();string reason="fixture replay",sourceKey="1-source",jobId=f.Command.JobId,targetKey=f.Original.Target.TargetKey;
        object choice=new {replayId=id,reason,sourceKey,jobId,targetKey};
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await client.PostAsJsonAsync(RecoveryReplayEndpoint.Path+"/preview",choice)).StatusCode);
        Assert.AreEqual(0,wire.Queries);
        client.DefaultRequestHeaders.Authorization=new AuthenticationHeaderValue("Bearer",Key);
        wire.AmbiguousLookup=true;
        Assert.AreEqual(HttpStatusCode.Conflict,(await client.PostAsJsonAsync(RecoveryReplayEndpoint.Path+"/preview",choice)).StatusCode);
        wire.AmbiguousLookup=false;
        var preview=await (await client.PostAsJsonAsync(RecoveryReplayEndpoint.Path+"/preview",choice)).Content.ReadFromJsonAsync<ReplayPreview>();
        Assert.IsNotNull(preview);Assert.AreEqual(id,preview.ReplayId);
        object approved=new {replayId=id,reason,sourceKey,jobId,targetKey,expectedEvidenceSha256=preview.EvidenceSha256,confirm=true};
        Assert.AreEqual(HttpStatusCode.Created,(await client.PostAsJsonAsync(RecoveryReplayEndpoint.Path+"/admit",approved)).StatusCode);
        Assert.AreEqual(1,wire.Inserts);Assert.HasCount(1,f.Audits);Assert.AreEqual(0,f.Sends);
        var audit=f.Audits[id];Assert.AreEqual(Actor,audit.Action.Actor);Assert.AreEqual(RecoveryActionKind.RequestReplay,audit.Action.Kind);
        Assert.AreEqual(id,audit.NewReplayRequestId);Assert.AreEqual(jobId,audit.OriginalJobId);Assert.AreEqual(targetKey,audit.Action.TargetKey);
        Assert.AreEqual(f.Plan.PlanSha256,audit.FrozenPlanDigest);Assert.AreEqual(preview.EvidenceSha256,audit.Action.ReplayEvidenceSha256);
        Assert.AreEqual(HttpStatusCode.Created,(await client.PostAsJsonAsync(RecoveryReplayEndpoint.Path+"/admit",approved)).StatusCode);
        Assert.AreEqual(1,wire.Inserts);Assert.HasCount(1,f.Audits);Assert.AreEqual(0,f.Sends);
        client.DefaultRequestHeaders.Authorization=new AuthenticationHeaderValue("Bearer",new string('b',64));
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await client.PostAsJsonAsync(RecoveryReplayEndpoint.Path+"/status",new {replayId=id})).StatusCode);
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await client.PostAsJsonAsync(RecoveryReplayEndpoint.Path+"/execute",new {replayId=id,confirm=true})).StatusCode);
        client.DefaultRequestHeaders.Authorization=new AuthenticationHeaderValue("Bearer",Key);
        Assert.AreEqual(0,wire.Updates);Assert.AreEqual(0,f.Sends);
        var status=await (await client.PostAsJsonAsync(RecoveryReplayEndpoint.Path+"/status",new {replayId=id})).Content.ReadFromJsonAsync<ReplayStatus>();
        Assert.AreEqual(ReplayExecutionPhase.Ready,status!.State);
        // A fictional missing Table row represents an audit-only interrupted
        // admission. The actual mapped endpoint must serialize no original IDs.
        var savedRow=wire.Row;wire.Row=null;int queriesBefore=wire.Queries;
        using(var held=await client.PostAsJsonAsync(RecoveryReplayEndpoint.Path+"/status",new {replayId=id}))
        {
            Assert.AreEqual(HttpStatusCode.OK,held.StatusCode);
            var raw=await held.Content.ReadAsStringAsync();
            using var json=JsonDocument.Parse(raw);var data=json.RootElement;
            Assert.AreEqual((int)ReplayExecutionPhase.AwaitingCustody,data.GetProperty("state").GetInt32());
            Assert.AreEqual(id,data.GetProperty("replayId").GetGuid());
            foreach(var field in new[]{"originalJobId","targetKey","acceptedOperations","totalOperations","claimExpiresAt"})
                Assert.AreEqual(JsonValueKind.Null,data.GetProperty(field).ValueKind);
            Assert.IsFalse(data.GetProperty("custodyRecorded").GetBoolean());
            Assert.IsFalse(raw.Contains(jobId,StringComparison.Ordinal)||raw.Contains(targetKey,StringComparison.Ordinal));
        }
        Assert.AreEqual(queriesBefore,wire.Queries);Assert.AreEqual(0,f.Sends);Assert.AreEqual(0,wire.Updates);
        wire.Row=savedRow;
        Assert.AreEqual(HttpStatusCode.BadRequest,(await client.PostAsJsonAsync(RecoveryReplayEndpoint.Path+"/execute",new {replayId=id,confirm=false})).StatusCode);
        var result=await (await client.PostAsJsonAsync(RecoveryReplayEndpoint.Path+"/execute",new {replayId=id,confirm=true})).Content.ReadFromJsonAsync<ReplayStatus>();
        Assert.AreEqual(ReplayExecutionPhase.Complete,result!.State);Assert.AreEqual(1,f.Sends);Assert.AreEqual(2,wire.Updates);
        var again=await (await client.PostAsJsonAsync(RecoveryReplayEndpoint.Path+"/execute",new {replayId=id,confirm=true})).Content.ReadFromJsonAsync<ReplayStatus>();
        Assert.AreEqual(result,again);Assert.AreEqual(1,f.Sends);
        var replay=await store.ReadAsync(owner,id,default);
        Assert.AreEqual(f.Original.Target.TargetKey,replay!.TargetKey);Assert.AreEqual(1,replay.Receipts.Length);
        Assert.AreEqual(1,f.Original.Receipts.Length);Assert.AreEqual(2,wire.Updates);
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test,"TEST")]
    [DataRow(DeploymentEnvironment.Prod,"PROD")]
    public async Task MappedSameJobResumeKeepsPauseAndExactIdempotentAuditWithoutProvider(DeploymentEnvironment environment,string stage)
    {
        var owner=Scope with {Environment=stage};
        var f=new Fixture(pending:true,environment:stage);f.Gate=f.Gate with {Paused=true};using var wire=new Wire(f,stage);
        var originals=new ReplayOriginalReader(new TableReplayOriginalLocator(wire,owner),f,f,f,(_,plan)=>plan.PlanSha256==f.Plan.PlanSha256,new Clock(),owner);
        var coordinator=new DurableDispatchCoordinator(f,f,f,f,f,f,new Clock(),f);
        var resume=new OperatorJobResume(originals,f,coordinator,new Clock());
        var builder=WebApplication.CreateBuilder();builder.WebHost.UseTestServer();
        builder.Configuration.AddInMemoryCollection(new Dictionary<string,string?>
        {
            ["Intelliman:Relay:RecoveryControl:Enabled"]="true",["Intelliman:Relay:DurableDispatch:Enabled"]="true",
            ["WHATSAPP_SENDER_OPERATOR_KEY"]=Key
        });
        builder.Services.AddSingleton(owner);builder.Services.AddSingleton<IDispatchAdmissionGate>(f);
        var profile=HostProfile.Create(new IntellimanOptions{Environment=environment,Role=HostRole.Dispatcher});
        Assert.IsTrue(RecoveryReplayEndpoint.Register(builder,profile,true));builder.Services.AddSingleton(resume);
        await using var app=builder.Build();
        app.Use((context,next)=>{context.Connection.RemoteIpAddress=IPAddress.Loopback;return next(context);});
        app.Services.GetRequiredService<RecoveryReplayEndpoint>().Map(app);await app.StartAsync();
        using var client=app.GetTestClient();client.BaseAddress=new Uri("http://localhost");
        client.DefaultRequestHeaders.Add("X-Intelliman-Operation","recovery");
        const string path="/operator/recovery/resume-job";
        var input=new {actionId=Guid.NewGuid(),reason="fictional resume",sourceKey="1-source",jobId=f.Command.JobId,targetKey=f.Original.Target.TargetKey,confirm=true};
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await client.PostAsJsonAsync(path,input)).StatusCode);
        client.DefaultRequestHeaders.Authorization=new AuthenticationHeaderValue("Bearer",Key);
        Assert.AreEqual(HttpStatusCode.BadRequest,(await client.PostAsJsonAsync(path,input with {confirm=false})).StatusCode);
        Assert.AreEqual(HttpStatusCode.Conflict,(await client.PostAsJsonAsync(path,input with {sourceKey="1-foreign"})).StatusCode);
        Assert.AreEqual(0,wire.Queries);Assert.IsEmpty(f.Audits);
        client.DefaultRequestHeaders.Remove("X-Intelliman-Operation");client.DefaultRequestHeaders.Add("X-Intelliman-Operation","dashboard");
        Assert.AreEqual(HttpStatusCode.BadRequest,(await client.PostAsJsonAsync(path,input)).StatusCode);Assert.AreEqual(0,wire.Queries);
        client.DefaultRequestHeaders.Remove("X-Intelliman-Operation");client.DefaultRequestHeaders.Add("X-Intelliman-Operation","recovery");
        for(int i=0;i<2;i++)
        {
            using var response=await client.PostAsJsonAsync(path,input);Assert.AreEqual(HttpStatusCode.OK,response.StatusCode);
            Assert.AreEqual(new DurableDispatchTargetResult(input.targetKey,DurableDispatchOutcome.Retryable,0),await response.Content.ReadFromJsonAsync<DurableDispatchTargetResult>());
        }
        Assert.AreEqual(HttpStatusCode.Conflict,(await client.PostAsJsonAsync(path,input with {reason="Changed reason"})).StatusCode);
        Assert.HasCount(1,f.Audits);var audit=f.Audits[input.actionId];
        Assert.AreEqual(Actor,audit.Action.Actor);Assert.AreEqual(RecoveryActionKind.ResumeJob,audit.Action.Kind);
        Assert.AreEqual(input.jobId,audit.OriginalJobId);Assert.AreEqual(input.targetKey,audit.Action.TargetKey);
        Assert.AreEqual(f.Plan.PlanSha256,audit.FrozenPlanDigest);Assert.IsNull(audit.NewReplayRequestId);
        Assert.IsTrue(f.Gate.Paused);Assert.AreEqual(1L,f.Gate.Version);Assert.AreEqual(1L,audit.GateVersion);
        Assert.AreEqual("original-etag",f.Original.StoreETag);Assert.AreEqual(TargetState.Ready,f.Original.State);
        Assert.AreEqual(0,f.Sends);Assert.AreEqual(0,wire.Inserts);Assert.AreEqual(0,wire.Updates);
    }
}
