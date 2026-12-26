using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Preprocessing;
using Intelliman.Core.Direct;
using Intelliman.Core.Hosting;
using Intelliman.Core.Preprocessing;
using Intelliman.Server.Direct;
using Intelliman.Server.Preprocessing;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.Messaging;
using Niobium.Messaging.Dapr;
#if INTELLIMAN_NIOBIUM_AI
using Microsoft.Extensions.AI;
using Niobium.AI;
using Niobium.AI.OpenAI;
using OpenTelemetry.Instrumentation.Http;
#endif

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class PreprocessorRuntimeTests
{
    private static IConfigurationRoot Configuration(bool queue=true,string version="v1")=>new ConfigurationBuilder()
        .AddInMemoryCollection(new Dictionary<string,string?>
        {
            ["RoutingRevision"]="revision",
            ["Routes:WhatsApp:direct:SourceId"]="direct-source",
            ["Routes:WhatsApp:direct:NextHop:Kind"]="Destination",
            ["Routes:WhatsApp:direct:NextHop:Destinations:0:GroupAlias"]="group",
            ["Routes:WhatsApp:direct:NextHop:Destinations:0:AccountAlias"]="sender",
            ["Routes:FacebookPage:rewrite:SourceId"]="ai-source",
            ["Routes:FacebookPage:rewrite:NextHop:Kind"]=queue?"Queue":"Destination",
            [queue?"Routes:FacebookPage:rewrite:NextHop:Queue":"Routes:FacebookPage:rewrite:NextHop:Destinations:0"]=queue?"preprocesspostcommand":"group",
            ["Routes:FacebookPage:rewrite:Preprocess:ProfileId"]="caption",
            ["Routes:FacebookPage:rewrite:Preprocess:ProfileVersion"]=version,
            ["Routes:FacebookPage:rewrite:Preprocess:Destinations:0:GroupAlias"]="group",
            ["Routes:FacebookPage:rewrite:Preprocess:Destinations:0:AccountAlias"]="sender",
            ["Dapr:PublisherAppId"]="edge-test",
            ["Dapr:PublisherComponent"]="edge-test-bus",
            ["Preprocessing:Endpoint"]="https://api.example.invalid/v1",
            ["Preprocessing:Provider"]="OpenAI",
            ["Preprocessing:Model"]="model-fixture",
            ["Preprocessing:Profiles:caption:Version"]="v1",
            ["Preprocessing:Profiles:caption:Instructions"]="Preserve facts.",
            ["Preprocessing:Profiles:caption:MaximumTextLength"]="120",
            ["Preprocessing:Profiles:caption:RequiredVerbatim:0"]="15 NZD"
        }).Build();

    private static RelayPost Post(SourceKind kind,string source)=>new(new(kind,source),"fixture",
        DateTimeOffset.UnixEpoch,DateTimeOffset.UnixEpoch,"Original 15 NZD.",[]);

    [TestMethod]
    public void MixedRoutingAndExactProfileVersionDoNotRequireDifferentVariablePrefixes()
    {
        var config=Configuration();
        var routes=PreprocessRouteSettings.Read(config,Enum.GetValues<SourceKind>(),true);
        var direct=routes.Edge.Route(Post(SourceKind.WhatsApp,"direct-source"));
        Assert.IsNull(routes.Preprocess.Select(direct));
        var selected=routes.Preprocess.Select(routes.Edge.Route(Post(SourceKind.FacebookPage,"ai-source")))!;
        Assert.AreEqual("caption",selected.ProfileId);
        Assert.AreEqual("sender",selected.Original.Destinations.Single().AccountAlias);
        var profile=new PreprocessorSettings(config.GetSection("Preprocessing"),routes).Resolve(selected);
        Assert.AreEqual("v1",profile.Version);
        StringAssert.Contains(profile.ProviderConfiguration!,"model-fixture");
        Assert.Throws<NotSupportedException>(()=>PreprocessRouteSettings.Read(config,Enum.GetValues<SourceKind>(),false));
        var mismatched=Configuration(version:"v2");
        var mismatchRoutes=PreprocessRouteSettings.Read(mismatched,Enum.GetValues<SourceKind>(),true);
        Assert.Throws<InvalidDataException>(()=>new PreprocessorSettings(mismatched.GetSection("Preprocessing"),mismatchRoutes));
        Assert.Throws<InvalidOperationException>(()=>PreprocessRouteSettings.Read(Configuration(false),Enum.GetValues<SourceKind>(),true));
        // A source may stop selecting Queue next hops while keeping its
        // existing input lookup capability; no manual route prefix change.
        var directOnly=PreprocessRouteSettings.Read(config,[SourceKind.WhatsApp],true);
        Assert.IsNull(directOnly.Preprocess.Select(directOnly.Edge.Route(Post(SourceKind.WhatsApp,"direct-source"))));
        Assert.Throws<InvalidOperationException>(()=>PreprocessRouteSettings.Read(config,[SourceKind.WhatsApp],true,requireQueue:true));
    }

    [TestMethod]
    public async Task ActualDaprPreprocessSubscriptionRejectsCrossedPairAndForwardedCall()
    {
        var config=Configuration();
        var route=PreprocessRouteSettings.Read(config,Enum.GetValues<SourceKind>(),true);
        var input=route.Preprocess.Select(route.Edge.Route(Post(SourceKind.FacebookPage,"ai-source")))!;
        var builder=WebApplication.CreateSlimBuilder();
        builder.WebHost.UseTestServer();
        QueueHandler handler=new();
        builder.Services.AddSingleton<IMessageHandler<PreprocessPostCommand>>(handler);
        await using var app=builder.Build();
        app.Use(async(context,next)=>{context.Connection.RemoteIpAddress=IPAddress.Loopback;await next(context);});
        new PreprocessorSubscription(PreprocessorAuthority.Require("fixture-preprocessor","fixture-preprocessor-bus"),
            config["Dapr:PublisherAppId"]!,config["Dapr:PublisherComponent"]!).Map(app);
        await app.StartAsync();
        using var client=app.GetTestClient();
        async Task<string> deliver(string source,string component)
        {
            using var response=await client.PostAsJsonAsync("/dapr/receive",new
            {specversion="1.0",id="fixture",source,type="com.dapr.event.sent",pubsubname=component,
             topic="preprocesspostcommand",data=input});
            return (await response.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("status").GetString()!;
        }
        Assert.AreEqual("RETRY",await deliver("edge-test","other-bus"));
        Assert.AreEqual("RETRY",await deliver("other-app","edge-test-bus"));
        Assert.AreEqual(0,handler.Calls);
        Assert.AreEqual("SUCCESS",await deliver("edge-test","edge-test-bus"));
        Assert.AreEqual(input.JobId,handler.Message!.JobId);
        Assert.AreEqual(1,handler.Calls);
        client.DefaultRequestHeaders.Add("X-Forwarded-For","127.0.0.1");
        using var blocked=await client.GetAsync("/dapr/subscribe");
        Assert.AreEqual(HttpStatusCode.Forbidden,blocked.StatusCode);
    }

    [TestMethod]
    [DataRow("Dispatch:Enabled", "true")]
    [DataRow("WhatsApp:Runtime:Enabled", "true")]
    [DataRow("GroupAdministration:Enabled", "true")]
    [DataRow("Relay:RecoveryControl:Enabled", "true")]
    [DataRow("Dapr:AppId", "edge-test")]
    [DataRow("Dapr:PubSubName", "edge-test-bus")]
    [DataRow("Dapr:PublisherAppId", "fixture-preprocessor")]
    [DataRow("Dapr:PublisherComponent", "fixture-preprocessor-bus")]
    public void HostRejectsMixedRoleAndCrossedComponentsBeforeRegisteringWorkers(string key, string value)
    {
        var host = Host();
        host.Configuration["Intelliman:" + key] = value;
        Assert.Throws<InvalidOperationException>(() => PreprocessorHost.Register(host, Profile(), () => "fixture-preprocessor"));
        Assert.IsFalse(host.Services.Any(x => x.ServiceType == typeof(PreprocessorWorker)));
    }

    [TestMethod]
    public void DisabledPreprocessingIsInertAndLocalOrNonPreprocessorHostCannotEnableIt()
    {
        var disabled = Host();
        disabled.Configuration["Intelliman:Preprocessing:Enabled"] = "false";
        Assert.IsFalse(PreprocessorHost.Register(disabled, Profile(DeploymentEnvironment.Prod, HostRole.Dispatcher)));
        Assert.IsFalse(disabled.Services.Any(x => x.ServiceType == typeof(PreprocessorSubscription)));

        foreach (var profile in new[] { Profile(DeploymentEnvironment.Local),
            Profile(role: HostRole.Edge), Profile(role: HostRole.Dispatcher) })
        {
            var enabled = Host();
            var error = Assert.Throws<InvalidOperationException>(() => PreprocessorHost.Register(enabled, profile, () => "fixture-preprocessor"));
            StringAssert.Contains(error.Message, "isolated hosted role");
            Assert.IsFalse(enabled.Services.Any(x => x.ServiceType == typeof(PreprocessorSubscription)));
        }
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test)]
    [DataRow(DeploymentEnvironment.Prod)]
    public void HostRequiresNativeAppMetadataRatherThanMergedConfiguration(DeploymentEnvironment environment)
    {
        var host=Host();
        host.Configuration["CONTAINER_APP_NAME"]="fixture-preprocessor";
        foreach(string? native in new string?[]{null,"fixture-other-app"})
        {
            var error=Assert.Throws<InvalidOperationException>(()=>PreprocessorHost.Register(host,Profile(environment),()=>native));
            StringAssert.Contains(error.Message,"native hosted app identity");
            Assert.IsFalse(host.Services.Any(x=>x.ServiceType==typeof(PreprocessorWorker)));
        }
        const string alternate="fixture-claimed-app-not-native";
        string fake=Environment.GetEnvironmentVariable("CONTAINER_APP_NAME")==alternate ? alternate+"-other" : alternate;
        var substituted=Host(fake);
        substituted.Configuration["CONTAINER_APP_NAME"]=fake;
        Assert.ThrowsExactly<InvalidOperationException>(()=>PreprocessorHost.Register(substituted,Profile(environment)));
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test)]
    [DataRow(DeploymentEnvironment.Prod)]
    public void SourceRegistrationUsesSameDurableQueueProjectionWithoutStartingProvider(DeploymentEnvironment environment)
    {
        var profile=HostProfile.Create(new IntellimanOptions
        {
            Environment=environment,Role=HostRole.Edge,
            Watchers=new(){FacebookPage=new(){Enabled=true}}
        });
        WebApplicationBuilder Source(bool outbox)
        {
            var source=WebApplication.CreateSlimBuilder();
            source.Configuration.Sources.Clear();
            var settings=PagePollingTests.Settings();
            settings["Intelliman:Environment"]=environment.ToString();
            settings.Remove("Intelliman:Direct:Enabled");
            settings["Intelliman:Relay:Enabled"]="true";
            settings["Intelliman:Relay:PublicationOutbox:Enabled"]=outbox.ToString();
            settings["Intelliman:Relay:PreprocessSource:Enabled"]="true";
            const string route="Intelliman:Routes:FacebookPage:pages:";
            settings.Remove(route+"Destinations:0");
            settings[route+"NextHop:Kind"]="Queue";
            settings[route+"NextHop:Queue"]="preprocesspostcommand";
            settings[route+"Preprocess:ProfileId"]="caption";
            settings[route+"Preprocess:ProfileVersion"]="v1";
            settings[route+"Preprocess:Destinations:0:AccountAlias"]="sender";
            settings[route+"Preprocess:Destinations:0:GroupAlias"]="group";
            source.Configuration.AddInMemoryCollection(settings);
            return source;
        }
        var missing=Source(false);
        Assert.ThrowsExactly<InvalidOperationException>(()=>missing.AddDirect(profile));
        Assert.IsFalse(missing.Services.Any(x=>x.ServiceType==typeof(PreprocessSourceOutbox)));
        var configured=Source(true);
        Assert.IsTrue(configured.AddDirect(profile));
        Assert.IsTrue(configured.Services.Any(x=>x.ServiceType==typeof(PreprocessSourceOutbox)));
        Assert.IsTrue(configured.Services.Any(x=>x.ServiceType==typeof(IMessagePublisher<PreprocessPostCommand>)));
        Assert.IsFalse(configured.Services.Any(x=>x.ServiceType==typeof(PreprocessorWorker)));
        // Deliberately no Build/Start, model request, actual source call or queue submission.
    }

    [TestMethod]
    [DataRow("http://api.example.invalid/v1")]
    [DataRow("https://localhost/v1")]
    [DataRow("https://user@api.example.invalid/v1")]
    [DataRow("https://api.example.invalid/v1?key=fixture")]
    [DataRow("https://api.example.invalid/v1#fixture")]
    public void ProviderBindingRejectsUntrustedEndpointShapes(string endpoint)
    {
        var config = Configuration();
        config["Preprocessing:Endpoint"] = endpoint;
        var routes = PreprocessRouteSettings.Read(config, Enum.GetValues<SourceKind>(), true);
        var error = Assert.Throws<InvalidOperationException>(() =>
            new PreprocessorSettings(config.GetSection("Preprocessing"), routes));
        StringAssert.Contains(error.Message, "explicit provider HTTPS endpoint");
    }

    [TestMethod]
    [DataRow(false)]
    [DataRow(true)]
    public async Task DispatchCustodyIsFrozenBeforeBrokerHandoffAndRecoveryNeverRewrites(bool cancelHandoff)
    {
        var config = Configuration();
        var routes = PreprocessRouteSettings.Read(config, Enum.GetValues<SourceKind>(), true);
        var input = routes.Preprocess.Select(routes.Edge.Route(Post(SourceKind.FacebookPage, "ai-source")))!;
        var clock = new FixtureClock();
        var inputRows = new IntentRows();
        var dispatchRows = new IntentRows();
        var blobs = new Payloads();
        var provider = new RewriteFixture();
        using var cancellation = new CancellationTokenSource();
        var sent = new List<DispatchPostCommand>();
        var outbox = new PublicationOutbox(dispatchRows, blobs,
            (_, _) => throw new AssertFailedException("The text fixture does not contain media."),
            (cmd, token) =>
            {
                sent.Add(cmd);
                if (sent.Count > 1) return Task.CompletedTask;
                if (!cancelHandoff) return Task.FromException(new IOException("Synthetic unavailable broker."));
                cancellation.Cancel();
                return Task.FromCanceled(token);
            }, clock);
        var processor = new PreprocessInputProcessor(inputRows, blobs, routes.Preprocess, clock);
        var settings = new PreprocessorSettings(config.GetSection("Preprocessing"), routes);
        var worker = new PreprocessorWorker(processor, settings, new VersionedRewrite(provider, provider),
            outbox, dispatchRows, blobs, routes.Edge, NullLogger<PreprocessorWorker>.Instance);
        var inputs = new PreprocessSourceOutbox(inputRows, blobs, (_, _) => Task.CompletedTask,
            (_, _) => Task.CompletedTask, clock, routes.Preprocess);
        _ = await inputs.CaptureAsync(input, default);

        if (cancelHandoff)
            await Assert.ThrowsAsync<TaskCanceledException>(() => worker.HandleAsync(input, cancellation.Token));
        else
            await worker.HandleAsync(input, cancellation.Token);

        Assert.AreEqual(cancelHandoff ? PublicationIntent.Publishing : PublicationIntent.Acknowledged,
            inputRows.Row!.Intent.State);
        Assert.AreEqual(PublicationIntent.Publishing, dispatchRows.Row!.Intent.State);
        Assert.AreEqual(1, provider.Calls);
        Assert.HasCount(1, sent);
        Assert.AreEqual("Rewritten 15 NZD.", sent[0].Post.Text);
        var frozen = dispatchRows.Row.Intent;
        Assert.AreEqual(input.JobId, frozen.JobId);

        clock.Now += TimeSpan.FromMinutes(3);
        var recovered = new PreprocessorWorker(new PreprocessInputProcessor(inputRows, blobs, routes.Preprocess, clock),
            settings, new VersionedRewrite(provider, provider), outbox, dispatchRows, blobs, routes.Edge,
            NullLogger<PreprocessorWorker>.Instance);
        Assert.IsTrue(await recovered.ProcessAsync(new(frozen.Source, frozen.Post), null, default));
        if (!cancelHandoff)
            Assert.IsTrue(await outbox.TryPublishAsync(frozen.Source, frozen.Post, TimeSpan.FromMinutes(2), default, routes.Edge.Admits));

        Assert.AreEqual(PublicationIntent.Acknowledged, inputRows.Row!.Intent.State);
        Assert.AreEqual(PublicationIntent.Acknowledged, dispatchRows.Row!.Intent.State);
        Assert.AreEqual(frozen.PayloadSha256, dispatchRows.Row.Intent.PayloadSha256);
        Assert.AreEqual(1, provider.Calls);
        Assert.HasCount(2, sent);
        Assert.AreEqual(JsonSerializer.Serialize(sent[0]), JsonSerializer.Serialize(sent[1]));
    }

    [TestMethod]
    public async Task RetiredQueueRevisionCannotRewriteOrRepublishSavedOutput()
    {
        var config = Configuration();
        var selected = PreprocessRouteSettings.Read(config, Enum.GetValues<SourceKind>(), true);
        var old = selected.Edge.Route(Post(SourceKind.FacebookPage, "ai-source"));
        // Two ordered, immutable fictional media references and existing route binding.
        var photo = new RelayPost(old.Post.Source, old.Post.ProviderPostId, old.Post.CreatedAt,
            old.Post.ObservedAt, old.Post.Text,
            [new MediaReference(new string('a', 64), "image/jpeg"), new MediaReference(new string('b', 64), "image/png")]);
        var input = selected.Preprocess.Select(selected.Edge.Route(photo))!;
        var clock = new FixtureClock { Now = DateTimeOffset.UnixEpoch.AddDays(1) };
        var inputRows = new IntentRows();
        var outputRows = new IntentRows();
        var blobs = new Payloads();
        var provider = new RewriteFixture();
        int dispatchAttempts = 0;
        PublicationOutbox Outbox() => new(outputRows, blobs, (_, _) => Task.CompletedTask,
            (_, _) => { dispatchAttempts++; return Task.FromException(new IOException("Fixture known-before-send failure.")); }, clock);
        var worker = new PreprocessorWorker(new PreprocessInputProcessor(inputRows, blobs, selected.Preprocess, clock),
            new PreprocessorSettings(config.GetSection("Preprocessing"), selected), new VersionedRewrite(provider, provider),
            Outbox(), outputRows, blobs, selected.Edge, NullLogger<PreprocessorWorker>.Instance);
        var source = new PreprocessSourceOutbox(inputRows, blobs, (_, _) => Task.CompletedTask,
            (_, _) => Task.CompletedTask, clock, selected.Preprocess);
        await source.CaptureAsync(input, default);
        await worker.HandleAsync(input, default);
        var original = inputRows.Row!;
        var pending = outputRows.Row!;
        var saved = (await provider.ReadAsync(input.JobId, default))!;
        var bytes = await blobs.ReadAsync(pending.Intent.PayloadSha256, pending.Intent.PayloadLength, default);
        var inputBytes = await blobs.ReadAsync(original.Intent.PayloadSha256, original.Intent.PayloadLength, default);
        Assert.AreEqual(PublicationIntent.Acknowledged, original.Intent.State);
        Assert.AreEqual(PublicationIntent.Publishing, pending.Intent.State);
        Assert.AreEqual(1, provider.Calls);
        Assert.AreEqual(1, dispatchAttempts);
        CollectionAssert.AreEqual(photo.Media.Select(m => (m.Sha256, m.ContentType)).ToArray(),
            saved.Dispatch.Post.Media.Select(m => (m.Sha256, m.ContentType)).ToArray());

        // Reconstruct the worker and outbox over the retained persistent stores,
        // with the mandatory new routing revision and no Queue selection.
        var directEdge = new EdgeRoutes("revision-retired", selected.Projection);
        var directRoutes = new PreprocessRoutes(directEdge, []);
        var after = new RuntimeRoutes(directEdge, directRoutes, selected.Projection);
        Assert.IsNull(directRoutes.Select(directEdge.Route(photo)));
        clock.Now += TimeSpan.FromMinutes(3);
        var restarted = new PreprocessorWorker(new PreprocessInputProcessor(inputRows, blobs, directRoutes, clock),
            new PreprocessorSettings(config.GetSection("Preprocessing"), after), new VersionedRewrite(provider, provider),
            Outbox(), outputRows, blobs, directEdge, NullLogger<PreprocessorWorker>.Instance);
        // Already acknowledged input never starts a new rewrite, even if a late
        // duplicate exact old queue envelope arrives. Existing output is immutable.
        await restarted.HandleAsync(input, default);
        Assert.AreEqual(original, inputRows.Row);
        Assert.AreEqual(1, provider.Calls);
        Assert.AreEqual(1, dispatchAttempts);
        // Retired route cannot acquire a new next-hop handoff. Retain exact
        // immutable payload and mark the old intent for operator reconciliation.
        await Assert.ThrowsAsync<InvalidDataException>(() => Outbox().TryPublishAsync(pending.Intent.Source,
            pending.Intent.Post, TimeSpan.FromMinutes(2), default, directEdge.Admits));
        Assert.AreEqual(PublicationIntent.ActionRequired, outputRows.Row!.Intent.State);
        Assert.AreEqual(PublicationIntent.RouteChanged, outputRows.Row.Intent.Problem);
        Assert.AreEqual(pending.Intent.JobId, outputRows.Row.Intent.JobId);
        Assert.AreEqual(pending.Intent.PayloadSha256, outputRows.Row.Intent.PayloadSha256);
        Assert.AreEqual(pending.Intent.PayloadLength, outputRows.Row.Intent.PayloadLength);
        Assert.AreEqual(saved, await provider.ReadAsync(input.JobId, default));
        CollectionAssert.AreEqual(bytes, await blobs.ReadAsync(pending.Intent.PayloadSha256, pending.Intent.PayloadLength, default));
        CollectionAssert.AreEqual(inputBytes, await blobs.ReadAsync(original.Intent.PayloadSha256, original.Intent.PayloadLength, default));
        Assert.AreEqual(1, provider.Calls);
        Assert.AreEqual(1, dispatchAttempts);
        await Assert.ThrowsAsync<InvalidDataException>(() => new PreprocessDispatchCustody(directRoutes, inputRows, blobs, provider)
            .VerifyAsync(saved.Dispatch, default));
    }

    [TestMethod]
    [DataRow(false)]
    [DataRow(true)]
    public async Task HostedSweepPersistsOnlyCompletedPagesAndStopsDuringCanceledScan(bool cancelScan)
    {
        var config = Configuration();
        var routes = PreprocessRouteSettings.Read(config, Enum.GetValues<SourceKind>(), true);
        var clock = new FixtureClock();
        var inputs = new IntentRows();
        var outputs = new IntentRows();
        var blobs = new Payloads();
        var rewriter = new RewriteFixture();
        using var transport = new SweepTransport(cancelScan);
        var repository = new CloudTableRepository<PreprocessInputCursor>(transport,
            NullLogger<CloudTableRepository<PreprocessInputCursor>>.Instance) { TableName = PreprocessInputRecord.Table };
        var services = new ServiceCollection();
        services.AddScoped(_ => new TablePreprocessScan(transport, repository));
        services.AddScoped(_ => new PreprocessorWorker(new PreprocessInputProcessor(inputs, blobs, routes.Preprocess, clock),
            new PreprocessorSettings(config.GetSection("Preprocessing"), routes), new VersionedRewrite(rewriter, rewriter),
            new PublicationOutbox(outputs, blobs, (_, _) => Task.CompletedTask,
                (_, _) => throw new AssertFailedException("An empty sweep cannot dispatch."), clock),
            outputs, blobs, routes.Edge, NullLogger<PreprocessorWorker>.Instance));
        await using var provider = services.BuildServiceProvider();
        using var worker = new PreprocessRecoveryHostedService(provider.GetRequiredService<IServiceScopeFactory>(), clock,
            NullLogger<PreprocessRecoveryHostedService>.Instance);
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(10));

        await worker.StartAsync(timeout.Token);
        try
        {
            try { await (cancelScan ? transport.ScanStarted.Task : transport.CursorSaved.Task).WaitAsync(timeout.Token); }
            catch (OperationCanceledException) when (timeout.IsCancellationRequested)
            {
                Assert.Fail("Synthetic sweep did not reach the expected stage: " + string.Join(", ", transport.Requests));
            }
        }
        finally { await worker.StopAsync(timeout.Token); }

        Assert.IsTrue(worker.ExecuteTask!.IsCompletedSuccessfully);
        Assert.AreEqual(1, transport.Pages);
        Assert.AreEqual(cancelScan ? 0 : 1, transport.CursorWrites);
        Assert.AreEqual(cancelScan, transport.ScanCanceled);
        if (!cancelScan)
        {
            Assert.IsNotNull(transport.Continuation);
            Assert.IsFalse(string.IsNullOrWhiteSpace(transport.Continuation));
        }
        Assert.AreEqual(0, rewriter.Calls);
    }

    private sealed class SweepTransport(bool blockScan) : HttpMessageHandler, IAzureTableClientFactory
    {
        internal readonly TaskCompletionSource ScanStarted = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource CursorSaved = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly System.Collections.Concurrent.ConcurrentQueue<string> Requests = new();
        internal int Pages, CursorWrites;
        internal bool ScanCanceled;
        internal string? Continuation;

        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions, string table,
            string? partition = null, CancellationToken cancellationToken = default)
        {
            Assert.AreEqual(PreprocessInputRecord.Table, table);
            return Task.FromResult(new TableServiceClient(new Uri("https://preprocess-fixture.table.invalid"),
                new TableSharedKeyCredential("fixture", Convert.ToBase64String(new byte[32])),
                new TableClientOptions { Transport = new HttpClientTransport(new HttpClient(this, false)),
                    Retry = { MaxRetries = 0 } }));
        }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Assert.AreEqual("preprocess-fixture.table.invalid", request.RequestUri!.Host);
            var path = Uri.UnescapeDataString(request.RequestUri.AbsolutePath);
            Requests.Enqueue(request.Method + " " + path);
            if (path.Contains("(PartitionKey=", StringComparison.Ordinal))
            {
                Assert.AreEqual(HttpMethod.Get, request.Method);
                var absent = new HttpResponseMessage(HttpStatusCode.NotFound)
                {
                    Content = new StringContent("""{"odata.error":{"code":"ResourceNotFound","message":{"value":"synthetic"}}}""",
                        null, "application/json")
                };
                absent.Headers.TryAddWithoutValidation("x-ms-error-code", "ResourceNotFound");
                return absent;
            }

            Assert.IsTrue(path == "/" + PreprocessInputRecord.Table || path == "/" + PreprocessInputRecord.Table + "()", path);
            if (request.Method == HttpMethod.Get)
            {
                Pages++;
                ScanStarted.TrySetResult();
                if (blockScan)
                {
                    try { await Task.Delay(Timeout.InfiniteTimeSpan, token); }
                    catch (OperationCanceledException) when (token.IsCancellationRequested)
                    {
                        ScanCanceled = true;
                        throw;
                    }
                }
                var page = new HttpResponseMessage(HttpStatusCode.OK)
                    { Content = new StringContent("""{"value":[]}""", null, "application/json") };
                page.Headers.TryAddWithoutValidation("x-ms-continuation-NextPartitionKey", "fixture-page");
                page.Headers.TryAddWithoutValidation("x-ms-continuation-NextRowKey", "fixture-row");
                return page;
            }

            Assert.AreEqual(HttpMethod.Post, request.Method);
            using var body = JsonDocument.Parse(await request.Content!.ReadAsStringAsync(token));
            Assert.AreEqual(PreprocessInputCursor.Partition, body.RootElement.GetProperty("PartitionKey").GetString());
            Assert.AreEqual(PreprocessInputCursor.Row, body.RootElement.GetProperty("RowKey").GetString());
            Continuation = body.RootElement.GetProperty("Continuation").GetString();
            CursorWrites++;
            CursorSaved.TrySetResult();
            return new HttpResponseMessage(HttpStatusCode.NoContent);
        }
    }

    private static HostProfile Profile(DeploymentEnvironment environment = DeploymentEnvironment.Test,
        HostRole role = HostRole.Preprocessor) => HostProfile.Create(new() { Environment = environment, Role = role });

    private static WebApplicationBuilder Host(string appId="fixture-preprocessor")
    {
        var builder = WebApplication.CreateSlimBuilder();
        builder.Configuration.Sources.Clear();
        builder.Configuration.AddInMemoryCollection(Configuration().AsEnumerable()
            .ToDictionary(x => "Intelliman:" + x.Key, x => x.Value));
        builder.Configuration.AddInMemoryCollection(new Dictionary<string, string?>
        {
            ["Intelliman:Preprocessing:Enabled"] = "true",
            ["Intelliman:Dapr:AppId"] = appId,
            ["Intelliman:Dapr:PubSubName"] = appId+"-bus",
            ["Intelliman:Storage:Media"] = "https://fixture.blob.core.windows.net",
            ["Intelliman:Storage:ApplicationState"] = "https://fixture.table.core.windows.net",
            ["OPENAI_API_KEY"] = null
        });
        return builder;
    }

    private sealed class FixtureClock : TimeProvider
    {
        internal DateTimeOffset Now = DateTimeOffset.UnixEpoch;
        public override DateTimeOffset GetUtcNow() => Now;
    }

    private sealed class IntentRows : IPreprocessInputStore, IPublicationIntentStore
    {
        internal StoredPublicationIntent? Row;
        public Task<StoredPublicationIntent?> ReadAsync(string source, string post, CancellationToken token)
            => Task.FromResult(Row?.Intent.Source == source && Row.Intent.Post == post ? Row : null);
        public Task<bool> TryCreateAsync(PublicationIntent intent, CancellationToken token)
        {
            if (Row is not null) return Task.FromResult(false);
            Row = new(intent, "fixture-1");
            return Task.FromResult(true);
        }
        public Task<bool> TryReplaceAsync(string expectedETag, PublicationIntent replacement, CancellationToken token)
        {
            if (Row?.ETag != expectedETag) return Task.FromResult(false);
            Row = new(replacement, "fixture-" + replacement.Version);
            return Task.FromResult(true);
        }
    }

    private sealed class Payloads : IPublicationPayloadStore
    {
        private readonly Dictionary<string, byte[]> values = [];
        public Task PutAsync(string hash, ReadOnlyMemory<byte> bytes, CancellationToken token)
        {
            values.TryAdd(hash, bytes.ToArray());
            return Task.CompletedTask;
        }
        public Task<byte[]> ReadAsync(string hash, int maximumBytes, CancellationToken token)
            => Task.FromResult(values[hash].ToArray());
    }

    private sealed class RewriteFixture : IStructuredPostRewriter, IRewriteResults
    {
        internal int Calls;
        private SavedRewrite? result;
        public Task<SavedRewrite?> ReadAsync(string job, CancellationToken token) => Task.FromResult(result);
        public Task<bool> TryCreateAsync(string job, SavedRewrite saved, CancellationToken token)
        {
            if (result is not null) return Task.FromResult(false);
            result = saved;
            return Task.FromResult(true);
        }
        public Task<RewriteText?> RewriteAsync(RelayPost original, RewriteProfile profile, CancellationToken token)
        {
            Calls++;
            return Task.FromResult<RewriteText?>(new("Rewritten 15 NZD."));
        }
    }

    private sealed class QueueHandler : IMessageHandler<PreprocessPostCommand>
    {
        public int Calls { get; private set; }
        public PreprocessPostCommand? Message { get; private set; }
        public Task HandleAsync(PreprocessPostCommand message,CancellationToken token)
        { Calls++; Message=message; return Task.CompletedTask; }
    }

#if INTELLIMAN_NIOBIUM_AI
    [TestMethod]
    [DataRow(DeploymentEnvironment.Test,"fixture-qa-processor")]
    [DataRow(DeploymentEnvironment.Prod,"fixture-live-processor")]
    public void HostRequiresAnExplicitCredentialAndDisablesContentAndNonTextCapabilities(DeploymentEnvironment environment,string appId)
    {
        var host = Host(appId);
        var error = Assert.Throws<InvalidOperationException>(() => PreprocessorHost.Register(host, Profile(environment), () => appId));
        StringAssert.Contains(error.Message, "provider credential is unavailable");
        Assert.IsFalse(host.Services.Any(x => x.ServiceType == typeof(PreprocessorWorker)));
        host.Configuration["OPENAI_API_KEY"] = "fixture-only-not-a-real-credential";
        host.Services.Configure<HttpClientTraceInstrumentationOptions>(options =>
            options.FilterHttpRequestMessage = request => request.Method == HttpMethod.Get);
        Assert.IsTrue(PreprocessorHost.Register(host, Profile(environment), () => appId));
        Assert.IsTrue(host.Services.Any(x => x.ServiceType == typeof(IHostedService) &&
            x.ImplementationType == typeof(PreprocessRecoveryHostedService)));
        Assert.IsTrue(host.Services.Any(x => x.ServiceType == typeof(IMessageHandler<PreprocessPostCommand>) &&
            x.Lifetime == ServiceLifetime.Scoped));
        using var services = host.Services.BuildServiceProvider();
        var options = services.GetRequiredService<IOptions<OpenAIOptions>>().Value;
        Assert.AreEqual("https://api.example.invalid/v1", options.ResponseEndpoint);
        Assert.AreEqual("fixture-only-not-a-real-credential", options.ResponseEndpointKey);
        Assert.AreEqual("", options.ImageEndpoint);
        Assert.AreEqual("", options.ImageEndpointKey);
        Assert.AreEqual("", options.VideoEndpoint);
        Assert.AreEqual("", options.VideoEndpointKey);
        Assert.IsFalse(options.EnableSensitiveDataTelemetry);
        Assert.AreEqual(0, options.MaxRetries);
        Assert.IsEmpty(options.RetryKeywords);
        var filter = services.GetRequiredService<IOptions<HttpClientTraceInstrumentationOptions>>().Value.FilterHttpRequestMessage!;
        using var provider = new HttpRequestMessage(HttpMethod.Get, "https://api.example.invalid/v1");
        using var permitted = new HttpRequestMessage(HttpMethod.Get, "https://another.example.invalid/health");
        using var previouslyDenied = new HttpRequestMessage(HttpMethod.Post, "https://another.example.invalid/health");
        Assert.IsFalse(filter(provider));
        Assert.IsTrue(filter(permitted));
        Assert.IsFalse(filter(previouslyDenied));
    }

    [TestMethod]
    public async Task SharedNiobiumTypedClientReceivesOnlyTextAndNoMediaOrDestinations()
    {
        var config=Configuration();
        var routes=PreprocessRouteSettings.Read(config,Enum.GetValues<SourceKind>(),true);
        var input=routes.Preprocess.Select(routes.Edge.Route(Post(SourceKind.FacebookPage,"ai-source")))!;
        var settings=new PreprocessorSettings(config.GetSection("Preprocessing"),routes);
        FixtureClientFactory fake=new();
        var adapter=new NiobiumTextRewriter(fake,settings);
        var result=await adapter.RewriteAsync(input.Original.Post,settings.Resolve(input),default);
        Assert.AreEqual("Revised 15 NZD.",result!.Text);
        Assert.AreEqual("model-fixture",fake.Model);
        Assert.AreEqual(1,fake.Client.Calls);
        Assert.IsTrue(fake.Client.Typed);
        StringAssert.Contains(fake.Client.Text,"Original 15 NZD.");
        Assert.IsFalse(fake.Client.Text.Contains("ai-source",StringComparison.Ordinal));
        Assert.IsFalse(fake.Client.Text.Contains("sender",StringComparison.Ordinal));
        Assert.IsFalse(fake.Client.Text.Contains("image/jpeg",StringComparison.Ordinal));
    }

    private sealed class FixtureClientFactory:IChatClientFactory
    {
        internal FakeChat Client { get; }=new();
        internal string? Model;
        public IChatClient CreateChatClient(string model,string? provider=null)
        { Model=model;return Client; }
    }

    private sealed class FakeChat:IChatClient
    {
        internal int Calls;
        internal bool Typed;
        internal string Text="";
        public Task<ChatResponse> GetResponseAsync(IEnumerable<ChatMessage> messages,ChatOptions? options=null,
            CancellationToken cancellationToken=default)
        {
            Calls++;
            Typed=options?.ResponseFormat is ChatResponseFormatJson;
            Text=string.Join("\n",messages.Select(x=>x.Text));
            return Task.FromResult(new ChatResponse(new ChatMessage(ChatRole.Assistant,JsonSerializer.Serialize(new RewriteText("Revised 15 NZD.")))));
        }
        public IAsyncEnumerable<ChatResponseUpdate> GetStreamingResponseAsync(IEnumerable<ChatMessage> messages,
            ChatOptions? options=null,CancellationToken cancellationToken=default)=>throw new AssertFailedException("No streaming/extra call.");
        public object? GetService(Type serviceType,object? serviceKey=null)=>serviceType.IsInstanceOfType(this)?this:null;
        public void Dispose(){}
    }
#endif
}
