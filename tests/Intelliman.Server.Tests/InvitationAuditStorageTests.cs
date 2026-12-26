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
    private sealed class Wire(string scope):HttpMessageHandler
    {
        internal JsonObject? Audit;
        internal string? Batch;
        internal bool Conflict,ExistingCounters;
        internal string? InvalidField,InvalidLane;
        internal int Requests;
        internal string ETag="W/\"datetime'2026-12-25T00%3A00%3A00.0000000Z'\"";
        private static HttpResponseMessage Error(HttpStatusCode status,string code)
        {
            var r=new HttpResponseMessage(status){Content=new StringContent("{\"odata.error\":{\"code\":\""+code+"\",\"message\":{\"lang\":\"en-US\",\"value\":\"fiction\"}}}",null,"application/json")};
            r.Headers.TryAddWithoutValidation("x-ms-error-code",code);return r;
        }
        internal static readonly string ProducerTag="W/\"datetime'2026-12-25T00%3A00%3A01.0000000Z'\"";
        internal static readonly string GroupTag="W/\"datetime'2026-12-25T00%3A00%3A02.0000000Z'\"";
        private HttpResponseMessage Point(JsonObject row,string? etag=null,bool omitTag=false)
        {
            var copy=row.DeepClone().AsObject();
            if(!omitTag)copy["odata.etag"]=etag??ETag;
            copy["Timestamp"]="2026-12-25T00:00:00Z";copy["Timestamp@odata.type"]="Edm.DateTime";
            var r=new HttpResponseMessage(HttpStatusCode.OK){Content=new StringContent(copy.ToJsonString(),null,"application/json")};
            if(!omitTag)r.Headers.TryAddWithoutValidation("ETag",etag??ETag);
            return r;
        }
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Assert.AreEqual("fiction.table.invalid",request.RequestUri!.Host);
            var path=Uri.UnescapeDataString(request.RequestUri.AbsolutePath);
            Requests++;
            if(request.Method==HttpMethod.Get)StringAssert.Contains(path,$"PartitionKey='{scope}'");
            if(request.Method==HttpMethod.Post&&path=="/InvitationAudits")
            {
                if(Audit!=null)return Error(HttpStatusCode.Conflict,"EntityAlreadyExists");
                Audit=JsonNode.Parse(await request.Content!.ReadAsStringAsync(token))!.AsObject();
                return new(HttpStatusCode.NoContent);
            }
            if(request.Method==HttpMethod.Get&&path.Contains("RowKey='audit-",StringComparison.Ordinal))
                return Audit==null?Error(HttpStatusCode.NotFound,"ResourceNotFound"):Point(Audit);
            if(request.Method==HttpMethod.Get&&path.Contains("RowKey='quota-",StringComparison.Ordinal))
            {
                if(!ExistingCounters)return Error(HttpStatusCode.NotFound,"ResourceNotFound");
                var key=path.Split("RowKey='")[1].Split("'")[0];
                var counter=new JsonObject{{"Count",1},{"PartitionKey",scope},{"RowKey",key},
                    {"Hour",Now.ToString("O")},{"Hour@odata.type","Edm.DateTime"}};
                string tag=key.StartsWith("quota-producer-",StringComparison.Ordinal)?ProducerTag:GroupTag;
                bool omitTag=false;
                if(InvalidLane!=null&&key.StartsWith("quota-"+InvalidLane+"-",StringComparison.Ordinal))
                {
                    switch(InvalidField)
                    {
                        case "PartitionKey":counter["PartitionKey"]=scope=="TEST"?"PROD":"TEST";break;
                        case "RowKey":counter["RowKey"]="wrong-counter";break;
                        case "Hour":counter["Hour"]=Now.AddHours(-1).ToString("O");break;
                        case "MissingHour":counter.Remove("Hour");counter.Remove("Hour@odata.type");break;
                        case "MissingTag":omitTag=true;break;
                        case "EmptyTag":tag="";break;
                        case "WhitespaceTag":tag=" ";break;
                        case "WildcardTag":tag="*";break;
                        case "PaddedWildcardTag":tag=" * ";break;
                        case "PaddedTag":tag=" "+tag;break;
                    }
                }
                return Point(counter,tag,omitTag);
            }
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
    [DataRow("TEST","PROD")]
    [DataRow("PROD","TEST")]
    public async Task ActualSdkBatchContainsConditionalAuditAndBothSamePartitionQuotaCounters(string scope,string foreign)
    {
        using var wire=new Wire(scope);using var http=new HttpClient(wire,false);
        var store=new TableInvitationAuditStore(new TableClient(new Uri("https://fiction.table.invalid"),"InvitationAudits",
            new TableSharedKeyCredential("fiction",Convert.ToBase64String(new byte[32])),
            new TableClientOptions{Transport=new HttpClientTransport(http),Retry={MaxRetries=0}}),scope);
        var admission=new InvitationAdmission(new byte[32],"fixture");
        var command=new InviteWhatsAppGroupMemberCommand(1,Guid.NewGuid(),"+12025550100","group","sender",Now,Now.AddMinutes(5));
        var binding=new InviteBinding("sender","group",new string('a',64),new string('b',64),true,InviteMode.ExistingLink);
        var policy=new InvitationPolicy(scope,[binding],[("producer","sender","group")],true);
        var consent=new InvitationConsent(scope,"producer",admission.RecipientCommitment(scope,command),binding.BindingDigest,new string('c',64),Now,Now.AddMinutes(5),true,true,false);
        var initial=admission.Capture(policy,"producer",command,consent,Now);
        var otherPolicy=new InvitationPolicy(foreign,[binding],[("producer","sender","group")],true);
        var otherConsent=consent with {Environment=foreign,RecipientCommitment=admission.RecipientCommitment(foreign,command)};
        var otherInitial=admission.Capture(otherPolicy,"producer",command,otherConsent,Now);
        var otherRead=otherInitial with {StoreETag=wire.ETag};
        var otherProof=new InvitationRuntimeProof(foreign,"sender",binding.BindingDigest,binding.ExistingLinkDigest,otherConsent.RecipientCommitment,Now,true,true,InviteContactState.VerifiedNonMember);
        var otherClaim=admission.Prepare(otherRead,0,otherPolicy,"producer",command,otherConsent,otherProof,Now);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.ReadAsync(foreign,command.CommandId,default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryCreateAsync(otherInitial,default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryReserveAsync(otherRead,otherClaim,Now,5,5,default));
        var otherFinal=InvitationAdmission.Record(otherClaim,otherClaim.Version,new(InviteProviderDecision.Accepted,new string('d',64)));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryReplaceAsync(otherClaim with {StoreETag=wire.ETag},otherFinal,default));
        Assert.AreEqual(0,wire.Requests);
        Assert.IsTrue(await store.TryCreateAsync(initial,default));Assert.IsFalse(await store.TryCreateAsync(initial,default));
        var read=(await store.ReadAsync(scope,command.CommandId,default))!;
        Assert.IsNotNull(read.StoreETag);Assert.AreEqual(scope,read.Environment);Assert.AreEqual(scope,wire.Audit!["PartitionKey"]!.GetValue<string>());
        var proof=new InvitationRuntimeProof(scope,"sender",binding.BindingDigest,binding.ExistingLinkDigest,consent.RecipientCommitment,Now,true,true,InviteContactState.VerifiedNonMember);
        var claim=admission.Prepare(read,0,policy,"producer",command,consent,proof,Now);
        Assert.AreEqual(InviteState.Submitting,claim.State);
        var final=InvitationAdmission.Record(claim,claim.Version,new(InviteProviderDecision.Accepted,new string('d',64)));
        foreach(string? tag in new string?[]{null,""," ","*"," * "," "+wire.ETag,wire.ETag+" "})
        {
            int requests=wire.Requests;
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryReserveAsync(read with {StoreETag=tag},claim,Now,5,5,default));
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryReplaceAsync(claim with {StoreETag=tag},final,default));
            Assert.AreEqual(requests,wire.Requests,"Malformed expected tokens must be refused before any SDK operation.");
        }
        wire.Conflict=true;
        Assert.AreEqual(InviteReserveStatus.Conflict,await store.TryReserveAsync(read,claim,Now,5,5,default));
        StringAssert.Contains(wire.Batch!,"If-Match: "+wire.ETag);
        StringAssert.Contains(wire.Batch!,"quota-producer-");StringAssert.Contains(wire.Batch!,"quota-group-");
        Assert.IsFalse(wire.Batch!.Contains(command.MobileNumber,StringComparison.Ordinal));
        Assert.AreEqual(3,System.Text.RegularExpressions.Regex.Matches(wire.Batch!,"\"PartitionKey\"\\s*:\\s*\""+scope+"\"").Count);
        wire.Conflict=false;
        Assert.AreEqual(InviteReserveStatus.Reserved,await store.TryReserveAsync(read,claim,Now,5,5,default));
        wire.ExistingCounters=true;
        foreach(string lane in new[]{"producer","group"})
        foreach(string field in new[]{"PartitionKey","RowKey","Hour","MissingHour","MissingTag","EmptyTag","WhitespaceTag","WildcardTag","PaddedWildcardTag","PaddedTag"})
        {
            wire.Batch=null;wire.InvalidLane=lane;wire.InvalidField=field;
            var ex=await Assert.ThrowsAsync<Exception>(()=>store.TryReserveAsync(read,claim,Now,5,5,default),lane+"/"+field);
            Assert.IsFalse(ex is AssertFailedException,lane+"/"+field);
            Assert.IsNull(wire.Batch,lane+"/"+field);
        }
        wire.InvalidLane=null;wire.InvalidField=null;
        Assert.AreEqual(InviteReserveStatus.Reserved,await store.TryReserveAsync(read,claim,Now,5,5,default));
        foreach(var tag in new[]{wire.ETag,Wire.ProducerTag,Wire.GroupTag})
            StringAssert.Contains(wire.Batch!,"If-Match: "+tag);
        Assert.AreEqual(3,System.Text.RegularExpressions.Regex.Matches(wire.Batch!,"If-Match: ").Count);
        Assert.AreEqual(3,System.Text.RegularExpressions.Regex.Matches(wire.Batch!,"\"PartitionKey\"\\s*:\\s*\""+scope+"\"").Count);
        Assert.AreEqual(InviteReserveStatus.RateLimited,await store.TryReserveAsync(read,claim,Now,1,5,default));
    }
}
