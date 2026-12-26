using System.Diagnostics;
using System.Text;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting.Server;
using Microsoft.AspNetCore.Hosting.Server.Features;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Logging;
using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text.Json;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Direct;
using Intelliman.Core.Recovery;
using Intelliman.Server.Recovery;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class DeadLetterOperatorEndpointTests
{
    private const string Section = "Intelliman:DeadLetterOperator:";
    private const string Path = "/operator/dead-letter";
    private static readonly string OperatorKey = new('a',64), Fingerprint = new('c',64);
    private static readonly Guid Tenant = Guid.NewGuid(), Subject = Guid.NewGuid();
    private static readonly DateTimeOffset Now = new(2026,12,25,0,0,0,TimeSpan.Zero);
    private static readonly DeadLetterScope Scope = new(DeploymentEnvironment.Test,"intelliman-sb-test",RelayQueue.Dispatch);

    private static Dictionary<string,string?> Settings() => new()
    {
        ["Intelliman:Environment"] = "Test", ["Intelliman:Role"] = "Dispatcher",
        [Section+"Enabled"] = "true", [Section+"Namespace"] = DeadLetterOperatorEndpoint.Namespace,
        [Section+"TableEndpoint"] = DeadLetterOperatorEndpoint.TableEndpoint,
        [Section+"BlobEndpoint"] = DeadLetterOperatorEndpoint.BlobEndpoint,
        ["WHATSAPP_SENDER_OPERATOR_KEY"] = OperatorKey,
        ["Intelliman:Relay:RecoveryControl:OperatorTenantId"] = Tenant.ToString("D"), ["Intelliman:Relay:RecoveryControl:OperatorSubjectId"] = Subject.ToString("D"),
        [Section+"ClientId"] = Guid.NewGuid().ToString("D"), [Section+"PublisherApp"] = "edge",
        [Section+"PublisherComponent"] = "producer", [Section+"CatalogAccountFingerprint"] = Fingerprint,
        [Section+"RoutingRevision"] = "rev", [Section+"AccountAlias"] = "sender",
        [Section+"Routes:WhatsApp:route:SourceId"] = "source", [Section+"Routes:WhatsApp:route:Destinations:0"] = "one",
        [Section+"Destinations:one:GroupId"] = "123456@g.us"
    };

    private sealed class Fixture : IDeadLetterEvidenceTransport, IPublicationIntentStore, IPublicationPayloadStore,
        ITargetDeliveryStore, IDeadLetterRepairIntentStore
    {
        internal int Peeks, Creates;
        internal long Sequence = 20;
        internal DeadLetterRepairIntent? Intent;
        internal readonly DispatchPostCommand Command;
        internal readonly PublicationIntent Publication;
        internal readonly byte[] Payload, Envelope;
        internal readonly FrozenDispatchPlan Plan;
        internal TargetDeliveryState State;
        public Fixture()
        {
            Command = DispatchPostCommand.Create("route","rev",new(new(SourceKind.WhatsApp,"source"),"fixture-post",Now,Now,"private fixture text",[]),
                [new("one")]);
            Payload = JsonSerializer.SerializeToUtf8Bytes(Command,JsonSerializerOptions.Web);
            Publication = PublicationIntentTransitions.Claim(PublicationIntentTransitions.Create(Command,Payload,Now),Now,TimeSpan.FromMinutes(1))!;
            string binding = Convert.ToHexStringLower(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(
                new { Schema=1, Account="sender", Alias="one", Address="123456@g.us", Fingerprint })));
            Plan = TargetDeliveryLedger.FreezePlan(Command,"sender",[binding]);
            State = TargetDeliveryLedger.Initial(Plan.Targets[0]) with { StoreETag = "initial" };
            for (int i=0;i<3;i++)
            {
                var claim = TargetDeliveryLedger.Admit(State,Now,Guid.NewGuid().ToString("N")).State;
                State = TargetDeliveryLedger.RefuseBeforeSubmit(claim,claim.Version,claim.ClaimId!,Now) with { StoreETag = "tag-"+i };
            }
            Envelope = JsonSerializer.SerializeToUtf8Bytes(new { specversion="1.0",type="com.dapr.event.sent",id="event",source="edge",
                pubsubname="producer",topic=Scope.QueueName,datacontenttype="application/json",data=Command },JsonSerializerOptions.Web);
        }

        public Task<IReadOnlyList<PeekedDeadLetter>> PeekAsync(DeadLetterScope scope,long sequence,int max,CancellationToken token)
        {
            Assert.AreEqual(Scope,scope);
            Assert.IsTrue(max <= 50);
            Peeks++;
            return Task.FromResult<IReadOnlyList<PeekedDeadLetter>>(sequence <= Sequence
                ? [new(Sequence,Envelope,"MaxDeliveryCountExceeded",10,new string('e',64))] : []);
        }
        private const string Reference = "opaque-source-fixture";
        private OpaqueDeadLetterObservation Observation => new(new string('f',64), Reference,Envelope,Envelope.Length,
            false,"MaxDeliveryCountExceeded",10,new string('e',64));
        public Task<OpaqueDeadLetterPage> InspectAsync(DeadLetterScope scope,string? continuation,int max,CancellationToken token)
        {
            Assert.AreEqual(Scope,scope); Peeks++;
            return Task.FromResult(new OpaqueDeadLetterPage(continuation == null ? [Observation] : [],
                continuation == null ? "opaque-next" : null));
        }
        public Task<OpaqueDeadLetterObservation?> ReadEvidenceAsync(DeadLetterScope scope,string reference,CancellationToken token)
        {
            Peeks++; return Task.FromResult<OpaqueDeadLetterObservation?>(scope == Scope && reference == Reference ? Observation : null);
        }
        public Task<PeekedDeadLetter?> ReadLegacyEvidenceAsync(DeadLetterScope scope,long sequence,CancellationToken token)
        {
            Peeks++; return Task.FromResult<PeekedDeadLetter?>(scope == Scope && sequence == Sequence
                ? new(Sequence,Envelope,"MaxDeliveryCountExceeded",10,new string('e',64)) : null);
        }
        public long LegacyCustodySequence(DeadLetterScope scope,string reference)
            => scope == Scope && reference == Reference ? Sequence : throw new ArgumentException("Unknown scope/reference.");
        public Task<StoredPublicationIntent?> ReadAsync(string source,string post,CancellationToken token)
            => Task.FromResult<StoredPublicationIntent?>(source==Publication.Source && post==Publication.Post ? new(Publication,"publication") : null);
        public Task<bool> TryCreateAsync(PublicationIntent intent,CancellationToken token) => throw new NotSupportedException();
        public Task<bool> TryReplaceAsync(string etag,PublicationIntent next,CancellationToken token) => throw new NotSupportedException();
        public Task PutAsync(string sha,ReadOnlyMemory<byte> bytes,CancellationToken token) => throw new NotSupportedException();
        public Task<byte[]> ReadAsync(string sha,int limit,CancellationToken token) => Task.FromResult(Payload);
        public Task<FrozenDispatchPlan?> ReadPlanAsync(string job,CancellationToken token)
            => Task.FromResult<FrozenDispatchPlan?>(job==Plan.JobId ? Plan : null);
        Task<TargetDeliveryState?> ITargetDeliveryStore.ReadAsync(string job,string key,CancellationToken token)
            => Task.FromResult<TargetDeliveryState?>(job==Plan.JobId && key==State.Target.TargetKey ? State : null);
        public Task<bool> TryCreatePlanAsync(FrozenDispatchPlan plan,CancellationToken token) => throw new NotSupportedException();
        public Task<bool> TryCreateAsync(TargetDeliveryState state,CancellationToken token) => throw new NotSupportedException();
        public Task<bool> TryReplaceAsync(TargetDeliveryState expected,TargetDeliveryState replacement,CancellationToken token) => throw new NotSupportedException();
        Task<DeadLetterRepairIntent?> IDeadLetterRepairIntentStore.ReadAsync(string scope,string key,CancellationToken token)
            => Task.FromResult(Intent?.ScopeKey==scope && Intent.OwnershipKey==key ? Intent : null);
        public Task<bool> TryCreateAsync(DeadLetterRepairIntent row,CancellationToken token)
        {
            if (Intent != null) return Task.FromResult(false);
            Creates++;
            Intent = row with { ETag = "intent-fixture" };
            return Task.FromResult(true);
        }
    }
    private static WebApplicationFactory<Program> WithFakes(ScaffoldServerFactory origin,Fixture fixture,string peer="127.0.0.1")
        => origin.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            services.AddSingleton<IStartupFilter>(new PeerAddress(IPAddress.Parse(peer)));
            services.RemoveAll<IDeadLetterPeekTransport>(); services.AddSingleton<IDeadLetterPeekTransport>(fixture);
            services.RemoveAll<IPublicationIntentStore>(); services.AddSingleton<IPublicationIntentStore>(fixture);
            services.RemoveAll<IPublicationPayloadStore>(); services.AddSingleton<IPublicationPayloadStore>(fixture);
            services.RemoveAll<ITargetDeliveryStore>(); services.AddSingleton<ITargetDeliveryStore>(fixture);
            services.RemoveAll<IDeadLetterRepairIntentStore>(); services.AddSingleton<IDeadLetterRepairIntentStore>(fixture);
        }));
    private static async Task<HttpResponseMessage> Post(HttpClient client,string operation,object body,
        bool authenticated=true,string? forwarded=null)
    {
        using var request = new HttpRequestMessage(HttpMethod.Post,Path+"/"+operation) { Content=JsonContent.Create(body) };
        request.Headers.Add("X-Intelliman-Operation","dead-letter");
        if (authenticated) request.Headers.Authorization = new AuthenticationHeaderValue("Bearer",OperatorKey);
        if (forwarded != null) request.Headers.Add("X-Forwarded-For",forwarded);
        return await client.SendAsync(request);
    }

    private static Dictionary<string,string?> PreprocessorSettings()
    {
        var settings=Settings();
        settings[Section+"RecoveryPublisherApp"]="intelliman-sender-test";
        settings[Section+"RecoveryPublisherComponent"]="intelliman-sender-test-bus";
        settings[Section+"PreprocessorPublisherEnabled"]="true";
        settings[Section+"PreprocessorPublisherApp"]="fixture-processor";
        settings[Section+"PreprocessorPublisherComponent"]="fixture-processor-bus";
        return settings;
    }

    [TestMethod]
    public async Task ReadOnlyDecoderUsesExactlyConfiguredIndependentPreprocessingPublisher()
    {
        var fixture=new Fixture();
        await using var origin=new ScaffoldServerFactory("Production",PreprocessorSettings());
        await using var app=WithFakes(origin,fixture);
        using var client=app.CreateClient();
        var decoder=app.Services.GetRequiredService<DaprDispatchDeadLetterDecoder>();
        byte[] Envelope(string publisher,string component)=>JsonSerializer.SerializeToUtf8Bytes(new
        {
            specversion="1.0",type="com.dapr.event.sent",id="fixture",source=publisher,pubsubname=component,
            topic=Scope.QueueName,datacontenttype="application/json",data=fixture.Command
        },JsonSerializerOptions.Web);
        Assert.AreEqual(fixture.Command.JobId,decoder.DecodeJobId(Scope,Envelope("fixture-processor","fixture-processor-bus")));
        Assert.IsNull(decoder.DecodeJobId(Scope,Envelope("fixture-processor","producer")));
        Assert.IsNull(decoder.DecodeJobId(Scope,Envelope("edge","fixture-processor-bus")));
        Assert.IsNull(decoder.DecodeJobId(Scope,Envelope("intelliman-preprocessor-test","intelliman-preprocessor-test-bus")));
        Assert.AreEqual(0,fixture.Peeks+fixture.Creates);
    }

    [TestMethod]
    [DataRow("PublisherApp","fixture-processor")]
    [DataRow("PublisherComponent","fixture-processor-bus")]
    [DataRow("PreprocessorPublisherComponent","unknown-bus")]
    public async Task ReadOnlyDecoderRefusesCrossedPreprocessingAuthority(string setting,string value)
    {
        var settings=PreprocessorSettings();
        settings[Section+setting]=value;
        await using var origin=new ScaffoldServerFactory("Production",settings);
        Assert.ThrowsExactly<InvalidOperationException>(()=>origin.CreateClient());
    }

    [TestMethod]
    [DataRow(false)]
    [DataRow(true)]
    public async Task PrivateOptInRequiresActorBoundPreviewAndExplicitConfirmationBeforeRecordingOnly(bool opaque)
    {
        var f = new Fixture();
        await using var origin = new ScaffoldServerFactory("Production",Settings());
        await using var app = WithFakes(origin,f);
        using var client = app.CreateClient();
        object scan = opaque ? new { maximumMessages=1 } : (object)new { fromSequenceNumber=0L,maximumMessages=1 };
        Assert.AreEqual(HttpStatusCode.BadRequest,(await Post(client,"inspect",new { fromSequenceNumber=0L,continuation="fixture",maximumMessages=1 })).StatusCode);
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await Post(client,"inspect",scan,false)).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound,(await Post(client,"inspect",scan,forwarded:"127.0.0.1")).StatusCode);
        Assert.AreEqual(0,f.Peeks);
        var response = await Post(client,"inspect",scan);
        Assert.AreEqual(HttpStatusCode.OK,response.StatusCode);
        Assert.IsTrue(response.Headers.CacheControl!.NoStore);
        var page = await response.Content.ReadFromJsonAsync<DeadLetterPage>();
        Assert.IsNotNull(page);
        var evidence = page.Items.Single();
        Assert.AreEqual(opaque ? -1L : 20L,evidence.SequenceNumber);
        Assert.AreEqual(opaque ? "opaque-next" : null,page.Continuation);
        Assert.AreEqual(opaque,evidence.EvidenceReference != null);
        string redacted = JsonSerializer.Serialize(page);
        Assert.IsFalse(redacted.Contains("private fixture text",StringComparison.Ordinal));
        Assert.IsFalse(redacted.Contains("123456@g.us",StringComparison.Ordinal));
        Guid id = Guid.NewGuid();
        string reason = "controlled fixture";
        var previewResponse = await Post(client,"preview",new { evidence, action=RepairAction.ResumeExhausted, repairId=id, reason, targetKey=f.State.Target.TargetKey });
        Assert.AreEqual(HttpStatusCode.OK,previewResponse.StatusCode);
        using var preview = JsonDocument.Parse(await previewResponse.Content.ReadAsStringAsync());
        var root = preview.RootElement;
        Assert.IsFalse(root.GetProperty("executionAvailable").GetBoolean());
        var request = root.GetProperty("request").Deserialize<DeadLetterRepairRequest>(JsonSerializerOptions.Web)!;
        string ownership = root.GetProperty("preview").GetProperty("ownershipSha256").GetString()!;
        object admit = new { repairId=id,reason,request,expectedOwnershipSha256=ownership,confirm=true };
        Assert.AreEqual(HttpStatusCode.BadRequest,(await Post(client,"admit",new { repairId=id,reason,request,expectedOwnershipSha256=ownership,confirm=false })).StatusCode);
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await Post(client,"admit",new { repairId=id,reason="changed",request,expectedOwnershipSha256=ownership,confirm=true })).StatusCode);
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await Post(client,"admit",new { repairId=Guid.NewGuid(),reason,request,expectedOwnershipSha256=ownership,confirm=true })).StatusCode);
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await Post(client,"admit",new { repairId=id,reason,request,expectedOwnershipSha256=new string('9',64),confirm=true })).StatusCode);
        Assert.AreEqual(0,f.Creates);
        var admitted = await Post(client,"admit",admit);
        if (!opaque)
        {
            Assert.AreEqual(HttpStatusCode.Conflict,admitted.StatusCode);
            Assert.AreEqual(0,f.Creates);
            return;
        }
        Assert.AreEqual(HttpStatusCode.Created,admitted.StatusCode);
        using var result = JsonDocument.Parse(await admitted.Content.ReadAsStringAsync());
        Assert.AreEqual(id.ToString("N"),result.RootElement.GetProperty("repairId").GetString());
        Assert.IsFalse(result.RootElement.GetProperty("executionAvailable").GetBoolean());
        Assert.IsTrue(result.RootElement.GetProperty("originalNotSettledByOperator").GetBoolean());
        Assert.AreEqual(Tenant,f.Intent!.ActorTenant);
        Assert.AreEqual(Subject,f.Intent.ActorSubject);
        Assert.AreEqual(f.Command.JobId,f.Intent.JobId);
        Assert.AreEqual(1,f.Creates);
        Assert.AreEqual(HttpStatusCode.Created,(await Post(client,"admit",admit)).StatusCode);
        Assert.AreEqual(1,f.Creates);
        int peeks = f.Peeks;
        Assert.AreEqual(HttpStatusCode.OK,(await Post(client,"status",new { repairId=id,evidence,expectedOwnershipSha256=ownership })).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound,(await Post(client,"status",new { repairId=Guid.NewGuid(),evidence,expectedOwnershipSha256=ownership })).StatusCode);
        Assert.AreEqual(peeks,f.Peeks);
        f.State = f.State with { StoreETag="changed" };
        Assert.AreEqual(HttpStatusCode.Conflict,(await Post(client,"admit",admit)).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound,(await Post(client,"execute",admit)).StatusCode);
    }

    [TestMethod]
    public async Task PrivateBrowserUsesActualMappedApiOpaquePointAndExactDurableVersion()
    {
        const long sequence = 9007199254740993L, version = 9007199254740995L;
        var f = new Fixture { Sequence=sequence };
        f.State = f.State with { Version = version };
        await using var origin = new ScaffoldServerFactory("Production",Settings());
        await using var nonLocal = WithFakes(origin,f,"192.0.2.1");
        using var remote = nonLocal.CreateClient();
        Assert.AreEqual(HttpStatusCode.NotFound,(await remote.GetAsync(Path)).StatusCode);
        await using var app = WithFakes(origin,f);
        using var client=app.CreateClient();
        using var shell=await client.GetAsync(Path);
        Assert.AreEqual(HttpStatusCode.OK,shell.StatusCode);
        Assert.IsTrue(shell.Headers.CacheControl!.NoStore);
        Assert.IsTrue(shell.Headers.Contains("Content-Security-Policy"));
        Assert.AreEqual(HttpStatusCode.OK,(await client.GetAsync(Path+"/app.js")).StatusCode);
        Assert.AreEqual(0,f.Peeks);
        var scan=new { maximumMessages="5" };
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await Post(client,"ui/inspect",scan,false)).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound,(await Post(client,"ui/inspect",scan,forwarded:"127.0.0.1")).StatusCode);
        Assert.AreEqual(0,f.Peeks);

        // The legacy read-only API still faithfully represents large 64-bit
        // positions for existing clients, but the new UI never exposes them.
        using var legacy=await Post(client,"ui/inspect",new { fromSequenceNumber=sequence.ToString(),maximumMessages="1" });
        using var legacyPage=JsonDocument.Parse(await legacy.Content.ReadAsStringAsync());
        Assert.AreEqual(sequence.ToString(),legacyPage.RootElement.GetProperty("items")[0].GetProperty("sequenceNumber").GetString());
        Assert.AreEqual((sequence+1).ToString(),legacyPage.RootElement.GetProperty("nextSequence").GetString());
        using var response=await Post(client,"ui/inspect",scan);
        Assert.AreEqual(HttpStatusCode.OK,response.StatusCode);
        using var page=JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        var evidence=page.RootElement.GetProperty("items")[0];
        Assert.AreEqual("-1",evidence.GetProperty("sequenceNumber").GetString());
        Assert.AreEqual("opaque-source-fixture",evidence.GetProperty("evidenceReference").GetString());
        Assert.AreEqual("opaque-next",page.RootElement.GetProperty("continuation").GetString());
        Guid id=Guid.NewGuid(); const string why="browser fixture";
        using var previewResponse=await Post(client,"ui/preview",new { evidence,action=RepairAction.ResumeExhausted,repairId=id,reason=why,targetKey=f.State.Target.TargetKey });
        Assert.AreEqual(HttpStatusCode.OK,previewResponse.StatusCode);
        using var preview=JsonDocument.Parse(await previewResponse.Content.ReadAsStringAsync());
        var request=preview.RootElement.GetProperty("request");
        var p=preview.RootElement.GetProperty("preview");
        Assert.AreEqual(version.ToString(),p.GetProperty("eligibleTargets")[0].GetProperty("version").GetString());
        Assert.AreEqual("opaque-source-fixture",request.GetProperty("evidence").GetProperty("evidenceReference").GetString());
        Assert.AreEqual(0,f.Creates);
        string ownership=p.GetProperty("ownershipSha256").GetString()!;
        Assert.AreEqual(HttpStatusCode.BadRequest,(await Post(client,"ui/admit",new { repairId=id,reason=why,request,
            expectedOwnershipSha256=ownership,confirm=false })).StatusCode);
        Assert.AreEqual(0,f.Creates);

        if(Environment.GetEnvironmentVariable("INTELLIMAN_REAL_HOSTED_BROWSER")=="1")
        {
            await RunDeadLetterChrome(client,f);
            Assert.AreEqual(1,f.Creates);
            Assert.AreEqual(sequence,f.Intent!.SequenceNumber);
            Assert.AreEqual(version,f.Intent.TargetVersion);
            Assert.AreEqual("opaque-source-fixture",f.Intent.EvidenceReference);
            Console.WriteLine("PASS DLQ_REAL_BROWSER: actual mapped private review, opaque continuation, exact durable version, lost admission response and status; no provider or execution.");
        }
    }

    private static async Task RunDeadLetterChrome(HttpClient product,Fixture fixture)
    {
        var builder=WebApplication.CreateSlimBuilder(new WebApplicationOptions { Args=[] });
        builder.Logging.ClearProviders();
        builder.WebHost.ConfigureKestrel(k=>k.Listen(IPAddress.Loopback,0));
        await using WebApplication bridge=builder.Build();
        string? address=null;
        int admittedReplies=0, executed=0;
        bridge.Run(async context =>
        {
            string path=context.Request.Path.Value??"";
            if(path.EndsWith("/execute",StringComparison.Ordinal))Interlocked.Increment(ref executed);
            if(!context.Request.Path.StartsWithSegments(Path)||context.Request.QueryString.HasValue
                ||!HttpMethods.IsGet(context.Request.Method)&&!HttpMethods.IsPost(context.Request.Method))
            { context.Response.StatusCode=404;return; }
            bool post=HttpMethods.IsPost(context.Request.Method);
            using var request=new HttpRequestMessage(new HttpMethod(context.Request.Method),path);
            if(post)
            {
                if(context.Request.Headers.Origin.ToString()!=address
                    ||context.Request.Headers["Sec-Fetch-Site"].ToString()!="same-origin")
                { context.Response.StatusCode=403;return; }
                using var body=new StreamReader(context.Request.Body,Encoding.UTF8);
                request.Content=new StringContent(await body.ReadToEndAsync(context.RequestAborted),Encoding.UTF8,"application/json");
                request.Headers.TryAddWithoutValidation("Authorization",context.Request.Headers.Authorization.ToString());
                request.Headers.TryAddWithoutValidation("X-Intelliman-Operation",context.Request.Headers["X-Intelliman-Operation"].ToString());
                if(path.EndsWith("/inspect",StringComparison.Ordinal)) await Task.Delay(600,context.RequestAborted);
            }
            using var response=await product.SendAsync(request,context.RequestAborted);
            // Simulate losing the response *after* the actual mapped product
            // durably recorded the fictional intent. The browser must not
            // retry; it must read the same stored receipt.
            if(path.EndsWith("/admit",StringComparison.Ordinal) && response.StatusCode==HttpStatusCode.Created)
            {
                Assert.AreEqual(1,Interlocked.Increment(ref admittedReplies));
                Assert.IsNotNull(fixture.Intent);
                context.Response.StatusCode=503;return;
            }
            context.Response.StatusCode=(int)response.StatusCode;
            foreach(var header in response.Headers.Concat(response.Content.Headers))
                if(header.Key is not ("Transfer-Encoding" or "Connection" or "Content-Length"))
                    context.Response.Headers[header.Key]=header.Value.ToArray();
            await response.Content.CopyToAsync(context.Response.Body,context.RequestAborted);
        });
        using var deadline=new CancellationTokenSource(TimeSpan.FromSeconds(100));
        await bridge.StartAsync(deadline.Token);
        address=bridge.Services.GetRequiredService<IServer>().Features.Get<IServerAddressesFeature>()!.Addresses.Single();
        try
        {
            string dir=Directory.GetCurrentDirectory();
            while(!File.Exists(System.IO.Path.Combine(dir,"Intelliman.slnx")))
                dir=System.IO.Path.GetDirectoryName(dir)??throw new InvalidOperationException("Repository root was not found.");
            ProcessStartInfo start=new("node") { RedirectStandardOutput=true,RedirectStandardError=true,UseShellExecute=false };
            start.ArgumentList.Add(System.IO.Path.Combine(dir,"scripts/ci/dead-letter-hosted-real-browser.mjs"));
            start.Environment["INTELLIMAN_REAL_BROWSER_ORIGIN"]=address;
            start.Environment["INTELLIMAN_FIXTURE_OPERATOR_KEY"]=OperatorKey;
            using Process process=Process.Start(start)??throw new InvalidOperationException("Cannot start browser fixture.");
            var stdout=process.StandardOutput.ReadToEndAsync(deadline.Token);
            var stderr=process.StandardError.ReadToEndAsync(deadline.Token);
            try { await process.WaitForExitAsync(deadline.Token); }
            catch(OperationCanceledException){if(!process.HasExited)process.Kill(entireProcessTree:true);throw;}
            string output=await stdout,errors=await stderr;
            Console.WriteLine(output);
            Assert.AreEqual(0,process.ExitCode,errors);
            StringAssert.Contains(output,"PASS actual private dead-letter browser workflow");
            Assert.AreEqual(1,admittedReplies);
            Assert.AreEqual(0,executed);
        }
        finally { await bridge.StopAsync(CancellationToken.None); }
    }

    [TestMethod]
    [DataRow("Intelliman:Environment","Prod")]
    [DataRow("Intelliman:Role","Edge")]
    [DataRow("Intelliman:Relay:Enabled","true")]
    [DataRow("Intelliman:WhatsAppOnboarding:Enabled","true")]
    [DataRow(Section+"Namespace","intelliman-sb-prod.servicebus.windows.net")]
    [DataRow("WHATSAPP_SENDER_OPERATOR_KEY","weak")]
    public async Task RefusesCrossEnvironmentAndCoHostedWorkerProfiles(string setting,string value)
    {
        var settings = Settings(); settings[setting]=value;
        await using var origin = new ScaffoldServerFactory("Production",settings);
        Assert.ThrowsExactly<InvalidOperationException>(() => origin.CreateClient());
    }

    [TestMethod]
    public async Task ChangedBindingCannotPreviewAndNonLoopbackCannotPeek()
    {
        var settings = Settings(); settings[Section+"CatalogAccountFingerprint"]=new string('d',64);
        var f = new Fixture();
        await using var origin = new ScaffoldServerFactory("Production",settings);
        await using var nonLocal = WithFakes(origin,f,"192.0.2.1");
        using var remote = nonLocal.CreateClient();
        Assert.AreEqual(HttpStatusCode.NotFound,(await Post(remote,"inspect",new { fromSequenceNumber=0L,maximumMessages=1 })).StatusCode);
        Assert.AreEqual(0,f.Peeks);
        await using var app = WithFakes(origin,f);
        using var client=app.CreateClient();
        var scan=await Post(client,"inspect",new { fromSequenceNumber=0L,maximumMessages=1 });
        var page=await scan.Content.ReadFromJsonAsync<DeadLetterPage>();
        Assert.AreEqual(HttpStatusCode.Conflict,(await Post(client,"preview",new { evidence=page!.Items.Single(),action=RepairAction.ResumeExhausted,repairId=Guid.NewGuid(),reason="fixture" })).StatusCode);
        Assert.AreEqual(0,f.Creates);
    }
}
