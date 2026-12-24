using System.Net;
using System.Text.Json.Nodes;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Recovery;
using Intelliman.Server.Recovery;
using Microsoft.Extensions.Logging.Abstractions;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.Messaging.ServiceBus;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class DeadLetterAdapterTests
{
    private sealed class FixtureInspector : IServiceBusDeadLetterInspector
    {
        public string FullyQualifiedNamespace { get; set; } = "fixture.servicebus.windows.net";
        public string QueueName { get; set; } = "dispatchpostcommand";
        public int Calls;
        public Task<IReadOnlyList<ServiceBusDeadLetter>> PeekAsync(long sequence,int count,CancellationToken token)
        {
            Calls++;
            Assert.AreEqual(20L,sequence);
            Assert.AreEqual(1,count);
            return Task.FromResult<IReadOnlyList<ServiceBusDeadLetter>>([new(20,new string('e',64),new byte[] {1,2},"fixture",10)]);
        }
    }

    [TestMethod]
    public async Task FrameworkTransportChecksEnvironmentAndActualNativeQueueBeforePeek()
    {
        var scope = new DeadLetterScope(DeploymentEnvironment.Test,"fixture",RelayQueue.Dispatch);
        var fixture = new FixtureInspector();
        var transport = new ServiceBusDeadLetterTransport(scope,fixture.FullyQualifiedNamespace,fixture);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => transport.PeekAsync(new(DeploymentEnvironment.Prod,"fixture",RelayQueue.Dispatch),20,1,default));
        fixture.QueueName = "preprocesspostcommand";
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => transport.PeekAsync(scope,20,1,default));
        Assert.AreEqual(0,fixture.Calls);
        fixture.QueueName = scope.QueueName;
        var row = (await transport.PeekAsync(scope,20,1,default)).Single();
        Assert.AreEqual(new string('e',64),row.BrokerMessageIdSha256);
        Assert.AreEqual(20L,row.SequenceNumber);
    }

    [TestMethod]
    public async Task ActualNiobiumRepairTableUsesCreateIfAbsentAndReadsRealETag()
    {
        using var wire = new FixtureTable();
        var repo = new CloudTableRepository<DeadLetterRepairIntent>(wire,
            NullLogger<CloudTableRepository<DeadLetterRepairIntent>>.Instance) { TableName = DeadLetterRepairIntent.Table };
        var store = new TableDeadLetterRepairIntentStore(repo);
        var intent = new DeadLetterRepairIntent { ScopeKey = new string('a',64), OwnershipKey = new string('9',64), RepairId = Guid.NewGuid().ToString("N"),
            Fingerprint = new string('b',64), JobId = new string('c',64), OwnershipSha256 = new string('d',64),
            ActorTenant = Guid.NewGuid(), ActorSubject = Guid.NewGuid(), Reason = "fixture", Action = (int)RepairAction.ResumeExhausted,
            SequenceNumber = 20, BrokerMessageIdSha256 = new string('e',64), BodySha256 = new string('f',64),
            RecordedAt = new(2026,12,25,0,0,0,TimeSpan.Zero), PublicationSource = "1-source",
            PublicationPost = new string('1',64), PublicationETag = "publication-etag", PlanSha256 = new string('2',64),
            TargetKey = new string('3',64), TargetETag = "target-etag", OperationIndex = 0, TargetVersion = 6, GrantedAttempt = 4 };
        Assert.IsNull(await store.ReadAsync(intent.ScopeKey,intent.OwnershipKey,default));
        Assert.IsTrue(await store.TryCreateAsync(intent,default));
        Assert.IsFalse(await store.TryCreateAsync(intent with { Reason = "changed" },default));
        var read = await store.ReadAsync(intent.ScopeKey,intent.OwnershipKey,default);
        Assert.AreEqual(intent,read! with { ETag = null });
        Assert.AreEqual(FixtureTable.Tag,read!.ETag);
        Assert.AreEqual(1,wire.Creates);
    }

    private sealed class FixtureTable : HttpMessageHandler, IAzureTableClientFactory
    {
        internal const string Tag = "W/\"datetime'2026-12-25T00%3A00%3A00.0000000Z'\"";
        private JsonObject? row;
        internal int Creates;
        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,string table,string? partition=null,CancellationToken cancellationToken=default)
        {
            Assert.AreEqual(DeadLetterRepairIntent.Table,table);
            return Task.FromResult(new TableServiceClient(new Uri("https://repair.fixture.invalid"),
                new TableSharedKeyCredential("fixture",Convert.ToBase64String(new byte[32])),
                new TableClientOptions { Transport = new HttpClientTransport(new HttpClient(this,false)), Retry = { MaxRetries = 0 } }));
        }
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Assert.AreEqual("repair.fixture.invalid",request.RequestUri!.Host);
            if (request.Method == HttpMethod.Post)
            {
                Assert.AreEqual("/"+DeadLetterRepairIntent.Table,request.RequestUri.AbsolutePath);
                if (row != null) return Error(HttpStatusCode.Conflict,"EntityAlreadyExists");
                row = JsonNode.Parse(await request.Content!.ReadAsStringAsync(token))!.AsObject();
                Creates++;
                var accepted = new HttpResponseMessage(HttpStatusCode.NoContent);
                accepted.Headers.TryAddWithoutValidation("ETag",Tag);
                return accepted;
            }
            Assert.AreEqual(HttpMethod.Get,request.Method); // no delete, put or merge ever
            if (row == null) return Error(HttpStatusCode.NotFound,"ResourceNotFound");
            string path = Uri.UnescapeDataString(request.RequestUri.AbsolutePath);
            Assert.IsTrue(path.Contains("PartitionKey='"+row["PartitionKey"]!.GetValue<string>()+"'",StringComparison.Ordinal));
            Assert.IsTrue(path.Contains("RowKey='"+row["RowKey"]!.GetValue<string>()+"'",StringComparison.Ordinal));
            var data = row.DeepClone().AsObject();
            data["odata.etag"] = Tag;
            data["Timestamp"] = "2026-12-25T00:00:00Z";
            data["Timestamp@odata.type"] = "Edm.DateTime";
            var response = new HttpResponseMessage(HttpStatusCode.OK) { Content = new StringContent(data.ToJsonString(),null,"application/json") };
            response.Headers.TryAddWithoutValidation("ETag",Tag);
            return response;
        }
        private static HttpResponseMessage Error(HttpStatusCode status,string code)
        {
            var response = new HttpResponseMessage(status) { Content = new StringContent("{\"odata.error\":{\"code\":\""+code+"\",\"message\":{\"lang\":\"en-US\",\"value\":\"fixture\"}}}",null,"application/json") };
            response.Headers.TryAddWithoutValidation("x-ms-error-code",code);
            return response;
        }
    }
}
