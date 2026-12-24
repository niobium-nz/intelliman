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
public sealed class TargetDeliveryStorageTests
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
    public async Task ActualNiobiumTableConditionalCreateReadAndCompetingClaims()
    {
        using Wire wire = new();
        var store = Store(wire);
        FrozenDispatchPlan plan = Plan(Command());
        Assert.IsNull(await store.ReadPlanAsync(plan.JobId, Token));
        var initial = TargetDeliveryLedger.Initial(plan.Targets[0]);
        await Assert.ThrowsAsync<InvalidDataException>(() => store.TryCreateAsync(initial, Token));
        wire.ExpectTwoCreates();
        bool[] planCreates = await Task.WhenAll(store.TryCreatePlanAsync(plan, Token), Store(wire).TryCreatePlanAsync(plan, Token));
        Assert.AreEqual(1, planCreates.Count(x => x));
        TargetDeliveryLedger.RequireSamePlan(plan, (await store.ReadPlanAsync(plan.JobId, Token))!);
        wire.ExpectTwoCreates();
        bool[] targetCreates = await Task.WhenAll(store.TryCreateAsync(initial, Token), Store(wire).TryCreateAsync(initial, Token));
        Assert.AreEqual(1, targetCreates.Count(x => x));
        TargetDeliveryState a = (await store.ReadAsync(plan.JobId, initial.Target.TargetKey, Token))!;
        TargetDeliveryState b = (await Store(wire).ReadAsync(plan.JobId, initial.Target.TargetKey, Token))!;
        Assert.AreEqual(a.StoreETag, b.StoreETag);
        var forged = a with { Version = a.Version + 1, Index = 1, State = TargetState.Complete,
            Receipts = [new(0, 1, new string('e', 64), false)] };
        await Assert.ThrowsAsync<InvalidOperationException>(() => store.TryReplaceAsync(a, forged, Token));
        var claimA = TargetDeliveryLedger.Admit(a, Now, "one").State;
        var claimB = TargetDeliveryLedger.Admit(b, Now, "two").State;
        wire.WaitAtTwoPuts = true;
        bool[] winners = await Task.WhenAll(store.TryReplaceAsync(a, claimA, Token), Store(wire).TryReplaceAsync(b, claimB, Token));
        Assert.AreEqual(1, winners.Count(x => x));
        Assert.AreEqual(1, wire.ConditionalConflicts);
        var claimed = (await store.ReadAsync(plan.JobId, initial.Target.TargetKey, Token))!;
        Assert.AreNotEqual(a.StoreETag, claimed.StoreETag);
        Assert.AreEqual(TargetState.Claimed, claimed.State);
        var complete = TargetDeliveryLedger.Acknowledge(claimed, claimed.Version, claimed.ClaimId!, Now, new string('f', 64));
        Assert.IsTrue(await store.TryReplaceAsync(claimed, complete, Token));
        Assert.IsFalse(await store.TryReplaceAsync(a, claimA, Token));
        var restored = (await Store(wire).ReadAsync(plan.JobId, initial.Target.TargetKey, Token))!;
        Assert.AreEqual(TargetState.Complete, restored.State);
        Assert.AreEqual(1, restored.Receipts.Length);
        Assert.IsTrue(await store.TryCreateAsync(TargetDeliveryLedger.Initial(plan.Targets[1]), Token));
        Assert.AreEqual(2, wire.Mutations);
        Assert.AreEqual(3, wire.Creates);
    }

    [TestMethod]
    public async Task ActualTableConsumesOneRepairGrantWithClaimAndPreservesReceiptIdentity()
    {
        using Wire wire = new();
        var store = Store(wire);
        var plan = Plan(Command(1));
        Assert.IsTrue(await store.TryCreatePlanAsync(plan,Token));
        var target = plan.Targets.Single();
        Assert.IsTrue(await store.TryCreateAsync(TargetDeliveryLedger.Initial(target),Token));
        var state = (await store.ReadAsync(plan.JobId,target.TargetKey,Token))!;
        for (int i=0;i<3;i++)
        {
            var admitted = TargetDeliveryLedger.Admit(state,Now,Guid.NewGuid().ToString("N")).State;
            Assert.IsTrue(await store.TryReplaceAsync(state,admitted,Token));
            state = (await store.ReadAsync(plan.JobId,target.TargetKey,Token))!;
            var refused = TargetDeliveryLedger.RefuseBeforeSubmit(state,state.Version,state.ClaimId!,Now);
            Assert.IsTrue(await store.TryReplaceAsync(state,refused,Token));
            state = (await store.ReadAsync(plan.JobId,target.TargetKey,Token))!;
        }
        var repair = new TargetRepairClaim(Guid.NewGuid(),new string('e',64),state.Index,4,state.Version);
        var claim = TargetDeliveryLedger.AdmitRepair(state,Now,"repair-one",repair);
        var competitor = TargetDeliveryLedger.AdmitRepair(state,Now,"repair-other",repair);
        wire.WaitAtTwoPuts = true;
        bool[] winners=await Task.WhenAll(store.TryReplaceAsync(state,claim,Token),Store(wire).TryReplaceAsync(state,competitor,Token));
        Assert.AreEqual(1,winners.Count(v=>v));
        var saved = (await Store(wire).ReadAsync(plan.JobId,target.TargetKey,Token))!;
        Assert.AreEqual(repair,saved.LastRepairClaim);
        Assert.AreEqual(4,saved.Attempts);
        var complete = TargetDeliveryLedger.Acknowledge(saved,saved.Version,saved.ClaimId!,Now,new string('f',64));
        Assert.IsTrue(await store.TryReplaceAsync(saved,complete,Token));
        var restored = (await Store(wire).ReadAsync(plan.JobId,target.TargetKey,Token))!;
        Assert.AreEqual(repair,restored.LastRepairClaim);
        Assert.AreEqual(repair.RepairId,restored.Receipts.Single().RepairId);
        Assert.AreEqual(4,restored.Receipts.Single().Attempt);
        Assert.IsFalse(await store.TryReplaceAsync(state,claim,Token));
    }

    [TestMethod]
    public async Task ActualTablePreservesKnownDirectAcceptanceAcrossRestartAndCompletesWithoutClaim()
    {
        using Wire wire=new();
        var store=Store(wire);
        var plan=Plan(Command(1));
        var target=plan.Targets.Single();
        Assert.IsTrue(await store.TryCreatePlanAsync(plan,Token));
        Assert.IsTrue(await store.TryCreateAsync(TargetDeliveryLedger.Initial(target),Token));
        var ready=(await store.ReadAsync(plan.JobId,target.TargetKey,Token))!;
        var claim=TargetDeliveryLedger.Admit(ready,Now,"exact-known").State;
        Assert.IsTrue(await store.TryReplaceAsync(ready,claim,Token));
        var owned=(await store.ReadAsync(plan.JobId,target.TargetKey,Token))!;
        var evidence=TargetDeliveryLedger.PreserveAcceptedReceipt(owned,owned.Version,owned.ClaimId!,new string('f',64));
        wire.LoseReplace=true;
        await Assert.ThrowsAsync<IOException>(()=>store.TryReplaceAsync(owned,evidence,Token));
        var recovered=(await Store(wire).ReadAsync(plan.JobId,target.TargetKey,Token))!;
        Assert.IsTrue(recovered.PendingAcceptedReceipt);
        Assert.IsTrue(TargetRecoveryIndex.From(recovered).Due(Now.AddDays(1)));
        Assert.AreEqual(TargetAdmission.NeedsHistory,TargetDeliveryLedger.Admit(recovered,Now.AddDays(1),"never-send").Admission);
        var complete=TargetDeliveryLedger.CompletePendingAcceptedReceipt(recovered);
        Assert.IsTrue(await Store(wire).TryReplaceAsync(recovered,complete,Token));
        Assert.IsFalse(await store.TryReplaceAsync(owned,evidence,Token));
        var final=(await Store(wire).ReadAsync(plan.JobId,target.TargetKey,Token))!;
        Assert.AreEqual(TargetState.Complete,final.State);
        Assert.IsFalse(final.PendingAcceptedReceipt);
        Assert.AreEqual(new string('f',64),final.Receipts.Single().ProviderIdentitySha256);
        Assert.IsFalse(final.Receipts.Single().FromHistory);
    }

    [TestMethod]
    public async Task LostResponsesRequirePointReadAndStaleWriterCannotOverride()
    {
        using Wire wire = new() { LoseCreate = true };
        var store = Store(wire);
        FrozenDispatchPlan plan = Plan(Command());
        await Assert.ThrowsAsync<IOException>(() => store.TryCreatePlanAsync(plan, Token));
        TargetDeliveryLedger.RequireSamePlan(plan, (await Store(wire).ReadPlanAsync(plan.JobId, Token))!);
        var initial = TargetDeliveryLedger.Initial(plan.Targets[0]);
        wire.LoseCreate = true;
        await Assert.ThrowsAsync<IOException>(() => store.TryCreateAsync(initial, Token));
        var ready = (await Store(wire).ReadAsync(plan.JobId, initial.Target.TargetKey, Token))!;
        var claim = TargetDeliveryLedger.Admit(ready, Now, "one").State;
        wire.LoseReplace = true;
        await Assert.ThrowsAsync<IOException>(() => store.TryReplaceAsync(ready, claim, Token));
        var current = (await Store(wire).ReadAsync(plan.JobId, initial.Target.TargetKey, Token))!;
        Assert.AreEqual("one", current.ClaimId);
        Assert.IsFalse(await store.TryReplaceAsync(ready, claim, Token));
        Assert.AreEqual(1, wire.Mutations);
    }

    [TestMethod]
    public async Task FullFanoutManifestFitsTableStringBudgetAndValidatesPayload()
    {
        using Wire wire = new();
        DispatchPostCommand command = Command(TargetDeliveryLedger.MaximumTargets, TargetDeliveryLedger.MaximumOperations);
        FrozenDispatchPlan plan = Plan(command);
        byte[] bytes = JsonSerializer.SerializeToUtf8Bytes(command, JsonSerializerOptions.Web);
        Assert.AreEqual(command.JobId, TargetDeliveryLedger.ValidatePayload(plan, bytes).JobId);
        var store = Store(wire);
        Assert.IsTrue(await store.TryCreatePlanAsync(plan, Token));
        var restored = (await store.ReadPlanAsync(plan.JobId, Token))!;
        TargetDeliveryLedger.RequireSamePlan(plan, restored);
        Assert.AreEqual(command.JobId, TargetDeliveryLedger.ValidatePayload(restored, bytes).JobId);
        bytes[^1] ^= 1;
        Assert.ThrowsExactly<InvalidDataException>(() => TargetDeliveryLedger.ValidatePayload(restored, bytes));
        Assert.IsTrue(wire.MaxPropertyBytes < 60 * 1024);
        var target = TargetDeliveryLedger.Initial(restored.Targets[^1]);
        Assert.IsTrue(await store.TryCreateAsync(target, Token));
        var wrong = target with { Target = target.Target with { SnapshotSha256 = new string('f', 64) } };
        await Assert.ThrowsAsync<InvalidOperationException>(() => store.TryCreateAsync(wrong, Token));
    }

    private sealed class Wire : HttpMessageHandler, IAzureTableClientFactory
    {
        private readonly Dictionary<(string, string), (JsonObject Row, string Tag)> rows = [];
        private readonly object gate = new();
        internal bool LoseCreate, LoseReplace;
        internal int Creates, Mutations, MaxPropertyBytes, ConditionalConflicts;
        internal bool WaitAtTwoPuts;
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
