#if INTELLIMAN_REPLAY_AZURE_FIXTURE
using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using Azure;
using Azure.Data.Tables;
using Azure.Identity;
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

public sealed partial class ReplayOperatorEndpointTests
{
    private const string NativePartition="TEST-sender-sender";
    private sealed record NativeScope(string GateTable,string ReplayTable,Guid Client)
    {
        internal static NativeScope Parse(string? mode,string? nonce,string? account,string? gate,string? replay,string? client)
        {
            if(mode!="isolated-fictional-replay-once"||nonce is not {Length:16}||!nonce.All(char.IsAsciiHexDigitLower)
                ||account!="intellimanstdtest"||gate!="im31gate"+nonce||replay!="im31replay"+nonce||!Guid.TryParseExact(client,"D",out Guid id)||id==Guid.Empty)
                throw new InvalidOperationException("Invalid isolated TEST replay scope.");
            return new(gate,replay,id);
        }
        internal TableServiceClient Service()=>new(new Uri("https://intellimanstdtest.table.core.windows.net"),
            new ManagedIdentityCredential(ManagedIdentityId.FromUserAssignedClientId(Client.ToString("D"))),new TableClientOptions{Retry={MaxRetries=0,NetworkTimeout=TimeSpan.FromSeconds(15)}});
    }
    private sealed class NativeFactory(NativeScope scope):IAzureTableClientFactory
    {
        internal int Calls;
        internal static void ValidateRequest(string table,IEnumerable<DatabasePermissions> permissions,string? partition)
        {
            var requested=permissions.ToArray();
            // The released CloudTableRepository asks for table-level Add/Update
            // (null partition) before serializing its exact entity key. Only the
            // nonce replay table has this narrow exception; gate and reads remain point-scoped.
            bool tableMutation=table==ReplayExecutionRecord.Table&&partition==null&&requested.Length>0
                &&requested.All(p=>p is DatabasePermissions.Add or DatabasePermissions.Update);
            if(table is not (TableRecoveryControlStore.Table or ReplayExecutionRecord.Table)
                ||(partition!=NativePartition&&!tableMutation)||requested.Length==0
                ||requested.Any(p=>p is not(DatabasePermissions.Query or DatabasePermissions.Add or DatabasePermissions.Update)))
                throw new InvalidOperationException("Fixture scope denied.");
        }
        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,string table,string? partition=null,CancellationToken cancellationToken=default)
        {
            string physical=table switch {TableRecoveryControlStore.Table=>scope.GateTable,ReplayExecutionRecord.Table=>scope.ReplayTable,_=>throw new InvalidOperationException("No original table access.")};
            ValidateRequest(table,permissions,partition);
            Calls++;return Task.FromResult<TableServiceClient>(new NativeMap(scope.Service(),table,physical));
        }
    }
    private sealed class NativeMap(TableServiceClient client,string logical,string physical):TableServiceClient
    {
        public override TableClient GetTableClient(string tableName)=>tableName==logical?client.GetTableClient(physical):throw new InvalidOperationException("Only exact nonce Table allowed.");
    }
    private sealed class NativeOriginal(Fixture f):IReplayOriginalLocator
    {
        public Task<string?> FindPostAsync(RecoveryScope scope,string sourceKey,string jobId,CancellationToken token)
            =>Task.FromResult<string?>(scope==Scope&&sourceKey==f.Publication.Intent.Source&&jobId==f.Command.JobId?f.Publication.Intent.Post:null);
    }
    private sealed class NativeTransport(Fixture f,TableClient replay,TableClient gate,Guid id):IDurableDispatchTransport
    {
        public async Task<DispatchSubmissionResult> SubmitAsync(DispatchSubmissionRequest request,CancellationToken token)
        {
            var row=(await replay.GetEntityAsync<TableEntity>(NativePartition,id.ToString("N"),cancellationToken:token)).Value;
            var claim=JsonSerializer.Deserialize<ReplayExecutionState>(row.GetString("StateJson")!,JsonSerializerOptions.Web)!;
            Assert.AreEqual(ReplayExecutionPhase.Claimed,claim.State);Assert.AreEqual(request.ClaimId,claim.ClaimId);Assert.AreEqual(1L,claim.Version);
            var permits=new List<TableRecoveryControlStore.ReplayGrant>();
            await foreach(var item in gate.QueryAsync<TableEntity>(filter:TableClient.CreateQueryFilter($"PartitionKey eq {NativePartition}"),cancellationToken:token))
                if(item.RowKey.StartsWith("replay-",StringComparison.Ordinal))permits.Add(JsonSerializer.Deserialize<TableRecoveryControlStore.ReplayGrant>(item.GetString("StateJson")!,JsonSerializerOptions.Web)!);
            var permit=permits.Single();Assert.AreEqual(id,permit.Permit.ReplayId);Assert.AreEqual(request.ClaimId,permit.Permit.ClaimId);
            Assert.AreEqual(0L,permit.Permit.ReplayVersion);Assert.AreEqual(f.Original.StoreETag,permit.OriginalTargetETag);
            return await f.SubmitAsync(request,token); // purely fictional accepted receipt, no provider/client/queue.
        }
    }
    [TestMethod]
    public void NativeReplayScopeRejectsOriginalTablesAndForeignAccount()
    {
        const string n="0123456789abcdef",c="10000000-0000-0000-0000-000000000001";
        Assert.AreEqual("im31gate"+n,NativeScope.Parse("isolated-fictional-replay-once",n,"intellimanstdtest","im31gate"+n,"im31replay"+n,c).GateTable);
        Assert.ThrowsExactly<InvalidOperationException>(()=>NativeScope.Parse("isolated-fictional-replay-once",n,"intellimanstdtest",TableRecoveryControlStore.Table,"im31replay"+n,c));
        Assert.ThrowsExactly<InvalidOperationException>(()=>NativeScope.Parse("isolated-fictional-replay-once",n,"intellimanstdtest","im31gate"+n,ReplayExecutionRecord.Table,c));
        Assert.ThrowsExactly<InvalidOperationException>(()=>NativeScope.Parse("isolated-fictional-replay-once",n,"foreign","im31gate"+n,"im31replay"+n,c));
        NativeFactory.ValidateRequest(ReplayExecutionRecord.Table,[DatabasePermissions.Add],null);
        NativeFactory.ValidateRequest(ReplayExecutionRecord.Table,[DatabasePermissions.Update],null);
        Assert.ThrowsExactly<InvalidOperationException>(()=>NativeFactory.ValidateRequest(ReplayExecutionRecord.Table,[DatabasePermissions.Query],null));
        Assert.ThrowsExactly<InvalidOperationException>(()=>NativeFactory.ValidateRequest(TableRecoveryControlStore.Table,[DatabasePermissions.Add],null));
        Assert.ThrowsExactly<InvalidOperationException>(()=>NativeFactory.ValidateRequest(ReplayExecutionRecord.Table,[DatabasePermissions.Update],"foreign"));
        Assert.ThrowsExactly<InvalidOperationException>(()=>NativeFactory.ValidateRequest(PublicationIntent.Table,[DatabasePermissions.Add],null));
    }
    [TestMethod,DoNotParallelize]
    public async Task ActualAzureMappedReplayCustodyAndOneUsePermitAcrossFreshHosts()
    {
        var scope=NativeScope.Parse(Environment.GetEnvironmentVariable("INTELLIMAN_REPLAY_FIXTURE_MODE"),Environment.GetEnvironmentVariable("INTELLIMAN_REPLAY_FIXTURE_NONCE"),
            Environment.GetEnvironmentVariable("INTELLIMAN_REPLAY_FIXTURE_ACCOUNT"),Environment.GetEnvironmentVariable("INTELLIMAN_REPLAY_FIXTURE_GATE"),
            Environment.GetEnvironmentVariable("INTELLIMAN_REPLAY_FIXTURE_TABLE"),Environment.GetEnvironmentVariable("INTELLIMAN_REPLAY_FIXTURE_IDENTITY"));
        using var budget=new CancellationTokenSource(TimeSpan.FromMinutes(4));var token=budget.Token;
        var physicalGate=scope.Service().GetTableClient(scope.GateTable);var physicalReplay=scope.Service().GetTableClient(scope.ReplayTable);
        foreach(var table in new[]{physicalGate,physicalReplay})await foreach(var row in table.QueryAsync<TableEntity>(maxPerPage:1,cancellationToken:token))Assert.Fail("Nonce Table not empty.");
        var f=new Fixture();Guid id=Guid.NewGuid();var clock=new Clock();var routes=new EdgeRoutes("revision",[DirectRoute.ForReferences(f.Command.Post.Source,"route",f.Command.Destinations)]);
        var factory=new NativeFactory(scope);
        TableReplayExecutionStore Store(NativeFactory n)=>new(new CloudTableRepository<ReplayExecutionRecord>(n,NullLogger<CloudTableRepository<ReplayExecutionRecord>>.Instance){TableName=ReplayExecutionRecord.Table});
        Assert.IsTrue(await new TableRecoveryControlStore(factory).TryInitializeAsync(Scope,false,token));
        var before=await physicalGate.GetEntityAsync<TableEntity>(NativePartition,"gate",cancellationToken:token);
        // Each mapped request creates fresh host, repository, SDK clients and adapters;
        // read-only original and scripted transport are the only shared fixture data.
        async Task<(HttpStatusCode Code,string Body)> Request(string operation,object input,bool authorized=true,string purpose="recovery")
        {
            var actualFactory=new NativeFactory(scope);var store=Store(actualFactory);var gate=new TableRecoveryControlStore(actualFactory);var audits=new ReplayAuditStore(gate);
            var originals=new ReplayOriginalReader(new NativeOriginal(f),f,f,f,(_,plan)=>plan.PlanSha256==f.Plan.PlanSha256,clock);
            var permits=new TableReplayAdmissionGate(gate,Scope,routes,f,f,f,store,audits,clock);
            var admission=new ReplayAdmission(originals,audits,store,clock);
            var execute=new ReplayExecutionCoordinator(originals,audits,store,f,new NativeTransport(f,physicalReplay,physicalGate,id),permits,clock);
            var builder=WebApplication.CreateSlimBuilder(new WebApplicationOptions{Args=[],EnvironmentName="Production"});builder.WebHost.UseTestServer();builder.Configuration.Sources.Clear();
            builder.Configuration.AddInMemoryCollection(new Dictionary<string,string?>{["Intelliman:Relay:RecoveryControl:Enabled"]="true",["Intelliman:Relay:DurableDispatch:Enabled"]="true",["WHATSAPP_SENDER_OPERATOR_KEY"]=Key});
            builder.Services.AddSingleton(Scope);builder.Services.AddSingleton<IDispatchAdmissionGate>(f);builder.Services.AddSingleton<IReplayAdmissionGate>(permits);
            Assert.IsTrue(RecoveryReplayEndpoint.Register(builder,HostProfile.Create(new IntellimanOptions{Environment=DeploymentEnvironment.Test,Role=HostRole.Dispatcher}),true));
            builder.Services.AddSingleton(admission);builder.Services.AddSingleton(execute);
            await using var app=builder.Build();app.Use((ctx,next)=>{ctx.Connection.RemoteIpAddress=IPAddress.Loopback;return next(ctx);});app.Services.GetRequiredService<RecoveryReplayEndpoint>().Map(app);await app.StartAsync(token);
            using var client=app.GetTestClient();client.BaseAddress=new Uri("http://localhost");client.DefaultRequestHeaders.Authorization=new AuthenticationHeaderValue("Bearer",authorized?Key:new string('b',64));client.DefaultRequestHeaders.Add("X-Intelliman-Operation",purpose);
            using var reply=await client.PostAsJsonAsync(RecoveryReplayEndpoint.Path+"/"+operation,input,token);
            if(!authorized||purpose!="recovery")Assert.AreEqual(0,actualFactory.Calls);
            return(reply.StatusCode,await reply.Content.ReadAsStringAsync(token));
        }
        string jobId=f.Command.JobId,targetKey=f.Original.Target.TargetKey,sourceKey=f.Publication.Intent.Source,reason="fictional explicit replay";
        var choice=new {replayId=id,reason,sourceKey,jobId,targetKey};
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await Request("preview",choice,false)).Code);
        var previewReply=await Request("preview",choice);Assert.AreEqual(HttpStatusCode.OK,previewReply.Code);
        var preview=JsonSerializer.Deserialize<ReplayPreview>(previewReply.Body,JsonSerializerOptions.Web)!;
        Assert.AreEqual(id,preview.ReplayId);Assert.AreEqual(0,f.Sends);
        var input=new {replayId=id,reason,sourceKey,jobId,targetKey,expectedEvidenceSha256=preview.EvidenceSha256,confirm=true};
        Assert.AreEqual(HttpStatusCode.BadRequest,(await Request("admit",input with{confirm=false})).Code);
        Assert.AreEqual(HttpStatusCode.Created,(await Request("admit",input)).Code);
        var ready=await Store(factory).ReadAsync(Scope,id,token);Assert.IsNotNull(ready);Assert.AreEqual(ReplayExecutionPhase.Ready,ready.State);Assert.AreEqual(0L,ready.Version);
        var physicalReady=(await physicalReplay.GetEntityAsync<TableEntity>(NativePartition,id.ToString("N"),cancellationToken:token)).Value;
        Assert.AreEqual(ready.StoreETag,physicalReady.ETag.ToString());
        Assert.AreEqual(HttpStatusCode.Created,(await Request("admit",input)).Code);Assert.AreEqual(HttpStatusCode.Conflict,(await Request("admit",input with{reason="changed"})).Code);
        Assert.AreEqual(physicalReady.ETag,(await physicalReplay.GetEntityAsync<TableEntity>(NativePartition,id.ToString("N"),cancellationToken:token)).Value.ETag);
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await Request("execute",new {replayId=id,confirm=true},false)).Code);
        Assert.AreEqual(HttpStatusCode.BadRequest,(await Request("execute",new {replayId=id,confirm=false})).Code);Assert.AreEqual(0,f.Sends);
        var result=await Request("execute",new {replayId=id,confirm=true});Assert.AreEqual(HttpStatusCode.OK,result.Code);
        var status=JsonSerializer.Deserialize<ReplayStatus>(result.Body,JsonSerializerOptions.Web)!;Assert.AreEqual(ReplayExecutionPhase.Complete,status.State);Assert.AreEqual(1,status.AcceptedOperations);
        var final=await Store(factory).ReadAsync(Scope,id,token);Assert.IsNotNull(final);Assert.AreEqual(2L,final.Version);Assert.AreEqual(1,final.Receipts.Length);Assert.AreNotEqual(ready.StoreETag,final.StoreETag);
        // A real stale conditional replay-row update and duplicate create must fail,
        // independently of the endpoint idempotence, preserving the final receipt.
        Assert.IsFalse(await Store(factory).TryReplaceAsync(ready,ReplayLedger.Claim(ready,"stale-fictional-claim",Now),token));
        Assert.IsFalse(await Store(factory).TryCreateAsync(ReplayLedger.Initial(ready.Request),token));
        var again=await Request("execute",new {replayId=id,confirm=true});Assert.AreEqual(HttpStatusCode.OK,again.Code);Assert.AreEqual(status,JsonSerializer.Deserialize<ReplayStatus>(again.Body,JsonSerializerOptions.Web));
        var latest=await Request("status",new {replayId=id});Assert.AreEqual(HttpStatusCode.OK,latest.Code);Assert.AreEqual(status,JsonSerializer.Deserialize<ReplayStatus>(latest.Body,JsonSerializerOptions.Web));
        Assert.AreEqual(1,f.Sends);Assert.AreEqual(1,f.Original.Receipts.Length);Assert.AreEqual("original-etag",f.Original.StoreETag);
        var gateRow=(await physicalGate.GetEntityAsync<TableEntity>(NativePartition,"gate",cancellationToken:token)).Value;
        var gate=JsonSerializer.Deserialize<RecoveryGate>(gateRow.GetString("StateJson")!,JsonSerializerOptions.Web)!;Assert.AreEqual(2L,gate.Version);Assert.IsFalse(gate.Paused);Assert.AreNotEqual(before.Value.ETag,gateRow.ETag);
        var auditRow=(await physicalGate.GetEntityAsync<TableEntity>(NativePartition,"action-"+id.ToString("N"),cancellationToken:token)).Value;
        var audit=JsonSerializer.Deserialize<RecoveryActionAudit>(auditRow.GetString("StateJson")!,JsonSerializerOptions.Web)!;
        Assert.AreEqual(RecoveryActionKind.RequestReplay,audit.Action.Kind);Assert.AreEqual(Actor,audit.Action.Actor);Assert.AreEqual(id,audit.NewReplayRequestId);Assert.AreEqual(jobId,audit.OriginalJobId);Assert.AreEqual(f.Plan.PlanSha256,audit.FrozenPlanDigest);Assert.AreEqual(preview.EvidenceSha256,audit.Action.ReplayEvidenceSha256);Assert.AreEqual(1L,audit.GateVersion);
        var saved=(await physicalReplay.GetEntityAsync<TableEntity>(NativePartition,id.ToString("N"),cancellationToken:token)).Value;Assert.AreEqual(final.StoreETag,saved.ETag.ToString());
        int replayRows=0,gateRows=0;await foreach(var row in physicalReplay.QueryAsync<TableEntity>(cancellationToken:token)){Assert.AreEqual(NativePartition,row.PartitionKey);replayRows++;}await foreach(var row in physicalGate.QueryAsync<TableEntity>(cancellationToken:token)){Assert.AreEqual(NativePartition,row.PartitionKey);gateRows++;}
        Assert.AreEqual(1,replayRows);Assert.AreEqual(3,gateRows);Console.WriteLine("PASS actual fictional replay custody, one conditional claim, one permit, exact audit and final receipt across fresh hosts; no real provider.");
    }
}
#endif
