using System.Net;
using System.Text.Json;
using System.Text.Json.Nodes;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Intelliman.Contracts.Invitations;
using Intelliman.Core.Invitations;
using Intelliman.Server.Invitations;

namespace Intelliman.Server.Tests;
[TestClass]
public sealed class InvitationAuditStorageTests
{
    private static readonly DateTimeOffset Now=new(2026,12,25,0,0,0,TimeSpan.Zero);
    private sealed class Wire:HttpMessageHandler
    {
        internal JsonObject? Audit;
        internal string? Batch;
        internal bool Conflict,ExistingCounters;
        internal string ETag="W/\"datetime'2026-12-25T00%3A00%3A00.0000000Z'\"";
        private static HttpResponseMessage Error(HttpStatusCode status,string code)
        {
            var r=new HttpResponseMessage(status){Content=new StringContent("{\"odata.error\":{\"code\":\""+code+"\",\"message\":{\"lang\":\"en-US\",\"value\":\"fiction\"}}}",null,"application/json")};
            r.Headers.TryAddWithoutValidation("x-ms-error-code",code);return r;
        }
        private HttpResponseMessage Point(JsonObject row)
        {
            var copy=row.DeepClone().AsObject();copy["odata.etag"]=ETag;copy["Timestamp"]="2026-12-25T00:00:00Z";copy["Timestamp@odata.type"]="Edm.DateTime";
            var r=new HttpResponseMessage(HttpStatusCode.OK){Content=new StringContent(copy.ToJsonString(),null,"application/json")};
            r.Headers.TryAddWithoutValidation("ETag",ETag);return r;
        }
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Assert.AreEqual("fiction.table.invalid",request.RequestUri!.Host);
            var path=Uri.UnescapeDataString(request.RequestUri.AbsolutePath);
            if(request.Method==HttpMethod.Post&&path=="/InvitationAudits")
            {
                if(Audit!=null)return Error(HttpStatusCode.Conflict,"EntityAlreadyExists");
                Audit=JsonNode.Parse(await request.Content!.ReadAsStringAsync(token))!.AsObject();
                return new(HttpStatusCode.NoContent);
            }
            if(request.Method==HttpMethod.Get&&path.Contains("RowKey='audit-",StringComparison.Ordinal))
                return Audit==null?Error(HttpStatusCode.NotFound,"ResourceNotFound"):Point(Audit);
            if(request.Method==HttpMethod.Get&&path.Contains("RowKey='quota-",StringComparison.Ordinal))
                return ExistingCounters?Point(new JsonObject{{"Count",1},{"PartitionKey","TEST"},{"RowKey",path.Split("RowKey='")[1].Split("'")[0]}})
                    :Error(HttpStatusCode.NotFound,"ResourceNotFound");
            if(request.Method==HttpMethod.Post&&path=="/$batch")
            {
                Batch=await request.Content!.ReadAsStringAsync(token);
                if(Conflict)return Error(HttpStatusCode.Conflict,"EntityAlreadyExists");
                const string boundary="batchresponse_fixture",changeset="changesetresponse_fixture";
                List<string> parts=["--"+boundary,"Content-Type: multipart/mixed; boundary="+changeset,""];
                for(int i=0;i<3;i++)
                {
                    parts.AddRange(["--"+changeset,"Content-Type: application/http","Content-Transfer-Encoding: binary","Content-ID: "+i,"","HTTP/1.1 204 No Content","ETag: "+ETag,"Content-Length: 0","",""]);
                }
                parts.AddRange(["--"+changeset+"--","--"+boundary+"--",""]);
                var result=new HttpResponseMessage(HttpStatusCode.Accepted){Content=new StringContent(string.Join("\r\n",parts))};
                result.Content.Headers.ContentType=System.Net.Http.Headers.MediaTypeHeaderValue.Parse("multipart/mixed; boundary="+boundary);
                return result;
            }
            throw new InvalidOperationException("Unexpected synthetic Table path.");
        }
    }
    [TestMethod]
    public async Task ActualSdkBatchContainsConditionalAuditAndBothSamePartitionQuotaCounters()
    {
        using var wire=new Wire();using var http=new HttpClient(wire,false);
        var store=new TableInvitationAuditStore(new TableClient(new Uri("https://fiction.table.invalid"),"InvitationAudits",
            new TableSharedKeyCredential("fiction",Convert.ToBase64String(new byte[32])),
            new TableClientOptions{Transport=new HttpClientTransport(http),Retry={MaxRetries=0}}));
        var admission=new InvitationAdmission(new byte[32],"fixture");
        var command=new InviteWhatsAppGroupMemberCommand(1,Guid.NewGuid(),"+12025550100","group","sender",Now,Now.AddMinutes(5));
        var binding=new InviteBinding("sender","group",new string('a',64),new string('b',64),true,InviteMode.ExistingLink);
        var policy=new InvitationPolicy("TEST",[binding],[("producer","sender","group")],true);
        var consent=new InvitationConsent("TEST","producer",admission.RecipientCommitment("TEST",command),binding.BindingDigest,new string('c',64),Now,Now.AddMinutes(5),true,true,false);
        var initial=admission.Capture(policy,"producer",command,consent,Now);
        Assert.IsTrue(await store.TryCreateAsync(initial,default));Assert.IsFalse(await store.TryCreateAsync(initial,default));
        var read=(await store.ReadAsync("TEST",command.CommandId,default))!;
        Assert.IsNotNull(read.StoreETag);
        var proof=new InvitationRuntimeProof("TEST","sender",binding.BindingDigest,binding.ExistingLinkDigest,consent.RecipientCommitment,Now,true,true,InviteContactState.VerifiedNonMember);
        var claim=admission.Prepare(read,0,policy,"producer",command,consent,proof,Now);
        Assert.AreEqual(InviteState.Submitting,claim.State);
        wire.Conflict=true;
        Assert.AreEqual(InviteReserveStatus.Conflict,await store.TryReserveAsync(read,claim,Now,5,5,default));
        StringAssert.Contains(wire.Batch!,"If-Match: "+wire.ETag);
        StringAssert.Contains(wire.Batch!,"quota-producer-");StringAssert.Contains(wire.Batch!,"quota-group-");
        Assert.IsFalse(wire.Batch!.Contains(command.MobileNumber,StringComparison.Ordinal));
        wire.Conflict=false;
        Assert.AreEqual(InviteReserveStatus.Reserved,await store.TryReserveAsync(read,claim,Now,5,5,default));
        wire.ExistingCounters=true;
        Assert.AreEqual(InviteReserveStatus.RateLimited,await store.TryReserveAsync(read,claim,Now,1,5,default));
    }
}
