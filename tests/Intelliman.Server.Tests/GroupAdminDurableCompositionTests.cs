#if INTELLIMAN_WAHA_ADMIN
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Azure.Core.Pipeline;
using Azure.Core;
using Azure;
using Azure.Identity;
using Azure.Data.Tables;
using Intelliman.Contracts.Configuration;
using Intelliman.Core.Administration;
using Intelliman.Core.Hosting;
using Intelliman.Server.Administration;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Routing;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Tests;

// Real private endpoint, typed WAHA client, catalog proof, administration
// runtime and Azure Table SDK store. Both service transports are entirely
// fictional: the Table service persists its row to a test-only file to
// distinguish fresh DI hosts from in-memory application state.
[TestClass]
public sealed class GroupAdminDurableCompositionTests
{
    private const string OperatorKey = "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc";
    private const string Sender = "900@c.us";
    private static readonly string Fingerprint = Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(Sender)));
    private static readonly AdminActor Actor = new(Guid.Parse("10000000-0000-0000-0000-000000000001"),
        Guid.Parse("20000000-0000-0000-0000-000000000001"));
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);
    private enum Loss { None, ClaimCommitted, FinalCommitted, FinalBeforeCommit }

    private sealed class ManualClock : TimeProvider
    {
        internal DateTimeOffset Now = new(2026,12,25,0,0,0,TimeSpan.Zero);
        public override DateTimeOffset GetUtcNow() => Now;
    }

    // Opt-in native trial only: one exact nonce table within TEST, no user
    // supplied host, original table, credential chain, key, SAS or provider network.
    private sealed record NativeScope(string Table,Guid Client)
    {
        internal static NativeScope Parse(string? mode,string? nonce,string? account,string? table,string? client)
        {
            if(mode!="isolated-fictional-group-admin-once"||nonce is not {Length:16}||!nonce.All(char.IsAsciiHexDigitLower)
                ||account!="intellimanstdtest"||table!="im29admin"+nonce||!Guid.TryParseExact(client,"D",out var id)||id==Guid.Empty)
                throw new InvalidOperationException("Invalid isolated TEST trial scope.");
            return new(table,id);
        }
        internal TableClient Create(HttpPipelinePolicy? policy=null)
        {
            var options=new TableClientOptions{Retry={MaxRetries=0}};
            options.Diagnostics.IsLoggingContentEnabled=false;
            if(policy!=null)options.AddPolicy(policy,HttpPipelinePosition.PerCall);
            return new TableClient(new Uri("https://intellimanstdtest.table.core.windows.net"),Table,
                new ManagedIdentityCredential(ManagedIdentityId.FromUserAssignedClientId(Client.ToString("D"))),options);
        }
    }
    private static readonly AsyncLocal<NativeScope?> Native = new();

    // The real HTTP pipeline, not a simulated Table response. Only inject
    // caller response-loss and an independent real final-writer race.
    private sealed class NativeFaultPolicy(Fixture fixture):HttpPipelinePolicy
    {
        private AdminAudit? Before(HttpMessage message)
        {
            var method=message.Request.Method;
            if(method!=RequestMethod.Put)return null;
            var prior=fixture.Saved();Assert.IsNotNull(prior);
            if(prior.Phase==AdminAuditPhase.Submitting&&fixture.LossMode==Loss.FinalBeforeCommit)
            {fixture.LossMode=Loss.None;throw new IOException("fictional final request lost before service call");}
            if(prior.Phase==AdminAuditPhase.Submitting&&fixture.RaceFinalOnExpiry)
            {
                fixture.RaceFinalOnExpiry=false;
                var row=fixture.Physical!.GetEntity<TableEntity>("TEST",fixture.Id.ToString("D")).Value;
                var winner=GroupAdministration.Record(prior,prior.Version,
                    [new AdminProviderResult("902@lid","902@lid",AdminDecision.Accepted,200)],prior.SubmitUntil!.Value);
                row["AuditJson"]=JsonSerializer.Serialize(winner,Json);row["Version"]=winner.Version;
                fixture.Physical.UpdateEntity(row,row.ETag,TableUpdateMode.Replace);fixture.Replaces++;
            }
            return prior;
        }
        private void After(HttpMessage message,AdminAudit? prior)
        {
            if(message.Response.Status==412){fixture.Conflicts++;return;}
            if(message.Response.Status is <200 or >=300)return;
            if(message.Request.Method==RequestMethod.Post){fixture.Creates++;return;}
            if(message.Request.Method!=RequestMethod.Put)return;
            fixture.Replaces++;
            if((prior?.Phase==AdminAuditPhase.Planned&&fixture.LossMode==Loss.ClaimCommitted)
                ||(prior?.Phase==AdminAuditPhase.Submitting&&fixture.LossMode==Loss.FinalCommitted))
            {fixture.LossMode=Loss.None;throw new IOException("fictional caller lost actual committed response");}
        }
        public override void Process(HttpMessage message,ReadOnlyMemory<HttpPipelinePolicy> pipeline)
        {var prior=Before(message);ProcessNext(message,pipeline);After(message,prior);}
        public override async ValueTask ProcessAsync(HttpMessage message,ReadOnlyMemory<HttpPipelinePolicy> pipeline)
        {var prior=Before(message);await ProcessNextAsync(message,pipeline);After(message,prior);}
    }

    private sealed class Fixture : IDisposable
    {
        private readonly string directory = System.IO.Directory.CreateTempSubdirectory("im-admin-fixture-").FullName;
        internal TableClient? Physical { get; } = Native.Value?.Create();
        internal string Row => Path.Combine(directory, "one-fictional-row.json");
        internal Guid Id { get; } = Guid.NewGuid();
        internal readonly ManualClock Clock = new();
        internal Loss LossMode;
        internal bool LoseProvider, RevokeOnReserve, RaceFinalOnExpiry;
        internal int ProviderCalls, InventoryCalls, Creates, Replaces, Conflicts;
        internal string Command(string reason = "fictional reason") => JsonSerializer.Serialize(new {
            commandId = Id, operation = "remove", reason, participantIds = new[] {"901@lid", "902@lid", "903@lid", "999@lid"}
        });
        internal AdminAudit? Saved()
        {
            if(Physical is not null)
            {
                var result=Physical.GetEntityIfExists<TableEntity>("TEST",Id.ToString("D"));
                if(!result.HasValue)return null;
                var entity=result.Value!;Assert.AreNotEqual(default(ETag),entity.ETag);Assert.AreEqual(1,entity.GetInt32("Schema"));
                var audit=JsonSerializer.Deserialize<AdminAudit>(entity.GetString("AuditJson")!,Json)!;
                Assert.AreEqual(audit.Version,entity.GetInt64("Version"));return audit;
            }
            if (!File.Exists(Row)) return null;
            var row = JsonNode.Parse(File.ReadAllText(Row))!.AsObject();
            return JsonSerializer.Deserialize<AdminAudit>(row["AuditJson"]!.GetValue<string>(), Json);
        }
        internal ETag? PhysicalTag()=>Physical?.GetEntity<TableEntity>("TEST",Id.ToString("D")).Value.ETag;
        internal void Persist(JsonObject row)
        {
            var tmp = Row + ".new";
            File.WriteAllText(tmp, row.ToJsonString());
            File.Move(tmp, Row, overwrite: true);
        }
        public void Dispose() => System.IO.Directory.Delete(directory, recursive: true);
    }

    private sealed class TableWire(Fixture fixture) : HttpMessageHandler
    {
        private static HttpResponseMessage Error(HttpStatusCode status, string code)
        {
            var result = new HttpResponseMessage(status) {
                Content = new StringContent("{\"odata.error\":{\"code\":\"" + code
                    + "\",\"message\":{\"lang\":\"en-US\",\"value\":\"fictional transport\"}}}", null, "application/json")
            };
            result.Headers.TryAddWithoutValidation("x-ms-error-code", code);
            return result;
        }
        private static string Et(long v) => $"W/\"datetime'2026-12-25T00%3A00%3A{v:D2}.0000000Z'\"";

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Assert.AreEqual("fixture.table.invalid", request.RequestUri!.Host);
            string path = Uri.UnescapeDataString(request.RequestUri.AbsolutePath);
            var prior = fixture.Saved();
            if (request.Method == HttpMethod.Post)
            {
                Assert.AreEqual("/GroupAdminAudits", path);
                if (prior is not null) return Error(HttpStatusCode.Conflict, "EntityAlreadyExists");
                var row = JsonNode.Parse(await request.Content!.ReadAsStringAsync(token))!.AsObject();
                Assert.AreEqual("TEST", row["PartitionKey"]!.GetValue<string>());
                Assert.AreEqual(fixture.Id.ToString("D"), row["RowKey"]!.GetValue<string>());
                fixture.Persist(row);
                Assert.AreEqual(0L, fixture.Saved()!.Version);
                fixture.Creates++;
                return new(HttpStatusCode.NoContent);
            }
            Assert.AreEqual($"/GroupAdminAudits(PartitionKey='TEST',RowKey='{fixture.Id:D}')", path);
            if (request.Method == HttpMethod.Get)
            {
                if (prior is null) return Error(HttpStatusCode.NotFound, "ResourceNotFound");
                var row = JsonNode.Parse(File.ReadAllText(fixture.Row))!.AsObject();
                row["odata.etag"] = Et(prior.Version);
                row["Timestamp"] = "2026-12-25T00:00:00Z";
                row["Timestamp@odata.type"] = "Edm.DateTime";
                var result = new HttpResponseMessage(HttpStatusCode.OK) {
                    Content = new StringContent(row.ToJsonString(), null, "application/json")
                };
                result.Headers.TryAddWithoutValidation("ETag", Et(prior.Version));
                return result;
            }
            Assert.AreEqual(HttpMethod.Put, request.Method);
            if (prior is null) return Error(HttpStatusCode.NotFound, "ResourceNotFound");
            Assert.AreEqual(Et(prior.Version), request.Headers.GetValues("If-Match").Single());
            var replacement = JsonNode.Parse(await request.Content!.ReadAsStringAsync(token))!.AsObject();
            var audit = JsonSerializer.Deserialize<AdminAudit>(replacement["AuditJson"]!.GetValue<string>(), Json)!;
            Assert.AreEqual(prior.Version + 1, audit.Version);
            Assert.AreEqual(fixture.Id, audit.Command.CommandId);
            if (audit.Phase == AdminAuditPhase.Recorded && prior.Phase == AdminAuditPhase.Submitting
                && fixture.LossMode == Loss.FinalBeforeCommit)
            {
                fixture.LossMode = Loss.None;
                throw new IOException("fictional final write lost before commit");
            }
            // A delayed real-result finalizer wins immediately before this
            // expiry CAS at the service. Simulate one exact ETag conflict,
            // not an unconditional overwrite or second provider call.
            if (fixture.RaceFinalOnExpiry && prior.Phase == AdminAuditPhase.Submitting
                && audit.Phase == AdminAuditPhase.Recorded && audit.Targets[1].Decision == AdminDecision.Unknown)
            {
                fixture.RaceFinalOnExpiry=false;
                var winner=GroupAdministration.Record(prior,prior.Version,
                    [new AdminProviderResult("902@lid","902@lid",AdminDecision.Accepted,200)],prior.SubmitUntil!.Value);
                replacement["AuditJson"]=JsonSerializer.Serialize(winner,Json);
                fixture.Persist(replacement);
                fixture.Replaces++;
                return Error(HttpStatusCode.PreconditionFailed,"UpdateConditionNotSatisfied");
            }
            fixture.Persist(replacement);
            fixture.Replaces++;
            if ((audit.Phase == AdminAuditPhase.Submitting && fixture.LossMode == Loss.ClaimCommitted)
                || (audit.Phase == AdminAuditPhase.Recorded && prior.Phase == AdminAuditPhase.Submitting
                    && fixture.LossMode == Loss.FinalCommitted))
            {
                fixture.LossMode = Loss.None;
                throw new IOException("fictional durable commit response lost");
            }
            return new(HttpStatusCode.NoContent);
        }
    }

    private sealed class ProviderWire(Fixture fixture) : DelegatingHandler
    {
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage req, CancellationToken token)
        {
            string path = Uri.UnescapeDataString(req.RequestUri!.AbsolutePath);
            string data;
            if (path.EndsWith("/server/version", StringComparison.Ordinal))
                data = """{"version":"2026.11.1","engine":"NOWEB"}""";
            else if (path.EndsWith("/sessions/default", StringComparison.Ordinal))
                data = """{"name":"default","status":"WORKING"}""";
            else if (path.EndsWith("/participants/v2", StringComparison.Ordinal))
            {
                Assert.IsTrue(path.Contains("100-10@g.us", StringComparison.Ordinal));
                fixture.InventoryCalls++;
                data = fixture.RevokeOnReserve && fixture.InventoryCalls >= 2
                    ? """[{"id":"900@c.us","role":"participant"},{"id":"901@lid","role":"superadmin"},{"id":"902@lid","role":"participant"},{"id":"903@lid","role":"participant"}]"""
                    : """[{"id":"900@c.us","role":"admin"},{"id":"901@lid","role":"superadmin"},{"id":"902@lid","role":"participant"},{"id":"903@lid","role":"participant"}]""";
            }
            else if (path.EndsWith("/participants/join-requests", StringComparison.Ordinal))
                data = """[]""";
            else if (path.EndsWith("/participants/remove", StringComparison.Ordinal) && req.Method == HttpMethod.Post)
            {
                Assert.IsTrue(path.Contains("100-10@g.us", StringComparison.Ordinal));
                var persisted = fixture.Saved();
                Assert.IsNotNull(persisted);
                Assert.AreEqual(AdminAuditPhase.Submitting, persisted.Phase);
                Assert.AreEqual(1L, persisted.Version);
                Assert.AreEqual(Actor, persisted.Command.Actor);
                CollectionAssert.AreEqual(new[]{"902@lid","903@lid"}, persisted.Targets
                    .Where(x=>x.Decision==AdminDecision.Eligible).Select(x=>x.ParticipantId).ToArray());
                string body = await req.Content!.ReadAsStringAsync(token);
                StringAssert.Contains(body,"902@lid");StringAssert.Contains(body,"903@lid");
                Assert.DoesNotContain("901@lid",body);Assert.DoesNotContain("999@lid",body);
                fixture.ProviderCalls++;
                if (fixture.LoseProvider) throw new IOException("fictional provider outcome unavailable");
                data = """[{"jid":"902@lid","status":"200"}]""";
            }
            else throw new InvalidOperationException("Unexpected fictional provider request.");
            var response = new HttpResponseMessage(HttpStatusCode.OK){Content=new StringContent(data,null,"application/json")};
            response.Headers.Add("X-Intelliman-Guard","group-admin-v1");
            response.Headers.Add("X-Intelliman-Catalog-Account",Fingerprint);
            return response;
        }
    }

    private sealed class Host : IAsyncDisposable
    {
        private readonly WebApplication app;
        private readonly HttpClient http;
        private readonly RouteEndpoint commandEndpoint;
        private Host(WebApplication app, HttpClient http, RouteEndpoint commandEndpoint)
        { this.app=app; this.http=http; this.commandEndpoint=commandEndpoint; }

        internal static Host Create(Fixture fixture, AdminActor? actor=null, string groupAddress="100-10@g.us")
        {
            actor ??= Actor;
            var builder = WebApplication.CreateSlimBuilder();
            builder.Configuration.AddInMemoryCollection(new Dictionary<string,string?> {
                ["Intelliman:GroupAdministration:Enabled"]="true",
                ["WHATSAPP_SENDER_GUARD_KEY"]=new string('a',64),["WHATSAPP_SENDER_OPERATOR_KEY"]=OperatorKey,
                ["Intelliman:GroupAdministration:Operator:TenantId"]=actor.TenantId.ToString(),
                ["Intelliman:GroupAdministration:Operator:SubjectId"]=actor.SubjectId.ToString(),
                ["AZURE_CLIENT_ID"]="30000000-0000-0000-0000-000000000001",
                ["Intelliman:WhatsApp:AccountAlias"]="fixture-account",
                ["Intelliman:GroupAdministration:SenderId"]=Sender,
                ["Intelliman:WhatsApp:CatalogAccountFingerprint"]=Fingerprint,
                ["Intelliman:RoutingRevision"]="fixture-rev",
                ["Intelliman:Destinations:fixture-group:GroupId"]=groupAddress,
                ["Intelliman:GroupAdministration:Groups:fixture-group:OwnerAdminIds:0"]="900@c.us",
                ["Intelliman:GroupAdministration:Groups:fixture-group:OwnerAdminIds:1"]="901@lid",
                ["Intelliman:GroupAdministration:TableEndpoint"]="https://intellimanstdtest.table.core.windows.net/"
            });
            var profile = HostProfile.Create(new IntellimanOptions { Environment=DeploymentEnvironment.Test, Role=HostRole.Dispatcher });
            Assert.IsTrue(GroupAdminEndpoint.Register(builder,profile));
            // Keep the real typed client, existing proof delegating handler, role
            // registration and actual endpoint; terminal transports cannot network.
            builder.Services.AddHttpClient(typeof(IWahaGroupAdmin).FullName!)
                .AddHttpMessageHandler(()=>new ProviderWire(fixture));
            var http = new HttpClient(new TableWire(fixture));
            var options = new TableClientOptions{Transport=new HttpClientTransport(http),Retry={MaxRetries=0}};
            options.Diagnostics.IsLoggingContentEnabled=false;
            var client = new TableClient(new Uri("https://fixture.table.invalid"),"GroupAdminAudits",
                new TableSharedKeyCredential("fixture",Convert.ToBase64String(new byte[32])),options);
            if(Native.Value is { } native)client=native.Create(new NativeFaultPolicy(fixture));
            builder.Services.RemoveAll<TimeProvider>();
            builder.Services.AddSingleton<TimeProvider>(fixture.Clock);
            builder.Services.RemoveAll<IGroupAdminAuditStore>();
            builder.Services.AddSingleton<IGroupAdminAuditStore>(new TableGroupAdminAuditStore(client));
            var app=builder.Build();
            app.Services.GetRequiredService<GroupAdminEndpoint>().Map(app);
            var route=((IEndpointRouteBuilder)app).DataSources.SelectMany(x=>x.Endpoints).OfType<RouteEndpoint>()
                .Single(x=>x.RoutePattern.RawText=="/operator/group-administration/{group}/commands");
            return new(app,http,route);
        }

        internal async Task<(int Code,string Body)> CommandAsync(string body, string key=OperatorKey,string group="fixture-group")
        {
            await using var scope=app.Services.CreateAsyncScope();
            DefaultHttpContext ctx=new(){RequestServices=scope.ServiceProvider};
            ctx.Connection.RemoteIpAddress=IPAddress.Loopback;
            ctx.Request.Host=new HostString("localhost");
            ctx.Request.Method="POST";ctx.Request.ContentType="application/json";
            ctx.Request.Headers.Authorization="Bearer "+key;
            ctx.Request.Headers["X-Intelliman-Operation"]="group-administration";
            ctx.Request.RouteValues["group"]=group;
            var data=Encoding.UTF8.GetBytes(body);ctx.Request.ContentLength=data.Length;
            ctx.Request.Body=new MemoryStream(data);
            await using var response=new MemoryStream();ctx.Response.Body=response;
            await commandEndpoint.RequestDelegate!(ctx);
            return(ctx.Response.StatusCode,Encoding.UTF8.GetString(response.ToArray()));
        }

        internal async Task<AdminAudit?> ReadAsync(Guid id)
        {
            await using var scope=app.Services.CreateAsyncScope();
            return await scope.ServiceProvider.GetRequiredService<IGroupAdminAuditStore>().ReadAsync("TEST",id,default);
        }

        public async ValueTask DisposeAsync()
        { await app.DisposeAsync();http.Dispose(); }
    }

    [TestMethod]
    public async Task RealMappedRoleAndSdkPersistPartialOutcomeAcrossFreshHosts()
    {
        using var f=new Fixture();
        await using(var host=Host.Create(f))
        {
            Assert.AreEqual(404,(await host.CommandAsync(f.Command(),key:"not-the-owner")).Code);
            Assert.AreEqual(404,(await host.CommandAsync(f.Command(),group:"different")).Code);
            Assert.IsNull(f.Saved());Assert.AreEqual(0,f.InventoryCalls);
            Assert.AreEqual(200,(await host.CommandAsync(f.Command())).Code);
        }
        var saved=f.Saved();Assert.IsNotNull(saved);
        Assert.AreEqual(AdminAuditPhase.Recorded,saved.Phase);Assert.AreEqual(2L,saved.Version);
        Assert.AreEqual(Actor,saved.Command.Actor);Assert.AreEqual("fictional reason",saved.Command.Reason);
        CollectionAssert.AreEqual(new[]{AdminDecision.Protected,AdminDecision.Accepted,AdminDecision.Unknown,AdminDecision.AlreadyCompleted},
            saved.Targets.Select(x=>x.Decision).ToArray());
        int before=f.InventoryCalls;var physicalTag=f.PhysicalTag();
        f.Clock.Now=saved.SubmitUntil!.Value.AddMinutes(1);
        await using(var host=Host.Create(f,groupAddress:"100-11@g.us"))
            Assert.AreEqual(409,(await host.CommandAsync(f.Command())).Code);
        await using(var host=Host.Create(f))
        {
            var repeat=await host.CommandAsync(f.Command());Assert.AreEqual(200,repeat.Code);
            StringAssert.Contains(repeat.Body,"Accepted");StringAssert.Contains(repeat.Body,"Unknown");
            Assert.AreEqual(409,(await host.CommandAsync(f.Command("different-reason"))).Code);
            var audit=await host.ReadAsync(f.Id);Assert.IsNotNull(audit);
            Assert.AreEqual(saved.Fingerprint,audit.Fingerprint);Assert.AreEqual(saved.ScopeFingerprint,audit.ScopeFingerprint);
            Assert.AreEqual(saved.Version,audit.Version);
        }
        await using(var other=Host.Create(f,new AdminActor(Actor.TenantId,Guid.Parse("20000000-0000-0000-0000-000000000002"))))
            Assert.AreEqual(409,(await other.CommandAsync(f.Command())).Code);
        Assert.AreEqual(before,f.InventoryCalls);Assert.AreEqual(1,f.ProviderCalls);
        Assert.AreEqual(1,f.Creates);Assert.AreEqual(2,f.Replaces);
        Assert.AreEqual(physicalTag,f.PhysicalTag());
    }

    [TestMethod]
    public async Task RevokedPermissionBetweenPlanAndReservePersistsWithoutMutation()
    {
        using var f=new Fixture{RevokeOnReserve=true};
        await using(var host=Host.Create(f))
            Assert.AreEqual(200,(await host.CommandAsync(f.Command())).Code);
        var saved=f.Saved();Assert.IsNotNull(saved);Assert.AreEqual(AdminAuditPhase.Recorded,saved.Phase);
        CollectionAssert.AreEqual(new[]{AdminDecision.Protected,AdminDecision.PermissionDenied,AdminDecision.PermissionDenied,AdminDecision.AlreadyCompleted},
            saved.Targets.Select(x=>x.Decision).ToArray());
        await using(var host=Host.Create(f))
            Assert.AreEqual(200,(await host.CommandAsync(f.Command())).Code);
        Assert.AreEqual(2,f.InventoryCalls);Assert.AreEqual(0,f.ProviderCalls);Assert.AreEqual(1,f.Creates);Assert.AreEqual(1,f.Replaces);
    }

    [TestMethod]
    [DataRow(true)]
    [DataRow(false)]
    public async Task LostProviderOrCommittedFinalResponseDoesNotReplayAfterRestart(bool providerLoss)
    {
        using var f=new Fixture{LoseProvider=providerLoss,LossMode=providerLoss?Loss.None:Loss.FinalCommitted};
        await using(var host=Host.Create(f))
            Assert.AreEqual(providerLoss?200:503,(await host.CommandAsync(f.Command())).Code);
        var saved=f.Saved();Assert.IsNotNull(saved);Assert.AreEqual(AdminAuditPhase.Recorded,saved.Phase);
        Assert.AreEqual(providerLoss?AdminDecision.Unknown:AdminDecision.Accepted,saved.Targets[1].Decision);
        Assert.AreEqual(AdminDecision.Unknown,saved.Targets[2].Decision);
        int before=f.InventoryCalls;
        await using(var host=Host.Create(f))
        {
            Assert.AreEqual(200,(await host.CommandAsync(f.Command())).Code);
            Assert.AreEqual(2L,(await host.ReadAsync(f.Id))!.Version);
        }
        Assert.AreEqual(before,f.InventoryCalls);Assert.AreEqual(1,f.ProviderCalls);Assert.AreEqual(1,f.Creates);Assert.AreEqual(2,f.Replaces);
    }

    [TestMethod]
    [DataRow(true)]
    [DataRow(false)]
    public async Task UncertainDurableSubmittingCustodyDoesNotReplayAfterRestart(bool claimReplyLost)
    {
        using var f=new Fixture{LossMode=claimReplyLost?Loss.ClaimCommitted:Loss.FinalBeforeCommit};
        await using(var host=Host.Create(f))
            Assert.AreEqual(503,(await host.CommandAsync(f.Command())).Code);
        var saved=f.Saved();Assert.IsNotNull(saved);Assert.AreEqual(AdminAuditPhase.Submitting,saved.Phase);
        Assert.AreEqual(1L,saved.Version);
        int before=f.InventoryCalls;
        await using(var host=Host.Create(f))
        {
            var repeat=await host.CommandAsync(f.Command());Assert.AreEqual(200,repeat.Code);
            StringAssert.Contains(repeat.Body,"Submitting");Assert.DoesNotContain("Accepted",repeat.Body);
            Assert.AreEqual(1L,(await host.ReadAsync(f.Id))!.Version);
        }
        // The original 30-second submit window and 10-second result-write
        // budget are both retained. An expired original claim is not a replay.
        f.Clock.Now=saved.SubmitUntil!.Value.AddSeconds(10).AddTicks(-1);
        await using(var host=Host.Create(f))
        {
            Assert.AreEqual(200,(await host.CommandAsync(f.Command())).Code);
            Assert.AreEqual(AdminAuditPhase.Submitting,(await host.ReadAsync(f.Id))!.Phase);
        }
        f.Clock.Now=f.Clock.Now.AddTicks(1);
        int wrongScope;
        await using(var host=Host.Create(f,groupAddress:"100-11@g.us"))
            wrongScope=(await host.CommandAsync(f.Command())).Code;
        Assert.AreEqual(AdminAuditPhase.Submitting,f.Saved()!.Phase);
        await using(var host=Host.Create(f))
        {
            var recovered=await host.CommandAsync(f.Command());Assert.AreEqual(200,recovered.Code);
            StringAssert.Contains(recovered.Body,"Recorded");StringAssert.Contains(recovered.Body,"Unknown");
            var audit=await host.ReadAsync(f.Id);Assert.IsNotNull(audit);
            Assert.AreEqual(2L,audit.Version);
            CollectionAssert.AreEqual(new[]{AdminDecision.Protected,AdminDecision.Unknown,AdminDecision.Unknown,AdminDecision.AlreadyCompleted},
                audit.Targets.Select(x=>x.Decision).ToArray());
        }
        await using(var host=Host.Create(f))
            Assert.AreEqual(200,(await host.CommandAsync(f.Command())).Code);
        Assert.AreEqual(409,wrongScope);
        Assert.AreEqual(before,f.InventoryCalls);Assert.AreEqual(claimReplyLost?0:1,f.ProviderCalls);
        Assert.AreEqual(1,f.Creates);Assert.AreEqual(2,f.Replaces);
    }
    [TestMethod]
    public async Task KnownResultWinningExpiredClaimCasIsNeverOverwritten()
    {
        using var f=new Fixture{LossMode=Loss.FinalBeforeCommit};
        await using(var host=Host.Create(f))
            Assert.AreEqual(503,(await host.CommandAsync(f.Command())).Code);
        var saved=f.Saved();Assert.IsNotNull(saved);Assert.AreEqual(AdminAuditPhase.Submitting,saved.Phase);
        f.Clock.Now=saved.SubmitUntil!.Value+GroupAdministration.ResultRecordingBudget;
        f.RaceFinalOnExpiry=true;
        int before=f.InventoryCalls;
        await using(var host=Host.Create(f))
        {
            var receipt=await host.CommandAsync(f.Command());
            Assert.AreEqual(200,receipt.Code);StringAssert.Contains(receipt.Body,"Accepted");
            var audit=await host.ReadAsync(f.Id);Assert.IsNotNull(audit);
            Assert.AreEqual(AdminAuditPhase.Recorded,audit.Phase);
            Assert.AreEqual(AdminDecision.Accepted,audit.Targets[1].Decision);
            Assert.AreEqual(AdminDecision.Unknown,audit.Targets[2].Decision);
        }
        await using(var host=Host.Create(f))
            StringAssert.Contains((await host.CommandAsync(f.Command())).Body,"Accepted");
        Assert.AreEqual(before,f.InventoryCalls);Assert.AreEqual(1,f.ProviderCalls);
        Assert.AreEqual(1,f.Creates);Assert.AreEqual(2,f.Replaces);
        if(f.Physical!=null)Assert.AreEqual(1,f.Conflicts,"The actual Table service must reject stale If-Match.");
    }
#if INTELLIMAN_GROUP_ADMIN_AZURE_FIXTURE
    [TestMethod]
    public void NativeFixtureScopeRejectsOriginalTableAndForeignHost()
    {
        const string nonce="12345678abcdef90";const string client="10000000-0000-0000-0000-000000000001";
        Assert.AreEqual("im29admin"+nonce,NativeScope.Parse("isolated-fictional-group-admin-once",nonce,"intellimanstdtest","im29admin"+nonce,client).Table);
        Assert.ThrowsExactly<InvalidOperationException>(()=>NativeScope.Parse("isolated-fictional-group-admin-once",nonce,"intellimanstdtest","GroupAdminAudits",client));
        Assert.ThrowsExactly<InvalidOperationException>(()=>NativeScope.Parse("isolated-fictional-group-admin-once",nonce,"other","im29admin"+nonce,client));
    }

    [TestMethod,DoNotParallelize]
    public async Task ActualAzureFreshHostAuditAndNoSecondProviderInvocation()
    {
        var scope=NativeScope.Parse(Environment.GetEnvironmentVariable("INTELLIMAN_ADMIN_FIXTURE_MODE"),
            Environment.GetEnvironmentVariable("INTELLIMAN_ADMIN_FIXTURE_NONCE"),Environment.GetEnvironmentVariable("INTELLIMAN_ADMIN_FIXTURE_ACCOUNT"),
            Environment.GetEnvironmentVariable("INTELLIMAN_ADMIN_FIXTURE_TABLE"),Environment.GetEnvironmentVariable("INTELLIMAN_ADMIN_FIXTURE_IDENTITY"));
        var physical=scope.Create();
        await foreach(var row in physical.QueryAsync<TableEntity>(maxPerPage:1))Assert.Fail("Nonce audit table is not empty.");
        Native.Value=scope;
        try
        {
            await RealMappedRoleAndSdkPersistPartialOutcomeAcrossFreshHosts();
            await RevokedPermissionBetweenPlanAndReservePersistsWithoutMutation();
            await LostProviderOrCommittedFinalResponseDoesNotReplayAfterRestart(true);
            await LostProviderOrCommittedFinalResponseDoesNotReplayAfterRestart(false);
            await UncertainDurableSubmittingCustodyDoesNotReplayAfterRestart(true);
            await UncertainDurableSubmittingCustodyDoesNotReplayAfterRestart(false);
            await KnownResultWinningExpiredClaimCasIsNeverOverwritten();
        }
        finally {Native.Value=null;}
        int count=0;await foreach(var row in physical.QueryAsync<TableEntity>())
        {Assert.AreEqual("TEST",row.PartitionKey);Assert.AreNotEqual(default(ETag),row.ETag);Assert.AreEqual(1,row.GetInt32("Schema"));
            var audit=JsonSerializer.Deserialize<AdminAudit>(row.GetString("AuditJson")!,Json)!;
            Assert.AreEqual(AdminAuditPhase.Recorded,audit.Phase);Assert.AreEqual(audit.Version,row.GetInt64("Version"));count++;}
        Assert.AreEqual(7,count);Console.WriteLine("PASS native fictional group admin exact seven audits; fresh hosts, conditional ETag, partial/revoked/expiry, no second provider invocation.");
    }
#endif
}
#endif
