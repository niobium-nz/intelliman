#if INTELLIMAN_DASHBOARD_AZURE_FIXTURE
using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using Azure;
using Azure.Data.Tables;
using Azure.Identity;
using Azure.Storage.Blobs;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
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
using Niobium.File;

namespace Intelliman.Server.Tests;

// Explicit private test build only. Never invoked by normal CI; no real provider,
// Dapr, notification, queue, ordinary host or access to any product storage.
[TestClass, DoNotParallelize]
public sealed class DashboardAzureFixtureTests
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    { Converters = { new JsonStringEnumConverter() } };
    private static readonly JsonSerializerOptions StateJson = new(JsonSerializerDefaults.Web);
    private static readonly SourceIdentity Source = new(SourceKind.WhatsApp, "fictional-source");
    private static readonly SourceIdentity Foreign = new(SourceKind.WhatsApp, "fictional-foreign");
    private static readonly SourceIdentity Page = new(SourceKind.FacebookPage, "fictional-page");
    private static readonly DestinationReference[] Destinations = [new("fixture-one", "fixture-sender"), new("fixture-two","fixture-sender")];
    private static readonly string[] Tables = [SourceObservation.Table, FacebookPollProgress.Table,
        PublicationIntent.Table, TargetDeliveryRecord.Table, TableSessionNoticeStore.Table, TableRecoveryControlStore.Table];
    private const string Container = "dashboard-fixture";
    private const string StatusPath = "/operator/dashboard/api/status";
    private const string AdmissionPath = "/operator/recovery/admission";
    private const string RunOptIn = "isolated-fictional-dashboard-once";
    private static readonly DateTimeOffset Now = new(2026,12,25,0,0,0,TimeSpan.Zero);
    private static string SourceKey(SourceIdentity source) => $"{(int)source.Provider}-{source.SourceId}";
    private static string Digest(string value) => Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(value)));
    private sealed class Clock : TimeProvider { public override DateTimeOffset GetUtcNow() => Now; }

    // No provider, account, history or transport binding is ever contacted.
    // Exact fictional configured aliases/digests reproduce the stored plan only.
    private sealed class FictionalBindings(EdgeRoutes routes) : IDispatchBindingResolver
    {
        public Task<VerifiedDispatchRoute> ResolveAsync(DispatchPostCommand command,CancellationToken token)
        {
            if(!routes.Admits(command))throw new InvalidOperationException("Fictional route is not configured.");
            return Task.FromResult(new VerifiedDispatchRoute(command.ConfigurationVersion,command.RouteId,command.Post.Source,
                [new("fixture-sender","fixture-one",new string('a',64),true),new("fixture-sender","fixture-two",new string('b',64),true)]));
        }
    }
    private sealed class NoProvider : IDurableDispatchTransport, ITargetHistory
    {
        internal int Calls;
        public Task<DispatchSubmissionResult> SubmitAsync(DispatchSubmissionRequest request,CancellationToken token)
        {Calls++;throw new InvalidOperationException("Fixture cannot submit.");}
        public Task<TargetHistoryEvidence> ReadAsync(TargetHistoryRequest request,CancellationToken token)
        {Calls++;throw new InvalidOperationException("Fixture cannot read provider history.");}
    }

    private sealed record Scope(string Account, Guid Identity)
    {
        internal static Scope Parse(string? mode, string? nonce, string? identity, string? account)
        {
            if (mode != RunOptIn || nonce is not { Length:16 } || !nonce.All(char.IsAsciiHexDigitLower)
                || account != "imdashfx" + nonce || !Guid.TryParseExact(identity,"D",out var id) || id==Guid.Empty)
                throw new InvalidOperationException("Exact disposable fixture scope required.");
            return new(account,id);
        }
    }

    [TestMethod]
    public void FixtureScopeIsExplicitAndCannotNameExistingStorage()
    {
        const string nonce = "0123456789abcdef";
        string id = Guid.NewGuid().ToString("D");
        Assert.AreEqual("imdashfx"+nonce, Scope.Parse(RunOptIn,nonce,id,"imdashfx"+nonce).Account);
        foreach(var arguments in new (string?,string?,string?,string?)[]
        {
            (null,nonce,id,"imdashfx"+nonce),(RunOptIn,nonce,id,"intellimanstdtest"),
            (RunOptIn,nonce,id,"intellimanstdprod"),(RunOptIn,nonce,id,"imdashfx"+new string('0',16)),
            (RunOptIn,nonce.ToUpperInvariant(),id,"imdashfx"+nonce),(RunOptIn,"123",id,"imdashfx123"),
            (RunOptIn,nonce,Guid.Empty.ToString("D"),"imdashfx"+nonce),(RunOptIn,nonce,null,"imdashfx"+nonce)
        }) Assert.ThrowsExactly<InvalidOperationException>(()=>Scope.Parse(arguments.Item1,arguments.Item2,arguments.Item3,arguments.Item4));
    }

    private sealed class Factory(TableServiceClient service) : IAzureTableClientFactory
    {
        internal int Calls;
        internal int MutatingCalls;
        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,string table,
            string? partition=null,CancellationToken cancellationToken=default)
        {
            if(!Tables.Contains(table,StringComparer.Ordinal) || partition is null)
                throw new InvalidOperationException("Fixture adapter requested an unbounded table.");
            var requested=permissions.ToArray();
            if(requested.Length==0 || requested.Any(p=>p!=DatabasePermissions.Query && (table!=TableRecoveryControlStore.Table
                || partition!="TEST-sender-fixture-sender" || p is not (DatabasePermissions.Add or DatabasePermissions.Update))))
                throw new InvalidOperationException("Unexpected fixture mutation.");
            if(requested.Any(p=>p!=DatabasePermissions.Query)) Interlocked.Increment(ref MutatingCalls);
            Interlocked.Increment(ref Calls);
            return Task.FromResult(service);
        }
    }

    private sealed class PayloadFiles(BlobContainerClient container) : IFileService
    {
        public async Task<Stream?> GetAsync(string partition,string filename,bool createIfNotExist=true,CancellationToken cancellationToken=default)
        {
            if(partition!=MediaReference.Container || createIfNotExist || !filename.StartsWith("/publication/v1/",StringComparison.Ordinal)
                || filename[16..] is not {Length:64} digest || !digest.All(char.IsAsciiHexDigitLower))
                throw new InvalidOperationException("Unscoped fixture Blob request.");
            try { return (await container.GetBlobClient(filename.TrimStart('/')).DownloadStreamingAsync(cancellationToken:cancellationToken)).Value.Content; }
            catch(RequestFailedException e) when(e.Status==404) { return null; }
        }
        public IAsyncEnumerable<string> GetPartitionsAsync(string? prefix=null,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
        public IAsyncEnumerable<string> ListAsync(string partition,string? prefix=null,bool createIfNotExist=true,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
        public Task PutAsync(string partition,string filename,Stream stream,bool replaceIfExist=false,IDictionary<string,string>? tags=null,bool createIfNotExist=true,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
        public Task TagAsync(string partition,string filename,IDictionary<string,string> tags,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
        public Task DeleteAsync(string partition,IEnumerable<string> filename,bool ignoreIfNotExist=true,bool createIfNotExist=true,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
    }

    private static CloudTableRepository<T> Repo<T>(Factory factory,string table) where T:class,new()
        => new(factory,NullLogger<CloudTableRepository<T>>.Instance){TableName=table};

    // Independently seed real physical SDK rows. The product readers do not share
    // these row projection helpers; actual service ETags/continuations are mandatory.
    private sealed record PreparedJob(DispatchPostCommand Command,FrozenDispatchPlan Plan,TableEntity Publication,byte[] Payload,
        TableEntity Manifest,TableEntity[] Targets);
    private enum FixtureTarget { Complete, Pending, ActionRequired, Uncertain, InFlight, ExpiredClaim }
    private static TargetDeliveryState PrepareTarget(FrozenTarget target,FixtureTarget fixture)
    {
        var state=TargetDeliveryLedger.Initial(target);
        if(fixture==FixtureTarget.Pending)return state;
        if(fixture==FixtureTarget.ActionRequired)
        {
            // Legacy cap: three individually proven pre-submit refusals, no provider receipt.
            for(int attempt=0;attempt<DurableDispatchCoordinator.MaximumAttemptsPerOperation;attempt++)
            {
                string id="fictional-refusal-"+attempt;
                var at=Now.AddMinutes(-4+attempt);
                var refused=TargetDeliveryLedger.Admit(state,at,id).State;
                state=TargetDeliveryLedger.RefuseBeforeSubmit(refused,refused.Version,id,at.AddSeconds(1));
            }
            return state;
        }
        var claimedAt=fixture is FixtureTarget.InFlight or FixtureTarget.Uncertain?Now.AddSeconds(-20):Now.AddMinutes(-2);
        var claim=TargetDeliveryLedger.Admit(state,claimedAt,"fictional-claim").State;
        return fixture switch
        {
            FixtureTarget.Complete=>TargetDeliveryLedger.Acknowledge(claim,claim.Version,"fictional-claim",claimedAt.AddSeconds(1),new string('e',64)),
            FixtureTarget.Uncertain=>TargetDeliveryLedger.MarkUncertain(claim,claim.Version,"fictional-claim",claimedAt.AddSeconds(1)),
            _=>claim
        };
    }
    private static PreparedJob PrepareJob(SourceIdentity source,string route,string post,bool missingTarget,FixtureTarget[]? fixture=null)
    {
        var command=DispatchPostCommand.Create(route,"fixture-revision",new(source,post,Now.AddMinutes(-5),Now.AddMinutes(-4),
            "fictional private payload never in response",[]),Destinations);
        var payload=JsonSerializer.SerializeToUtf8Bytes(command,StateJson);
        var publication=PublicationIntentTransitions.Acknowledge(PublicationIntentTransitions.Claim(
            PublicationIntentTransitions.Create(command,payload,Now.AddMinutes(-3)),Now.AddMinutes(-2),TimeSpan.FromMinutes(1))!,Now.AddMinutes(-2));
        var row=new TableEntity(publication.Source,publication.Post)
        {
            ["SchemaVersion"]=publication.SchemaVersion,["JobId"]=publication.JobId,["PayloadSha256"]=publication.PayloadSha256,
            ["PayloadLength"]=publication.PayloadLength,["State"]=publication.State,["Version"]=publication.Version,["Attempts"]=publication.Attempts,
            ["CapturedAt"]=publication.CapturedAt,["NextAttemptAt"]=publication.NextAttemptAt,["AcknowledgedAt"]=publication.AcknowledgedAt!.Value
        };
        var plan=TargetDeliveryLedger.FreezePlan(command,"fixture-sender",[new string('a',64),new string('b',64)]);
        var compact=new {plan.JobId,plan.PlanSha256,plan.PayloadSha256,plan.PayloadLength,Operations=plan.Targets[0].Operations,
            Targets=plan.Targets.Select(t=>new {t.TargetKey,t.SnapshotSha256,t.AccountAlias,t.GroupAlias,t.BindingSha256})};
        var manifest=new TableEntity(plan.JobId,DispatchTargetManifest.Row)
            {["SchemaVersion"]=1,["PlanSha256"]=plan.PlanSha256,["PlanJson"]=JsonSerializer.Serialize(compact,StateJson)};
        List<TableEntity> rows=[];
        int index=0;
        foreach(var target in plan.Targets.Take(missingTarget?1:2))
        {
            var state=PrepareTarget(target,fixture?[index++]??FixtureTarget.Complete);
            rows.Add(new TableEntity(plan.JobId,target.TargetKey)
                {["SchemaVersion"]=1,["SnapshotSha256"]=target.SnapshotSha256,["StateJson"]=JsonSerializer.Serialize(state,StateJson)});
        }
        return new(command,plan,row,payload,manifest,[..rows]);
    }

    [TestMethod]
    public void FictionalSeedRowsAreValidWithoutAzure()
    {
        var prepared=PrepareJob(Source,"fixture-route","offline",false);
        var row=prepared.Publication;
        var expected=new PublicationIntent{Source=row.PartitionKey,Post=row.RowKey,SchemaVersion=row.GetInt32("SchemaVersion")!.Value,
            JobId=row.GetString("JobId")!,PayloadSha256=row.GetString("PayloadSha256")!,PayloadLength=row.GetInt32("PayloadLength")!.Value,
            State=row.GetInt32("State")!.Value,Version=row.GetInt64("Version")!.Value,Attempts=row.GetInt32("Attempts")!.Value,
            CapturedAt=row.GetDateTimeOffset("CapturedAt")!.Value,NextAttemptAt=row.GetDateTimeOffset("NextAttemptAt")!.Value,
            AcknowledgedAt=row.GetDateTimeOffset("AcknowledgedAt")};
        Assert.AreEqual(prepared.Command.JobId,PublicationIntentTransitions.Decode(expected,prepared.Payload).JobId);
        _=TargetDeliveryLedger.ValidatePayload(prepared.Plan,prepared.Payload);
        Assert.AreEqual(2,prepared.Targets.Length);
        foreach(var targetRow in prepared.Targets)
        {
            var state=JsonSerializer.Deserialize<TargetDeliveryState>(targetRow.GetString("StateJson")!,StateJson)!;
            TargetDeliveryLedger.ValidateState(state);
            Assert.AreEqual(TargetState.Complete,state.State);
            Assert.AreEqual(targetRow.RowKey,state.Target.TargetKey);
            Assert.IsNull(state.StoreETag);
        }
        Assert.AreEqual(1,PrepareJob(Source,"fixture-route","offline-missing",true).Targets.Length);
        var actor=new RecoveryActor(Guid.NewGuid(),Guid.NewGuid());
        var scope=new RecoveryScope("TEST",RecoveryRole.Sender,"fixture-sender",[actor],[SourceKey(Source)]);
        foreach(var (shape,jobState,complete,active,uncertain) in StatusCases)
        {
            var seeded=PrepareJob(Source,"fixture-route","offline-status-"+shape, false,[FixtureTarget.Complete,shape]);
            var rows=seeded.Targets.Select(r=>JsonSerializer.Deserialize<TargetDeliveryState>(r.GetString("StateJson")!,StateJson)! with {StoreETag="fictional-authoritative"}).ToArray();
            foreach(var target in rows)TargetDeliveryLedger.ValidateState(target);
            var publication=expected with {JobId=seeded.Command.JobId,Post=seeded.Publication.RowKey,
                PayloadSha256=seeded.Publication.GetString("PayloadSha256")!,PayloadLength=seeded.Payload.Length};
            var status=OperatorRecovery.InspectJob(scope,actor,new("TEST",publication,seeded.Plan,[..rows],Now),Now);
            Assert.AreEqual(jobState,status.State,shape.ToString());Assert.AreEqual(2,status.TotalTargets);
            Assert.AreEqual(complete,status.CompletedTargets);Assert.AreEqual(active,status.InFlightTargets);
            Assert.AreEqual(uncertain,status.UncertainTargets);Assert.AreEqual(0,status.UnknownTargets);
        }
    }

    private static readonly (FixtureTarget Shape,RecoveryJobState State,int Complete,int Active,int Uncertain)[] StatusCases =
    [
        (FixtureTarget.Complete,RecoveryJobState.ProviderAccepted,2,0,0),
        (FixtureTarget.Pending,RecoveryJobState.Pending,1,0,0),
        (FixtureTarget.ActionRequired,RecoveryJobState.ActionRequired,1,0,0),
        (FixtureTarget.Uncertain,RecoveryJobState.Uncertain,1,0,1),
        (FixtureTarget.ExpiredClaim,RecoveryJobState.Uncertain,1,0,1),
        (FixtureTarget.InFlight,RecoveryJobState.InFlight,1,1,0)
    ];

    private static async Task<(DispatchPostCommand Command,FrozenDispatchPlan Plan)> SeedJob(
        TableServiceClient tables,BlobContainerClient blobs,SourceIdentity source,string route,string post,
        bool missingTarget,bool missingBlob,CancellationToken token,FixtureTarget[]? fixture=null)
    {
        var prepared=PrepareJob(source,route,post,missingTarget,fixture);
        await tables.GetTableClient(PublicationIntent.Table).AddEntityAsync(prepared.Publication,token);
        if(!missingBlob) await blobs.GetBlobClient("publication/v1/"+prepared.Publication.GetString("PayloadSha256"))
            .UploadAsync(BinaryData.FromBytes(prepared.Payload),overwrite:false,cancellationToken:token);
        var targetTable=tables.GetTableClient(TargetDeliveryRecord.Table);
        await targetTable.AddEntityAsync(prepared.Manifest,token);
        foreach(var target in prepared.Targets) await targetTable.AddEntityAsync(target,token);
        return (prepared.Command,prepared.Plan);
    }

    // The product admission parser deliberately requires a known 2..1024-byte
    // JSON body. TestServer's JsonContent/PostAsJsonAsync has no Content-Length;
    // frame exactly as the private console bridge does, without changing parser.
    private static async Task<HttpStatusCode> PostBoundedPauseAsync(HttpClient client,object action,CancellationToken token=default)
    {
        byte[] payload=JsonSerializer.SerializeToUtf8Bytes(action,StateJson);
        if(payload.Length is <2 or >1024)throw new InvalidOperationException("Fixture pause JSON exceeds its bound.");
        using var body=new ByteArrayContent(payload);
        body.Headers.ContentType=new MediaTypeHeaderValue("application/json");
        body.Headers.ContentLength=payload.Length;
        using var response=await client.PostAsync(AdmissionPath+"/pause",body,token);
        return response.StatusCode;
    }

    // Fictional store, real mapped private endpoint. This test deliberately
    // observes pause body framing without any Azure client or real scope.
    private sealed class LocalPauseStore : IRecoveryGateControl
    {
        internal RecoveryGate Gate = new("TEST","fixture-sender",0,false){StoreETag="fictional-gate-0"};
        internal Dictionary<Guid,RecoveryActionAudit> Audits=[];
        internal int Mutations,Reads;
        public Task<RecoveryGate?> ReadGateAsync(RecoveryScope scope,CancellationToken token)
        { Reads++;return Task.FromResult<RecoveryGate?>(Gate); }
        public Task<RecoveryActionAudit?> ReadAuditAsync(RecoveryScope scope,Guid actionId,CancellationToken token)
        { Reads++;return Task.FromResult(Audits.GetValueOrDefault(actionId)); }
        public Task<bool> TryApplyAsync(RecoveryGate expected,RecoveryGate replacement,RecoveryActionAudit audit,CancellationToken token)
        {
            if(expected!=Gate || !Audits.TryAdd(audit.Action.ActionId,audit))return Task.FromResult(false);
            Gate=replacement with {StoreETag="fictional-gate-"+replacement.Version};Mutations++;
            return Task.FromResult(true);
        }
        public Task<bool> TryGrantAsync(RecoveryGate expected,RecoveryGate replacement,RecoveryPermit permit,CancellationToken token)
            =>throw new InvalidOperationException("No fixture dispatch permits.");
    }

    [TestMethod]
    public async Task MappedPauseRequiresBoundedJsonLengthWithoutAzure()
    {
        var actor=new RecoveryActor(Guid.NewGuid(),Guid.NewGuid());
        var scope=new RecoveryScope("TEST",RecoveryRole.Sender,"fixture-sender",[actor],[SourceKey(Source)]);
        var store=new LocalPauseStore();string key=new('a',64);
        var builder=WebApplication.CreateSlimBuilder(new WebApplicationOptions {Args=[],EnvironmentName="Production"});
        builder.WebHost.UseTestServer();builder.Configuration.Sources.Clear();
        builder.Services.AddSingleton<IRecoveryGateControl>(store);
        await using var app=builder.Build();
        long? observedLength=null;
        app.Use((context,next)=>{context.Connection.RemoteIpAddress=IPAddress.Loopback;observedLength=context.Request.ContentLength;return next(context);});
        new RecoveryAdmissionEndpoint(key,scope,actor,new Clock()).Map(app);
        await app.StartAsync();
        using var client=app.GetTestClient();client.BaseAddress=new Uri("http://localhost");
        client.DefaultRequestHeaders.Authorization=new AuthenticationHeaderValue("Bearer",key);
        client.DefaultRequestHeaders.Add("X-Intelliman-Operation","pause");
        var id=Guid.NewGuid();var action=new {actionId=id.ToString("D"),reason="Fictional dashboard fixture pause"};
        using var unknownLength=await client.PostAsJsonAsync(AdmissionPath+"/pause",action);
        Assert.AreEqual(HttpStatusCode.BadRequest,unknownLength.StatusCode);
        Assert.IsNull(observedLength);Assert.AreEqual(0,store.Reads);Assert.AreEqual(0,store.Mutations);
        Assert.AreEqual(HttpStatusCode.OK,await PostBoundedPauseAsync(client,action));
        Assert.AreEqual((long)JsonSerializer.SerializeToUtf8Bytes(action,StateJson).Length,observedLength);
        Assert.AreEqual(HttpStatusCode.OK,await PostBoundedPauseAsync(client,action));
        Assert.AreEqual(1,store.Mutations);Assert.IsTrue(store.Gate.Paused);Assert.AreEqual(1L,store.Gate.Version);
        var audit=store.Audits.Single().Value;
        Assert.AreEqual(id,audit.Action.ActionId);Assert.AreEqual(actor,audit.Action.Actor);
        Assert.AreEqual(RecoveryActionKind.PauseAdmission,audit.Action.Kind);Assert.AreEqual(1L,audit.GateVersion);
    }

    [TestMethod]
    public async Task RealAzurePrivateEndpointEvidenceAndBoundedAdmission()
    {
        var scope=Scope.Parse(Environment.GetEnvironmentVariable("INTELLIMAN_DASHBOARD_FIXTURE_MODE"),
            Environment.GetEnvironmentVariable("INTELLIMAN_DASHBOARD_FIXTURE_NONCE"),
            Environment.GetEnvironmentVariable("INTELLIMAN_DASHBOARD_FIXTURE_IDENTITY"),
            Environment.GetEnvironmentVariable("INTELLIMAN_DASHBOARD_FIXTURE_ACCOUNT"));
        using var budget=new CancellationTokenSource(TimeSpan.FromMinutes(4));var token=budget.Token;
        // No default credential chain, SAS, shared key, host or storage endpoint input.
        var identity=new ManagedIdentityCredential(ManagedIdentityId.FromUserAssignedClientId(scope.Identity.ToString("D")));
        var tables=new TableServiceClient(new Uri($"https://{scope.Account}.table.core.windows.net"),identity,
            new TableClientOptions {Retry={MaxRetries=0}});
        var blobs=new BlobContainerClient(new Uri($"https://{scope.Account}.blob.core.windows.net/{Container}"),identity,
            new BlobClientOptions {Retry={MaxRetries=0}});
        // Do not repair/reuse nonempty resources: fail before any seed writes.
        foreach(string name in Tables)
        {
            await foreach(var unused in tables.GetTableClient(name).QueryAsync<TableEntity>(maxPerPage:1,cancellationToken:token))
                Assert.Fail("Disposable fixture table is not empty.");
        }
        await foreach(var unused in blobs.GetBlobsAsync(cancellationToken:token)) Assert.Fail("Disposable fixture container is not empty.");

        var observations=tables.GetTableClient(SourceObservation.Table);
        foreach(var (source,post,at,skipped) in new[]{(Source,"earlier",Now.AddMinutes(-8),false),
            (Source,"latest",Now.AddMinutes(-2),true),(Foreign,"foreign",Now.AddSeconds(-3),false)})
            await observations.AddEntityAsync(new TableEntity(SourceKey(source),Digest(post))
                {["ObservedAt"]=at,["SkippedUnsupported"]=skipped},token);
        await tables.GetTableClient(FacebookPollProgress.Table).AddEntityAsync(new TableEntity(SourceKey(Page),"latest")
            {["CompletedAt"]=Now.AddMinutes(-3)},token);
        var monitors=tables.GetTableClient(TableSessionNoticeStore.Table);
        foreach(var monitor in new[]{new SessionMonitor("TEST",RecoveryRole.Sender,"fixture-sender",1,0,false,RecoveryObservedSession.Working,Now.AddSeconds(-5)),
            new SessionMonitor("TEST",RecoveryRole.Reader,"fixture-reader",1,1,true,RecoveryObservedSession.AuthenticationNeeded,Now.AddSeconds(-8)),
            new SessionMonitor("TEST",RecoveryRole.Reader,"fixture-foreign",1,0,false,RecoveryObservedSession.Working,Now.AddSeconds(-1))})
            await monitors.AddEntityAsync(new TableEntity(TableSessionNoticeStore.Partition(monitor.Environment,monitor.Role,monitor.AccountAlias),"monitor")
                {["SchemaVersion"]=1,["StateJson"]=JsonSerializer.Serialize(monitor,StateJson)},token);
        var accepted=await SeedJob(tables,blobs,Source,"fixture-route","accepted",false,false,token);
        var missing=await SeedJob(tables,blobs,Source,"fixture-route","missing-target",true,false,token);
        var noBlob=await SeedJob(tables,blobs,Source,"fixture-route","missing-blob",false,true,token);
        var foreign=await SeedJob(tables,blobs,Foreign,"fixture-route","foreign-source",false,false,token);
        var otherRoute=await SeedJob(tables,blobs,Source,"fixture-other-route","other-route",false,false,token);

        var publicationKey=SourceObservation.Identity(accepted.Command.Post.Source,accepted.Command.Post.ProviderPostId);
        var physicalPublication=(await tables.GetTableClient(PublicationIntent.Table).GetEntityAsync<TableEntity>(publicationKey.Source,publicationKey.Post,cancellationToken:token)).Value;
        Assert.AreEqual(accepted.Command.JobId,physicalPublication.GetString("JobId"));
        var storedBytes=(await blobs.GetBlobClient("publication/v1/"+physicalPublication.GetString("PayloadSha256")).DownloadContentAsync(token)).Value.Content.ToArray();
        Assert.AreEqual(physicalPublication.GetString("PayloadSha256"),Convert.ToHexStringLower(SHA256.HashData(storedBytes)));
        var physicalTarget=(await tables.GetTableClient(TargetDeliveryRecord.Table).GetEntityAsync<TableEntity>(accepted.Command.JobId,accepted.Plan.Targets[0].TargetKey,cancellationToken:token)).Value;
        Assert.AreNotEqual(default(ETag),physicalTarget.ETag);

        var actor=new RecoveryActor(Guid.NewGuid(),Guid.NewGuid()); string key=new string('a',64);
        var gateTable=tables.GetTableClient(TableRecoveryControlStore.Table);const string gatePartition="TEST-sender-fixture-sender";
        await gateTable.AddEntityAsync(new TableEntity(gatePartition,"gate")
            {["SchemaVersion"]=1,["StateJson"]=JsonSerializer.Serialize(new RecoveryGate("TEST","fixture-sender",0,false),StateJson)},token);
        var before=await gateTable.GetEntityAsync<TableEntity>(gatePartition,"gate",cancellationToken:token);
        var factory=new Factory(tables);
        var builder=WebApplication.CreateSlimBuilder(new WebApplicationOptions{Args=[],EnvironmentName="Production"});builder.WebHost.UseTestServer();
        builder.Configuration.Sources.Clear();
        var config=new Dictionary<string,string?>
        {
            ["Intelliman:Environment"]="TEST",["Intelliman:WhatsApp:AccountAlias"]="fixture-sender",
            ["Intelliman:Relay:RecoveryControl:Enabled"]="true",["Intelliman:Relay:DurableDispatch:Enabled"]="true",
            ["Intelliman:Relay:RecoveryControl:OperatorTenantId"]=actor.TenantId.ToString("D"),
            ["Intelliman:Relay:RecoveryControl:OperatorSubjectId"]=actor.SubjectId.ToString("D"),
            ["WHATSAPP_SENDER_OPERATOR_KEY"]=key,["Intelliman:Watchers:WhatsApp:Sources:fictional-source:AccountAlias"]="fixture-reader"
        };
        foreach(var (kind,route,source) in new[]{("WhatsApp","fixture-route",Source.SourceId),("FacebookPage","fixture-page-route",Page.SourceId)})
        {
            var prefix=$"Intelliman:Routes:{kind}:{route}:";
            config[prefix+"SourceId"]=source;config[prefix+"NextHop:Kind"]="Destination";
            for(int i=0;i<Destinations.Length;i++){config[prefix+$"NextHop:Destinations:{i}:GroupAlias"]=Destinations[i].DestinationId;
                config[prefix+$"NextHop:Destinations:{i}:AccountAlias"]="fixture-sender";}
        }
        builder.Configuration.AddInMemoryCollection(config);
        builder.Services.AddSingleton<IAzureTableClientFactory>(factory);
        builder.Services.AddSingleton<TimeProvider>(new Clock());
        builder.Services.AddSingleton(new SenderDestinations("fixture-sender",[KeyValuePair.Create("fixture-one","10001@g.us"),KeyValuePair.Create("fixture-two","10002@g.us")]));
        builder.Services.AddSingleton<IPublicationIntentStore>(new TablePublicationIntentStore(Repo<PublicationIntent>(factory,PublicationIntent.Table)));
        builder.Services.AddSingleton<ITargetDeliveryStore>(new TableTargetDeliveryStore(Repo<DispatchTargetManifest>(factory,TargetDeliveryRecord.Table),Repo<TargetDeliveryRecord>(factory,TargetDeliveryRecord.Table)));
        builder.Services.AddSingleton<IPublicationPayloadStore>(new BlobPublicationPayloadStore(new PayloadFiles(blobs)));
        RecoveryAdmissionEndpoint.Register(builder.Services,builder.Configuration.GetSection("Intelliman"),key);
        var profile=HostProfile.Create(new IntellimanOptions{Environment=DeploymentEnvironment.Test,Role=HostRole.Dispatcher});
        Assert.IsTrue(DashboardEndpoint.Register(builder,profile,true));
        var routes=new EdgeRoutes("fixture-revision",[DirectRoute.ForReferences(Source,"fixture-route",Destinations),
            DirectRoute.ForReferences(Page,"fixture-page-route",Destinations)]);
        builder.Services.AddSingleton(routes);builder.Services.AddSingleton<IDispatchBindingResolver>(new FictionalBindings(routes));
        var noProvider=new NoProvider();
        builder.Services.AddSingleton<IDurableDispatchTransport>(noProvider);builder.Services.AddSingleton<ITargetHistory>(noProvider);
        builder.Services.AddScoped<DurableDispatchCoordinator>();
        Assert.IsTrue(RecoveryReplayEndpoint.Register(builder,profile,true));
        // Real locator, publication/blob, target and gate adapters; the configured
        // binding verification is fictional and the transport cannot send.
        builder.Services.AddScoped<ReplayOriginalReader>(sp=>new(sp.GetRequiredService<IReplayOriginalLocator>(),
            sp.GetRequiredService<IPublicationIntentStore>(),sp.GetRequiredService<IPublicationPayloadStore>(),
            sp.GetRequiredService<ITargetDeliveryStore>(),(command,plan)=>
            {
                if(!routes.Admits(command))return false;
                TargetDeliveryLedger.RequireSamePlan(plan,TargetDeliveryLedger.FreezePlan(command,"fixture-sender",[new string('a',64),new string('b',64)]));
                return true;
            },sp.GetRequiredService<TimeProvider>()));
        builder.Services.AddSingleton<IRepository<FacebookPollProgress>>(Repo<FacebookPollProgress>(factory,FacebookPollProgress.Table));
        await using var app=builder.Build();
        app.Use((context,next)=>{context.Connection.RemoteIpAddress=IPAddress.Loopback;return next(context);});
        app.Services.GetRequiredService<DashboardEndpoint>().Map(app);
        app.Services.GetRequiredService<RecoveryAdmissionEndpoint>().Map(app);
        app.Services.GetRequiredService<RecoveryReplayEndpoint>().Map(app);
        await app.StartAsync(token);
        using var client=app.GetTestClient();client.BaseAddress=new Uri("http://localhost");
        var query=new DashboardQuery("TEST",SourceKey(Source),"fixture-route");
        Assert.AreEqual(HttpStatusCode.NotFound,(await client.PostAsJsonAsync(StatusPath,query,token)).StatusCode);
        client.DefaultRequestHeaders.Authorization=new AuthenticationHeaderValue("Bearer",key);
        client.DefaultRequestHeaders.Add("X-Intelliman-Operation","dashboard");
        Assert.AreEqual(HttpStatusCode.NotFound,(await client.PostAsJsonAsync(StatusPath,query with {Environment="PROD"},token)).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound,(await client.PostAsJsonAsync(StatusPath,query with {SourceKey=SourceKey(Foreign)},token)).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound,(await client.PostAsJsonAsync(StatusPath,query with {RouteId="fixture-other-route"},token)).StatusCode);
        Assert.AreEqual(0,factory.Calls);

        async Task<DashboardView> Read(DashboardQuery q)
        {
            using var response=await client.PostAsJsonAsync(StatusPath,q,token);
            Assert.AreEqual(HttpStatusCode.OK,response.StatusCode);
            Assert.IsTrue(response.Headers.CacheControl!.NoStore);
            var body=await response.Content.ReadAsStringAsync(token);
            Assert.IsFalse(body.Contains("fictional private payload",StringComparison.Ordinal));
            Assert.IsFalse(body.Contains("10001@g.us",StringComparison.Ordinal));
            Assert.IsFalse(body.Contains(foreign.Command.JobId,StringComparison.Ordinal));
            Assert.IsFalse(body.Contains(otherRoute.Command.JobId,StringComparison.Ordinal));
            return JsonSerializer.Deserialize<DashboardView>(body,Json)!;
        }
        var view=await Read(query);
        Assert.AreEqual(2,view.Jobs.Length);
        Assert.IsFalse(view.JobListingComplete);Assert.IsTrue(view.SourceObservationListingComplete);
        Assert.AreEqual(Now.AddMinutes(-2),view.Source.LastObservedAt);
        Assert.AreEqual(true,view.Source.LastPostSkipped);
        Assert.AreEqual(DashboardHostState.Unavailable,view.CloudDispatcher);
        Assert.AreEqual(DashboardHostState.Unavailable,view.EdgeRoleSource);
        Assert.AreEqual(RecoveryObservedSession.Working,view.Sender);
        Assert.AreEqual(RecoveryObservedSession.AuthenticationNeeded,view.Reader);
        Assert.AreEqual(RecoveryJobState.ProviderAccepted,view.Jobs.Single(x=>x.JobId==accepted.Command.JobId).Status.State);
        var missingView=view.Jobs.Single(x=>x.JobId==missing.Command.JobId);
        Assert.AreEqual(RecoveryJobState.Unavailable,missingView.Status.State);Assert.AreEqual(1,missingView.Status.UnknownTargets);
        Assert.IsFalse(view.Jobs.Any(x=>x.JobId==noBlob.Command.JobId));
        var selected=await Read(query with {JobId=accepted.Command.JobId,TargetKey=accepted.Plan.Targets[0].TargetKey});
        Assert.AreEqual(1,selected.Jobs.Length);Assert.AreEqual(1,selected.Jobs[0].Targets.Length);
        var page=await Read(new("TEST",SourceKey(Page),"fixture-page-route"));
        Assert.AreEqual(Now.AddMinutes(-3),page.Source.LastPagePollCompletedAt);Assert.IsNull(page.Reader);
        // Actual continuation beyond the 2x25 source scan limit, independently inserted.
        var batch=Enumerable.Range(0,51).Select(i=>new TableTransactionAction(TableTransactionActionType.Add,
            new TableEntity(SourceKey(Source),Digest("extra-"+i)){["ObservedAt"]=Now.AddMinutes(-4),["SkippedUnsupported"]=false})).ToArray();
        await observations.SubmitTransactionAsync(batch,token);
        var bounded=await Read(query with {JobId=accepted.Command.JobId});
        Assert.IsFalse(bounded.SourceObservationListingComplete);Assert.IsNull(bounded.Source.LastObservedAt);
        var readerRow=await monitors.GetEntityAsync<TableEntity>("TEST-reader-fixture-reader","monitor",cancellationToken:token);
        await monitors.DeleteEntityAsync(readerRow.Value.PartitionKey,readerRow.Value.RowKey,readerRow.Value.ETag,token);
        Assert.AreEqual(RecoveryObservedSession.Unavailable,(await Read(query with {JobId=accepted.Command.JobId})).Reader);
        // Selected jobs after the prior listing assertions, not an unbounded rescan.
        // One completed sibling must not turn an ambiguous or pending job into a success.
        (DispatchPostCommand Command,FrozenDispatchPlan Plan)? pendingSeed=null;
        foreach(var (shape,jobState,complete,active,uncertain) in StatusCases)
        {
            var seeded=shape==FixtureTarget.Complete?accepted:await SeedJob(tables,blobs,Source,"fixture-route",
                "status-"+shape,false,false,token,[FixtureTarget.Complete,shape]);
            if(shape==FixtureTarget.Pending)pendingSeed=seeded;
            var targetTable=tables.GetTableClient(TargetDeliveryRecord.Table);
            var beforeRows=new Dictionary<string,TableEntity>();
            foreach(var target in seeded.Plan.Targets)
                beforeRows.Add(target.TargetKey,(await targetTable.GetEntityAsync<TableEntity>(seeded.Command.JobId,target.TargetKey,cancellationToken:token)).Value);
            var status=(await Read(query with {JobId=seeded.Command.JobId})).Jobs.Single();
            Assert.AreEqual(jobState,status.Status.State,shape.ToString());Assert.AreEqual(2,status.Status.TotalTargets);
            Assert.AreEqual(complete,status.Status.CompletedTargets);Assert.AreEqual(active,status.Status.InFlightTargets);
            Assert.AreEqual(uncertain,status.Status.UncertainTargets);Assert.AreEqual(0,status.Status.UnknownTargets);
            var finished=status.Targets.Single(t=>t.TargetKey==seeded.Plan.Targets[0].TargetKey);
            Assert.AreEqual(RecoveryJobState.ProviderAccepted,finished.State);Assert.AreEqual(1,finished.AcceptedOperations);
            var other=status.Targets.Single(t=>t.TargetKey==seeded.Plan.Targets[1].TargetKey);
            Assert.AreEqual(jobState,other.State);Assert.AreEqual(shape==FixtureTarget.Complete?1:0,other.AcceptedOperations);
            Assert.AreEqual(1,other.OperationCount);
            var targetOnly=(await Read(query with {JobId=seeded.Command.JobId,TargetKey=other.TargetKey})).Jobs.Single();
            Assert.AreEqual(other,targetOnly.Targets.Single());
            foreach(var target in seeded.Plan.Targets)
                Assert.AreEqual(beforeRows[target.TargetKey].ETag,(await targetTable.GetEntityAsync<TableEntity>(seeded.Command.JobId,target.TargetKey,cancellationToken:token)).Value.ETag);
        }
        Assert.AreEqual(0,factory.MutatingCalls);
        Assert.AreEqual(physicalPublication.ETag,(await tables.GetTableClient(PublicationIntent.Table).GetEntityAsync<TableEntity>(publicationKey.Source,publicationKey.Post,cancellationToken:token)).Value.ETag);
        Assert.AreEqual(physicalTarget.ETag,(await tables.GetTableClient(TargetDeliveryRecord.Table).GetEntityAsync<TableEntity>(accepted.Command.JobId,accepted.Plan.Targets[0].TargetKey,cancellationToken:token)).Value.ETag);

        // One explicit pause of a fictional gate only; never resume or send.
        var actionId=Guid.NewGuid();var action=new {actionId=actionId.ToString("D"),reason="Fictional dashboard fixture pause"};
        int reads=factory.Calls;
        Assert.AreEqual(HttpStatusCode.NotFound,await PostBoundedPauseAsync(client,action,token));
        Assert.AreEqual(reads,factory.Calls);
        client.DefaultRequestHeaders.Remove("X-Intelliman-Operation");client.DefaultRequestHeaders.Add("X-Intelliman-Operation","pause");
        client.DefaultRequestHeaders.Authorization=new AuthenticationHeaderValue("Bearer",new string('b',64));
        Assert.AreEqual(HttpStatusCode.NotFound,await PostBoundedPauseAsync(client,action,token));
        Assert.AreEqual(reads,factory.Calls);
        client.DefaultRequestHeaders.Authorization=new AuthenticationHeaderValue("Bearer",key);
        Assert.AreEqual(HttpStatusCode.OK,await PostBoundedPauseAsync(client,action,token));
        Assert.AreEqual(HttpStatusCode.OK,await PostBoundedPauseAsync(client,action,token));
        var gate=await gateTable.GetEntityAsync<TableEntity>(gatePartition,"gate",cancellationToken:token);
        var persisted=JsonSerializer.Deserialize<RecoveryGate>(gate.Value.GetString("StateJson")!,StateJson)!;
        Assert.IsTrue(persisted.Paused);Assert.AreEqual(1L,persisted.Version);Assert.AreNotEqual(before.Value.ETag,gate.Value.ETag);
        var audit=await gateTable.GetEntityAsync<TableEntity>(gatePartition,"action-"+actionId.ToString("N"),cancellationToken:token);
        var receipt=JsonSerializer.Deserialize<RecoveryActionAudit>(audit.Value.GetString("StateJson")!,StateJson)!;
        Assert.AreEqual(actionId,receipt.Action.ActionId);Assert.AreEqual(actor,receipt.Action.Actor);
        Assert.AreEqual(RecoveryActionKind.PauseAdmission,receipt.Action.Kind);Assert.AreEqual(1L,receipt.GateVersion);
        Assert.AreEqual(1,factory.MutatingCalls);

        // Existing same-job resume path, real original locator and audit store.
        // Gate stays paused: even a valid explicit request cannot obtain a permit.
        const string resumePath="/operator/recovery/resume-job";
        var pendingJob=pendingSeed??throw new InvalidOperationException("Missing pending fixture seed.");
        Guid resumeId=Guid.NewGuid();string targetKey=pendingJob.Plan.Targets[1].TargetKey;
        string sourceKey=SourceKey(Source),jobId=pendingJob.Command.JobId;
        var pendingPhysical=(await tables.GetTableClient(TargetDeliveryRecord.Table).GetEntityAsync<TableEntity>(jobId,targetKey,cancellationToken:token)).Value;
        var request=new {actionId=resumeId,reason="Fictional paused same-job resume",sourceKey,jobId,targetKey,confirm=true};
        client.DefaultRequestHeaders.Remove("X-Intelliman-Operation");client.DefaultRequestHeaders.Add("X-Intelliman-Operation","recovery");
        client.DefaultRequestHeaders.Authorization=new AuthenticationHeaderValue("Bearer",new string('b',64));
        reads=factory.Calls;
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await client.PostAsJsonAsync(resumePath,request,token)).StatusCode);
        Assert.AreEqual(reads,factory.Calls);
        client.DefaultRequestHeaders.Authorization=new AuthenticationHeaderValue("Bearer",key);
        Assert.AreEqual(HttpStatusCode.BadRequest,(await client.PostAsJsonAsync(resumePath,request with {confirm=false},token)).StatusCode);
        Assert.AreEqual(reads,factory.Calls);
        Assert.AreEqual(HttpStatusCode.Conflict,(await client.PostAsJsonAsync(resumePath,request with {sourceKey=SourceKey(Foreign)},token)).StatusCode);
        Assert.AreEqual(reads,factory.Calls);
        async Task<DurableDispatchTargetResult> Resume(object input)
        {
            using var reply=await client.PostAsJsonAsync(resumePath,input,token);
            Assert.AreEqual(HttpStatusCode.OK,reply.StatusCode);
            return (await reply.Content.ReadFromJsonAsync<DurableDispatchTargetResult>(StateJson,token))!;
        }
        var resumed=await Resume(request);
        Assert.AreEqual(new DurableDispatchTargetResult(targetKey,DurableDispatchOutcome.Retryable,0),resumed);
        Assert.AreEqual(resumed,await Resume(request));
        Assert.AreEqual(HttpStatusCode.Conflict,(await client.PostAsJsonAsync(resumePath,request with {reason="Changed reason"},token)).StatusCode);
        var resumeAudit=(await gateTable.GetEntityAsync<TableEntity>(gatePartition,"action-"+resumeId.ToString("N"),cancellationToken:token)).Value;
        var resumeReceipt=JsonSerializer.Deserialize<RecoveryActionAudit>(resumeAudit.GetString("StateJson")!,StateJson)!;
        Assert.AreEqual(actor,resumeReceipt.Action.Actor);Assert.AreEqual(resumeId,resumeReceipt.Action.ActionId);
        Assert.AreEqual(RecoveryActionKind.ResumeJob,resumeReceipt.Action.Kind);Assert.AreEqual(jobId,resumeReceipt.OriginalJobId);
        Assert.AreEqual(targetKey,resumeReceipt.Action.TargetKey);Assert.AreEqual(pendingJob.Plan.PlanSha256,resumeReceipt.FrozenPlanDigest);
        Assert.IsNull(resumeReceipt.NewReplayRequestId);Assert.AreEqual(2L,resumeReceipt.GateVersion);
        var stillPaused=(await gateTable.GetEntityAsync<TableEntity>(gatePartition,"gate",cancellationToken:token)).Value;
        var afterResume=JsonSerializer.Deserialize<RecoveryGate>(stillPaused.GetString("StateJson")!,StateJson)!;
        Assert.IsTrue(afterResume.Paused);Assert.AreEqual(2L,afterResume.Version);Assert.AreNotEqual(gate.Value.ETag,stillPaused.ETag);
        Assert.AreEqual(pendingPhysical.ETag,(await tables.GetTableClient(TargetDeliveryRecord.Table).GetEntityAsync<TableEntity>(jobId,targetKey,cancellationToken:token)).Value.ETag);
        Assert.AreEqual(2,factory.MutatingCalls);Assert.AreEqual(0,noProvider.Calls);
        var physicalGateRows=gateTable.QueryAsync<TableEntity>(filter:TableClient.CreateQueryFilter($"PartitionKey eq {gatePartition}"),cancellationToken:token);
        var ids=new List<string>();await foreach(var row in physicalGateRows)ids.Add(row.RowKey);
        CollectionAssert.AreEquivalent(new[]{"gate","action-"+actionId.ToString("N"),"action-"+resumeId.ToString("N")},ids.ToArray());
        // No provider or app state mutation. The account and identity are disposed by
        // the separately approved deployment owner, not this process.
        Console.WriteLine("Dashboard fictional persisted source/job/target/session status, bounded authorization, paused gate and same-job no-send resume audit verified.");
    }
}
#endif
