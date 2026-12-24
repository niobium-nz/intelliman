using System.Net;
using System.Text.Json;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Preprocessing;
using Intelliman.Core.Direct;
using Intelliman.Core.Hosting;
using Intelliman.Core.Preprocessing;
using Intelliman.Server.Preprocessing;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.AI;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Microsoft.Extensions.Hosting;
using Niobium.AI;
using Niobium.AI.OpenAI;
using Niobium.Messaging.Dapr;

internal static class FixtureProgram
{
    internal static readonly JsonSerializerOptions Json=new(JsonSerializerDefaults.Web){RespectNullableAnnotations=true,RespectRequiredConstructorParameters=true,AllowDuplicateProperties=false};
    private sealed class FixtureAssertionException(string label):Exception(label);
    internal static void Check(bool valid,string label){if(!valid)throw new FixtureAssertionException(label);}
    internal static string Hash(ReadOnlySpan<byte> bytes)=>Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(bytes));
    internal static Manifest FakeManifest(){var sub=Guid.NewGuid();const string nonce="0123456789abcdef";var id=Manifest.NamespaceId(sub,nonce);return new(Guid.NewGuid(),sub,nonce,id,id+"/queues/"+Manifest.InputQueue,id+"/queues/"+Manifest.OutputQueue,"im126-"+nonce,"Im126Input"+nonce,"Im126Result"+nonce,"Im126Dispatch"+nonce,new(Guid.NewGuid(),Guid.NewGuid()),new(Guid.NewGuid(),Guid.NewGuid()),new(Guid.NewGuid(),Guid.NewGuid()),"/tmp/im126/bin/daprd",Manifest.DaprDigest);}
    internal static WebApplicationBuilder Host(Manifest m,int port,ScriptedFactory model)
    {
        var builder=WebApplication.CreateSlimBuilder();builder.Configuration.Sources.Clear();builder.WebHost.UseTestServer();builder.Configuration.AddInMemoryCollection(new Dictionary<string,string?>{
            ["Intelliman:Environment"]="TEST",["Intelliman:RoutingRevision"]="fixture-revision-"+m.Nonce,["Intelliman:Routes:FacebookPage:fixture-rewrite:SourceId"]="fixture-source",["Intelliman:Routes:FacebookPage:fixture-rewrite:NextHop:Kind"]="Queue",["Intelliman:Routes:FacebookPage:fixture-rewrite:NextHop:Queue"]=Manifest.InputQueue,
            ["Intelliman:Routes:FacebookPage:fixture-rewrite:Preprocess:ProfileId"]="fixture-caption",["Intelliman:Routes:FacebookPage:fixture-rewrite:Preprocess:ProfileVersion"]="v1",["Intelliman:Routes:FacebookPage:fixture-rewrite:Preprocess:Destinations:0:GroupAlias"]="fixture-group",["Intelliman:Routes:FacebookPage:fixture-rewrite:Preprocess:Destinations:0:AccountAlias"]="fixture-account",
            ["Intelliman:Preprocessing:Enabled"]="true",["Intelliman:Preprocessing:Endpoint"]="https://api.example.invalid/v1",["Intelliman:Preprocessing:Provider"]="OpenAI",["Intelliman:Preprocessing:Model"]="fixture-model",["Intelliman:Preprocessing:Profiles:fixture-caption:Version"]="v1",["Intelliman:Preprocessing:Profiles:fixture-caption:Instructions"]="Preserve facts.",["Intelliman:Preprocessing:Profiles:fixture-caption:MaximumTextLength"]="120",["Intelliman:Preprocessing:Profiles:fixture-caption:RequiredVerbatim:0"]="15 NZD",
            ["Intelliman:Dapr:AppId"]=PreprocessRegistration.AppId,["Intelliman:Dapr:PubSubName"]=PreprocessRegistration.Component,["Intelliman:Dapr:PublisherAppId"]=m.EdgeApp,["Intelliman:Dapr:PublisherComponent"]=m.EdgeComponent,["DAPR_HTTP_PORT"]=port.ToString(System.Globalization.CultureInfo.InvariantCulture),["Intelliman:Storage:Media"]="https://intellimanstdtest.blob.core.windows.net",["Intelliman:Storage:ApplicationState"]="https://intellimanstdtest.table.core.windows.net",["OPENAI_API_KEY"]="fixture-only-not-a-real-credential"});
        Check(PreprocessorHost.Register(builder,HostProfile.Create(new(){Environment=DeploymentEnvironment.Test,Role=HostRole.Preprocessor})),"actual host selected");
        Check(builder.Services.Any(d=>d.ServiceType==typeof(IHostedService)&&d.ImplementationType==typeof(PreprocessRecoveryHostedService)),"actual hosted recovery registered");
        // Never instantiate the real provider or any image/video implementation. Retain product NiobiumTextRewriter.
        foreach(var d in builder.Services.Where(d=>d.ServiceType==typeof(IChatClientFactory)||d.ServiceType.Namespace=="Niobium.AI.OpenAI"||d.ImplementationType?.Namespace=="Niobium.AI.OpenAI"||d.ServiceType==typeof(IImageClientFactory)||d.ServiceType==typeof(IVideoClientFactory)||d.ImplementationType==typeof(PreprocessRecoveryHostedService)).ToArray())builder.Services.Remove(d);
        builder.Services.AddSingleton<IChatClientFactory>(model);
        Check(builder.Services.Any(d=>d.ServiceType==typeof(IStructuredPostRewriter)&&d.ImplementationType==typeof(NiobiumTextRewriter))&&builder.Services.Count(d=>d.ServiceType==typeof(IChatClientFactory))==1,"typed product adapter, scripted factory only");return builder;
    }
    internal static PreprocessPostCommand Command(EdgeRoutes routes,PreprocessRoutes preprocess,string label)=>preprocess.Select(routes.Route(new(new(SourceKind.FacebookPage,"fixture-source"),label,DateTimeOffset.UnixEpoch.AddDays(1),DateTimeOffset.UnixEpoch.AddDays(1),"Original 15 NZD "+label+".",[])))!;
    internal sealed class Clock(DateTimeOffset now):TimeProvider{internal DateTimeOffset Now=now;public override DateTimeOffset GetUtcNow()=>Now;}
    internal sealed class ScriptedFactory:IChatClientFactory
    {
        internal int Calls;internal int Good;internal int Invalid;
        public IChatClient CreateChatClient(string model,string? provider=null){Check(model=="fixture-model","exact fictional model");return new FakeChat(this);}
        private sealed class FakeChat(ScriptedFactory owner):IChatClient
        {
            public Task<ChatResponse> GetResponseAsync(IEnumerable<ChatMessage> messages,ChatOptions? options=null,CancellationToken cancellationToken=default)
            {
                cancellationToken.ThrowIfCancellationRequested();var list=messages.ToArray();Check(options?.ResponseFormat is ChatResponseFormatJson&&list.Length==2&&list[0].Role==ChatRole.System&&list[1].Role==ChatRole.User,"actual typed JSON model request");string text=list[1].Text;Check(text.Contains("Original 15 NZD",StringComparison.Ordinal)&&!text.Contains("fixture-account",StringComparison.Ordinal)&&!text.Contains("fixture-group",StringComparison.Ordinal)&&!text.Contains("fixture-source",StringComparison.Ordinal),"only fictional text/literal passed");owner.Calls++;string output;if(text.Contains("valid-fixture.",StringComparison.Ordinal)&&!text.Contains("invalid-fixture.",StringComparison.Ordinal)){owner.Good++;output="Rewritten 15 NZD valid-fixture.";}else if(text.Contains("invalid-fixture.",StringComparison.Ordinal)){owner.Invalid++;output="Missing required fact.";}else throw new InvalidOperationException("unexpected fictional model request");return Task.FromResult(new ChatResponse(new ChatMessage(ChatRole.Assistant,JsonSerializer.Serialize(new RewriteText(output)))));
            }
            public IAsyncEnumerable<ChatResponseUpdate> GetStreamingResponseAsync(IEnumerable<ChatMessage> messages,ChatOptions? options=null,CancellationToken cancellationToken=default)=>throw new InvalidOperationException("No streaming");
            public object? GetService(Type serviceType,object? serviceKey=null)=>serviceType.IsInstanceOfType(this)?this:null;public void Dispose(){}
        }
    }
    private static async Task SelfTest()
    {
        var m=FakeManifest();m.Validate();var fake=new ScriptedFactory();var b=Host(m,35126,fake);var config=b.Configuration.GetSection("Intelliman");var routes=PreprocessRouteSettings.Read(config,Enum.GetValues<SourceKind>(),true,true);var input=Command(routes.Edge,routes.Preprocess,"valid-fixture");var settings=new PreprocessorSettings(config.GetSection("Preprocessing"),routes);var typed=new NiobiumTextRewriter(fake,settings);Check((await typed.RewriteAsync(input.Original.Post,settings.Resolve(input),default))?.Text=="Rewritten 15 NZD valid-fixture."&&fake.Good==1,"actual typed adapter selftest");Check(!routes.Preprocess.Admits(new(1,input.Original,input.ProfileId,"changed")),"wrong profile rejected");try{(m with{Container="intelliman-media"}).Validate();throw new InvalidDataException("logical container accepted");}catch(InvalidOperationException){}Console.WriteLine("PASS offline actual TEST host registration, typed JSON scripted model and exact scope/revision; no Azure/provider calls");
#if FIXTURE_OFFLINE
        await OfflineRun.Run(m);
#endif
    }
    public static async Task<int> Main(string[] args){try{if(args is ["--self-test"]){await SelfTest();return 0;}
#if FIXTURE_OFFLINE
        throw new InvalidOperationException("offline mode excludes Azure execution");
#else
        if(args is not ["--execute",var path])throw new InvalidOperationException("explicit fixture manifest required");var m=JsonSerializer.Deserialize<Manifest>(await File.ReadAllBytesAsync(path),Json)??throw new InvalidDataException();using var budget=new CancellationTokenSource(TimeSpan.FromMinutes(4));await RealRun.Run(m,budget.Token);return 0;
#endif
    }catch(FixtureAssertionException e){Console.Error.WriteLine("Fixture assertion failed: "+e.Message);return 1;}catch(Exception e){Console.Error.WriteLine("Fixture refusal: "+e.GetType().Name);return 1;}}
}
