#if INTELLIMAN_WAHA_ADMIN
using System.Collections.Immutable;
using System.Net;
using System.Text.Json;
using Intelliman.Core.Administration;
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
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage req,CancellationToken token)
        {
            string path=Uri.UnescapeDataString(req.RequestUri!.AbsolutePath);
            string data;
            if(path.EndsWith("/server/version")) data="""{"version":"2026.11.1","engine":"NOWEB"}""";
            else if(path.EndsWith("/sessions/default")) data="""{"name":"default","status":"WORKING"}""";
            else if(path.EndsWith("/participants/v2"))
            {
                Inventories++;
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
            r.Headers.Add("X-Intelliman-Guard","group-admin-v1");r.Headers.Add("X-Intelliman-Catalog-Account",WrongProof?new string('b',64):Fingerprint);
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
}
#endif
