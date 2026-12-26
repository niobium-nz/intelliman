using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.Logging;
using Niobium.Messaging;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Hosting;
using Intelliman.Server.Direct;
using Microsoft.AspNetCore.Builder;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium.File;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class PublicationRecoveryCompositionTests
{
    private static WebApplicationBuilder Builder(bool recovery, string revision = "rev1", bool dispatch = true, DeploymentEnvironment environment = DeploymentEnvironment.Test)
    {
        WebApplicationBuilder builder = WebApplication.CreateSlimBuilder();
        string suffix = environment.ToString().ToLowerInvariant();
        builder.Configuration.AddInMemoryCollection(new Dictionary<string, string?>
        {
            ["Intelliman:Relay:Enabled"] = "true",
            ["Intelliman:Relay:PublicationRecovery:Enabled"] = recovery.ToString(),
            ["Intelliman:Environment"] = environment.ToString(),
            ["Intelliman:Dispatch:Enabled"] = dispatch.ToString(),
            ["Intelliman:WhatsApp:Runtime:Enabled"] = dispatch.ToString(),
            ["Intelliman:WhatsApp:AccountAlias"] = "sender",
            ["Intelliman:RoutingRevision"] = revision,
            ["Intelliman:Storage:Media"] = $"https://fixturemedia{suffix}.blob.core.windows.net",
            ["Intelliman:Storage:ApplicationState"] = $"https://fixturestate{suffix}.table.core.windows.net",
            ["Intelliman:Destinations:group:GroupId"] = "12345@g.us",
            ["Intelliman:Routes:WhatsApp:route:SourceId"] = "source",
            ["Intelliman:Routes:WhatsApp:route:Destinations:0"] = "group",
            ["Intelliman:Dapr:PubSubName"] = $"fixture-sender-{suffix}-bus",
            ["Intelliman:Dapr:PublisherAppId"] = $"fixture-edge-{suffix}",
            ["Intelliman:Dapr:PublisherComponent"] = $"fixture-edge-{suffix}-queues",
            ["Intelliman:Dapr:RecoveryPublisherAppId"] = $"fixture-sender-{suffix}",
            ["CONTAINER_APP_NAME"] = $"fixture-sender-{suffix}",
            ["WHATSAPP_SENDER_GUARD_KEY"] = new string('a', 64),
            ["WHATSAPP_SENDER_OPERATOR_KEY"] = new string('b', 48)
        });
        return builder;
    }

    private static bool AddFixtureDirect(WebApplicationBuilder builder, HostProfile profile)
        => builder.AddDirect(profile, () => builder.Configuration["CONTAINER_APP_NAME"]);

    private static HostProfile Profile(HostRole role = HostRole.Dispatcher, DeploymentEnvironment environment = DeploymentEnvironment.Test)
        => HostProfile.Create(new IntellimanOptions { Environment = environment, Role = role });

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test)]
    [DataRow(DeploymentEnvironment.Prod)]
    public async Task DispatcherSweepsPersistedWorkWithoutEdgeAndRefusesChangedRevision(DeploymentEnvironment environment)
    {
        foreach (var (changed, corrupted) in new[] { (false, false), (true, false), (false, true) })
        {
            SourceOutboxFixture state = new();
            MemoryFiles media = new();
            MediaReference reference = await new ImageWriter(media).StoreAsync("image/jpeg", [255, 216, 255, 1], default);
            RelayPost post = new(new(SourceKind.WhatsApp, "source"), "synthetic", state.Clock.Now,
                state.Clock.Now, "synthetic", [reference]);
            DispatchPostCommand original = DispatchPostCommand.Create("route", "rev1", post, [new("group")]);
            // Previous Edge process captures and then disconnects without publishing.
            PublicationOutbox prior = new(state, state, (_, _) => Task.CompletedTask,
                (_, _) => throw new InvalidOperationException(), state.Clock);
            var row = await prior.CaptureAsync(original, default);

            WebApplicationBuilder builder = Builder(true, changed ? "rev2" : "rev1", environment:environment);
            Assert.IsTrue(AddFixtureDirect(builder, Profile(environment:environment)));
            state.Register(builder.Services);
            builder.Services.AddSingleton<IFileService>(corrupted ? new MemoryFiles(read: () => new MemoryStream([42])) : media);
            builder.Services.AddSingleton<IPublicationScanStore>(new Scan(row));
            List<DispatchPostCommand> sent = [];
            builder.Services.AddSingleton<Func<DispatchPostCommand, CancellationToken, Task>>((command, _) =>
            { sent.Add(command); return Task.CompletedTask; });
            await using var services = builder.Services.BuildServiceProvider();
            Assert.IsTrue(services.GetServices<IHostedService>().Any(service => service is PublicationRecoveryHostedService));
            await using var scope = services.CreateAsyncScope();
            var receipt = await scope.ServiceProvider.GetRequiredService<PublicationRecovery>().SweepAsync(2, 25, default);
            bool blocked = changed || corrupted;
            Assert.AreEqual(blocked ? 0 : 1, receipt.NewlyAcknowledged);
            Assert.AreEqual(blocked ? 0 : 1, sent.Count);
            var saved = state.Rows.Values.Single().Intent;
            Assert.AreEqual(blocked ? PublicationIntent.ActionRequired : PublicationIntent.Acknowledged, saved.State);
            if (changed) Assert.AreEqual(PublicationIntent.RouteChanged, saved.Problem);
            else if (corrupted) Assert.AreEqual(PublicationIntent.InvalidPayload, saved.Problem);
            else
            {
                Assert.AreEqual(original.JobId, sent.Single().JobId);
                Assert.AreEqual(reference.Sha256, sent.Single().Post.Media.Single().Sha256);
            }
        }
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test)]
    [DataRow(DeploymentEnvironment.Prod)]
    public void DisabledOrNonConsumingDoesNotScheduleRecovery(DeploymentEnvironment environment)
    {
        var standby = Builder(false, dispatch: false, environment:environment);
        Assert.IsTrue(AddFixtureDirect(standby, Profile(environment:environment)));
        Assert.IsFalse(standby.Services.Any(d => d.ImplementationType == typeof(PublicationRecoveryHostedService)));
        Assert.IsFalse(standby.Services.Any(d => d.ServiceType == typeof(IPublicationScanStore)));
        Assert.Throws<InvalidOperationException>(() => AddFixtureDirect(Builder(true, dispatch: false, environment:environment), Profile(environment:environment)));
        Assert.Throws<InvalidOperationException>(() => AddFixtureDirect(Builder(true,environment:environment), Profile(HostRole.Edge,environment)));
        foreach (var (key,value) in new (string,string?)[]
        {
            ("Intelliman:Dapr:RecoveryPublisherAppId","wrong"),
            ("CONTAINER_APP_NAME","foreign-host"),
            ("CONTAINER_APP_NAME",null),
            ("Intelliman:Dapr:PublisherAppId",$"fixture-sender-{environment.ToString().ToLowerInvariant()}"),
            ("Intelliman:Dapr:PublisherComponent",$"fixture-sender-{environment.ToString().ToLowerInvariant()}-bus")
        })
        {
            var wrongPair=Builder(true,environment:environment);
            wrongPair.Configuration[key]=value;
            Assert.Throws<InvalidOperationException>(()=>AddFixtureDirect(wrongPair, Profile(environment:environment)),key);
        }
        Assert.Throws<InvalidOperationException>(()=>AddFixtureDirect(Builder(true,environment:DeploymentEnvironment.Local),
            Profile(environment:DeploymentEnvironment.Local)));
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test,false)]
    [DataRow(DeploymentEnvironment.Prod,false)]
    [DataRow(DeploymentEnvironment.Test,true)]
    [DataRow(DeploymentEnvironment.Prod,true)]
    public async Task ActualDaprSubscriptionAcceptsOnlyConfiguredIndependentPublisherPairs(DeploymentEnvironment environment,bool withPreprocessing)
    {
        var builder=Builder(true,environment:environment);
        builder.WebHost.UseTestServer();builder.Logging.ClearProviders();
        var capture=new SubscriptionCapture();
        builder.Services.AddSingleton<IMessageHandler<DispatchPostCommand>>(capture);
        var root=builder.Configuration.GetSection("Intelliman");
        string suffix=environment.ToString().ToLowerInvariant();
        string other=environment==DeploymentEnvironment.Test?"prod":"test";
        string preprocess=$"fixture-processor-{suffix}", preprocessComponent=preprocess+"-bus";
        if(withPreprocessing)
        {
            root["Relay:PreprocessorDispatch:Enabled"]="true";
            root["Relay:DurableDispatch:Enabled"]="true";
            root["Dapr:PreprocessorPublisherAppId"]=preprocess;
            root["Dapr:PreprocessorPublisherComponent"]=preprocessComponent;
        }
        var subscription=new DispatchSubscription(root,builder.Configuration["CONTAINER_APP_NAME"]);
        await using var host=builder.Build();
        host.Use(async (context,next)=>{context.Connection.RemoteIpAddress=IPAddress.Loopback;await next();});
        subscription.Map(host);
        await host.StartAsync();
        using var client=host.GetTestClient();
        string own=$"fixture-sender-{suffix}", ownComponent=$"fixture-sender-{suffix}-bus";
        string source=$"fixture-edge-{suffix}", sourceComponent=$"fixture-edge-{suffix}-queues";
        var routes=await client.GetFromJsonAsync<JsonElement>("/dapr/subscribe");
        Assert.HasCount(1,routes.EnumerateArray().ToArray());
        Assert.AreEqual(ownComponent,routes[0].GetProperty("pubsubname").GetString());
        var command=DispatchPostCommand.Create("route","rev1",new RelayPost(new(SourceKind.WhatsApp,"source"),
            "fictional",DateTimeOffset.UnixEpoch,DateTimeOffset.UnixEpoch,"fixture",[]),[new DestinationReference("group")]);
        foreach(var (app,component,expected) in new[]
        {
            (source,sourceComponent,"SUCCESS"),(own,ownComponent,"SUCCESS"),
            (source,ownComponent,"RETRY"),(own,sourceComponent,"RETRY"),
            ($"fixture-sender-{other}",$"fixture-sender-{other}-bus","RETRY"),
            ($"fixture-edge-{other}",$"fixture-edge-{other}-queues","RETRY"),
            (preprocess,preprocessComponent,withPreprocessing?"SUCCESS":"RETRY"),
            (preprocess,ownComponent,"RETRY"),(own,preprocessComponent,"RETRY"),
            (source,preprocessComponent,"RETRY"),(preprocess,sourceComponent,"RETRY"),
            ($"fixture-processor-{other}",$"fixture-processor-{other}-bus","RETRY")
        })
        {
            using var reply=await client.PostAsJsonAsync(routes[0].GetProperty("route").GetString(),new
            {
                specversion="1.0",type="com.dapr.event.sent",id=Guid.NewGuid().ToString("D"),
                source=app,pubsubname=component,topic="dispatchpostcommand",datacontenttype="application/json",data=command
            });
            Assert.AreEqual(HttpStatusCode.OK,reply.StatusCode);
            Assert.AreEqual(expected,(await reply.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("status").GetString());
        }
        Assert.HasCount(withPreprocessing?3:2,capture.Messages);
        Assert.IsTrue(capture.Messages.All(message=>message.JobId==command.JobId));
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test)]
    [DataRow(DeploymentEnvironment.Prod)]
    public void MergedConfigurationCannotSubstituteForNativeContainerAppIdentity(DeploymentEnvironment environment)
    {
        var builder=Builder(true,environment:environment);
        const string alternate="fictional-native-metadata-not-the-current-app";
        string fake=Environment.GetEnvironmentVariable("CONTAINER_APP_NAME")==alternate ? alternate+"-other" : alternate;
        builder.Configuration["CONTAINER_APP_NAME"]=fake;
        builder.Configuration["Intelliman:Dapr:RecoveryPublisherAppId"]=fake;
        // No injected fixture: the actual production composition must read the process environment.
        Assert.ThrowsExactly<InvalidOperationException>(()=>builder.AddDirect(Profile(environment:environment)));
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test)]
    [DataRow(DeploymentEnvironment.Prod)]
    public void OptionalPreprocessorCannotShareEitherOwningRoleIdentityOrComponent(DeploymentEnvironment environment)
    {
        var builder=Builder(true,environment:environment);
        var root=builder.Configuration.GetSection("Intelliman");
        root["Relay:PreprocessorDispatch:Enabled"]="true";
        root["Relay:DurableDispatch:Enabled"]="true";
        const string preprocessor="fixture-processor", preprocessComponent=preprocessor+"-bus";
        root["Dapr:PreprocessorPublisherAppId"]=preprocessor;
        root["Dapr:PreprocessorPublisherComponent"]=preprocessComponent;
        string nativeName=builder.Configuration["CONTAINER_APP_NAME"]!;
        string originalOwnComponent=root["Dapr:PubSubName"]!;
        string originalEdgeApp=root["Dapr:PublisherAppId"]!, originalEdgeComponent=root["Dapr:PublisherComponent"]!;
        Assert.IsNotNull(new DispatchSubscription(root,nativeName));
        root["Dapr:RecoveryPublisherAppId"]=preprocessor;
        Assert.ThrowsExactly<InvalidOperationException>(()=>new DispatchSubscription(root,preprocessor));
        root["Dapr:RecoveryPublisherAppId"]=nativeName;
        root["Dapr:PubSubName"]=preprocessComponent;
        Assert.ThrowsExactly<InvalidOperationException>(()=>new DispatchSubscription(root,nativeName));
        root["Dapr:PubSubName"]=originalOwnComponent;
        root["Dapr:PublisherAppId"]=preprocessor;
        Assert.ThrowsExactly<InvalidOperationException>(()=>new DispatchSubscription(root,nativeName));
        root["Dapr:PublisherAppId"]=originalEdgeApp;
        root["Dapr:PublisherComponent"]=preprocessComponent;
        Assert.ThrowsExactly<InvalidOperationException>(()=>new DispatchSubscription(root,nativeName));
        root["Dapr:PublisherComponent"]=originalEdgeComponent;
        root["Dapr:PreprocessorPublisherComponent"]="fixture-other-bus";
        Assert.ThrowsExactly<InvalidOperationException>(()=>new DispatchSubscription(root,nativeName));
        root["Dapr:PreprocessorPublisherComponent"]=preprocessComponent;
        Assert.IsNotNull(new DispatchSubscription(root,nativeName));
    }

    private sealed class SubscriptionCapture : IMessageHandler<DispatchPostCommand>
    {
        internal List<DispatchPostCommand> Messages {get;}=[];
        public Task HandleAsync(DispatchPostCommand command,CancellationToken token)
        { Messages.Add(command);return Task.CompletedTask; }
    }

    private sealed class Scan(PublicationIntent intent) : IPublicationScanStore
    {
        public Task<PublicationScanCursor?> ReadCursorAsync(CancellationToken token) => Task.FromResult<PublicationScanCursor?>(null);
        public Task<PublicationScanPage> ReadPageAsync(string? continuation, int limit, CancellationToken token)
            => Task.FromResult(new PublicationScanPage([new(intent.Source, intent.Post)], null));
        public Task<bool> TryAdvanceAsync(PublicationScanCursor? expected, string? continuation, CancellationToken token)
            => Task.FromResult(true);
    }
}
