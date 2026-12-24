using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Preprocessing;
using Intelliman.Core.Preprocessing;
using Intelliman.Server.Preprocessing;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Niobium.Messaging.Dapr;
#if INTELLIMAN_NIOBIUM_AI
using Microsoft.Extensions.AI;
using Niobium.AI;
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
        builder.Services.AddSingleton<IDaprQueueHandler<PreprocessPostCommand>>(handler);
        await using var app=builder.Build();
        app.Use(async(context,next)=>{context.Connection.RemoteIpAddress=IPAddress.Loopback;await next(context);});
        new PreprocessorSubscription(config).Map(app);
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

    private sealed class QueueHandler : IDaprQueueHandler<PreprocessPostCommand>
    {
        public int Calls { get; private set; }
        public PreprocessPostCommand? Message { get; private set; }
        public Task HandleAsync(PreprocessPostCommand message,CancellationToken token)
        { Calls++; Message=message; return Task.CompletedTask; }
    }

#if INTELLIMAN_NIOBIUM_AI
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
