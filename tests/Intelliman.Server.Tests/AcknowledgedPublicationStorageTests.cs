using System.Net;
using System.Text.Json;
using System.Text.Json.Nodes;
using Azure;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Server.Direct;
using Microsoft.Extensions.Logging.Abstractions;
using Niobium;
using Niobium.Database.StorageTable;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class AcknowledgedPublicationStorageTests
{
    private static readonly CancellationToken Token = CancellationToken.None;
    private static readonly DateTimeOffset Now = new(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);

    private static DispatchPostCommand Command(int count = 2, int images = 0)
        => DispatchPostCommand.Create("route", "rev", new(new(SourceKind.WhatsApp, "source"), "opaque", Now, Now, "fixture",
            Enumerable.Range(0, images).Select(i => new MediaReference(i.ToString("x64"), "image/jpeg")).ToArray()),
            Enumerable.Range(0, count).Select(i => new DestinationReference("group" + i)).ToArray());

    [TestMethod]
    public async Task ActualSdkFiltersAcknowledgedOnlyAndKeepsIndependentCursor()
    {
        using Wire wire = new();
        var repo = new CloudTableRepository<PublicationIntent>(wire,
            NullLogger<CloudTableRepository<PublicationIntent>>.Instance) { TableName = PublicationIntent.Table };
        var command = Command();
        byte[] payload = JsonSerializer.SerializeToUtf8Bytes(command, JsonSerializerOptions.Web);
        var initial = PublicationIntentTransitions.Create(command, payload, Now);
        var claimed = PublicationIntentTransitions.Claim(initial, Now, TimeSpan.FromMinutes(1))!;
        var acknowledged = PublicationIntentTransitions.Acknowledge(claimed, Now);
        _ = await repo.CreateAsync([acknowledged], replaceIfExist: false, cancellationToken: Token);
        var second = DispatchPostCommand.Create("route", "rev", new(new(SourceKind.WhatsApp, "source"),
            "different", Now, Now, "fiction", []), [new("group0")]);
        _ = await repo.CreateAsync([PublicationIntentTransitions.Create(second,
            JsonSerializer.SerializeToUtf8Bytes(second, JsonSerializerOptions.Web), Now)],
            replaceIfExist: false, cancellationToken: Token);

        var scan = new TableAcknowledgedPublicationScan(wire, new CloudTableRepository<AcknowledgedPublicationCursor>(
            wire, NullLogger<CloudTableRepository<AcknowledgedPublicationCursor>>.Instance) { TableName = PublicationIntent.Table });
        var page = await scan.ReadPageAsync(null, 10, Token);
        Assert.HasCount(1, page.Keys);
        Assert.AreEqual(acknowledged.Post, page.Keys[0].Post);
        Assert.IsNull(await scan.ReadCursorAsync(Token));
        Assert.IsTrue(await scan.TryAdvanceAsync(null, "fixture-cursor", Token));
        var cursor = (await scan.ReadCursorAsync(Token))!;
        Assert.AreEqual(AcknowledgedPublicationCursor.Row, cursor.RowKey);
        Assert.AreNotEqual(PublicationScanCursor.Row, cursor.RowKey);
        Assert.IsFalse(await scan.TryAdvanceAsync(null, null, Token));
        Assert.IsTrue(await scan.TryAdvanceAsync(cursor, null, Token));
        Assert.IsNull((await scan.ReadCursorAsync(Token))!.Continuation);
    }

    private sealed class Wire : HttpMessageHandler, IAzureTableClientFactory
    {
        private readonly Dictionary<(string, string), (JsonObject Row, string Tag)> rows = [];
        private readonly object gate = new();
        internal bool LoseCreate = false, LoseReplace = false;
        internal int Creates, Mutations, MaxPropertyBytes, ConditionalConflicts;
        internal bool WaitAtTwoPuts = false;
        internal int Queries;
        private int arrived;
        private readonly TaskCompletionSource both = new(TaskCreationOptions.RunContinuationsAsynchronously);
        private TaskCompletionSource? bothCreates;
        private int createdArrivals;
        internal void ExpectTwoCreates()
        {
            createdArrivals = 0;
            bothCreates = new(TaskCreationOptions.RunContinuationsAsynchronously);
        }

        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions, string table,
            string? partition = null, CancellationToken cancellationToken = default)
        {
            Assert.AreEqual(PublicationIntent.Table, table);
            return Task.FromResult(new TableServiceClient(new Uri("https://target.fixture.invalid"),
                new TableSharedKeyCredential("fixture", Convert.ToBase64String(new byte[32])),
                new TableClientOptions { Transport = new HttpClientTransport(new HttpClient(this, false)),
                    Retry = { MaxRetries = 0 } }));
        }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Assert.AreEqual("target.fixture.invalid", request.RequestUri!.Host);
            string path = Uri.UnescapeDataString(request.RequestUri.AbsolutePath);
            JsonObject? body = request.Content == null ? null : JsonNode.Parse(await request.Content.ReadAsStringAsync(token))!.AsObject();
            if (request.Method == HttpMethod.Post && bothCreates is { } createsBarrier)
            {
                if (Interlocked.Increment(ref createdArrivals) == 2)
                {
                    createsBarrier.TrySetResult();
                    bothCreates = null;
                }
                await createsBarrier.Task.WaitAsync(TimeSpan.FromSeconds(10), token);
            }
            if (request.Method == HttpMethod.Put && WaitAtTwoPuts)
            {
                if (Interlocked.Increment(ref arrived) == 2)
                {
                    WaitAtTwoPuts = false;
                    both.TrySetResult();
                }
                await both.Task.WaitAsync(TimeSpan.FromSeconds(10), token);
            }
            lock (gate)
            {
                if (body != null)
                {
                    foreach (var field in body)
                        if (field.Value is JsonValue value && value.TryGetValue<string>(out string? str))
                            MaxPropertyBytes = Math.Max(MaxPropertyBytes, System.Text.Encoding.Unicode.GetByteCount(str));
                }
                if (request.Method == HttpMethod.Post)
                {
                    Assert.AreEqual("/" + PublicationIntent.Table, path);
                    var key = (body!["PartitionKey"]!.GetValue<string>(), body["RowKey"]!.GetValue<string>());
                    if (rows.ContainsKey(key)) return Error(HttpStatusCode.Conflict, "EntityAlreadyExists");
                    Creates++;
                    rows[key] = (body, Tag());
                    if (LoseCreate) { LoseCreate = false; throw new IOException("synthetic create response lost"); }
                    return Success(rows[key].Tag);
                }
                if (request.Method == HttpMethod.Get && path == "/" + PublicationIntent.Table + "()")
                {
                    string query = Uri.UnescapeDataString(request.RequestUri.Query);
                    Assert.IsTrue(query.Contains("State eq 3", StringComparison.Ordinal));
                    Assert.IsFalse(query.Contains("PayloadSha256", StringComparison.Ordinal));
                    Queries++;
                    var value = new JsonArray();
                    foreach (var item in rows.Where(r => r.Value.Row["State"]?.GetValue<int>() == PublicationIntent.Acknowledged))
                        value.Add(new JsonObject { ["PartitionKey"] = item.Key.Item1, ["RowKey"] = item.Key.Item2 });
                    return new HttpResponseMessage(HttpStatusCode.OK)
                    { Content = new StringContent(new JsonObject { ["value"] = value }.ToJsonString(), null, "application/json") };
                }
                var match = System.Text.RegularExpressions.Regex.Match(path, "^/" + PublicationIntent.Table +
                    @"\(PartitionKey='([^']+)',RowKey='([^']+)'\)$");
                Assert.IsTrue(match.Success, path);
                var rowKey = (match.Groups[1].Value, match.Groups[2].Value);
                if (!rows.TryGetValue(rowKey, out var existing))
                    return Error(HttpStatusCode.NotFound, "ResourceNotFound");
                if (request.Method == HttpMethod.Get)
                {
                    JsonObject data = existing.Row.DeepClone().AsObject();
                    data["odata.etag"] = existing.Tag;
                    data["Timestamp"] = "2026-12-25T00:00:00Z";
                    data["Timestamp@odata.type"] = "Edm.DateTime";
                    var response = new HttpResponseMessage(HttpStatusCode.OK) { Content = new StringContent(data.ToJsonString(), null, "application/json") };
                    response.Headers.TryAddWithoutValidation("ETag", existing.Tag);
                    return response;
                }
                Assert.AreEqual(HttpMethod.Put, request.Method);
                Assert.IsTrue(request.Headers.TryGetValues("If-Match", out var tags));
                if (tags.Single() != existing.Tag)
                {
                    ConditionalConflicts++;
                    return Error(HttpStatusCode.PreconditionFailed, "UpdateConditionNotSatisfied");
                }
                Mutations++;
                rows[rowKey] = (body!, Tag());
                if (LoseReplace) { LoseReplace = false; throw new IOException("synthetic update response lost"); }
                return Success(rows[rowKey].Tag);
            }
        }

        private string Tag() => $"W/\"datetime'2026-12-25T00%3A00%3A{Creates + Mutations:D2}.0000000Z'\"";
        private static HttpResponseMessage Success(string tag)
        {
            var response = new HttpResponseMessage(HttpStatusCode.NoContent);
            response.Headers.TryAddWithoutValidation("ETag", tag);
            return response;
        }

        private static HttpResponseMessage Error(HttpStatusCode status, string code)
        {
            var response = new HttpResponseMessage(status)
            {
                Content = new StringContent("{\"odata.error\":{\"code\":\"" + code + "\",\"message\":{\"lang\":\"en-US\",\"value\":\"synthetic\"}}}", null, "application/json")
            };
            response.Headers.TryAddWithoutValidation("x-ms-error-code", code);
            return response;
        }
    }
}
