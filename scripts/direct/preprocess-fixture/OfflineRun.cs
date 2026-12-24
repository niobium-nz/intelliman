#if FIXTURE_OFFLINE
using System.Net;
using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Preprocessing;
using Intelliman.Core.Direct;
using Intelliman.Core.Preprocessing;
using Intelliman.Server.Preprocessing;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.File;

internal static class OfflineRun
{
    // No real Azure/provider client is instantiated. Exercise the actual host's
    // registration and callback against explicit in-memory custody ports.
    internal static async Task Run(Manifest m)
    {
        var clock=new FixtureProgram.Clock(new DateTimeOffset(2026,12,25,0,0,0,TimeSpan.Zero));var model=new FixtureProgram.ScriptedFactory();var builder=FixtureProgram.Host(m,35126,model);var routes=PreprocessRouteSettings.Read(builder.Configuration.GetSection("Intelliman"),Enum.GetValues<SourceKind>(),true,true);var input=FixtureProgram.Command(routes.Edge,routes.Preprocess,"valid-fixture");
        var inputRows=new Rows();var outputRows=new Rows();var blobs=new Blobs();var results=new Results();var services=builder.Services;
        services.RemoveAll<IAzureTableClientFactory>();services.RemoveAll<IFileService>();services.RemoveAll<IRepository<PreprocessInputRecord>>();services.RemoveAll<IRepository<RewriteResultRecord>>();services.RemoveAll<IRepository<PublicationIntent>>();services.RemoveAll<IRepository<PreprocessInputCursor>>();services.RemoveAll<IPreprocessInputStore>();services.AddSingleton<IPreprocessInputStore>(inputRows);services.RemoveAll<IPublicationIntentStore>();services.AddSingleton<IPublicationIntentStore>(outputRows);services.RemoveAll<IRewriteResults>();services.AddSingleton<IRewriteResults>(results);services.RemoveAll<IPublicationPayloadStore>();services.AddSingleton<IPublicationPayloadStore>(blobs);services.RemoveAll<TimeProvider>();services.AddSingleton<TimeProvider>(clock);services.RemoveAll<Func<DispatchPostCommand,CancellationToken,Task>>();int publishes=0;services.AddSingleton<Func<DispatchPostCommand,CancellationToken,Task>>((_,_)=>{publishes++;return Task.CompletedTask;});
        // Guard the source-only proof: any dependency on a cloud factory fails resolution; the only callback is TestServer.
        var source=new PreprocessSourceOutbox(inputRows,blobs,(_,_)=>throw new InvalidOperationException(),(_,_)=>Task.CompletedTask,clock,routes.Preprocess);await source.CaptureAsync(input,default);
        await using var app=builder.Build();app.Use(async(context,next)=>{context.Connection.RemoteIpAddress=IPAddress.Loopback;await next(context);});app.Services.GetRequiredService<PreprocessorSubscription>().Map(app);await app.StartAsync();using var client=app.GetTestClient();
        async Task<string?> Callback(string component){byte[] bytes=JsonSerializer.SerializeToUtf8Bytes(new{specversion="1.0",id="fictional",source=m.EdgeApp,type="com.dapr.event.sent",topic=Manifest.InputQueue,pubsubname=component,data=input},FixtureProgram.Json);using var content=new ByteArrayContent(bytes);content.Headers.ContentType=new("application/cloudevents+json");using var response=await client.PostAsync("/dapr/receive",content);response.EnsureSuccessStatusCode();using var json=JsonDocument.Parse(await response.Content.ReadAsByteArrayAsync());return json.RootElement.GetProperty("status").GetString();}
        FixtureProgram.Check(await Callback("wrong-fixture-component")=="RETRY"&&model.Calls==0,"actual callback rejects crossed pair");FixtureProgram.Check(await Callback(m.EdgeComponent)=="SUCCESS"&&model.Good==1&&publishes==1,"actual DI callback and product worker");FixtureProgram.Check(await Callback(m.EdgeComponent)=="SUCCESS"&&model.Good==1&&publishes==1,"actual duplicate callback no rewrite");await app.StopAsync();Console.WriteLine("PASS offline actual Host DI/typed callback and worker against in-memory custody; crossed pair denied and duplicate idempotent");
    }
    private sealed class Rows:IPreprocessInputStore,IPublicationIntentStore
    {
        StoredPublicationIntent? row;int tags;public Task<StoredPublicationIntent?> ReadAsync(string source,string post,CancellationToken token)=>Task.FromResult(row?.Intent.Source==source&&row.Intent.Post==post?row:null);
        public Task<bool> TryCreateAsync(PublicationIntent intent,CancellationToken token){if(row!=null)return Task.FromResult(false);row=new(intent,"tag-"+(++tags));return Task.FromResult(true);}
        public Task<bool> TryReplaceAsync(string expected,PublicationIntent replacement,CancellationToken token){if(row?.ETag!=expected)return Task.FromResult(false);row=new(replacement,"tag-"+(++tags));return Task.FromResult(true);}
    }
    private sealed class Blobs:IPublicationPayloadStore
    {
        private readonly Dictionary<string,byte[]> data=[];public Task PutAsync(string hash,ReadOnlyMemory<byte> bytes,CancellationToken token){data.TryAdd(hash,bytes.ToArray());return Task.CompletedTask;}public Task<byte[]> ReadAsync(string hash,int length,CancellationToken token)=>Task.FromResult(data[hash].ToArray());
    }
    private sealed class Results:IRewriteResults
    {
        SavedRewrite? saved;public Task<SavedRewrite?> ReadAsync(string jobId,CancellationToken token)=>Task.FromResult(saved?.Dispatch.JobId==jobId?saved:null);public Task<bool> TryCreateAsync(string jobId,SavedRewrite value,CancellationToken token){if(saved!=null)return Task.FromResult(false);saved=value;return Task.FromResult(true);}
    }
}
#endif
