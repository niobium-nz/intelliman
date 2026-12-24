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
public sealed class TargetRecoveryStorageTests
{
    private static readonly CancellationToken Token = CancellationToken.None;
    private static readonly DateTimeOffset Now = new(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);

    private static DispatchPostCommand Command(int count = 2, int images = 0)
        => DispatchPostCommand.Create("route", "rev", new(new(SourceKind.WhatsApp, "source"), "opaque", Now, Now, "fixture",
            Enumerable.Range(0, images).Select(i => new MediaReference(i.ToString("x64"), "image/jpeg")).ToArray()),
            Enumerable.Range(0, count).Select(i => new DestinationReference("group" + i)).ToArray());

    private static FrozenDispatchPlan Plan(DispatchPostCommand command)
        => TargetDeliveryLedger.FreezePlan(command, "sender",
            Enumerable.Range(1, command.Destinations.Count).Select(i => i.ToString("x64")).ToArray());

    private static TableTargetDeliveryStore Store(Wire wire)
        => new(new CloudTableRepository<DispatchTargetManifest>(wire,
            NullLogger<CloudTableRepository<DispatchTargetManifest>>.Instance) { TableName = TargetDeliveryRecord.Table },
            new CloudTableRepository<TargetDeliveryRecord>(wire,
            NullLogger<CloudTableRepository<TargetDeliveryRecord>>.Instance) { TableName = TargetDeliveryRecord.Table });

    [TestMethod]
    public async Task ActualSdkQueriesProjectedFieldsAndPersistsCursorConditionally()
    {
        using Wire wire = new();
        var store = Store(wire);
        var plan = Plan(Command());
        Assert.IsTrue(await store.TryCreatePlanAsync(plan, Token));
        var target = TargetDeliveryLedger.Initial(plan.Targets[0]);
        Assert.IsTrue(await store.TryCreateAsync(target, Token));
        var current = (await store.ReadAsync(plan.JobId, target.Target.TargetKey, Token))!;
        var scan = new TableTargetRecoveryScan(wire, new CloudTableRepository<TargetRecoveryCursor>(
            wire, NullLogger<CloudTableRepository<TargetRecoveryCursor>>.Instance) { TableName = TargetDeliveryRecord.Table });
        Assert.HasCount(1, (await scan.ReadPageAsync(Now, null, 10, Token)).Keys);
        Assert.IsNull(await scan.ReadCursorAsync(Token));
        Assert.IsTrue(await scan.TryAdvanceAsync(null, Now, "synthetic-continuation", Token));
        var cursor = (await scan.ReadCursorAsync(Token))!;
        Assert.AreEqual(Now, cursor.Cutoff);
        Assert.AreEqual("synthetic-continuation", cursor.Continuation);
        Assert.IsFalse(await scan.TryAdvanceAsync(null, Now, null, Token));
        Assert.IsTrue(await scan.TryAdvanceAsync(cursor, Now, null, Token));
        Assert.IsNull((await scan.ReadCursorAsync(Token))!.Cutoff);

        var claimed = TargetDeliveryLedger.Admit(current, Now, "claim").State;
        Assert.IsTrue(await store.TryReplaceAsync(current, claimed, Token));
        var persisted = (await store.ReadAsync(plan.JobId, current.Target.TargetKey, Token))!;
        var completed = TargetDeliveryLedger.Acknowledge(persisted, persisted.Version, persisted.ClaimId!, Now, new string('f',64));
        Assert.IsTrue(await store.TryReplaceAsync(persisted, completed, Token));
        Assert.HasCount(0, (await scan.ReadPageAsync(Now, null, 10, Token)).Keys);
        Assert.AreEqual(2, wire.Queries);
    }

    [TestMethod]
    public async Task ActualSdkPersistsFrozenRetryPolicyAndQueriesExactDueAcrossRestart()
    {
        using Wire wire=new();
        var store=Store(wire);
        var plan=Plan(Command(1));
        Assert.IsTrue(await store.TryCreatePlanAsync(plan,Token));
        var policy=new TargetRetryPolicy(2,5,10);
        var target=plan.Targets.Single();
        Assert.IsTrue(await store.TryCreateAsync(TargetDeliveryLedger.Initial(target,policy),Token));
        var initial=(await store.ReadAsync(plan.JobId,target.TargetKey,Token))!;
        var claim=TargetDeliveryLedger.Admit(initial,Now,"first").State;
        Assert.IsTrue(await store.TryReplaceAsync(initial,claim,Token));
        var owned=(await Store(wire).ReadAsync(plan.JobId,target.TargetKey,Token))!;
        var refused=TargetDeliveryLedger.RefuseBeforeSubmit(owned,owned.Version,owned.ClaimId!,Now.AddSeconds(2));
        Assert.IsTrue(await store.TryReplaceAsync(owned,refused,Token));
        var restored=(await Store(wire).ReadAsync(plan.JobId,target.TargetKey,Token))!;
        Assert.AreEqual(policy,restored.RetryPolicy);
        Assert.AreEqual(Now.AddSeconds(7),restored.RetryNotBefore);
        Assert.AreEqual(TargetAdmission.RetryDeferred,TargetDeliveryLedger.Admit(restored,Now.AddSeconds(6),"early").Admission);
        var scan=new TableTargetRecoveryScan(wire,new CloudTableRepository<TargetRecoveryCursor>(wire,
            NullLogger<CloudTableRepository<TargetRecoveryCursor>>.Instance){TableName=TargetDeliveryRecord.Table});
        Assert.HasCount(0,(await scan.ReadPageAsync(Now.AddSeconds(6),null,10,Token)).Keys);
        Assert.HasCount(1,(await scan.ReadPageAsync(Now.AddSeconds(7),null,10,Token)).Keys);
        var second=TargetDeliveryLedger.Admit(restored,Now.AddSeconds(7),"second",new TargetRetryPolicy(5,1,2)).State;
        Assert.AreEqual(policy,second.RetryPolicy);
        Assert.IsTrue(await store.TryReplaceAsync(restored,second,Token));
        var newest=(await Store(wire).ReadAsync(plan.JobId,target.TargetKey,Token))!;
        var exhausted=TargetDeliveryLedger.RefuseBeforeSubmit(newest,newest.Version,newest.ClaimId!,Now.AddSeconds(7));
        Assert.IsTrue(await store.TryReplaceAsync(newest,exhausted,Token));
        Assert.HasCount(0,(await scan.ReadPageAsync(Now.AddMinutes(10),null,10,Token)).Keys);
        Assert.IsTrue(TargetDeliveryLedger.IsExhausted((await Store(wire).ReadAsync(plan.JobId,target.TargetKey,Token))!));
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
            Assert.AreEqual(TargetDeliveryRecord.Table, table);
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
                    Assert.AreEqual("/" + TargetDeliveryRecord.Table, path);
                    var key = (body!["PartitionKey"]!.GetValue<string>(), body["RowKey"]!.GetValue<string>());
                    if (rows.ContainsKey(key)) return Error(HttpStatusCode.Conflict, "EntityAlreadyExists");
                    Creates++;
                    rows[key] = (body, Tag());
                    if (LoseCreate) { LoseCreate = false; throw new IOException("synthetic create response lost"); }
                    return Success(rows[key].Tag);
                }
                if (request.Method == HttpMethod.Get && path == "/" + TargetDeliveryRecord.Table + "()")
                {
                    string query = Uri.UnescapeDataString(request.RequestUri.Query);
                    Assert.IsTrue(query.Contains("RecoveryEligible eq true", StringComparison.Ordinal));
                    Assert.IsTrue(query.Contains("RecoveryNotBefore le", StringComparison.Ordinal));
                    Assert.IsTrue(query.Contains("RecoveryUntil gt", StringComparison.Ordinal));
                    Assert.IsFalse(query.Contains("StateJson", StringComparison.Ordinal));
                    Queries++;
                    var value = new JsonArray();
                    var cutoffMatches=System.Text.RegularExpressions.Regex.Matches(query,@"datetime'([^']+)'");
                    Assert.HasCount(2,cutoffMatches);
                    DateTimeOffset cutoff=DateTimeOffset.Parse(cutoffMatches[0].Groups[1].Value,System.Globalization.CultureInfo.InvariantCulture);
                    Assert.AreEqual(cutoff,DateTimeOffset.Parse(cutoffMatches[1].Groups[1].Value,System.Globalization.CultureInfo.InvariantCulture));
                    foreach (var item in rows.Where(r => r.Value.Row["RecoveryEligible"]?.GetValue<bool>() == true
                        && DateTimeOffset.Parse(r.Value.Row["RecoveryNotBefore"]!.GetValue<string>(),System.Globalization.CultureInfo.InvariantCulture)<=cutoff
                        && DateTimeOffset.Parse(r.Value.Row["RecoveryUntil"]!.GetValue<string>(),System.Globalization.CultureInfo.InvariantCulture)>cutoff))
                        value.Add(new JsonObject { ["PartitionKey"] = item.Key.Item1, ["RowKey"] = item.Key.Item2 });
                    return new HttpResponseMessage(HttpStatusCode.OK)
                    { Content = new StringContent(new JsonObject { ["value"] = value }.ToJsonString(), null, "application/json") };
                }
                var match = System.Text.RegularExpressions.Regex.Match(path, "^/" + TargetDeliveryRecord.Table +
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
