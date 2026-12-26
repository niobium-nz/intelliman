using System.Net;
using System.Text.Json.Nodes;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Intelliman.Core.Administration;
using Intelliman.Server.Administration;

namespace Intelliman.Server.Tests;
[TestClass]
public sealed class GroupAdminAuditStorageTests
{
    private sealed class Wire(string scopeName):HttpMessageHandler
    {
        private JsonObject? row;private int version;
        internal bool LoseClaim;
        internal string? OverrideReadTag;
        internal int Creates,Replaces;
        private string ETag=>$"W/\"datetime'2026-12-25T00%3A00%3A{version:D2}.0000000Z'\"";
        private static HttpResponseMessage Error(HttpStatusCode status,string code)
        {
            var r=new HttpResponseMessage(status){Content=new StringContent("{\"odata.error\":{\"code\":\""+code+"\",\"message\":{\"lang\":\"en-US\",\"value\":\"fixture\"}}}",null,"application/json")};
            r.Headers.TryAddWithoutValidation("x-ms-error-code",code);return r;
        }
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Assert.AreEqual("fiction.table.invalid",request.RequestUri!.Host);
            var path=Uri.UnescapeDataString(request.RequestUri.AbsolutePath);
            if(request.Method==HttpMethod.Post)
            {
                Assert.AreEqual("/GroupAdminAudits",path);
                if(row!=null)return Error(HttpStatusCode.Conflict,"EntityAlreadyExists");
                row=JsonNode.Parse(await request.Content!.ReadAsStringAsync(token))!.AsObject();version++;Creates++;
                return new(HttpStatusCode.NoContent);
            }
            StringAssert.StartsWith(path,$"/GroupAdminAudits(PartitionKey='{scopeName}',RowKey=");
            if(request.Method==HttpMethod.Get)
            {
                if(row==null)return Error(HttpStatusCode.NotFound,"ResourceNotFound");
                var tag=OverrideReadTag??ETag;
                var result=row.DeepClone().AsObject();result["odata.etag"]=tag;result["Timestamp"]="2026-12-25T00:00:00Z";result["Timestamp@odata.type"]="Edm.DateTime";
                var r=new HttpResponseMessage(HttpStatusCode.OK){Content=new StringContent(result.ToJsonString(),null,"application/json")};
                r.Headers.TryAddWithoutValidation("ETag",tag);return r;
            }
            Assert.AreEqual(HttpMethod.Put,request.Method);
            Assert.AreEqual(ETag,request.Headers.GetValues("If-Match").Single());
            row=JsonNode.Parse(await request.Content!.ReadAsStringAsync(token))!.AsObject();version++;Replaces++;
            if(LoseClaim){LoseClaim=false;throw new IOException("fixture lost response");}
            return new(HttpStatusCode.NoContent);
        }
    }
    [TestMethod]
    [DataRow("TEST","PROD")]
    [DataRow("PROD","TEST")]
    public async Task ActualTableConditionalClaimReadbackAndAmbiguousResultRemainDurable(string scopeName,string foreignScope)
    {
        using var wire=new Wire(scopeName);using var client=new HttpClient(wire,false);
        var store=new TableGroupAdminAuditStore(new TableClient(new Uri("https://fiction.table.invalid"),"GroupAdminAudits",
            new TableSharedKeyCredential("fiction",Convert.ToBase64String(new byte[32])),
            new TableClientOptions{Transport=new HttpClientTransport(client),Retry={MaxRetries=0}}),scopeName);
        var at=new DateTimeOffset(2026,12,25,0,0,0,TimeSpan.Zero);
        var actor=new AdminActor(Guid.NewGuid(),Guid.NewGuid());
        var scope=new AdminScope(scopeName,"r1","slot","group","100@g.us","1@lid",[actor],["1@lid","2@lid"]);
        var cmd=new AdminCommand(Guid.NewGuid(),scopeName,"r1","slot","group",actor,AdminOperation.Remove,"fixture",["3@lid"]);
        var inventory=new AdminInventory(scopeName,"slot","100@g.us","1@lid",at,true,
            [new("1@lid",null,AdminRole.Admin),new("2@lid",null,AdminRole.SuperAdmin),new("3@lid",null,AdminRole.Member)],[]);
        var plan=GroupAdministration.Plan(scope,actor,cmd,inventory,at);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.ReadAsync(foreignScope,cmd.CommandId,default));
        var otherPlan=GroupAdministration.Plan(scope with {Environment=foreignScope},actor,
            cmd with {Environment=foreignScope},inventory with {Environment=foreignScope},at);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryCreateAsync(otherPlan,default));
        var otherClaim=GroupAdministration.Reserve(otherPlan,otherPlan.Version,scope with {Environment=foreignScope},actor,
            inventory with {Environment=foreignScope},at);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryReplaceAsync(otherPlan,otherClaim,default));
        Assert.AreEqual(0,wire.Creates);Assert.AreEqual(0,wire.Replaces);
        Assert.IsNull(await store.ReadAsync(scopeName,cmd.CommandId,default));
        Assert.IsTrue(await store.TryCreateAsync(plan,default));
        Assert.IsFalse(await store.TryCreateAsync(plan,default));
        var read=(await store.ReadAsync(scopeName,cmd.CommandId,default))!;
        var claim=GroupAdministration.Reserve(read,read.Version,scope,actor,inventory,at);
        // A malformed returned storage token must never become an If-Match.
        // Exercise the actual Table SDK path in both configured partitions.
        foreach(string tag in new[]{"*", "", " ", " W/\"fictional\" ", "\t*"})
        {
            wire.OverrideReadTag=tag;
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.ReadAsync(scopeName,cmd.CommandId,default));
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryReplaceAsync(read,claim,default));
            Assert.AreEqual(0,wire.Replaces);
        }
        wire.OverrideReadTag=null;
        wire.LoseClaim=true;
        await Assert.ThrowsAsync<IOException>(()=>store.TryReplaceAsync(read,claim,default));
        var persisted=(await store.ReadAsync(scopeName,cmd.CommandId,default))!;
        Assert.AreEqual(AdminAuditPhase.Submitting,persisted.Phase);
        Assert.IsFalse(await store.TryReplaceAsync(read,claim,default));
        var unknown=GroupAdministration.MarkUnknown(persisted,persisted.Version,at);
        Assert.IsTrue(await store.TryReplaceAsync(persisted,unknown,default));
        Assert.AreEqual(AdminDecision.Unknown,(await store.ReadAsync(scopeName,cmd.CommandId,default))!.Targets.Single().Decision);
        Assert.AreEqual(1,wire.Creates);Assert.AreEqual(2,wire.Replaces);
    }
}
