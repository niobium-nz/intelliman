using System.Collections.Concurrent;
using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.Json.Nodes;
using Azure;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Azure.Storage;
using Azure.Storage.Blobs;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Contracts.Preprocessing;
using Intelliman.Core.Preprocessing;
using Intelliman.Server.Preprocessing;
using Intelliman.Server.Direct;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.File;
using Niobium.File.Blob;
using Niobium.Identity;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class PublicationStorageTests
{
    private static readonly DateTimeOffset Now = new(2026, 12, 24, 0, 0, 0, TimeSpan.Zero);
    private static readonly CancellationToken Token = CancellationToken.None;

    private static PublicationIntent Intent()
    {
        DispatchPostCommand command = DispatchPostCommand.Create("route", "rev",
            new RelayPost(new SourceIdentity(SourceKind.WhatsApp, "source"), "opaque", Now, Now, "fixture", []),
            [new DestinationReference("group")]);
        return PublicationIntentTransitions.Create(command,
            System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(command, System.Text.Json.JsonSerializerOptions.Web), Now);
    }

    [TestMethod]
    public async Task CursorCreateAndReplaceUseActualConditionalTableStorage()
    {
        using TableWire wire = new();
        var cursors = new CloudTableRepository<PublicationScanCursor>(wire,
            NullLogger<CloudTableRepository<PublicationScanCursor>>.Instance) { TableName = PublicationIntent.Table };
        var scan = new TablePublicationScanStore(wire, cursors);
        Assert.IsNull(await scan.ReadCursorAsync(Token));
        Assert.IsTrue(await scan.TryAdvanceAsync(null, "fixture-next", Token));
        Assert.IsFalse(await scan.TryAdvanceAsync(null, "other-writer", Token));
        var saved = await scan.ReadCursorAsync(Token);
        Assert.AreEqual("fixture-next", saved!.Continuation);
        Assert.AreEqual(wire.ETag, saved.ETag);
        Assert.IsTrue(await scan.TryAdvanceAsync(saved, null, Token));
        Assert.IsFalse(await scan.TryAdvanceAsync(saved, "stale", Token));
        var final = await scan.ReadCursorAsync(Token);
        Assert.AreEqual(2L, final!.Version);
        Assert.IsNull(final.Continuation);
    }

    [TestMethod]
    public async Task ActualTableQueryPreservesContinuationFromEmptyPage()
    {
        using ScanWire wire = new();
        var cursors = new CloudTableRepository<PublicationScanCursor>(wire,
            NullLogger<CloudTableRepository<PublicationScanCursor>>.Instance) { TableName = PublicationIntent.Table };
        var scan = new TablePublicationScanStore(wire, cursors);
        PublicationScanPage first = await scan.ReadPageAsync(null, 2, Token);
        Assert.IsEmpty(first.Keys);
        Assert.IsNotNull(first.Continuation);
        var next = await scan.ReadPageAsync(first.Continuation, 2, Token);
        Assert.HasCount(1, next.Keys);
        Assert.AreEqual(new PublicationKey("1-fictional", new string('a',64)), next.Keys[0]);
        Assert.IsNull(next.Continuation);
        Assert.AreEqual(2, wire.Reads);
    }

    [TestMethod]
    [DataRow(false)]
    [DataRow(true)]
    public async Task ActualHistoryStoragePersistsAttemptBeforeOnlyVerifiedCoverageAdvances(bool gap)
    {
        using TableWire markWire = new(SourceHistoryWatermark.Table);
        using TableWire evidenceWire = new(SourceHistoryCoverage.Table) { LoseCreateResponse = true };
        var marks = new CloudTableRepository<SourceHistoryWatermark>(markWire,
            NullLogger<CloudTableRepository<SourceHistoryWatermark>>.Instance) { TableName = SourceHistoryWatermark.Table };
        var attempts = new CloudTableRepository<SourceHistoryCoverage>(evidenceWire,
            NullLogger<CloudTableRepository<SourceHistoryCoverage>>.Instance) { TableName = SourceHistoryCoverage.Table };
        var persistence = new HistoryCoveragePersistence(new TableHistoryCoverageStore(marks,attempts));
        var source = new SourceIdentity(SourceKind.FacebookPage,"fictional");
        var start = SourceHistoryWatermark.Start(source, Now);
        SourceHistoryCoverage evidence = new() { Source = start.Source, Attempt = Guid.NewGuid().ToString("N"),
            SchemaVersion = SourceHistoryCoverage.CurrentSchema, WindowStartUtc = Now,
            WindowEndUtc = Now.AddMinutes(1), CompletedAtUtc = Now.AddMinutes(2), Inspected=1,
            Captured=gap?0:1, UnresolvedItems=gap?1:0, Pages=1, VerifiedRetainedWindow=true,
            GapFlags=gap?(int)HistoryGap.MissingMedia:0 };
        HistoryCoverageReceipt receipt = await persistence.PersistAsync(source,Now,evidence,Token);
        Assert.AreEqual(gap?Now:evidence.WindowEndUtc,receipt.CoveredThroughUtc);
        Assert.AreEqual(!gap,receipt.WatermarkAdvanced);
        Assert.AreEqual(1,evidenceWire.Creates);
        Assert.AreEqual(gap?0:1,markWire.Mutations);
        HistoryCoverageReceipt repeated = await persistence.PersistAsync(source,Now,evidence,Token);
        Assert.IsFalse(repeated.WatermarkAdvanced);
        Assert.AreEqual(1,evidenceWire.Creates);
        await Assert.ThrowsAsync<InvalidDataException>(()=>persistence.PersistAsync(source,Now,
            evidence with { CompletedAtUtc = evidence.CompletedAtUtc.AddMinutes(1) },Token));
    }

    [TestMethod]
    public async Task PreprocessRecoveryPreservesEmptyPageContinuationAndRejectsCanceledOrStaleCheckpoint()
    {
        using TableWire cursorWire = new(PreprocessInputRecord.Table);
        using ScanWire pageWire = new(PreprocessInputRecord.Table);
        var repository = new CloudTableRepository<PreprocessInputCursor>(cursorWire,
            NullLogger<CloudTableRepository<PreprocessInputCursor>>.Instance) { TableName = PreprocessInputRecord.Table };
        var scan = new TablePreprocessScan(pageWire, repository);
        Assert.IsNull(await scan.ReadCursorAsync(Token));

        var empty = await scan.ReadPageAsync(null, 2, Token);
        Assert.IsEmpty(empty.Keys);
        Assert.IsNotNull(empty.Continuation);
        Assert.IsTrue(await scan.AdvanceAsync(null, empty.Continuation, Token));
        Assert.IsFalse(await scan.AdvanceAsync(null, null, Token));

        var saved = await scan.ReadCursorAsync(Token);
        Assert.AreEqual(empty.Continuation, saved!.Continuation);
        Assert.AreEqual(1L, saved.Version);
        Assert.AreEqual(cursorWire.ETag, saved.ETag);
        var pending = await scan.ReadPageAsync(saved.Continuation, 2, Token);
        Assert.AreEqual(new PublicationKey("1-fictional", new string('a', 64)), pending.Keys.Single());
        Assert.IsNull(pending.Continuation);

        await Assert.ThrowsAsync<OperationCanceledException>(() =>
            scan.AdvanceAsync(saved, pending.Continuation, new CancellationToken(true)));
        Assert.AreEqual(0, cursorWire.Mutations);
        var persisted = await scan.ReadCursorAsync(Token);
        Assert.AreEqual(saved, persisted);

        Assert.IsTrue(await scan.AdvanceAsync(persisted, pending.Continuation, Token));
        Assert.IsFalse(await scan.AdvanceAsync(saved, empty.Continuation, Token));
        Assert.AreEqual(1, cursorWire.Mutations);
        var completed = await scan.ReadCursorAsync(Token);
        Assert.AreEqual(2L, completed!.Version);
        Assert.IsNull(completed.Continuation);
    }

    private sealed class ScanWire(string tableName = PublicationIntent.Table) : HttpMessageHandler, IAzureTableClientFactory
    {
        internal int Reads;
        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions, string table,
            string? partition = null, CancellationToken cancellationToken = default)
        {
            Assert.AreEqual(tableName,table);
            CollectionAssert.AreEqual(new[]{DatabasePermissions.Query},permissions.ToArray());
            return Task.FromResult(new TableServiceClient(new Uri("https://scan-fixture.table.invalid"),
                new TableSharedKeyCredential("fixture", Convert.ToBase64String(new byte[32])),
                new TableClientOptions { Transport = new HttpClientTransport(new HttpClient(this, false)),
                    Retry = { MaxRetries = 0 } }));
        }
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Assert.AreEqual(HttpMethod.Get,request.Method);
            Assert.AreEqual("scan-fixture.table.invalid",request.RequestUri!.Host);
            string query=Uri.UnescapeDataString(request.RequestUri.Query);
            StringAssert.Contains(query,"State eq 1 or State eq 2");
            StringAssert.Contains(query,"PartitionKey,RowKey");
            bool first=Reads++==0;
            var response=new HttpResponseMessage(HttpStatusCode.OK) { Content = new StringContent(
                first ? "{\"value\":[]}" : "{\"value\":[{\"PartitionKey\":\"1-fictional\",\"RowKey\":\""+new string('a',64)+"\"}]}",
                null,"application/json") };
            if (first)
            {
                response.Headers.TryAddWithoutValidation("x-ms-continuation-NextPartitionKey","fixture-p");
                response.Headers.TryAddWithoutValidation("x-ms-continuation-NextRowKey","fixture-r");
            }
            else
            {
                StringAssert.Contains(query,"NextPartitionKey=fixture-p");
                StringAssert.Contains(query,"NextRowKey=fixture-r");
            }
            return Task.FromResult(response);
        }
    }

    [TestMethod]
    public async Task RealNiobiumTableCreateAndConditionalReplaceThroughTransport()
    {
        using TableWire wire = new();
        var store = new TablePublicationIntentStore(new CloudTableRepository<PublicationIntent>(wire,
            NullLogger<CloudTableRepository<PublicationIntent>>.Instance) { TableName = PublicationIntent.Table });
        PublicationIntent original = Intent();
        Assert.IsNull(await store.ReadAsync(original.Source, original.Post, Token));
        Assert.IsTrue(await store.TryCreateAsync(original, Token));
        Assert.IsFalse(await store.TryCreateAsync(original, Token));
        StoredPublicationIntent first = (await store.ReadAsync(original.Source, original.Post, Token))!;
        Assert.AreEqual(original, first.Intent);
        Assert.AreEqual(wire.ETag, first.ETag);
        var a = PublicationIntentTransitions.Claim(first.Intent, Now, TimeSpan.FromMinutes(1))!;
        var b = PublicationIntentTransitions.Claim(first.Intent, Now, TimeSpan.FromMinutes(1))!;
        Assert.IsTrue(await store.TryReplaceAsync(first.ETag, a, Token));
        Assert.IsFalse(await store.TryReplaceAsync(first.ETag, b, Token));
        StoredPublicationIntent second = (await store.ReadAsync(original.Source, original.Post, Token))!;
        Assert.AreEqual(a, second.Intent);
        Assert.AreNotEqual(first.ETag, second.ETag);
        Assert.IsTrue(await store.TryReplaceAsync(second.ETag, PublicationIntentTransitions.Acknowledge(a, Now), Token));
        var ack = (await store.ReadAsync(original.Source, original.Post, Token))!.Intent;
        Assert.AreEqual(PublicationIntent.Acknowledged, ack.State);
        Assert.IsNull(ack.ClaimId);
        Assert.IsNull(ack.ClaimExpiresAt);
        Assert.AreEqual(Now, ack.AcknowledgedAt);
        Assert.IsFalse(await store.TryReplaceAsync(second.ETag, b, Token));
        Assert.AreEqual(2, wire.Mutations);
    }

    [TestMethod]
    public async Task ActualTableAmbiguousCreateRequiresNewPointRead()
    {
        using TableWire wire = new() { LoseCreateResponse = true };
        var store = new TablePublicationIntentStore(new CloudTableRepository<PublicationIntent>(wire,
            NullLogger<CloudTableRepository<PublicationIntent>>.Instance) { TableName = PublicationIntent.Table });
        PublicationIntent original = Intent();
        await Assert.ThrowsAsync<IOException>(() => store.TryCreateAsync(original, Token));
        Assert.AreEqual(original, (await store.ReadAsync(original.Source, original.Post, Token))!.Intent);
        Assert.IsFalse(await store.TryCreateAsync(original, Token));
        Assert.AreEqual(1, wire.Creates);
        var before = (await store.ReadAsync(original.Source, original.Post, Token))!;
        var claim = PublicationIntentTransitions.Claim(before.Intent, Now, TimeSpan.FromMinutes(1))!;
        wire.LoseReplaceResponse = true;
        await Assert.ThrowsAsync<IOException>(() => store.TryReplaceAsync(before.ETag, claim, Token));
        var committed = (await store.ReadAsync(original.Source, original.Post, Token))!;
        Assert.AreEqual(claim, committed.Intent);
        Assert.IsFalse(await store.TryReplaceAsync(before.ETag, claim, Token));
        Assert.AreNotEqual(before.ETag, committed.ETag);
    }

    [TestMethod]
    public async Task ActualBlobAdapterUsesCreateOnlyAndExactReadback()
    {
        using BlobWire wire = new();
        using HttpClient client = new(wire, disposeHandler: false);
        string endpoint = "https://publication-" + Guid.NewGuid().ToString("N") + ".fixtures.invalid";
        BlobServiceClient synthetic = new(new Uri(endpoint), new StorageSharedKeyCredential("fixture",
            Convert.ToBase64String(new byte[32])), new BlobClientOptions
            {
                Transport = new HttpClientTransport(client), Retry = { MaxRetries = 0 }
            });
        // The package's internal sealed client factory has no public transport
        // injection. Insert one unique synthetic endpoint in its actual cache,
        // and remove it in finally. No credential chain or network can run.
        Assembly assembly = typeof(StorageBlobOptions).Assembly;
        Type factoryType = assembly.GetType("Niobium.File.Blob.AzureBlobClientFactory", throwOnError: true)!;
        var cache = (ConcurrentDictionary<string, BlobServiceClient>)factoryType.GetField("clients",
            BindingFlags.Static | BindingFlags.NonPublic)!.GetValue(null)!;
        Assert.IsTrue(cache.TryAdd(endpoint, synthetic));
        try
        {
            var options = Options.Create(new StorageBlobOptions { FullyQualifiedDomainName = endpoint,
                MaxRetries = 0, MaximumDownloadBytes = MediaReference.MaximumBytes });
            object factory = Activator.CreateInstance(factoryType, options, new ConfigurationBuilder().Build(),
                new Lazy<IAuthenticator>(() => throw new AssertFailedException("No authentication permitted"))) !;
            Type repoType = assembly.GetType("Niobium.File.Blob.CloudBlobRepository", throwOnError: true)!;
            IFileService files = (IFileService)Activator.CreateInstance(repoType, factory, options)!;
            var store = new BlobPublicationPayloadStore(files);
            byte[] bytes = [1, 2, 3, 4];
            string digest = Convert.ToHexStringLower(SHA256.HashData(bytes));
            wire.ExpectedPath = "/intelliman-media/publication/v1/" + digest;
            wire.LosePutResponse = true;
            await Assert.ThrowsAsync<IOException>(() => store.PutAsync(digest, bytes, Token));
            // A fresh process may re-submit the immutable create; exact readback
            // is required to accept the existing bytes after the lost response.
            await store.PutAsync(digest, bytes, Token);
            CollectionAssert.AreEqual(bytes, await store.ReadAsync(digest, bytes.Length, Token));
            await store.PutAsync(digest, bytes, Token);
            Assert.AreEqual(1, wire.Writes);
            Assert.AreEqual(3, wire.PutAttempts);
            wire.Data![0] ^= 1;
            await Assert.ThrowsAsync<InvalidDataException>(() => store.PutAsync(digest, bytes, Token));
            await Assert.ThrowsAsync<InvalidDataException>(() => store.ReadAsync(digest, bytes.Length, Token));
            wire.Data = null;
            await Assert.ThrowsAsync<InvalidDataException>(() => store.ReadAsync(digest, bytes.Length, Token));
        }
        finally
        {
            Assert.IsTrue(cache.TryRemove(endpoint, out _));
        }
    }

    [TestMethod]
    public async Task ActualPreprocessTableUsesIndependentConditionalCustody()
    {
        using TableWire wire = new(PreprocessInputRecord.Table);
        var adapter = new TablePreprocessInputStore(new CloudTableRepository<PreprocessInputRecord>(wire,
            NullLogger<CloudTableRepository<PreprocessInputRecord>>.Instance){ TableName=PreprocessInputRecord.Table });
        PublicationIntent input=Intent();
        Assert.IsNull(await adapter.ReadAsync(input.Source,input.Post,Token));
        Assert.IsTrue(await adapter.TryCreateAsync(input,Token));
        Assert.IsFalse(await adapter.TryCreateAsync(input,Token));
        var first=(await adapter.ReadAsync(input.Source,input.Post,Token))!;
        Assert.AreEqual(input,first.Intent);
        Assert.AreEqual(wire.ETag,first.ETag);
        var claim=PublicationIntentTransitions.Claim(input,Now,TimeSpan.FromMinutes(2))!;
        Assert.IsTrue(await adapter.TryReplaceAsync(first.ETag,claim,Token));
        Assert.IsFalse(await adapter.TryReplaceAsync(first.ETag,claim,Token));
        Assert.AreEqual(claim,(await adapter.ReadAsync(input.Source,input.Post,Token))!.Intent);
    }

    [TestMethod]
    public async Task ActualRewriteTableStoresImmutablePayloadReference()
    {
        using TableWire wire = new(RewriteResultRecord.Table);
        PayloadFixture blob=new();
        var adapter=new TableRewriteResults(new CloudTableRepository<RewriteResultRecord>(wire,
            NullLogger<CloudTableRepository<RewriteResultRecord>>.Instance){ TableName=RewriteResultRecord.Table },blob);
        var command=DispatchPostCommand.Create("route","revision",
            new RelayPost(new SourceIdentity(SourceKind.WhatsApp,"source"),"fixture",Now,Now,"Revised fact.",[]),
            [new DestinationReference("group")]);
        var saved=new SavedRewrite(1,new string('a',64),new string('b',64),"caption","v1",command,"OpenAI:fixture");
        Assert.IsNull(await adapter.ReadAsync(command.JobId,Token));
        Assert.IsTrue(await adapter.TryCreateAsync(command.JobId,saved,Token));
        Assert.IsFalse(await adapter.TryCreateAsync(command.JobId,saved with { ProfileVersion="changed" },Token));
        var restored=await adapter.ReadAsync(command.JobId,Token);
        Assert.AreEqual("v1",restored!.ProfileVersion);
        Assert.AreEqual(command.JobId,restored.Dispatch.JobId);
        Assert.AreEqual(command.Post.Text,restored.Dispatch.Post.Text);
        Assert.AreEqual(1,wire.Creates);
        blob.Blobs.Values.First()[0]^=1;
        await Assert.ThrowsAsync<InvalidDataException>(()=>adapter.ReadAsync(command.JobId,Token));
    }

    private sealed class PayloadFixture:IPublicationPayloadStore
    {
        internal Dictionary<string,byte[]> Blobs {get;}=[];
        public Task PutAsync(string sha256,ReadOnlyMemory<byte> bytes,CancellationToken token)
        { Blobs.TryAdd(sha256,bytes.ToArray());return Task.CompletedTask; }
        public Task<byte[]> ReadAsync(string sha256,int maximumBytes,CancellationToken token)
            =>Task.FromResult(Blobs[sha256].ToArray());
    }

    private sealed class TableWire(string tableName = PublicationIntent.Table) : HttpMessageHandler, IAzureTableClientFactory
    {
        private JsonObject? row;
        private int sequence;
        internal bool LoseCreateResponse, LoseReplaceResponse;
        internal int Creates;
        internal int Mutations;
        internal string ETag => $"W/\"datetime'2026-12-24T00%3A00%3A{sequence:D2}.0000000Z'\"";

        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions, string table,
            string? partition = null, CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            Assert.AreEqual(tableName, table);
            return Task.FromResult(new TableServiceClient(new Uri("https://fixture.table.invalid"),
                new TableSharedKeyCredential("fixture", Convert.ToBase64String(new byte[32])),
                new TableClientOptions { Transport = new HttpClientTransport(new HttpClient(this, false)),
                    Retry = { MaxRetries = 0 } }));
        }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Assert.AreEqual("fixture.table.invalid", request.RequestUri!.Host);
            string path = Uri.UnescapeDataString(request.RequestUri.AbsolutePath);
            if (request.Method == HttpMethod.Post)
            {
                Assert.AreEqual("/" + tableName, path);
                if (row is not null) return Error(HttpStatusCode.Conflict, "EntityAlreadyExists");
                row = JsonNode.Parse(await request.Content!.ReadAsStringAsync(token))!.AsObject();
                Creates++;
                sequence++;
                if (LoseCreateResponse)
                {
                    LoseCreateResponse = false;
                    throw new IOException("synthetic response lost");
                }
                return Success();
            }
            Assert.IsTrue(path.StartsWith("/" + tableName + "(PartitionKey=", StringComparison.Ordinal));
            if (request.Method == HttpMethod.Get)
            {
                if (row is null) return Error(HttpStatusCode.NotFound, "ResourceNotFound");
                JsonObject output = row.DeepClone().AsObject();
                output["odata.etag"] = ETag;
                output["Timestamp"] = "2026-12-24T00:00:00Z";
                output["Timestamp@odata.type"] = "Edm.DateTime";
                var response = new HttpResponseMessage(HttpStatusCode.OK) { Content = new StringContent(output.ToJsonString(), null, "application/json") };
                response.Headers.TryAddWithoutValidation("ETag", ETag);
                return response;
            }
            Assert.AreEqual(HttpMethod.Put, request.Method);
            Assert.IsTrue(request.Headers.TryGetValues("If-Match", out var matches));
            if (matches.Single() != ETag) return Error(HttpStatusCode.PreconditionFailed, "UpdateConditionNotSatisfied");
            row = JsonNode.Parse(await request.Content!.ReadAsStringAsync(token))!.AsObject();
            Mutations++;
            sequence++;
            if (LoseReplaceResponse)
            {
                LoseReplaceResponse = false;
                throw new IOException("synthetic replacement response lost");
            }
            return Success();
        }

        private HttpResponseMessage Success()
        {
            var result = new HttpResponseMessage(HttpStatusCode.NoContent);
            result.Headers.TryAddWithoutValidation("ETag", ETag);
            return result;
        }

        private static HttpResponseMessage Error(HttpStatusCode status, string code)
        {
            var result = new HttpResponseMessage(status)
            {
                Content = new StringContent("{\"odata.error\":{\"code\":\"" + code
                    + "\",\"message\":{\"lang\":\"en-US\",\"value\":\"synthetic\"}}}", null, "application/json")
            };
            result.Headers.TryAddWithoutValidation("x-ms-error-code", code);
            return result;
        }
    }

    private sealed class BlobWire : HttpMessageHandler
    {
        internal string ExpectedPath = "";
        internal byte[]? Data;
        internal int Writes, PutAttempts;
        internal bool LosePutResponse;
        private const string Tag = "\"fixture-v1\"";
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Assert.IsTrue(request.RequestUri!.Host.EndsWith(".fixtures.invalid", StringComparison.Ordinal));
            string path = Uri.UnescapeDataString(request.RequestUri.AbsolutePath);
            Assert.AreEqual(ExpectedPath, path);
            if (request.Method == HttpMethod.Put)
            {
                PutAttempts++;
                Assert.AreEqual("*", request.Headers.GetValues("If-None-Match").Single());
                if (Data is not null) return Error(HttpStatusCode.Conflict, "BlobAlreadyExists");
                Data = await request.Content!.ReadAsByteArrayAsync(token);
                Writes++;
                if (LosePutResponse)
                {
                    LosePutResponse = false;
                    throw new IOException("synthetic upload response lost");
                }
                return Result(HttpStatusCode.Created, []);
            }
            if (Data is null) return Error(HttpStatusCode.NotFound, "BlobNotFound");
            if (request.Method == HttpMethod.Head)
            {
                var result = Result(HttpStatusCode.OK, []);
                result.Content.Headers.ContentLength = Data.Length;
                return result;
            }
            Assert.AreEqual(HttpMethod.Get, request.Method);
            Assert.AreEqual(Tag, request.Headers.GetValues("If-Match").Single());
            return Result(HttpStatusCode.OK, Data);
        }

        private static HttpResponseMessage Result(HttpStatusCode status, byte[] body)
        {
            var result = new HttpResponseMessage(status) { Content = new ByteArrayContent(body) };
            result.Headers.TryAddWithoutValidation("ETag", Tag);
            result.Headers.TryAddWithoutValidation("x-ms-blob-type", "BlockBlob");
            result.Content.Headers.LastModified = Now;
            result.Content.Headers.ContentType = new("application/octet-stream");
            result.Content.Headers.ContentLength = body.Length;
            return result;
        }
        private static HttpResponseMessage Error(HttpStatusCode status, string code)
        {
            var result = new HttpResponseMessage(status) { Content = new StringContent("<Error><Code>" + code + "</Code><Message>synthetic</Message></Error>", null, "application/xml") };
            result.Headers.TryAddWithoutValidation("x-ms-error-code", code);
            return result;
        }
    }
}
