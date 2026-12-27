using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Intelliman.Core.Recovery;
using Intelliman.Server.Recovery;
using Microsoft.AspNetCore.WebUtilities;
using Niobium;
using Niobium.Database.StorageTable;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class SessionNoticeStorageTests
{
    private static readonly DateTimeOffset Now = new(2026,12,25,0,0,0,TimeSpan.Zero);
    private static readonly RecoveryScope Scope = new("TEST",RecoveryRole.Sender,"sender",
        [new(Guid.NewGuid(),Guid.NewGuid())],["1-source"]);

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task ActualSdkAtomicallyStoresMonitorAndNoticesThenUsesExactConditionalClaim(string environment)
    {
        var scope=Scope with{Environment=environment};
        using Wire wire = new(environment);
        var store = new TableSessionNoticeStore(wire);
        var current = (await store.ReadMonitorAsync(scope,default))!;
        Assert.AreEqual("W/\"monitor-1\"",current.StoreETag);
        var (next,intents) = SessionNotifications.Observe(scope,current,
            new(environment,RecoveryRole.Sender,"sender",Now,true,RecoveryObservedSession.AuthenticationNeeded),
            new("weekly",Now,7),Now);
        Assert.HasCount(2,intents);
        string foreign=environment=="TEST"?"PROD":"TEST";
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryObserveAsync(current,next with{Environment=foreign},intents,default));
        Assert.IsNull(wire.Batch);
        Assert.IsTrue(await store.TryObserveAsync(current,next,intents,default));
        StringAssert.Contains(wire.Batch!,"W/\"monitor-1\"");
        StringAssert.Contains(wire.Batch!,TableSessionNoticeStore.Partition(environment,RecoveryRole.Sender,"sender"));
        Assert.IsFalse(wire.Batch!.Contains(TableSessionNoticeStore.Partition(foreign,RecoveryRole.Sender,"sender"),StringComparison.Ordinal));
        foreach (var notice in intents) StringAssert.Contains(wire.Batch!,"notice-"+notice.NoticeId);
        wire.Notice = intents[0];
        var due = await store.ReadDueAsync(scope,Now,10,default);
        CollectionAssert.AreEqual(new[] {wire.Notice.NoticeId},due.NoticeIds.ToArray());
        Assert.IsTrue(await store.AdvanceDueAsync(scope,due,default));
        var selected = (await store.ReadNoticeAsync(scope,wire.Notice.NoticeId,default))!;
        var claim = SessionNotifications.Advance(selected,Guid.NewGuid(),Now);
        Assert.IsTrue(await store.TryReplaceNoticeAsync(selected,claim,default));
        Assert.AreEqual("W/\"notice-1\"",wire.ClaimETag);
        Assert.IsFalse(await store.TryReplaceNoticeAsync(selected,claim,default)); // simulated stale ETag
    }

    [TestMethod]
    [DataRow("TEST", "PROD")]
    [DataRow("PROD", "TEST")]
    public async Task DueScanIsReadOnlyAndRejectsOutOfScopeOrOversizedPages(string environment, string other)
    {
        var scope = Scope with { Environment = environment };
        string partition = TableSessionNoticeStore.Partition(environment, scope.Role, scope.AccountAlias);
        string foreign = TableSessionNoticeStore.Partition(other, scope.Role, scope.AccountAlias);
        string row = "notice-" + new string('a', 64);
        using Wire wire = new(environment);
        var store = new TableSessionNoticeStore(wire);
        foreach (var page in new[]
        {
            new[] { new { PartitionKey = foreign, RowKey = row } },
            [new { PartitionKey = partition, RowKey = "monitor" }],
            [new { PartitionKey = partition, RowKey = "notice-unknown" }],
            [new { PartitionKey = partition, RowKey = row }, new { PartitionKey = partition, RowKey = "notice-" + new string('b', 64) }]
        })
        {
            wire.Page = page;
            await Assert.ThrowsExactlyAsync<InvalidDataException>(() => store.ReadDueAsync(scope, Now, 1, default));
        }
        Assert.AreEqual(4, wire.PageReads);
        CollectionAssert.AreEqual(Enumerable.Repeat(DatabasePermissions.Query, 4).ToArray(), wire.Requested);
        Assert.IsNull(wire.ClaimETag);
        Assert.IsNull(wire.Batch);
    }

    private sealed class Wire(string environment) : HttpMessageHandler,IAzureTableClientFactory
    {
        private readonly string partition = TableSessionNoticeStore.Partition(environment,RecoveryRole.Sender,"sender");
        internal string? Batch,ClaimETag;
        internal SessionNotice? Notice;
        internal object[]? Page;
        internal int PageReads;
        internal List<DatabasePermissions> Requested { get; } = [];
        private int updates;
        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,string table,
            string? scope = null,CancellationToken cancellationToken = default)
        {
            Assert.AreEqual(TableSessionNoticeStore.Table,table);
            Assert.AreEqual(partition,scope);
            Requested.AddRange(permissions);
            return Task.FromResult(new TableServiceClient(new Uri("https://notice.fixture.invalid"),
                new TableSharedKeyCredential("fictional",Convert.ToBase64String(new byte[32])),
                new TableClientOptions { Transport = new HttpClientTransport(new HttpClient(this,false)),
                    Retry = { MaxRetries = 0 } }));
        }
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Assert.AreEqual("notice.fixture.invalid",request.RequestUri!.Host);
            string path = Uri.UnescapeDataString(request.RequestUri.AbsolutePath);
            if (request.Method == HttpMethod.Get && path.Contains("RowKey=",StringComparison.Ordinal))
                StringAssert.Contains(path,"PartitionKey='"+partition+"'");
            if (request.Method == HttpMethod.Put)
                StringAssert.Contains(path,"PartitionKey='"+partition+"'");
            if (request.Method == HttpMethod.Get && path.Contains("monitor",StringComparison.Ordinal))
                return Entity("monitor", "monitor-1",new SessionMonitor(environment,RecoveryRole.Sender,"sender",0,0,false,RecoveryObservedSession.Unavailable,null));
            if (request.Method == HttpMethod.Get && path.Contains("notice-",StringComparison.Ordinal))
                return Entity("notice-"+Notice!.NoticeId,"notice-1",Notice,true);
            if (request.Method == HttpMethod.Get && path.Contains("due-cursor",StringComparison.Ordinal))
                return new(HttpStatusCode.NotFound);
            if (request.Method == HttpMethod.Get)
            {
                var query = QueryHelpers.ParseQuery(request.RequestUri.Query);
                Assert.AreEqual("PartitionKey,RowKey", query["$select"].ToString());
                Assert.AreEqual(Page is null ? "10" : "1", query["$top"].ToString());
                string filter = TableClient.CreateQueryFilter($"PartitionKey eq {partition} and RecoveryActive eq {true} and DueUtc le {Now}");
                Assert.AreEqual(filter, query["$filter"].ToString());
                PageReads++;
                if (Page is not null)
                    return new(HttpStatusCode.OK) { Content = JsonContent.Create(new { value = Page }) };
                return new(HttpStatusCode.OK) { Content = JsonContent.Create(new
                    { value = new[] { new Dictionary<string,string> { ["PartitionKey"] = partition, ["RowKey"] = "notice-"+Notice!.NoticeId } } }) };
            }
            if (request.Method == HttpMethod.Put)
            {
                ClaimETag = request.Headers.IfMatch.Single().ToString();
                Assert.AreEqual("W/\"notice-1\"",ClaimETag);
                return ++updates == 1 ? new(HttpStatusCode.NoContent) : new(HttpStatusCode.PreconditionFailed)
                { Content = JsonContent.Create(new { error = new { code = "UpdateConditionNotSatisfied", message = "fictional" } }) };
            }
            Assert.AreEqual(HttpMethod.Post,request.Method);
            Assert.IsTrue(path.EndsWith("/$batch",StringComparison.Ordinal));
            Batch = await request.Content!.ReadAsStringAsync(token);
            string response = "--batchresponse\r\nContent-Type: multipart/mixed; boundary=changesetresponse\r\n\r\n";
            for (int i=0;i<3;i++)
                response += "--changesetresponse\r\nContent-Type: application/http\r\nContent-Transfer-Encoding: binary\r\nContent-ID: "+i
                    +"\r\n\r\nHTTP/1.1 204 No Content\r\nETag: W/\"fixture-new\"\r\n\r\n";
            response += "--changesetresponse--\r\n--batchresponse--\r\n";
            var result = new HttpResponseMessage(HttpStatusCode.Accepted) { Content = new StringContent(response,Encoding.ASCII) };
            result.Content.Headers.ContentType = MediaTypeHeaderValue.Parse("multipart/mixed; boundary=batchresponse");
            return result;
        }
        private HttpResponseMessage Entity(string row,string tag,object state,bool notice=false)
        {
            var values = new Dictionary<string,object>
            {
                ["PartitionKey"] = partition, ["RowKey"] = row, ["SchemaVersion"] = 1,
                ["odata.etag"] = "W/\""+tag+"\"", ["StateJson"] = JsonSerializer.Serialize(state,JsonSerializerOptions.Web)
            };
            if (notice)
            {
                values["RecoveryActive"] = true;
                values["DueUtc@odata.type"] = "Edm.DateTime";
                values["DueUtc"] = Now;
            }
            var response = new HttpResponseMessage(HttpStatusCode.OK) { Content = JsonContent.Create(values) };
            response.Headers.ETag = new EntityTagHeaderValue("\""+tag+"\"",true);
            return response;
        }
    }
}
