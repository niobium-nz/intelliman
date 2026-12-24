using System.Collections.Concurrent;
using System.Net;
using System.Reflection;
using System.Text.Json.Nodes;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Azure.Storage;
using Azure.Storage.Blobs;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.File;
using Niobium.File.Blob;
using Niobium.Identity;

namespace Intelliman.Server.Tests;

public sealed partial class PagePollingTests
{
    // Real application PagePoller/domain/outbox/media composition and actual
    // Niobium Table/Blob SDK adapters. Only terminal transports and broker are
    // fictional; no provider connection, local post storage or Azure identity.
    private sealed class PageFaultTable(string fault) : HttpMessageHandler, IAzureTableClientFactory
    {
        private readonly Dictionary<string,(JsonObject Row,int Version)> rows=[];
        internal string Fault = fault;
        internal int Faults, ProgressWrites, IntentWrites;
        internal int IntentCount=>rows.Keys.Count(k=>k.StartsWith("/PublicationIntents(",StringComparison.Ordinal));
        internal int ObservationCount=>rows.Keys.Count(k=>k.StartsWith("/SourceObservations(",StringComparison.Ordinal));
        internal int ProgressCount=>rows.Keys.Count(k=>k.StartsWith("/FacebookPollProgress(",StringComparison.Ordinal));

        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,string table,
            string? partition=null,CancellationToken cancellationToken=default)
        {
            Assert.IsTrue(table is "SourceObservations" or "FacebookPollProgress" or "PublicationIntents");
            return Task.FromResult(new TableServiceClient(new Uri("https://page-fixture.table.invalid"),
                new TableSharedKeyCredential("fixture",Convert.ToBase64String(new byte[32])),
                new TableClientOptions{Transport=new HttpClientTransport(new HttpClient(this,false)),Retry={MaxRetries=0}}));
        }

        private static string Key(string table,JsonObject row) =>
            $"/{table}(PartitionKey='{row["PartitionKey"]!.GetValue<string>()}',RowKey='{row["RowKey"]!.GetValue<string>()}')";
        private static string Tag(int version)=>$"W/\"datetime'2026-12-24T00%3A00%3A{version:D2}.0000000Z'\"";
        private static HttpResponseMessage Error(HttpStatusCode status,string code)
        {
            var result=new HttpResponseMessage(status){Content=new StringContent(
                "{\"odata.error\":{\"code\":\""+code+"\",\"message\":{\"lang\":\"en-US\",\"value\":\"fictional service\"}}}",null,"application/json")};
            result.Headers.TryAddWithoutValidation("x-ms-error-code",code);return result;
        }
        private HttpResponseMessage Unavailable(){Faults++;return Error(HttpStatusCode.ServiceUnavailable,"ServerBusy");}

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Assert.AreEqual("page-fixture.table.invalid",request.RequestUri!.Host);
            string path=Uri.UnescapeDataString(request.RequestUri.AbsolutePath);
            string table=path.TrimStart('/').Split('(',2)[0];
            Assert.IsTrue(table is "SourceObservations" or "FacebookPollProgress" or "PublicationIntents");
            if(request.Method==HttpMethod.Get)
            {
                StringAssert.StartsWith(path,"/"+table+"(PartitionKey=");
                if(Fault==(table switch {"SourceObservations"=>"observation-read","FacebookPollProgress"=>"progress-read",_=>"intent-read"}))
                    return Unavailable();
                if(!rows.TryGetValue(path,out var existing))return Error(HttpStatusCode.NotFound,"ResourceNotFound");
                var json=existing.Row.DeepClone().AsObject();
                json["odata.etag"]=Tag(existing.Version);json["Timestamp"]="2026-12-24T00:00:00Z";json["Timestamp@odata.type"]="Edm.DateTime";
                var found=new HttpResponseMessage(HttpStatusCode.OK){Content=new StringContent(json.ToJsonString(),null,"application/json")};
                found.Headers.TryAddWithoutValidation("ETag",Tag(existing.Version));return found;
            }
            Assert.IsTrue(request.Method==HttpMethod.Post||request.Method==HttpMethod.Put||
                (table=="FacebookPollProgress"&&(HttpMethod.Patch==request.Method||string.Equals(request.Method.Method,"MERGE",StringComparison.OrdinalIgnoreCase))),
                $"Unexpected fictional Table operation: {table} {request.Method.Method}");
            var replacement=JsonNode.Parse(await request.Content!.ReadAsStringAsync(token))!.AsObject();
            string key=Key(table,replacement);
            bool existingRow=rows.TryGetValue(key,out var prior);
            if(request.Method==HttpMethod.Post)
            {
                Assert.AreEqual("/"+table,path);
                if(existingRow)return Error(HttpStatusCode.Conflict,"EntityAlreadyExists");
            }
            else
            {
                Assert.AreEqual(key,path);
                if(table=="PublicationIntents")
                {
                    Assert.IsTrue(existingRow,"Publication update must own existing row.");
                    Assert.AreEqual(Tag(prior.Version),request.Headers.GetValues("If-Match").Single());
                }
            }
            if(table=="PublicationIntents"&&!existingRow&&Fault=="intent-create")return Unavailable();
            if(table=="FacebookPollProgress")ProgressWrites++;
            if(table=="PublicationIntents")IntentWrites++;
            rows[key]=(replacement,existingRow?prior.Version+1:1);
            if(table=="PublicationIntents"&&!existingRow&&Fault=="intent-ambiguous")
            {Faults++;throw new IOException("fictional successful create response lost");}
            var success=new HttpResponseMessage(HttpStatusCode.NoContent);
            success.Headers.TryAddWithoutValidation("ETag",Tag(rows[key].Version));return success;
        }
    }

    private sealed class PageFaultBlob(string fault) : HttpMessageHandler
    {
        private readonly Dictionary<string,byte[]> rows=[];
        private const string Tag="\"fixture-v1\"";
        private static readonly DateTimeOffset Now=new(2026,12,24,0,0,0,TimeSpan.Zero);
        internal string Fault=fault;
        internal int Faults;
        internal int MediaCount=>rows.Keys.Count(k=>k.StartsWith("/intelliman-media/direct/v1/",StringComparison.Ordinal));
        internal int PayloadCount=>rows.Keys.Count(k=>k.StartsWith("/intelliman-media/publication/v1/",StringComparison.Ordinal));
        private static HttpResponseMessage Error(HttpStatusCode status,string code)
        {
            var result=new HttpResponseMessage(status){Content=new StringContent(
                "<Error><Code>"+code+"</Code><Message>fictional storage</Message></Error>",null,"application/xml")};
            result.Headers.TryAddWithoutValidation("x-ms-error-code",code);return result;
        }
        private static HttpResponseMessage Result(HttpStatusCode status,byte[] bytes)
        {
            var response=new HttpResponseMessage(status){Content=new ByteArrayContent(bytes)};
            response.Headers.TryAddWithoutValidation("ETag",Tag);
            response.Headers.TryAddWithoutValidation("x-ms-blob-type","BlockBlob");
            response.Content.Headers.LastModified=Now;
            response.Content.Headers.ContentType=new("application/octet-stream");
            response.Content.Headers.ContentLength=bytes.Length;return response;
        }
        private HttpResponseMessage Unavailable(){Faults++;return Error(HttpStatusCode.ServiceUnavailable,"ServerBusy");}
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Assert.IsTrue(request.RequestUri!.Host.EndsWith(".fixtures.invalid",StringComparison.Ordinal));
            string path=Uri.UnescapeDataString(request.RequestUri.AbsolutePath);
            bool payload=path.StartsWith("/intelliman-media/publication/v1/",StringComparison.Ordinal);
            Assert.IsTrue(payload||path.StartsWith("/intelliman-media/direct/v1/",StringComparison.Ordinal));
            if(request.Method==HttpMethod.Put)
            {
                if(Fault==(payload?"payload-write":"media-write"))return Unavailable();
                if(payload)
                {
                    Assert.AreEqual("*",request.Headers.GetValues("If-None-Match").Single());
                    if(rows.ContainsKey(path))return Error(HttpStatusCode.Conflict,"BlobAlreadyExists");
                }
                rows[path]=await request.Content!.ReadAsByteArrayAsync(token);
                return Result(HttpStatusCode.Created,[]);
            }
            if(!rows.TryGetValue(path,out var bytes))return Error(HttpStatusCode.NotFound,"BlobNotFound");
            if(Fault==(payload?"payload-readback":"media-readback"))return Unavailable();
            if(request.Method==HttpMethod.Head)
            {
                var response=Result(HttpStatusCode.OK,[]);response.Content.Headers.ContentLength=bytes.Length;
                return response;
            }
            Assert.AreEqual(HttpMethod.Get,request.Method);
            Assert.AreEqual(Tag,request.Headers.GetValues("If-Match").Single());
            return Result(HttpStatusCode.OK,bytes);
        }
    }

    private sealed class PageCloudFailureFixture : IDisposable
    {
        private readonly HttpClient blobHttp;
        private readonly ConcurrentDictionary<string,BlobServiceClient> cache;
        private readonly string endpoint="https://page-capture-"+Guid.NewGuid().ToString("N")+".fixtures.invalid";
        internal readonly PageFaultTable Table;
        internal readonly PageFaultBlob Blob;
        internal readonly IFileService Files;
        internal readonly SourceOutboxFixture.FixtureClock Clock=new();
        internal PageCloudFailureFixture(string fault)
        {
            Table=new(fault);Blob=new(fault);blobHttp=new(Blob,false);
            var client=new BlobServiceClient(new Uri(endpoint),new StorageSharedKeyCredential("fixture",
                Convert.ToBase64String(new byte[32])),new BlobClientOptions{Transport=new HttpClientTransport(blobHttp),Retry={MaxRetries=0}});
            // Same narrowly isolated synthetic cache injection used by the
            // actual package adapter test in PublicationStorageTests.
            var assembly=typeof(StorageBlobOptions).Assembly;
            Type factoryType=assembly.GetType("Niobium.File.Blob.AzureBlobClientFactory",throwOnError:true)!;
            cache=(ConcurrentDictionary<string,BlobServiceClient>)factoryType.GetField("clients",BindingFlags.Static|BindingFlags.NonPublic)!.GetValue(null)!;
            Assert.IsTrue(cache.TryAdd(endpoint,client));
            var options=Options.Create(new StorageBlobOptions{FullyQualifiedDomainName=endpoint,MaxRetries=0,
                MaximumDownloadBytes=MediaReference.MaximumBytes});
            object factory=Activator.CreateInstance(factoryType,options,new ConfigurationBuilder().Build(),
                new Lazy<IAuthenticator>(()=>throw new AssertFailedException("No authentication permitted")))!;
            var repoType=assembly.GetType("Niobium.File.Blob.CloudBlobRepository",throwOnError:true)!;
            Files=(IFileService)Activator.CreateInstance(repoType,factory,options)!;
        }
        internal void Configure(IServiceCollection services)
        {
            services.RemoveAll<IAzureTableClientFactory>();services.AddSingleton<IAzureTableClientFactory>(Table);
            services.RemoveAll<TimeProvider>();services.AddSingleton<TimeProvider>(Clock);
        }
        public void Dispose()
        {Assert.IsTrue(cache.TryRemove(endpoint,out _));blobHttp.Dispose();Blob.Dispose();Table.Dispose();}
    }

    private static Dictionary<string,string?> DurablePageSettings()
    {
        var settings=Settings();
        settings["Intelliman:Relay:PublicationOutbox:Enabled"]="true";
        settings["SCRAPECREATORS_API_KEY"]="fixture-scrape";
        return settings;
    }

    [TestMethod]
    [DataRow("progress-read",0,0,0,0,0)]
    [DataRow("observation-read",1,0,0,0,0)]
    [DataRow("intent-read",1,0,0,0,0)]
    [DataRow("media-write",1,1,0,0,0)]
    [DataRow("media-readback",1,1,1,0,0)]
    [DataRow("payload-write",1,1,1,0,0)]
    [DataRow("payload-readback",1,1,1,1,0)]
    [DataRow("intent-create",1,1,1,1,0)]
    [DataRow("intent-ambiguous",1,1,1,1,1)]
    public async Task PageCloudFailureBeforeConfirmedCaptureNeverReturnsCompleteOrSignalsQueue(
        string fault,int feed,int photos,int media,int payload,int intents)
    {
        using var cloud=new PageCloudFailureFixture(fault);
        using var unused=new DirectHostTests.TableTransport();
        using(var provider=new SwitchFixture(false))
        {
            Sink sink=new();
            await using ScaffoldServerFactory factory=new("Staging",DurablePageSettings());
            await using var app=Create(factory,provider,unused,cloud.Files,sink,configure:cloud.Configure);
            await using var scope=app.Services.CreateAsyncScope();
            var poller=scope.ServiceProvider.GetRequiredService<PagePoller>();
            var error=await Assert.ThrowsAsync<Exception>(()=>poller.PollAsync(Selection,2,default));
            Assert.IsFalse(error is AssertFailedException,"The intended SDK fault, not a transport-fixture assertion, must fail the poll.");
            Assert.AreEqual(feed,provider.FeedReads);Assert.AreEqual(photos,provider.PhotoReads);
            Assert.IsEmpty(sink.Messages);
            Assert.AreEqual(1,cloud.Table.Faults+cloud.Blob.Faults);
            Assert.AreEqual(media,cloud.Blob.MediaCount);Assert.AreEqual(payload,cloud.Blob.PayloadCount);
            Assert.AreEqual(intents,cloud.Table.IntentCount);Assert.AreEqual(0,cloud.Table.ObservationCount);
            Assert.AreEqual(0,cloud.Table.ProgressCount);Assert.AreEqual(0,cloud.Table.ProgressWrites);
        }

        // A separate process composition reopens only the external fixture
        // service. After recovery the exact source gets one durable handoff,
        // or a previously committed/lost-response intent is known and never
        // rebuilt/resubmitted merely to finish the Page checkpoint.
        cloud.Table.Fault=cloud.Blob.Fault="";
        cloud.Clock.Now+=TimeSpan.FromMinutes(1);
        using var restartedProvider=new SwitchFixture(false);
        Sink recovered=new();
        await using ScaffoldServerFactory nextFactory=new("Staging",DurablePageSettings());
        await using var next=Create(nextFactory,restartedProvider,unused,cloud.Files,recovered,configure:cloud.Configure);
        await using var nextScope=next.Services.CreateAsyncScope();
        var result=await nextScope.ServiceProvider.GetRequiredService<PagePoller>().PollAsync(Selection,2,default);
        Assert.AreEqual(1,cloud.Table.IntentCount);Assert.AreEqual(1,cloud.Table.ProgressCount);
        Assert.AreEqual(1,cloud.Table.ProgressWrites);
        Assert.AreEqual(0,result.PersistedPending);
        if(fault=="intent-ambiguous")
        {
            Assert.AreEqual(1,result.Known);Assert.AreEqual(0,result.Published);
            Assert.AreEqual(0,restartedProvider.PhotoReads);Assert.IsEmpty(recovered.Messages);
        }
        else
        {
            Assert.AreEqual(1,result.Published);Assert.AreEqual(0,result.Known);
            Assert.HasCount(1,recovered.Messages);Assert.AreEqual(1,restartedProvider.PhotoReads);
        }
    }

    private sealed class PageLossLogger : ILoggerProvider
    {
        private sealed class Capture(ConcurrentQueue<(LogLevel Level,string Message)> messages) : ILogger
        {
            public IDisposable? BeginScope<TState>(TState state) where TState:notnull=>null;
            public bool IsEnabled(LogLevel level)=>true;
            public void Log<TState>(LogLevel level,EventId id,TState state,Exception? error,Func<TState,Exception?,string> format)
                =>messages.Enqueue((level,format(state,error)));
        }
        internal readonly ConcurrentQueue<(LogLevel Level,string Message)> Messages=new();
        public ILogger CreateLogger(string categoryName)=>new Capture(categoryName.EndsWith(".PageWatcher",StringComparison.Ordinal)?Messages:new());
        public void Dispose(){}
    }

    [TestMethod]
    public async Task HostedPageWatcherStopsAfterMediaStorageFailureWithoutSuccessReceipt()
    {
        using var cloud=new PageCloudFailureFixture("media-write");
        using var unused=new DirectHostTests.TableTransport();
        using var provider=new SwitchFixture(false);
        using var logging=new PageLossLogger();
        Sink sink=new();
        await using ScaffoldServerFactory factory=new("Staging",DurablePageSettings());
        await using var app=Create(factory,provider,unused,cloud.Files,sink,background:true,configure:services=>
        {
            cloud.Configure(services);services.AddSingleton<ILoggerProvider>(logging);
        });
        using HttpClient client=app.CreateClient();
        var worker=app.Services.GetServices<IHostedService>().OfType<BackgroundService>()
            .Single(service=>service.GetType().Name=="PageWatcher");
        await worker.ExecuteTask!.WaitAsync(TimeSpan.FromSeconds(8));
        Assert.AreEqual(1,cloud.Blob.Faults);Assert.AreEqual(0,cloud.Table.ProgressWrites);
        Assert.AreEqual(0,cloud.Table.IntentCount);Assert.IsEmpty(sink.Messages);
        Assert.IsTrue(logging.Messages.Any(m=>m.Level==LogLevel.Error&&m.Message.Contains("stopped after an incomplete poll",StringComparison.Ordinal)));
        Assert.IsFalse(logging.Messages.Any(m=>m.Message.Contains(" polled ",StringComparison.Ordinal)));
    }
}
