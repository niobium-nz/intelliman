using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Recovery;
using Intelliman.Server.Recovery;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;
using Niobium;
using Niobium.Database.StorageTable;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class RecoveryGateStorageTests
{
    private static readonly DateTimeOffset Now = new(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);
    private static readonly RecoveryActor Actor = new(Guid.Parse("11111111-1111-1111-1111-111111111111"),
        Guid.Parse("22222222-2222-2222-2222-222222222222"));
    private static readonly RecoveryScope Scope = new("TEST", RecoveryRole.Sender, "sender", [Actor], ["1-source"]);
    private static readonly string Partition = TableRecoveryControlStore.Partition(Scope);

    [TestMethod]
    public async Task ActualSdkBatchesGateAndAuditWithExactConditionalTag()
    {
        using Wire wire = new();
        var store = new TableRecoveryControlStore(wire);
        RecoveryGate gate = (await store.ReadGateAsync(Scope, default))!;
        Assert.IsFalse(gate.Paused);
        Assert.AreEqual("W/\"gate-1\"", gate.StoreETag);
        var action = new RecoveryAction(Guid.NewGuid(), Scope.Environment, Scope.AccountAlias, Actor,
            RecoveryActionKind.PauseAdmission, "fixture pause");
        var (next, audit) = OperatorRecovery.Apply(Scope, Actor, gate, action, null, Now);
        Assert.IsTrue(await store.TryApplyAsync(gate, next, audit, default));
        StringAssert.Contains(wire.LastBatch!, "W/\"gate-1\"");
        StringAssert.Contains(wire.LastBatch!, "action-" + action.ActionId.ToString("N"));
        StringAssert.Contains(wire.LastBatch!, Partition);
        Assert.AreEqual(1, wire.Batches);
        wire.Conflict = true;
        Assert.IsFalse(await store.TryApplyAsync(gate, next, audit, default));
        Assert.AreEqual(2, wire.Batches);
    }

    [TestMethod]
    public async Task AdmissionUsesCurrentGateAndExactTargetVersion()
    {
        using Wire wire = new();
        var store = new TableRecoveryControlStore(wire);
        var source = new SourceIdentity(SourceKind.WhatsApp, "source");
        var route = new DirectRoute(source, "route", ["group"]);
        var routes = new EdgeRoutes("rev", [route]);
        var command = routes.Route(new(source, "post", Now, Now, "fixture", []));
        var plan = TargetDeliveryLedger.FreezePlan(command, "sender", [new string('a', 64)]);
        byte[] payload = JsonSerializer.SerializeToUtf8Bytes(command, JsonSerializerOptions.Web);
        var publication = PublicationIntentTransitions.Claim(PublicationIntentTransitions.Create(command, payload, Now),
            Now, TimeSpan.FromMinutes(2))!;
        var stored = new StoredPublicationIntent(publication, "pub-tag");
        var target = TargetDeliveryLedger.Initial(plan.Targets[0]) with { StoreETag = "target-tag" };
        var adapter = new TableDispatchAdmissionGate(store, Scope, routes, new Clock());
        var permit = await adapter.TryGrantAsync(command, stored, plan, target, "unique-claim", null, default);
        Assert.IsNotNull(permit);
        Assert.AreEqual("unique-claim", permit.ClaimId);
        Assert.AreEqual("target-tag", permit.TargetETag);
        Assert.AreEqual(target.Version, permit.TargetVersion);
        Assert.AreEqual(Now.AddSeconds(20), permit.ExpiresAt);
        StringAssert.Contains(wire.LastBatch!, "dispatch-");
        StringAssert.Contains(wire.LastBatch!, "target-tag");
        wire.Paused = true;
        Assert.IsNull(await adapter.TryGrantAsync(command, stored, plan, target, "another-claim", null, default));
        Assert.AreEqual(1, wire.Batches);
        wire.Paused = false;
        wire.Conflict = true;
        Assert.IsNull(await adapter.TryGrantAsync(command, stored, plan, target, "another-claim", null, default));
        Assert.AreEqual(2, wire.Batches);
    }

    [TestMethod]
    public async Task PrivateOperatorPauseResumeAuditsExactActionAndReadsBackLostResponse()
    {
        var store = new OperatorFixture();
        var builder = WebApplication.CreateSlimBuilder();
        builder.WebHost.UseTestServer();
        builder.Services.AddSingleton<IRecoveryGateControl>(store);
        await using var app = builder.Build();
        app.Use((context, continuation) =>
        {
            context.Connection.RemoteIpAddress = IPAddress.Loopback;
            return continuation(context);
        });
        new RecoveryAdmissionEndpoint(new string('a', 64), Scope, Actor, new Clock()).Map(app);
        await app.StartAsync();
        using HttpClient client = app.GetTestClient();
        const string path = "/operator/recovery/admission";
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync(path)).StatusCode);
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", new string('a', 64));
        Assert.AreEqual(HttpStatusCode.OK, (await client.GetAsync(path)).StatusCode);
        Guid actionId = Guid.NewGuid();
        async Task<HttpStatusCode> Action(string operation, Guid id, string reason, bool forwarded = false)
        {
            using var request = new HttpRequestMessage(HttpMethod.Post, path + "/" + operation)
            { Content = new StringContent(JsonSerializer.Serialize(new { actionId = id.ToString("D"), reason }), Encoding.UTF8, "application/json") };
            request.Headers.Add("X-Intelliman-Operation", operation);
            if (forwarded) request.Headers.Add("X-Forwarded-For", "127.0.0.1");
            using HttpResponseMessage result = await client.SendAsync(request);
            return result.StatusCode;
        }
        Assert.AreEqual(HttpStatusCode.NotFound, await Action("pause", actionId, "fixture", forwarded: true));
        Assert.AreEqual(0, store.Audits.Count);
        store.LoseReply = true;
        Assert.AreEqual(HttpStatusCode.OK, await Action("pause", actionId, "fixture"));
        Assert.IsTrue(store.Gate.Paused);
        Assert.AreEqual(Actor, store.Audits[actionId].Action.Actor);
        Assert.AreEqual(HttpStatusCode.OK, await Action("pause", actionId, "fixture"));
        Assert.AreEqual(HttpStatusCode.Conflict, await Action("pause", actionId, "different"));
        Assert.HasCount(1, store.Audits);
        Assert.AreEqual(HttpStatusCode.OK, await Action("resume", Guid.NewGuid(), "fixture resume"));
        Assert.IsFalse(store.Gate.Paused);
        Assert.HasCount(2, store.Audits);
    }

    private sealed class OperatorFixture : IRecoveryGateControl
    {
        internal RecoveryGate Gate = new("TEST", "sender", 0, false) { StoreETag = "tag-0" };
        internal Dictionary<Guid, RecoveryActionAudit> Audits = [];
        internal bool LoseReply;
        public Task<RecoveryGate?> ReadGateAsync(RecoveryScope scope, CancellationToken token) => Task.FromResult<RecoveryGate?>(Gate);
        public Task<RecoveryActionAudit?> ReadAuditAsync(RecoveryScope scope, Guid actionId, CancellationToken token)
            => Task.FromResult(Audits.GetValueOrDefault(actionId));
        public Task<bool> TryApplyAsync(RecoveryGate expected, RecoveryGate replacement, RecoveryActionAudit audit, CancellationToken token)
        {
            if (expected.StoreETag != Gate.StoreETag || !Audits.TryAdd(audit.Action.ActionId, audit))
                return Task.FromResult(false);
            Gate = replacement with { StoreETag = "tag-" + replacement.Version };
            if (LoseReply) { LoseReply = false; throw new IOException("fixture response loss"); }
            return Task.FromResult(true);
        }
        public Task<bool> TryGrantAsync(RecoveryGate expected, RecoveryGate replacement, RecoveryPermit permit, CancellationToken token)
            => throw new NotSupportedException();
    }

    private sealed class Clock : TimeProvider
    {
        public override DateTimeOffset GetUtcNow() => Now;
    }

    private sealed class Wire : HttpMessageHandler, IAzureTableClientFactory
    {
        internal bool Paused;
        internal bool Conflict;
        internal int Batches;
        internal string? LastBatch;
        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions, string table,
            string? partition = null, CancellationToken cancellationToken = default)
        {
            Assert.AreEqual(TableRecoveryControlStore.Table, table);
            Assert.AreEqual(Partition, partition);
            return Task.FromResult(new TableServiceClient(new Uri("https://control.fixture.invalid"),
                new TableSharedKeyCredential("fictional", Convert.ToBase64String(new byte[32])),
                new TableClientOptions { Transport = new HttpClientTransport(new HttpClient(this, false)),
                    Retry = { MaxRetries = 0 } }));
        }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Assert.AreEqual("control.fixture.invalid", request.RequestUri!.Host);
            if (request.Method == HttpMethod.Get)
            {
                var response = new HttpResponseMessage(HttpStatusCode.OK)
                {
                    Content = JsonContent.Create(new Dictionary<string, object>
                    {
                        ["PartitionKey"] = Partition, ["RowKey"] = "gate", ["SchemaVersion"] = 1,
                        ["odata.etag"] = "W/\"gate-1\"", ["StateJson"] = JsonSerializer.Serialize(
                            new RecoveryGate("TEST", "sender", 1, Paused), JsonSerializerOptions.Web)
                    })
                };
                response.Headers.ETag = new EntityTagHeaderValue("\"gate-1\"", true);
                return response;
            }
            Assert.AreEqual(HttpMethod.Post, request.Method);
            Assert.IsTrue(request.RequestUri.AbsolutePath.EndsWith("/$batch", StringComparison.Ordinal));
            LastBatch = await request.Content!.ReadAsStringAsync(cancellationToken);
            Batches++;
            if (Conflict) return new(HttpStatusCode.PreconditionFailed)
            {
                Content = JsonContent.Create(new { error = new { code = "UpdateConditionNotSatisfied", message = "fixture" } })
            };
            const string part = "Content-Type: application/http\r\nContent-Transfer-Encoding: binary\r\nContent-ID: ";
            string body = "--batchresponse\r\nContent-Type: multipart/mixed; boundary=changesetresponse\r\n\r\n"
                + "--changesetresponse\r\n" + part + "0\r\n\r\nHTTP/1.1 204 No Content\r\nETag: W/\"gate-2\"\r\n\r\n"
                + "--changesetresponse\r\n" + part + "1\r\n\r\nHTTP/1.1 204 No Content\r\nETag: W/\"new\"\r\n\r\n"
                + "--changesetresponse--\r\n--batchresponse--\r\n";
            var result = new HttpResponseMessage(HttpStatusCode.Accepted) { Content = new StringContent(body, Encoding.ASCII) };
            result.Content.Headers.ContentType = MediaTypeHeaderValue.Parse("multipart/mixed; boundary=batchresponse");
            return result;
        }
    }
}
