#if INTELLIMAN_WAHA_INVITATION
using System.Net;
using System.Text.Json.Nodes;
using Azure;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Invitations;
using Intelliman.Core.Hosting;
using Intelliman.Server.Direct;
using Intelliman.Core.Invitations;
using Intelliman.Server.Invitations;
using Microsoft.AspNetCore.Builder;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;

namespace Intelliman.Server.Tests;

// Actual Azure SDK parse/point-read transport, no network or real consent.
// These entirely fictional rows represent only the expected issuer contract.
[TestClass]
public sealed class InvitationConsentReaderTests
{
    private const string Producer="fixture-producer", Version="fixture-v1";
    private static readonly string Binding=new('b',64), Reference=new('c',64), Link=new('d',64);
    private static readonly DateTimeOffset Now=new(2026,12,25,0,0,0,TimeSpan.Zero);
    private static readonly InvitationAdmission Admission=new(new byte[32],Version);
    private static InviteWhatsAppGroupMemberCommand Command()=>new(1,Guid.NewGuid(),"+15550000001","fixture-group",
        "fixture-sender",Now,Now.AddMinutes(10));
    private static string Recipient(InviteWhatsAppGroupMemberCommand command,string scope="TEST")=>Admission.RecipientCommitment(scope,command);
    private static InvitationPolicy Policy(string scope="TEST")=>new(scope,[new("fixture-sender","fixture-group",Binding,Link,true,InviteMode.ExistingLink)],
        [(Producer,"fixture-sender","fixture-group")],true);
    private static JsonObject Current(string recipient,string scope="TEST",string? binding=null) => new()
    {
        ["PartitionKey"]=scope+"|"+Version+"|"+Producer,["RowKey"]=recipient+"-"+(binding??Binding),
        ["Schema"]=1,["KeyVersion"]=Version,["Environment"]=scope,["Producer"]=Producer,
        ["RecipientCommitment"]=recipient,["BindingDigest"]=binding??Binding,["ConsentReference"]=Reference,
        ["VerifiedAt"]=Now.AddMinutes(-1).ToString("O"),["VerifiedAt@odata.type"]="Edm.DateTime",
        ["ExpiresAt"]=Now.AddMinutes(5).ToString("O"),["ExpiresAt@odata.type"]="Edm.DateTime",
        ["AuthorizedToInvite"]=true,["ExplicitConsent"]=true,["OptedOut"]=false,
        ["Timestamp"]=Now.ToString("O"),["Timestamp@odata.type"]="Edm.DateTime",
        ["odata.etag"]="W/\"datetime'2026-12-25T00%3A00%3A00.0000000Z'\""
    };

    private sealed class Wire(string recipient,string scope="TEST",string? binding=null,string host="fiction.table.invalid") : HttpMessageHandler
    {
        internal int Reads;
        internal HttpStatusCode Status=HttpStatusCode.OK;
        internal bool LoseResponse;
        internal JsonObject Data=Current(recipient,scope,binding);
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Assert.AreEqual(host,request.RequestUri!.Host);
            Assert.AreEqual(HttpMethod.Get,request.Method);
            Assert.AreEqual($"/InvitationConsents(PartitionKey='{scope}|{Version}|{Producer}',RowKey='{recipient}-{binding??Binding}')",
                Uri.UnescapeDataString(request.RequestUri.AbsolutePath));
            // No list, scan, write, filters, or raw command/phone. Point read
            // returns only explicit consent schema fields, not evidence bodies.
            var query=request.RequestUri.Query.TrimStart('?').Split('&')
                .Select(part=>part.Split('=',2)).ToDictionary(part=>Uri.UnescapeDataString(part[0]),
                    part=>Uri.UnescapeDataString(part[1]),StringComparer.Ordinal);
            Assert.IsTrue(query.Keys.All(k=>k is "$select" or "$format") && query.ContainsKey("$select"),
                "Only exact SDK field projection and wire format are allowed.");
            CollectionAssert.AreEquivalent(new[]{"PartitionKey","RowKey","Schema","KeyVersion","Environment","Producer",
                "RecipientCommitment","BindingDigest","ConsentReference","VerifiedAt","ExpiresAt",
                "AuthorizedToInvite","ExplicitConsent","OptedOut"},query["$select"].Split(','));
            Reads++;
            if(LoseResponse)throw new IOException("fictional service response lost");
            if(Status!=HttpStatusCode.OK)
            {
                string code=Status==HttpStatusCode.NotFound?"ResourceNotFound":"FixtureUnavailable";
                var error=new HttpResponseMessage(Status){Content=new StringContent(
                    "{\"odata.error\":{\"code\":\""+code+"\",\"message\":{\"lang\":\"en-US\",\"value\":\"fictional service\"}}}",
                    null,"application/json")};
                error.Headers.TryAddWithoutValidation("x-ms-error-code",code);
                return Task.FromResult(error);
            }
            var result=new HttpResponseMessage(HttpStatusCode.OK){Content=new StringContent(Data.ToJsonString(),null,"application/json")};
            if(Data["odata.etag"] is { } etag)result.Headers.TryAddWithoutValidation("ETag",etag.GetValue<string>());
            return Task.FromResult(result);
        }
    }

    private sealed class Fixture : IDisposable
    {
        private readonly HttpClient http;
        internal readonly Wire Wire;
        internal readonly TableInvitationConsentReader Reader;
        internal readonly InviteWhatsAppGroupMemberCommand Command=InvitationConsentReaderTests.Command();
        internal readonly string Recipient;
        internal readonly string Scope;
        internal Fixture(string scope="TEST")
        {
            Scope=scope;Recipient=InvitationConsentReaderTests.Recipient(Command,scope);
            Wire=new Wire(Recipient,scope);http=new HttpClient(Wire,false);
            var options=new TableClientOptions{Transport=new HttpClientTransport(http),Retry={MaxRetries=0}};
            options.Diagnostics.IsLoggingContentEnabled=false;
            var table=new TableClient(new Uri("https://fiction.table.invalid"),TableInvitationConsentReader.TableName,
                new TableSharedKeyCredential("fiction",Convert.ToBase64String(new byte[32])),options);
            Reader=new TableInvitationConsentReader(table,scope,Producer,Version,[Binding]);
        }
        internal Task<InvitationConsent?> Read()=>Reader.ReadAsync(Scope,Producer,Recipient,Binding,default);
        internal InviteState State(InvitationConsent? grant)=>Admission.Capture(Policy(Scope),Producer,Command,grant,Now).State;
        public void Dispose(){http.Dispose();Wire.Dispose();}
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task ExactCurrentPointReadRevocationExpiryAndAbsenceAreFreshAndUnchanged(string scope)
    {
        using var f=new Fixture(scope);
        var result=await f.Read();Assert.IsNotNull(result);
        Assert.AreEqual(new InvitationConsent(scope,Producer,f.Recipient,Binding,Reference,Now.AddMinutes(-1),Now.AddMinutes(5),
            true,true,false),result);
        Assert.AreEqual(InviteState.Ready,f.State(result));Assert.AreEqual(1,f.Wire.Reads);
        f.Wire.Data["OptedOut"]=true;
        var revoked=await f.Read();Assert.IsNotNull(revoked);Assert.IsTrue(revoked.OptedOut);
        Assert.AreEqual(Reference,revoked.ConsentReference);Assert.AreEqual(InviteState.OptedOut,f.State(revoked));
        f.Wire.Data["OptedOut"]=false;f.Wire.Data["VerifiedAt"]=Now.AddMinutes(-10).ToString("O");
        f.Wire.Data["ExpiresAt"]=Now.AddMinutes(-1).ToString("O");
        var expired=await f.Read();Assert.IsNotNull(expired);Assert.AreEqual(Now.AddMinutes(-1),expired.ExpiresAt);
        Assert.AreEqual(InviteState.Unauthorized,f.State(expired));
        f.Wire.Status=HttpStatusCode.NotFound;
        Assert.IsNull(await f.Read());Assert.AreEqual(InviteState.Unauthorized,f.State(null));Assert.AreEqual(4,f.Wire.Reads);
        // Even a previous null is not cached; a new verified issuer row is read.
        f.Wire.Status=HttpStatusCode.OK;f.Wire.Data=Current(f.Recipient,scope);
        f.Wire.Data["ConsentReference"]=new string('e',64);
        Assert.AreEqual(new string('e',64),(await f.Read())!.ConsentReference);
        Assert.AreEqual(5,f.Wire.Reads);
    }

    [TestMethod]
    [DataRow("TEST","PROD")]
    [DataRow("PROD","TEST")]
    public async Task InvalidOrCrossScopeRequestNeverReachesTable(string scope,string foreign)
    {
        using var f=new Fixture(scope);
        foreach(var tuple in new[]{
            (foreign,Producer,f.Recipient,Binding),(scope,"other",f.Recipient,Binding),
            (scope,Producer,"raw-number-not-commitment",Binding),
            (scope,Producer,f.Recipient,new string('a',64)),
            (scope,Producer,f.Recipient,"malformed-binding"),
            (scope,Producer,f.Recipient.ToUpperInvariant(),Binding)})
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>f.Reader.ReadAsync(tuple.Item1,tuple.Item2,tuple.Item3,tuple.Item4,default));
        Assert.AreEqual(0,f.Wire.Reads);
    }

    [TestMethod]
    public async Task MalformedOrWrongScopeIssuerRowsFailClosedNotAsFabricatedConsent()
    {
        using var f=new Fixture();
        (string field,JsonNode? wrong)[] changes=[
            ("PartitionKey",JsonValue.Create("TEST|other|fixture-producer")),
            ("RowKey",JsonValue.Create("different")),
            ("Schema",JsonValue.Create(2)),
            ("Environment",JsonValue.Create("PROD")),
            ("Producer",JsonValue.Create("other")),
            ("KeyVersion",JsonValue.Create("other")),
            ("RecipientCommitment",JsonValue.Create(new string('a',64))),
            ("BindingDigest",JsonValue.Create(new string('a',64))),
            ("ConsentReference",JsonValue.Create("not-an-opaque-reference")),
            ("AuthorizedToInvite",null),("ExplicitConsent",JsonValue.Create("true")),("OptedOut",null),
            ("ExpiresAt",JsonValue.Create(Now.AddMinutes(-2).ToString("O"))),
            ("VerifiedAt",JsonValue.Create("not-a-date")),
            ("odata.etag",null)
        ];
        foreach(var (field,wrong) in changes)
        {
            f.Wire.Data=Current(f.Recipient);
            if(wrong==null)f.Wire.Data.Remove(field);
            else f.Wire.Data[field]=wrong.DeepClone();
            var error=await Assert.ThrowsAsync<Exception>(()=>f.Read(),field);
            Assert.IsFalse(error is AssertFailedException,field);
        }
        Assert.AreEqual(changes.Length,f.Wire.Reads);
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task UnverifiedOpaqueIssuerTagsCannotQualifyConsent(string scope)
    {
        using var f=new Fixture(scope);
        string valid=Current(f.Recipient,scope)["odata.etag"]!.GetValue<string>();
        foreach(string? tag in new string?[]{null,""," ","*"," * "," "+valid,valid+" "})
        {
            f.Wire.Data=Current(f.Recipient,scope);
            if(tag==null)f.Wire.Data.Remove("odata.etag");
            else f.Wire.Data["odata.etag"]=tag;
            var error=await Assert.ThrowsAsync<Exception>(()=>f.Read(),"Malformed issuer token");
            Assert.IsFalse(error is AssertFailedException);
        }
        Assert.AreEqual(7,f.Wire.Reads);
        f.Wire.Data=Current(f.Recipient,scope);
        Assert.IsNotNull(await f.Read());
        Assert.AreEqual(8,f.Wire.Reads);
    }

    [TestMethod]
    public async Task FutureObservationAndNegativeIssuerFlagsDoNotGrantConsent()
    {
        using var f=new Fixture();
        f.Wire.Data["VerifiedAt"]=Now.AddMinutes(1).ToString("O");
        var future=await f.Read();Assert.IsNotNull(future);Assert.AreEqual(Now.AddMinutes(1),future.VerifiedAt);
        Assert.AreEqual(InviteState.Unauthorized,f.State(future));
        f.Wire.Data=Current(f.Recipient);f.Wire.Data["AuthorizedToInvite"]=false;
        Assert.AreEqual(InviteState.Unauthorized,f.State(await f.Read()));
        f.Wire.Data=Current(f.Recipient);f.Wire.Data["ExplicitConsent"]=false;
        Assert.AreEqual(InviteState.Unauthorized,f.State(await f.Read()));
        Assert.AreEqual(3,f.Wire.Reads);
    }

    [TestMethod]
    public async Task AuthorizationAndServiceFailuresPropagateAndDoNotCache()
    {
        using var f=new Fixture();
        Assert.IsNotNull(await f.Read());
        foreach(HttpStatusCode status in new[]{HttpStatusCode.Forbidden,HttpStatusCode.TooManyRequests,HttpStatusCode.ServiceUnavailable})
        {
            f.Wire.Status=status;
            var error=await Assert.ThrowsAsync<RequestFailedException>(()=>f.Read());
            Assert.AreEqual((int)status,error.Status);
        }
        f.Wire.Status=HttpStatusCode.OK;f.Wire.LoseResponse=true;
        await Assert.ThrowsAsync<Exception>(()=>f.Read());
        f.Wire.LoseResponse=false;Assert.IsNotNull(await f.Read());
        Assert.AreEqual(6,f.Wire.Reads);
    }

    private sealed class CustomReader : IInvitationConsentReader
    {
        public Task<InvitationConsent?> ReadAsync(string environment,string producer,string recipient,string binding,CancellationToken token)
            =>throw new InvalidOperationException("Startup probe must never read consent.");
    }

    private static WebApplicationBuilder Worker(string? selection,bool enabled=true,string scope="TEST")
    {
        var b=WebApplication.CreateSlimBuilder();
        b.Configuration.AddInMemoryCollection(new Dictionary<string,string?> {
            ["Intelliman:Invitation:Enabled"]=enabled?"true":"false",
            ["Intelliman:Invitation:OwningAppName"]=NativeApp(scope),
            ["Intelliman:Storage:ApplicationState"]=$"https://fiction{scope.ToLowerInvariant()}.table.core.windows.net",
            ["Intelliman:Invitation:ConsentStore"]=selection,["Intelliman:Invitation:Producer"]=Producer,
            ["Intelliman:Invitation:PublisherApp"]="fixture-app",["Intelliman:Invitation:PublisherComponent"]="fixture-publisher",
            ["Intelliman:Invitation:Component"]="fictional-invitation-bus",["Intelliman:Invitation:CommitmentKeyVersion"]=Version,
            ["Intelliman:Invitation:Groups:fixture-group:Enabled"]="true",["Intelliman:Invitation:Groups:fixture-group:ExistingLinkDigest"]=Link,
            ["Intelliman:WhatsApp:AccountAlias"]="fixture-sender",["Intelliman:WhatsApp:CatalogAccountFingerprint"]=new string('a',64),
            ["Intelliman:Destinations:fixture-group:GroupId"]="100-10@g.us",
            ["WHATSAPP_SENDER_GUARD_KEY"]=new string('f',64),
            ["INTELLIMAN_INVITATION_COMMITMENT_KEY"]=Convert.ToBase64String(new byte[32]),
            ["AZURE_CLIENT_ID"]=Identity(scope).ToString("D")
        });
        return b;
    }

    private static string NativeApp(string scope)=>scope=="TEST"?"fictional-orchid":"fictional-maple";
    private static Guid Identity(string scope)=>Guid.Parse(scope=="TEST"?"10000000-0000-0000-0000-000000000001":"20000000-0000-0000-0000-000000000002");
    private static HostProfile Profile(DeploymentEnvironment env=DeploymentEnvironment.Test,HostRole role=HostRole.Dispatcher)
        =>HostProfile.Create(new IntellimanOptions{Environment=env,Role=role});

    private sealed class AuditWire(string scope,Guid commandId,string host) : HttpMessageHandler
    {
        internal int Reads;
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Assert.AreEqual(host,request.RequestUri!.Host);
            Assert.AreEqual(HttpMethod.Get,request.Method);
            Assert.AreEqual($"/InvitationAudits(PartitionKey='{scope}',RowKey='audit-{commandId:D}')",
                Uri.UnescapeDataString(request.RequestUri.AbsolutePath));
            Reads++;
            var response=new HttpResponseMessage(HttpStatusCode.NotFound){Content=new StringContent(
                "{\"odata.error\":{\"code\":\"ResourceNotFound\",\"message\":{\"lang\":\"en-US\",\"value\":\"fiction\"}}}",null,"application/json")};
            response.Headers.TryAddWithoutValidation("x-ms-error-code","ResourceNotFound");
            return Task.FromResult(response);
        }
    }

    [TestMethod]
    [DataRow("TEST","PROD")]
    [DataRow("PROD","TEST")]
    public async Task OptInTableStartupAndExistingCustomReaderAreSeparateAndNoNetwork(string scope,string foreign)
    {
        var profile=Profile(Enum.Parse<DeploymentEnvironment>(scope,true));
        var off=Worker("AzureTable",false,scope);
        Assert.IsFalse(InvitationWorkerRegistration.Register(off,profile));
        Assert.IsFalse(off.Services.Any(x=>x.ServiceType==typeof(IInvitationConsentReader)));
        var optional=Worker("AzureTable",scope:scope);
        var command=Command();string recipient=Recipient(command,scope);
        string binding=CatalogDispatchBindings.BindingDigest("fixture-sender","fixture-group","100-10@g.us",new string('a',64));
        string host=$"fiction{scope.ToLowerInvariant()}.table.core.windows.net";
        using var consentWire=new Wire(recipient,scope,binding,host);using var consentHttp=new HttpClient(consentWire,false);
        using var auditWire=new AuditWire(scope,command.CommandId,host);using var auditHttp=new HttpClient(auditWire,false);
        var constructed=new List<string>();
        TableClient Create(Uri endpoint,string name,Guid identity,TableClientOptions options)
        {
            Assert.AreEqual($"https://{host}/",endpoint.AbsoluteUri);Assert.AreEqual(Identity(scope),identity);
            Assert.AreEqual(0,options.Retry.MaxRetries);Assert.IsFalse(options.Diagnostics.IsLoggingEnabled);
            Assert.IsFalse(options.Diagnostics.IsLoggingContentEnabled);Assert.IsFalse(options.Diagnostics.IsDistributedTracingEnabled);
            Assert.IsTrue(name is "InvitationConsents" or "InvitationAudits");constructed.Add(name);
            options.Transport=new HttpClientTransport(name=="InvitationConsents"?consentHttp:auditHttp);
            return new TableClient(endpoint,name,new TableSharedKeyCredential("fiction",Convert.ToBase64String(new byte[32])),options);
        }
        Assert.IsTrue(InvitationWorkerRegistration.Register(optional,profile,()=>NativeApp(scope),Create));
        await using(var app=optional.Build())
        {
            var reader=app.Services.GetRequiredService<IInvitationConsentReader>();
            Assert.IsInstanceOfType<TableInvitationConsentReader>(reader);
            Assert.AreEqual(scope,(await reader.ReadAsync(scope,Producer,recipient,binding,default))!.Environment);
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>reader.ReadAsync(foreign,Producer,recipient,binding,default));
            var audit=app.Services.GetRequiredService<IInvitationAuditStore>();
            Assert.IsInstanceOfType<TableInvitationAuditStore>(audit);
            Assert.IsNull(await audit.ReadAsync(scope,command.CommandId,default));
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>audit.ReadAsync(foreign,command.CommandId,default));
            Assert.AreEqual(1,consentWire.Reads);Assert.AreEqual(1,auditWire.Reads);
        }
        CollectionAssert.AreEquivalent(new[]{"InvitationConsents","InvitationAudits"},constructed);
        var custom=Worker(null,scope:scope);var selected=new CustomReader();
        custom.Services.AddSingleton<IInvitationConsentReader>(selected);
        Assert.IsTrue(InvitationWorkerRegistration.Register(custom,profile,()=>NativeApp(scope),Create));
        await using(var app=custom.Build())
            Assert.AreSame(selected,app.Services.GetRequiredService<IInvitationConsentReader>());
        Assert.AreEqual(2,constructed.Count);
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public void MissingUnknownConflictingOrCrossRoleSelectionCannotEnable(string scope)
    {
        var profile=Profile(Enum.Parse<DeploymentEnvironment>(scope,true));
        bool Register(WebApplicationBuilder b)=>InvitationWorkerRegistration.Register(b,profile,()=>NativeApp(scope));
        foreach(string? store in new string?[]{null,"unknown","azuretable",""})
            Assert.ThrowsExactly<InvalidOperationException>(()=>Register(Worker(store,scope:scope)));
        var both=Worker("AzureTable",scope:scope);both.Services.AddSingleton<IInvitationConsentReader>(new CustomReader());
        Assert.ThrowsExactly<InvalidOperationException>(()=>Register(both));
        var duplicate=Worker(null,scope:scope);duplicate.Services.AddSingleton<IInvitationConsentReader>(new CustomReader());
        duplicate.Services.AddSingleton<IInvitationConsentReader>(new CustomReader());
        Assert.ThrowsExactly<InvalidOperationException>(()=>Register(duplicate));
        var nested=Worker("AzureTable",scope:scope);nested.Configuration["Intelliman:Invitation:ConsentStore:Other"]="x";
        Assert.ThrowsExactly<InvalidOperationException>(()=>Register(nested));
        Assert.ThrowsExactly<InvalidOperationException>(()=>InvitationWorkerRegistration.Register(Worker("AzureTable",scope:scope),Profile(DeploymentEnvironment.Local),()=>NativeApp(scope)));
        Assert.ThrowsExactly<InvalidOperationException>(()=>InvitationWorkerRegistration.Register(Worker("AzureTable",scope:scope),Profile(Enum.Parse<DeploymentEnvironment>(scope,true),HostRole.Edge),()=>NativeApp(scope)));
    }
}
#endif
