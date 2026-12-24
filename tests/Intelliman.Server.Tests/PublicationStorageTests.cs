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

    private sealed class TableWire : HttpMessageHandler, IAzureTableClientFactory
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
            Assert.AreEqual(PublicationIntent.Table, table);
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
                Assert.AreEqual("/" + PublicationIntent.Table, path);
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
            Assert.IsTrue(path.StartsWith("/" + PublicationIntent.Table + "(PartitionKey=", StringComparison.Ordinal));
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
