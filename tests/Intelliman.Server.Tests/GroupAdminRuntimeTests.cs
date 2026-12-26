#if INTELLIMAN_WAHA_ADMIN
using System.Collections.Immutable;
using System.Net;
using System.Text.Json;
using Intelliman.Core.Administration;
using Intelliman.Contracts.Configuration;
using Intelliman.Core.Hosting;
using Microsoft.Extensions.Configuration;
using Intelliman.Server.Administration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Routing;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Tests;
[TestClass]
public sealed class GroupAdminRuntimeTests
{
    private static readonly AdminActor Actor=new(Guid.Parse("10000000-0000-0000-0000-000000000001"),Guid.Parse("20000000-0000-0000-0000-000000000001"));
    private static readonly AdminScope Scope=new("TEST","rev-1","account","group","100-10@g.us","900@c.us",[Actor],["900@c.us","901@lid"]);
    private const string Fingerprint="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
    private sealed class Wire : DelegatingHandler
    {
        public int Mutations, Inventories;
        public bool RevokeSecond, WrongProof, LoseMutation;
        public string? OverrideFingerprint;
        public HttpStatusCode InventoryStatus=HttpStatusCode.OK;
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage req,CancellationToken token)
        {
            string path=Uri.UnescapeDataString(req.RequestUri!.AbsolutePath);
            string data;
            if(path.EndsWith("/server/version")) data="""{"version":"2026.11.1","engine":"NOWEB"}""";
            else if(path.EndsWith("/sessions/default")) data="""{"name":"default","status":"WORKING"}""";
            else if(path.EndsWith("/participants/v2"))
            {
                Inventories++;
                if(InventoryStatus!=HttpStatusCode.OK) return Task.FromResult(new HttpResponseMessage(InventoryStatus){Content=new StringContent("{}")});
                data=RevokeSecond&&Inventories>=2
                ? """[{"id":"900@c.us","role":"participant"},{"id":"901@lid","role":"admin"},{"id":"902@lid","role":"participant"}]"""
                : """[{"id":"900@c.us","role":"admin"},{"id":"901@lid","role":"superadmin"},{"id":"902@lid","role":"participant"},{"id":"903@lid","role":"participant"}]""";
            }
            else if(path.EndsWith("/participants/join-requests")) data="""[{"requesterId":"904@lid","timestamp":1}]""";
            else if(path.EndsWith("/participants/remove")&&req.Method==HttpMethod.Post)
            {
                Mutations++;
                if(LoseMutation) throw new IOException("fixture response lost");
                data="""[{"jid":"902@lid","status":"200"}]""";
            }
            else if(path.EndsWith("/participants/join-requests/approve")&&req.Method==HttpMethod.Post)
            {Mutations++; data="""[{"requesterId":"904@lid","success":true}]""";}
            else throw new InvalidOperationException("Unexpected fixture path.");
            var r=new HttpResponseMessage(HttpStatusCode.OK){Content=new StringContent(data,null,"application/json")};
            r.Headers.Add("X-Intelliman-Guard","group-admin-v1");r.Headers.Add("X-Intelliman-Catalog-Account",WrongProof?new string('b',64):OverrideFingerprint??Fingerprint);
            return Task.FromResult(r);
        }
    }
    private sealed class Store : IGroupAdminAuditStore
    {
        private AdminAudit? saved;
        public Task<AdminAudit?> ReadAsync(string env,Guid id,CancellationToken token)=>Task.FromResult(saved);
        public Task<bool> TryCreateAsync(AdminAudit record,CancellationToken token){if(saved!=null)return Task.FromResult(false);saved=record;return Task.FromResult(true);}
        public Task<bool> TryReplaceAsync(AdminAudit expected,AdminAudit replacement,CancellationToken token)
        {if(saved!=expected)return Task.FromResult(false);saved=replacement;return Task.FromResult(true);}
    }
    private static ServiceProvider Host(Wire wire)
    {
        IServiceCollection s=new ServiceCollection();s.AddWahaGroupAdmin("fixture-key");
        s.AddHttpClient(typeof(IWahaGroupAdmin).FullName!).AddHttpMessageHandler(()=>new AdminCatalogProof(Fingerprint)).AddHttpMessageHandler(()=>wire);
        return s.BuildServiceProvider();
    }
    private static AdminCommand Command(AdminOperation op,params string[] ids)=>new(Guid.NewGuid(),Scope.Environment,Scope.Revision,Scope.AccountAlias,Scope.GroupAlias,Actor,op,"fixture group administration",[ .. ids]);
    [TestMethod]
    public async Task MappedPrivateOperatorRouteBindsActorAndRejectsForeignGroupOrBody()
    {
        using var wire=new Wire();
        var builder=WebApplication.CreateSlimBuilder();
        const string key="fiction-owner-key-no-real-secret";
        builder.Services.AddWahaGroupAdmin("fixture-key");
        builder.Services.AddHttpClient(typeof(IWahaGroupAdmin).FullName!).AddHttpMessageHandler(()=>new AdminCatalogProof(Fingerprint)).AddHttpMessageHandler(()=>wire);
        builder.Services.AddSingleton<IGroupAdminAuditStore>(new Store());
        builder.Services.AddSingleton(TimeProvider.System);
        builder.Services.AddScoped<GroupAdminRuntime>();
        await using var app=builder.Build();
        new GroupAdminEndpoint(key,Actor,new Dictionary<string,AdminScope>{{Scope.GroupAlias,Scope}}).Map(app);
        var endpoint=((IEndpointRouteBuilder)app).DataSources.SelectMany(x=>x.Endpoints).OfType<RouteEndpoint>()
            .Single(x=>x.RoutePattern.RawText=="/operator/group-administration/{group}/commands");
        async Task<int> Invoke(string group,string auth,string body,bool loopback=true)
        {
            await using var scope=app.Services.CreateAsyncScope();
            DefaultHttpContext ctx=new(){RequestServices=scope.ServiceProvider};
            ctx.Connection.RemoteIpAddress=loopback?IPAddress.Loopback:IPAddress.Parse("192.0.2.1");
            ctx.Request.Host=new HostString("localhost");ctx.Request.Method="POST";ctx.Request.ContentType="application/json";
            ctx.Request.Headers.Authorization="Bearer "+auth;ctx.Request.Headers["X-Intelliman-Operation"]="group-administration";
            ctx.Request.RouteValues["group"]=group;
            var data=System.Text.Encoding.UTF8.GetBytes(body);
            ctx.Request.ContentLength=data.Length;ctx.Request.Body=new MemoryStream(data);ctx.Response.Body=new MemoryStream();
            await endpoint.RequestDelegate!(ctx);return ctx.Response.StatusCode;
        }
        var body=JsonSerializer.Serialize(new{commandId=Guid.NewGuid(),operation="remove",reason="fiction",participantIds=new[]{"902@lid"}});
        Assert.AreEqual(404,await Invoke("group","wrong",body));
        Assert.AreEqual(404,await Invoke("other",key,body));
        Assert.AreEqual(404,await Invoke("group",key,body,false));
        Assert.AreEqual(400,await Invoke("group",key,body[..^1]+",\"actor\":\"spoof\"}"));
        Assert.AreEqual(0,wire.Mutations);
        Assert.AreEqual(200,await Invoke("group",key,body));
        Assert.AreEqual(200,await Invoke("group",key,body));
        Assert.AreEqual(1,wire.Mutations);
    }
    [TestMethod]
    public async Task PrivateProviderReadsAndConditionalAuditedPartialRemoval()
    {
        using var wire=new Wire(); await using var host=Host(wire); var store=new Store();
        var admin=host.GetRequiredService<IWahaGroupAdmin>();
        Assert.IsFalse(admin is IWahaSender); Assert.IsFalse(admin is IWahaSession);
        var runtime=new GroupAdminRuntime(admin,store,TimeProvider.System);
        var snapshot=await runtime.QueryAsync(Scope,Actor,AdminOperation.ReadMembers,default);
        Assert.AreEqual(2,snapshot.Policy.VerifiedOwnerAdmins);
        var command=Command(AdminOperation.Remove,"901@lid","902@lid","903@lid","999@lid");
        var receipt=await runtime.ExecuteAsync(Scope,Actor,command,default);
        CollectionAssert.AreEqual(new[]{AdminDecision.Protected,AdminDecision.Accepted,AdminDecision.Unknown,AdminDecision.AlreadyCompleted},receipt.Targets.Select(t=>t.Decision).ToArray());
        Assert.AreEqual(receipt,await new GroupAdminRuntime(admin,store,TimeProvider.System).ExecuteAsync(Scope,Actor,command,default));
        Assert.AreEqual(1,wire.Mutations);
    }
    [TestMethod]
    public async Task ApproveExactPendingAndNoUnknownReplay()
    {
        using var wire=new Wire();await using var host=Host(wire);
        var store=new Store();var admin=host.GetRequiredService<IWahaGroupAdmin>();
        var runtime=new GroupAdminRuntime(admin,store,TimeProvider.System);
        var command=Command(AdminOperation.Approve,"904@lid","902@lid","999@lid");
        var result=await runtime.ExecuteAsync(Scope,Actor,command,default);
        CollectionAssert.AreEqual(new[]{AdminDecision.Accepted,AdminDecision.AlreadyCompleted,AdminDecision.NotPending},result.Targets.Select(x=>x.Decision).ToArray());
        Assert.AreEqual(1,wire.Mutations);
    }
    [TestMethod]
    public async Task ChangedPermissionAndWrongActorOrCatalogProofDenyWithoutMutation()
    {
        using var wire=new Wire{RevokeSecond=true};await using var host=Host(wire);
        var runtime=new GroupAdminRuntime(host.GetRequiredService<IWahaGroupAdmin>(),new Store(),TimeProvider.System);
        var receipt=await runtime.ExecuteAsync(Scope,Actor,Command(AdminOperation.Remove,"902@lid"),default);
        Assert.AreEqual(AdminDecision.PermissionDenied,receipt.Targets.Single().Decision);
        Assert.AreEqual(0,wire.Mutations);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>runtime.QueryAsync(Scope,new(Guid.NewGuid(),Guid.NewGuid()),AdminOperation.ReadMembers,default));
        wire.WrongProof=true;
        await Assert.ThrowsExactlyAsync<WahaException>(()=>runtime.QueryAsync(Scope,Actor,AdminOperation.ReadMembers,default));
        Assert.AreEqual(0,wire.Mutations);
    }
    [TestMethod]
    public async Task LostProviderResponseIsUnknownAndDuplicateNeverRepeats()
    {
        using var wire=new Wire{LoseMutation=true};await using var host=Host(wire);
        var admin=host.GetRequiredService<IWahaGroupAdmin>(); var store=new Store();var cmd=Command(AdminOperation.Remove,"902@lid");
        var result=await new GroupAdminRuntime(admin,store,TimeProvider.System).ExecuteAsync(Scope,Actor,cmd,default);
        Assert.AreEqual(AdminDecision.Unknown,result.Targets.Single().Decision);
        Assert.AreEqual(result,await new GroupAdminRuntime(admin,store,TimeProvider.System).ExecuteAsync(Scope,Actor,cmd,default));
        Assert.AreEqual(1,wire.Mutations);
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task RegisteredPrivateInventoryAndCommandsUseOwnedScopeAndPersistOutcome(string environment)
    {
        var settings = AdminSettings(environment);
        var builder = WebApplication.CreateSlimBuilder();
        builder.Configuration.AddInMemoryCollection(settings);
        var profile = HostProfile.Create(new IntellimanOptions { Environment=Enum.Parse<DeploymentEnvironment>(environment,true),Role=HostRole.Dispatcher });
        Assert.IsTrue(GroupAdminEndpoint.Register(builder,profile,()=>FixtureOwningApp(environment)));
        using var wire=new Wire();
        // Use the real registration's typed client and proof; replace its transport
        // and table audit only, never contact the configured fictional account.
        wire.OverrideFingerprint=settings["Intelliman:WhatsApp:CatalogAccountFingerprint"];
        builder.Services.AddHttpClient(typeof(IWahaGroupAdmin).FullName!).AddHttpMessageHandler(()=>wire);
        var audits=new Store();
        builder.Services.AddSingleton<IGroupAdminAuditStore>(audits);
        await using var app=builder.Build();
        var admin=app.Services.GetRequiredService<GroupAdminEndpoint>();
        Assert.IsTrue(admin.IsConfigured);
        admin.Map(app);
        var routes=((IEndpointRouteBuilder)app).DataSources.SelectMany(s=>s.Endpoints).OfType<RouteEndpoint>().ToArray();

        async Task<(int Code,string Body)> Invoke(string path,string group="group",string? json=null,
            string host="localhost",string? forwarded=null,string? marker="group-administration",string contentType="application/json")
        {
            await using var scope=app.Services.CreateAsyncScope();
            DefaultHttpContext ctx=new(){RequestServices=scope.ServiceProvider};
            ctx.Connection.RemoteIpAddress=IPAddress.Loopback;ctx.Request.Host=new HostString(host);
            ctx.Request.Method=json==null?"GET":"POST";
            ctx.Request.Headers.Authorization="Bearer "+settings["WHATSAPP_SENDER_OPERATOR_KEY"];
            if(forwarded!=null)ctx.Request.Headers["X-Forwarded-Host"]=forwarded;
            if(marker!=null)ctx.Request.Headers["X-Intelliman-Operation"]=marker;
            ctx.Request.RouteValues["group"]=group;
            if(json!=null){var bytes=System.Text.Encoding.UTF8.GetBytes(json);ctx.Request.Body=new MemoryStream(bytes);ctx.Request.ContentLength=bytes.Length;ctx.Request.ContentType=contentType;}
            using var response=new MemoryStream();ctx.Response.Body=response;
            await routes.Single(r=>r.RoutePattern.RawText=="/operator/group-administration"+path).RequestDelegate!(ctx);
            return(ctx.Response.StatusCode,System.Text.Encoding.UTF8.GetString(response.ToArray()));
        }

        var list=await Invoke("/groups");
        Assert.AreEqual(200,list.Code);StringAssert.Contains(list.Body,"group");Assert.DoesNotContain("100-10@g.us",list.Body);
        Assert.AreEqual(404,(await Invoke("/groups",host:"example.invalid")).Code);
        Assert.AreEqual(404,(await Invoke("/{group}/members",forwarded:"localhost")).Code);
        Assert.AreEqual(404,(await Invoke("/{group}/pending",group:"unselected")).Code);
        Assert.AreEqual(0,wire.Inventories);
        var members=await Invoke("/{group}/members");
        Assert.AreEqual(200,members.Code);StringAssert.Contains(members.Body,"902@lid");Assert.DoesNotContain("904@lid",members.Body);
        var pending=await Invoke("/{group}/pending");
        Assert.AreEqual(200,pending.Code);StringAssert.Contains(pending.Body,"904@lid");Assert.DoesNotContain("902@lid",pending.Body);

        var id=Guid.NewGuid();
        var body=JsonSerializer.Serialize(new{commandId=id,operation="approve",reason="fixture",participantIds=new[]{"904@lid"}});
        Assert.AreEqual(400,(await Invoke("/{group}/commands",json:body,marker:null)).Code);
        Assert.AreEqual(400,(await Invoke("/{group}/commands",json:body,contentType:"text/plain")).Code);
        Assert.AreEqual(400,(await Invoke("/{group}/commands",json:new string(' ',8193))).Code);
        Assert.AreEqual(400,(await Invoke("/{group}/commands",json:body.Replace("approve","invite"))).Code);
        Assert.AreEqual(400,(await Invoke("/{group}/commands",json:body[..^1]+",\"operation\":\"remove\"}")).Code);
        Assert.AreEqual(0,wire.Mutations);
        var accepted=await Invoke("/{group}/commands",json:body);
        Assert.AreEqual(200,accepted.Code);StringAssert.Contains(accepted.Body,"Accepted");
        var stored=await audits.ReadAsync(environment,id,default);
        Assert.IsNotNull(stored);Assert.AreEqual(Actor,stored.Command.Actor);Assert.AreEqual(AdminAuditPhase.Recorded,stored.Phase);
        Assert.AreEqual(environment,stored.Command.Environment);Assert.AreEqual("rev-1",stored.Command.Revision);Assert.AreEqual("account",stored.Command.AccountAlias);
        Assert.AreEqual(409,(await Invoke("/{group}/commands",json:body.Replace("fixture","different"))).Code);
        Assert.AreEqual(1,wire.Mutations);

        wire.RevokeSecond=true;
        Assert.AreEqual(403,(await Invoke("/{group}/members")).Code);
        wire.RevokeSecond=false;wire.InventoryStatus=HttpStatusCode.Forbidden;
        Assert.AreEqual(403,(await Invoke("/{group}/pending")).Code);
        wire.InventoryStatus=HttpStatusCode.ServiceUnavailable;
        Assert.AreEqual(503,(await Invoke("/{group}/members")).Code);
        wire.InventoryStatus=HttpStatusCode.OK;wire.WrongProof=true;
        Assert.AreEqual(503,(await Invoke("/{group}/members")).Code);
        Assert.AreEqual(1,wire.Mutations);
    }

    private static string FixtureOwningApp(string environment) => environment=="TEST" ? "alpha-owned-fixture" : "beta-owned-fiction";
    private static Dictionary<string,string?> AdminSettings(string environment="TEST")=>new()
    {
        ["Intelliman:GroupAdministration:Enabled"]="true",
        ["Intelliman:GroupAdministration:OwningAppName"]=FixtureOwningApp(environment),
        ["WHATSAPP_SENDER_GUARD_KEY"]=new string('a',64),
        ["WHATSAPP_SENDER_OPERATOR_KEY"]=new string('c',64),
        ["Intelliman:GroupAdministration:Operator:TenantId"]=Actor.TenantId.ToString(),
        ["Intelliman:GroupAdministration:Operator:SubjectId"]=Actor.SubjectId.ToString(),
        ["AZURE_CLIENT_ID"]="30000000-0000-0000-0000-000000000001",
        ["Intelliman:WhatsApp:AccountAlias"]="account",
        ["Intelliman:GroupAdministration:SenderId"]="900@c.us",
        ["Intelliman:WhatsApp:CatalogAccountFingerprint"]=Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(System.Text.Encoding.UTF8.GetBytes("900@c.us"))),
        ["Intelliman:RoutingRevision"]="rev-1",
        ["Intelliman:Destinations:group:GroupId"]="100-10@g.us",
        ["Intelliman:GroupAdministration:Groups:group:OwnerAdminIds:0"]="900@c.us",
        ["Intelliman:GroupAdministration:Groups:group:OwnerAdminIds:1"]="901@lid",
        ["Intelliman:Storage:ApplicationState"]=$"https://fictionalcontract{environment.ToLowerInvariant()}.table.core.windows.net/"
    };

    [TestMethod]
    public void GroupAdminRequiresIndependentRoleAndVerifiedBindingAndExplicitOwners()
    {
        var test=HostProfile.Create(new IntellimanOptions{Environment=DeploymentEnvironment.Test,Role=HostRole.Dispatcher});
        var prod=HostProfile.Create(new IntellimanOptions{Environment=DeploymentEnvironment.Prod,Role=HostRole.Dispatcher});
        var edge=HostProfile.Create(new IntellimanOptions{Environment=DeploymentEnvironment.Test,Role=HostRole.Edge});
        var local=HostProfile.Create(new IntellimanOptions{Environment=DeploymentEnvironment.Local,Role=HostRole.Dispatcher});
        var disabled=WebApplication.CreateSlimBuilder();
        Assert.IsFalse(GroupAdminEndpoint.Register(disabled,test));
        foreach(var profile in new[]{edge,local})
        {
            var b=WebApplication.CreateSlimBuilder();b.Configuration.AddInMemoryCollection(AdminSettings());
            Assert.ThrowsExactly<InvalidOperationException>(()=>GroupAdminEndpoint.Register(b,profile,()=>FixtureOwningApp("TEST")));
        }
        foreach(var (profile,env,wrong) in new[]{(test,"TEST","PROD"),(prod,"PROD","TEST")})
        {
            var config=AdminSettings(env);
            config["CONTAINER_APP_NAME"]=FixtureOwningApp(env); // merged configuration must not impersonate process metadata.
            var b=WebApplication.CreateSlimBuilder();b.Configuration.AddInMemoryCollection(config);
            Assert.ThrowsExactly<InvalidOperationException>(()=>GroupAdminEndpoint.Register(b,profile,()=>FixtureOwningApp(wrong)));
            Assert.ThrowsExactly<InvalidOperationException>(()=>GroupAdminEndpoint.Register(b,profile,()=>null));
            Assert.IsTrue(GroupAdminEndpoint.Register(b,profile,()=>FixtureOwningApp(env)));
        }
        foreach(var profile in new[]{test,prod})
        {
            var env=profile.Environment.ToString().ToUpperInvariant();
            foreach(bool both in new[]{false,true})
            {
                var config=AdminSettings(env);
                config["Intelliman:GroupAdministration:TableEndpoint"]=config["Intelliman:Storage:ApplicationState"];
                if(!both) config.Remove("Intelliman:Storage:ApplicationState");
                var b=WebApplication.CreateSlimBuilder(); b.Configuration.AddInMemoryCollection(config);
                Assert.IsTrue(GroupAdminEndpoint.Register(b,profile,()=>FixtureOwningApp(env)));
            }
        }
        foreach(var (key,value) in new (string,string?)[]
        {
            ("Intelliman:Dispatch:Enabled","true"),("Intelliman:Relay:Enabled","true"),
            ("Intelliman:WhatsAppOnboarding:Enabled","true"),("Intelliman:Preprocessing:Enabled","true"),
            ("WHATSAPP_SENDER_OPERATOR_KEY",new string('a',64)),
            ("Intelliman:GroupAdministration:Operator:SubjectId",Guid.Empty.ToString()),
            ("AZURE_CLIENT_ID","not-a-guid"),("Intelliman:WhatsApp:CatalogAccountFingerprint",new string('b',64)),
            ("Intelliman:Destinations:group:GroupId",null),
            ("Intelliman:GroupAdministration:Groups:group:OwnerAdminIds:1","900@s.whatsapp.net"),
            ("Intelliman:Storage:ApplicationState","https://other.invalid/"),
            ("Intelliman:Storage:ApplicationState","https://fictionalcontracttest.table.core.windows.net:444/"),
            ("Intelliman:Storage:ApplicationState","https://fictionalcontracttest.table.core.windows.net/#unexpected"),
            ("Intelliman:Storage:ApplicationState",null),
            ("Intelliman:GroupAdministration:TableEndpoint","https://fictionalcontractother.table.core.windows.net/"),
            ("Intelliman:GroupAdministration:TableEndpoint","https://other.invalid/"),
            ("Intelliman:Watchers:WhatsApp:Enabled","true"),("Intelliman:Relay:DurableDispatch:Enabled","true"),
            ("Intelliman:Invitation:Enabled","true"),("Intelliman:Relay:SessionNotices:Enabled","true"),
            ("Intelliman:Relay:HistoryRecovery:Enabled","true"),("Intelliman:Relay:PublicationOutbox:Enabled","true"),
            ("Intelliman:Relay:PreprocessSource:Enabled","true"),("Intelliman:Relay:PreprocessorDispatch:Enabled","true"),
            ("Intelliman:WhatsApp:LegacyCatalog:Enabled","true"),("Intelliman:Relay:DurableDispatch:RepairExecution:Enabled","true"),
            ("Intelliman:GroupAdministration:OwningAppName",null),
            ("Intelliman:GroupAdministration:OwningAppName","not-the-owning-app"),
            ("Intelliman:GroupAdministration:OwningAppName","invalid--app")
        })
        {
            var config=AdminSettings();config[key]=value;var b=WebApplication.CreateSlimBuilder();b.Configuration.AddInMemoryCollection(config);
            Assert.ThrowsExactly<InvalidOperationException>(()=>GroupAdminEndpoint.Register(b,test,()=>FixtureOwningApp("TEST")),key);
        }
    }
}
#endif
