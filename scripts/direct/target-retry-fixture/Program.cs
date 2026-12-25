using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Azure.Data.Tables;
using Azure.Identity;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Direct;
using Intelliman.Core.Recovery;
using Intelliman.Server.Direct;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Logging.Abstractions;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.Messaging.Dapr;

internal static class RetryProof
{
    internal static readonly JsonSerializerOptions Json=new(JsonSerializerDefaults.Web);
    internal static void Check(bool ok,string label){if(!ok)throw new InvalidDataException(label);}
    private static readonly DateTimeOffset Start=new(2026,12,25,0,0,0,TimeSpan.Zero);
    internal static readonly DispatchPostCommand Command=DispatchPostCommand.Create("fixture-route","fixture-rev",
        new(new(SourceKind.FacebookPage,"fixture-page"),"fictional-post",Start,Start,"fictional album",
            [MediaReference.Create("image/jpeg",[255,216,255,1]),MediaReference.Create("image/jpeg",[255,216,255,2])]),
        [new("partial","fixture-sender"),new("sibling","fixture-sender")]);
    private static readonly byte[] Payload=JsonSerializer.SerializeToUtf8Bytes(Command,Json);
    private static readonly byte[] Envelope=JsonSerializer.SerializeToUtf8Bytes(new {specversion="1.0",type="com.dapr.event.sent",id="fictional-event",source="fixture-edge",pubsubname="fixture-bus",topic="dispatchpostcommand",datacontenttype="application/json",data=Command},Json);
    private static readonly DeadLetterScope Scope=new(DeploymentEnvironment.Test,"intelliman-sb-test",RelayQueue.Dispatch);
    private static readonly Guid Tenant=Guid.Parse("11111111-1111-1111-1111-111111111111"),Subject=Guid.Parse("22222222-2222-2222-2222-222222222222"),Repair=Guid.Parse("33333333-3333-3333-3333-333333333333");
    private static string Hash(string text)=>Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(text)));
    private static readonly string[] Bindings=[Hash("fictional-binding-partial"),Hash("fictional-binding-sibling")];
    private static readonly FrozenDispatchPlan Plan=TargetDeliveryLedger.FreezePlan(Command,"fixture-sender",Bindings);
    private static readonly FrozenTarget Partial=Plan.Targets.Single(t=>t.GroupAlias=="partial"),Sibling=Plan.Targets.Single(t=>t.GroupAlias=="sibling");
    private static readonly TargetRetryPolicy Original=new(2,7,14),Changed=new(5,1,2);

    public static async Task<int> Main(string[] args)
    {
        try
        {
            using var budget=new CancellationTokenSource(TimeSpan.FromMinutes(4));
            if(args is ["--self-test"])
            {
                using var fake=new OfflineWire();await RunAsync(fake,fake.Physical,budget.Token,"synthetic");
                Console.WriteLine("PASS offline target retry mapped callback, native SDK transport fixture; no Azure/provider");return 0;
            }
#if FIXTURE_OFFLINE
            throw new InvalidOperationException("Offline build only");
#else
            if(args is not ["--execute", "intellimanstdtest", var nonce,var id]||nonce.Length!=16||!nonce.All(char.IsAsciiHexDigitLower)||!Guid.TryParseExact(id,"D",out Guid client)||client==Guid.Empty)throw new InvalidOperationException("Exact TEST fixture scope required");
            var service=new TableServiceClient(new Uri("https://intellimanstdtest.table.core.windows.net"),new ManagedIdentityCredential(ManagedIdentityId.FromUserAssignedClientId(client.ToString("D"))),new TableClientOptions{Retry={MaxRetries=0,NetworkTimeout=TimeSpan.FromSeconds(15)},Diagnostics={IsLoggingContentEnabled=false}});
            string physical="im116r"+nonce;await RunAsync(new FixtureFactory(service,physical),service.GetTableClient(physical),budget.Token,"actual");
            Console.WriteLine("PASS actual isolated target retry custody; loopback callback and fictional transport only");return 0;
#endif
        }
        catch(Exception e){if(args is ["--self-test"])Console.Error.WriteLine(e);else Console.Error.WriteLine($"FAIL {e.GetType().Name}: fixture not verified");return 1;}
    }
    internal static bool AllowedPartition(string? partition)=>partition==null||partition==Command.JobId||partition==TargetRecoveryCursor.Partition;
    private sealed class FixtureFactory(TableServiceClient service,string physical):IAzureTableClientFactory
    {
        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,string table,string? partition=null,CancellationToken cancellationToken=default)
        {Check(table==TargetDeliveryRecord.Table&&AllowedPartition(partition)&&permissions.Any()&&permissions.All(p=>p is DatabasePermissions.Query or DatabasePermissions.Add or DatabasePermissions.Update),"fixture table scope");return Task.FromResult<TableServiceClient>(new Map(service,physical));}
    }
    private sealed class Map(TableServiceClient service,string physical):TableServiceClient
    {public override TableClient GetTableClient(string tableName)=>tableName==TargetDeliveryRecord.Table?service.GetTableClient(physical):throw new InvalidOperationException("fixture table denied");}
    private sealed class Clock:TimeProvider { public DateTimeOffset Now=Start;public override DateTimeOffset GetUtcNow()=>Now; }
    private static CloudTableRepository<T> Repo<T>(IAzureTableClientFactory factory) where T:class,new()=>new(factory,NullLogger<CloudTableRepository<T>>.Instance){TableName=TargetDeliveryRecord.Table};
    private static TableTargetDeliveryStore Store(IAzureTableClientFactory factory)=>new(Repo<DispatchTargetManifest>(factory),Repo<TargetDeliveryRecord>(factory));
    private static TableTargetRecoveryScan Scan(IAzureTableClientFactory factory)=>new(factory,Repo<TargetRecoveryCursor>(factory));
    private static TargetRetryPolicy Configured(TargetRetryPolicy policy)
    {
        // Use exact product configuration registration without constructing or
        // starting its unrelated provider/recovery host services.
        var cfg=new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string,string?>{
            ["Environment"]="TEST",["Dispatch:Enabled"]="true",["Relay:PublicationRecovery:Enabled"]="true",
            ["Relay:DurableDispatch:MaximumAttemptsPerOperation"]=policy.AttemptLimit.ToString(System.Globalization.CultureInfo.InvariantCulture),
            ["Relay:DurableDispatch:InitialRetryBackoffSeconds"]=policy.InitialBackoffSeconds.ToString(System.Globalization.CultureInfo.InvariantCulture),
            ["Relay:DurableDispatch:MaximumRetryBackoffSeconds"]=policy.MaximumBackoffSeconds.ToString(System.Globalization.CultureInfo.InvariantCulture)}).Build();
        var services=new ServiceCollection();services.AddDurableDispatchRuntime(cfg,Hash("fictional-account"));
        var actual=(TargetRetryPolicy)services.Single(s=>s.ServiceType==typeof(TargetRetryPolicy)).ImplementationInstance!;Check(actual==policy,"runtime policy config");return actual;
    }
    private sealed class Host(WebApplication app,HttpClient client):IAsyncDisposable
    {
        public async Task<string> Callback(CancellationToken token)
        {using var body=new ByteArrayContent(Envelope);body.Headers.ContentType=new("application/json");using var response=await client.PostAsync("/dapr/receive",body,token);Check(response.StatusCode==HttpStatusCode.OK,"callback HTTP status");using var doc=JsonDocument.Parse(await response.Content.ReadAsStringAsync(token));return doc.RootElement.GetProperty("status").GetString()!;}
        public async Task<TargetRecoveryReceipt> Sweep(CancellationToken token){await using var scope=app.Services.CreateAsyncScope();return await scope.ServiceProvider.GetRequiredService<TargetRecovery>().SweepAsync(2,10,token);}
        public async Task<DurableDispatchRepairResult> Execute(DeadLetterRepairIntent grant,CancellationToken token){await using var scope=app.Services.CreateAsyncScope();return await scope.ServiceProvider.GetRequiredService<DurableDispatchCoordinator>().RunRepairAsync(Scope,grant.OwnershipKey,Repair,Tenant,Subject,token);}
        public async ValueTask DisposeAsync(){client.Dispose();using var stop=new CancellationTokenSource(TimeSpan.FromSeconds(10));await app.StopAsync(stop.Token);await app.DisposeAsync();}
    }
    private static async Task<Host> Open(IAzureTableClientFactory factory,Script script,Clock clock,TargetRetryPolicy policy,CancellationToken token)
    {
        var builder=WebApplication.CreateSlimBuilder(new WebApplicationOptions{Args=[],ApplicationName=typeof(RetryProof).Assembly.GetName().Name});
        builder.Configuration.Sources.Clear();builder.Configuration.AddInMemoryCollection();builder.Logging.ClearProviders();builder.WebHost.UseUrls("http://127.0.0.1:0");
        var authority=new Authority();var services=builder.Services;services.AddSingleton<TimeProvider>(clock);services.AddSingleton(Configured(policy));
        services.AddSingleton<IPublicationIntentStore>(authority);services.AddSingleton<IPublicationPayloadStore>(authority);services.AddSingleton<IDispatchBindingResolver>(authority);
        services.AddSingleton<IDurableDispatchTransport>(script);services.AddSingleton<IDispatchAdmissionGate>(script);services.AddSingleton<IDeadLetterRepairIntentStore>(script);services.AddSingleton<ITargetHistory,UnavailableWahaTargetHistory>();
        services.AddScoped<ITargetDeliveryStore>(_=>Store(factory));services.AddScoped<ITargetRecoveryScan>(_=>Scan(factory));services.AddScoped<DurableDispatchCoordinator>();services.AddScoped<TargetRecovery>();services.AddScoped<IDaprQueueHandler<DispatchPostCommand>,DurableQueueDispatch>();
        var app=builder.Build();app.MapDaprQueue(new DaprQueue<DispatchPostCommand>("fixture-local",Scope.QueueName),"fixture-edge","fixture-bus");
        await app.StartAsync(token);var address=new Uri(app.Urls.Single());Check(address.Scheme=="http"&&address.Host=="127.0.0.1"&&address.Port>0,"loopback-only callback");
        return new(app,new HttpClient(new SocketsHttpHandler{UseProxy=false,AllowAutoRedirect=false}){BaseAddress=address,Timeout=TimeSpan.FromSeconds(40)});
    }
    private static async Task RunAsync(IAzureTableClientFactory factory,TableClient physical,CancellationToken token,string stage)
    {
        await foreach(var _ in physical.QueryAsync<TableEntity>(maxPerPage:1,cancellationToken:token))throw new InvalidOperationException("fixture table not empty");
        var clock=new Clock();var script=new Script(clock);var initialHost=await Open(factory,script,clock,Original,token);
        TargetDeliveryState initial,sibling;string manifestTag;
        await using(initialHost)
        {
            Check(await initialHost.Callback(token)=="RETRY","initial Dapr unfinished");
            initial=await Read(factory,Partial,token);sibling=await Read(factory,Sibling,token);
            Check(initial is {State:TargetState.Ready,Index:1,Attempts:1}&&initial.RetryPolicy==Original&&initial.RetryNotBefore==Start.AddSeconds(7)&&initial.Receipts.Length==1,"frozen due and partial receipt");
            Check(sibling is {State:TargetState.Complete,Index:2}&&sibling.Receipts.Length==2&&sibling.RetryPolicy==Original&&script.Calls.Count==4&&script.GateCalls==4,"completed sibling and exact first fanout");
            manifestTag=await Physical(physical,initial,sibling,false,token);
            Check(await initialHost.Callback(token)=="RETRY","immediate callback does not acknowledge");
            var early=await initialHost.Sweep(token);Check(early is {Examined:0,Jobs:0,ReachedEnd:true}&&script.Calls.Count==4&&script.GateCalls==4,"immediate scan no due claims");
            Check(Same(await Read(factory,Partial,token),initial)&&Same(await Read(factory,Sibling,token),sibling)&&await Physical(physical,initial,sibling,true,token)==manifestTag,"no state mutation before due");
            Console.WriteLine($"EVIDENCE {stage} deferred cap=2 initialBackoff=7 maxBackoff=14 attempts=1 partialReceipt=1 siblingReceipts=2 callback=RETRY sweepExamined=0 providerCalls=4 gateCalls=4 targetETagsUnchanged=true");
        }
        // Recreate HTTP host, DI, repos, immutable source authority and coordinator;
        // the actual Table is the only target custody across this restart.
        await using var restarted=await Open(factory,script,clock,Changed,token);
        clock.Now=initial.RetryNotBefore!.Value.AddSeconds(-1);
        Check(await restarted.Callback(token)=="RETRY"&&(await restarted.Sweep(token)).Examined==0&&script.Calls.Count==4&&script.GateCalls==4,"changed config cannot shorten prior due");
        Check(Same(await Read(factory,Partial,token),initial)&&Same(await Read(factory,Sibling,token),sibling)&&await Physical(physical,initial,sibling,true,token)==manifestTag,"persisted old policy and ETags after restart");
        clock.Now=initial.RetryNotBefore.Value;
        var due=await restarted.Sweep(token);Check(due is {Examined:1,Jobs:1,Unresolved:1,ReachedEnd:true}&&script.Calls.Count==5&&script.GateCalls==5,"exact due query one new attempt");
        var exhausted=await Read(factory,Partial,token);Check(exhausted is {State:TargetState.Ready,Attempts:2,Index:1,RetryNotBefore:null}&&TargetDeliveryLedger.IsExhausted(exhausted)&&exhausted.RetryPolicy==Original&&exhausted.Receipts.SequenceEqual(initial.Receipts)&&exhausted.StoreETag!=initial.StoreETag,"exhaustion uses original cap and preserves partial receipt");
        Check(Same(await Read(factory,Sibling,token),sibling)&&await Physical(physical,exhausted,sibling,true,token)==manifestTag,"physical exhaustion and sibling unchanged");
        var stale=TargetDeliveryLedger.Admit(initial,clock.Now,"fictional-stale").State;
        Check(!await Store(factory).TryReplaceAsync(initial,stale,token)&&Same(await Read(factory,Partial,token),exhausted),"real stale ETag rejected");
        clock.Now=clock.Now.AddMinutes(10);Check(await restarted.Callback(token)=="RETRY"&&(await restarted.Sweep(token)).Examined==0&&script.Calls.Count==5&&script.GateCalls==5,"no auto attempt beyond frozen cap");
        Console.WriteLine($"EVIDENCE {stage} restarted configuredCap=5 frozenCap=2 beforeDueExamined=0 dueExamined=1 attempts=2 exhausted=true staleETagRejected=true originalPartialReceipt=true siblingETagUnchanged=true providerCalls=5 gateCalls=5");
        var authority=new Authority();var decoder=new DaprDispatchDeadLetterDecoder("fixture-edge","fixture-bus");
        var inspection=new DeadLetterInspection(Scope,script,decoder,new DurableDeadLetterRecoveryState(Scope,decoder,authority,authority,Store(factory),(c,p)=>c.JobId==Command.JobId&&p.PlanSha256==Plan.PlanSha256,clock),script);
        var evidence=(await inspection.InspectAsync(0,1,token)).Items.Single();var request=script.ApprovedPreview=new(evidence,RepairAction.ResumeExhausted,"fictional-explicit-approval",Partial.TargetKey);
        var preview=await inspection.PreviewRepairAsync(request,token);var repair=script.ApprovedRepair=new(Repair,Tenant,Subject,"fictional approved same-job repair",request,preview.OwnershipSha256!);
        var grant=await new DeadLetterRepairAdmission(inspection,script,script,clock).RecordAsync(repair,token);Check(grant.GrantedAttempt==3&&grant.TargetETag==exhausted.StoreETag,"exact one extra attempt after cap2");
        script.RepairAllowed=true;var repaired=await restarted.Execute(grant,token);Check(repaired.OperationAccepted&&repaired.GrantConsumed,"one repair accepted fictionally");
        var done=await Read(factory,Partial,token);Check(done is {State:TargetState.Complete,Index:2}&&done.RetryPolicy==Original&&done.LastRepairClaim?.GrantedAttempt==3&&done.Receipts[0]==initial.Receipts[0]&&done.Receipts[1].Attempt==3&&done.Receipts[1].RepairId==Repair,"persist repair consumed with accepted receipt");
        Check((await restarted.Execute(grant,token)).OperationAccepted&&await restarted.Callback(token)=="SUCCESS"&&(await restarted.Sweep(token)).Examined==0&&script.Calls.Count==6&&script.GateCalls==6,"same grant readback only and final callback succeeds");
        Check(Same(await Read(factory,Partial,token),done)&&Same(await Read(factory,Sibling,token),sibling)&&await Physical(physical,done,sibling,true,token)==manifestTag,"all final physical records and ETags exact");
        Check(script.Calls.SequenceEqual(new[]{("partial",0),("partial",1),("sibling",0),("sibling",1),("partial",1),("partial",1)}),"exact scripted attempts only");
        Console.WriteLine($"EVIDENCE {stage} repair grantedAttempt=3 sameJob=true consumed=true repeatReadbackOnly=true finalCallback=SUCCESS finalSweepExamined=0 targetRows=2 manifestRows=1 cursorRows=1 providerCalls=6 gateCalls=6 earlierReceiptsUnchanged=true siblingETagUnchanged=true");
    }
    private static bool Same(TargetDeliveryState a,TargetDeliveryState b)=>JsonSerializer.Serialize(a,Json)==JsonSerializer.Serialize(b,Json);
    private static async Task<TargetDeliveryState> Read(IAzureTableClientFactory f,FrozenTarget t,CancellationToken token)=>await Store(f).ReadAsync(t.JobId,t.TargetKey,token)??throw new InvalidDataException("missing target");
    private static async Task<string> Physical(TableClient physical,TargetDeliveryState partial,TargetDeliveryState sibling,bool cursor,CancellationToken token)
    {
        List<TableEntity> rows=[];await foreach(var r in physical.QueryAsync<TableEntity>(maxPerPage:5,cancellationToken:token)){Check(rows.Count<4&&r.ETag.ToString() is {Length:>0} tag&&tag!="*"&&r.GetInt32("SchemaVersion")==1,"physical row bound/tag/schema");rows.Add(r);}
        Check(rows.Count==(cursor?4:3),"exact row count");var manifest=rows.Single(r=>r.PartitionKey==Command.JobId&&r.RowKey==DispatchTargetManifest.Row);Check(manifest.GetString("PlanSha256")==Plan.PlanSha256,"exact manifest");
        foreach(var t in new[]{partial,sibling})
        {var r=rows.Single(r=>r.PartitionKey==Command.JobId&&r.RowKey==t.Target.TargetKey);var state=JsonSerializer.Deserialize<TargetDeliveryState>(r.GetString("StateJson")!,Json)! with{StoreETag=r.ETag.ToString()};var index=TargetRecoveryIndex.From(t);Check(Same(state,t)&&r.GetString("SnapshotSha256")==t.Target.SnapshotSha256&&r.GetBoolean("RecoveryEligible")==index.Eligible&&r.GetDateTimeOffset("RecoveryNotBefore")==index.NotBefore&&r.GetDateTimeOffset("RecoveryUntil")==index.Until,"physical exact target/index/ETag");}
        if(cursor){var r=rows.Single(r=>r.PartitionKey==TargetRecoveryCursor.Partition&&r.RowKey==TargetRecoveryCursor.Row);Check(r.GetInt64("Version")>=1&&r.GetString("Continuation")==null&&r.GetDateTimeOffset("Cutoff")==null,"physical cursor complete");}return manifest.ETag.ToString();
    }
    private sealed class Authority:IPublicationIntentStore,IPublicationPayloadStore,IDispatchBindingResolver
    {
        private readonly PublicationIntent intent=PublicationIntentTransitions.Acknowledge(PublicationIntentTransitions.Claim(PublicationIntentTransitions.Create(Command,Payload,Start),Start,TimeSpan.FromMinutes(1))!,Start);
        public Task<StoredPublicationIntent?> ReadAsync(string source,string post,CancellationToken token)=>Task.FromResult<StoredPublicationIntent?>(source==intent.Source&&post==intent.Post?new(intent,"fictional-immutable-publication"):null);
        public Task<bool> TryCreateAsync(PublicationIntent value,CancellationToken token)=>throw new NotSupportedException();public Task<bool> TryReplaceAsync(string etag,PublicationIntent value,CancellationToken token)=>throw new NotSupportedException();
        public Task PutAsync(string sha,ReadOnlyMemory<byte> bytes,CancellationToken token)=>throw new NotSupportedException();
        public Task<byte[]> ReadAsync(string sha,int length,CancellationToken token){Check(sha==intent.PayloadSha256&&length==Payload.Length,"fictional immutable input exact");return Task.FromResult(Payload.ToArray());}
        public Task<VerifiedDispatchRoute> ResolveAsync(DispatchPostCommand command,CancellationToken token){Check(command.JobId==Command.JobId&&command.ConfigurationVersion==Command.ConfigurationVersion,"fixture immutable owning binding");return Task.FromResult(new VerifiedDispatchRoute(Command.ConfigurationVersion,Command.RouteId,Command.Post.Source,[..Command.Destinations.Select((d,i)=>new VerifiedDispatchBinding("fixture-sender",d.DestinationId,Bindings[i],true))]));}
    }
    private sealed class Script(Clock clock):IDurableDispatchTransport,IDispatchAdmissionGate,IDeadLetterPeekTransport,IDeadLetterReceiptVerifier,IConfirmedDeadLetterRepairVerifier,IDeadLetterRepairIntentStore
    {
        internal List<(string,int)> Calls=[];internal int GateCalls;internal bool RepairAllowed;internal DeadLetterRepairRequest? ApprovedPreview;internal ConfirmedDeadLetterRepair? ApprovedRepair;private DeadLetterRepairIntent? intent;
        public Task<DispatchAdmissionPermit?> TryGrantAsync(DispatchPostCommand command,StoredPublicationIntent publication,FrozenDispatchPlan plan,TargetDeliveryState target,string claimId,Guid? repairId,CancellationToken token)
        {Check(command.JobId==Command.JobId&&plan.PlanSha256==Plan.PlanSha256&&(!repairId.HasValue||repairId==Repair),"fictional gate scope");GateCalls++;return Task.FromResult<DispatchAdmissionPermit?>(new(command.JobId,target.Target.TargetKey,target.Version,target.StoreETag!,claimId,clock.Now.AddSeconds(20)));}
        public Task<DispatchSubmissionResult> SubmitAsync(DispatchSubmissionRequest request,CancellationToken token)
        {token.ThrowIfCancellationRequested();Check(request.Command.JobId==Command.JobId&&request.SubmitDeadline>clock.Now,"scripted deadline");Calls.Add((request.Target.GroupAlias,request.OperationIndex));bool refuse=request.Target.GroupAlias=="partial"&&request.OperationIndex==1&&!RepairAllowed;return Task.FromResult<DispatchSubmissionResult>(refuse?new(DispatchSubmissionOutcome.ProvenBeforeSubmitFailure):new(DispatchSubmissionOutcome.ProviderAccepted,request.Target.BindingSha256,Hash("fictional-receipt-"+Calls.Count)));}
        public Task<IReadOnlyList<PeekedDeadLetter>> PeekAsync(DeadLetterScope scope,long sequence,int maximum,CancellationToken token){Check(scope==Scope&&maximum is>=1 and<=50,"fictional DLQ scope");return Task.FromResult<IReadOnlyList<PeekedDeadLetter>>(sequence<=20?[new(20,Envelope,"MaxDeliveryCountExceeded",3,Hash("fictional-broker-id"))]:[]);}
        public Task<bool> AuthorizesAsync(DeadLetterRepairRequest r,CancellationToken token)=>Task.FromResult(r==ApprovedPreview);public Task<bool> AuthorizesAsync(ConfirmedDeadLetterRepair r,CancellationToken token)=>Task.FromResult(r==ApprovedRepair);
        public Task<DeadLetterRepairIntent?> ReadAsync(string scope,string key,CancellationToken token)=>Task.FromResult(intent?.ScopeKey==scope&&intent.OwnershipKey==key?intent:null);
        public Task<bool> TryCreateAsync(DeadLetterRepairIntent value,CancellationToken token){if(intent!=null)return Task.FromResult(false);intent=value with{ETag="fictional-durable-grant-etag"};return Task.FromResult(true);}
    }
}
