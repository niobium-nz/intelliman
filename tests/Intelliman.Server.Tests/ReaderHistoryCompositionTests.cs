#if INTELLIMAN_WAHA_HISTORY
using System.Net;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Configuration;
using Intelliman.Server.Direct;
using Intelliman.Core.Direct;
using Microsoft.AspNetCore.Hosting;
using Microsoft.Extensions.DependencyInjection;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Tests;

public sealed partial class ReaderCaptureTests
{
    [TestMethod]
    public void WhatsAppHistoryCommandOnlyParsesExplicitHostedScopeAndBoundedWindow()
    {
        string[] Args(string scope,string through="2025-01-02T00:00:00Z") =>
            [WhatsAppHistoryCommand.Command,scope,"group","2025-01-01T00:00:00Z",through,"1","25","60"];
        Assert.AreEqual(DeploymentEnvironment.Test,WhatsAppHistoryCommand.Parse(Args("TEST"))!.Scope);
        Assert.AreEqual(DeploymentEnvironment.Prod,WhatsAppHistoryCommand.Parse(Args("PROD"))!.Scope);
        foreach(string scope in new[]{"LOCAL","prod","0","unknown"})
            Assert.IsNull(WhatsAppHistoryCommand.Parse(Args(scope)));
        Assert.IsNull(WhatsAppHistoryCommand.Parse(Args("PROD","2025-01-03T00:00:00Z")));
    }

    private sealed class RetainedFixture(DateTimeOffset at):IWahaRetainedReaderHistory
    {
        internal int Calls;
        public Task<WahaRetainedPage> ReadInboundAsync(string group,string accountFingerprint,DateTimeOffset fromInclusive,
            DateTimeOffset throughExclusive,int offset,int limit,CancellationToken token=default)
        {
            Calls++;Assert.AreEqual("111@g.us",group);Assert.AreEqual(new string('a',64),accountFingerprint);
            return Task.FromResult(new WahaRetainedPage(offset,limit,[
                new("opaque-text",at,"text 🌿",WahaRetainedKind.Text),
                new("retained-new",at,"fiction recovered",WahaRetainedKind.Text),
                new("retained-photo",at,null,WahaRetainedKind.MediaUnavailable)]));
        }
    }
    private sealed class CoverageFixture:IHistoryCoverageStore
    {
        internal SourceHistoryWatermark? Watermark;
        internal SourceHistoryCoverage? Attempt;
        public Task<SourceHistoryWatermark?> ReadWatermarkAsync(string source,CancellationToken token)=>Task.FromResult(Watermark);
        public Task<bool> TryCreateWatermarkAsync(SourceHistoryWatermark value,CancellationToken token)
        {if(Watermark!=null)return Task.FromResult(false);Watermark=value with{ETag="watermark"};return Task.FromResult(true);}
        public Task<bool> TryAdvanceWatermarkAsync(SourceHistoryWatermark expected,SourceHistoryWatermark next,CancellationToken token)
            =>throw new InvalidOperationException("Unverified history must not advance.");
        public Task<SourceHistoryCoverage?> ReadCoverageAsync(string source,string attempt,CancellationToken token)
            =>Task.FromResult(Attempt?.Attempt==attempt?Attempt:null);
        public Task<bool> TryCreateCoverageAsync(SourceHistoryCoverage evidence,CancellationToken token)
        {Attempt=evidence with{ETag="attempt"};return Task.FromResult(true);}
    }
    [TestMethod]
    [DataRow(DeploymentEnvironment.Test,DeploymentEnvironment.Prod)]
    [DataRow(DeploymentEnvironment.Prod,DeploymentEnvironment.Test)]
    public async Task ExplicitRetainedRecoveryUsesSameLiveDurableSourceIdentityAndKeepsPhotosUnresolved(DeploymentEnvironment stage,DeploymentEnvironment foreign)
    {
        var settings=Settings();
        string account=$"example{stage.ToString().ToLowerInvariant()}";
        settings["Intelliman:Environment"]=stage.ToString();
        settings["Intelliman:Storage:Media"]=$"https://{account}.blob.core.windows.net";
        settings["Intelliman:Storage:ApplicationState"]=$"https://{account}.table.core.windows.net";
        var durable=new SourceOutboxFixture();
        var start=durable.Clock.Now.AddHours(-1);
        var at=start.AddMinutes(1);
        settings["Intelliman:Relay:PublicationOutbox:Enabled"]="true";
        settings["Intelliman:Relay:HistoryRecovery:WhatsAppEnabled"]="true";
        settings[Watch+"Runtime:AccountFingerprint"]=new string('a',64);
        settings[Watch+"Sources:group:HistoryRecovery:Enabled"]="true";
        settings[Watch+"Sources:group:WatchStartUtc"]=start.ToString("O");
        using var live=new LocalReader();using var tables=new DirectHostTests.TableTransport(account);
        var sink=new Sink();var retained=new RetainedFixture(at);var coverage=new CoverageFixture();
        await using var root=new ScaffoldServerFactory("Staging",settings);
        await using var app=Start(root,live,tables,new MemoryFiles(),sink).WithWebHostBuilder(b=>b.ConfigureServices(services=>
        {
            durable.Register(services);services.AddSingleton<IHistoryCoverageStore>(coverage);
            services.AddSingleton<IWahaRetainedReaderHistory>(retained);
        }));
        using var client=app.CreateClient();
        Assert.AreEqual(0,retained.Calls); // registration does not read history.
        using var evt=Event(timestamp:(int)at.ToUnixTimeSeconds());
        Assert.AreEqual(HttpStatusCode.NoContent,(await client.SendAsync(evt)).StatusCode);
        Assert.HasCount(1,sink.Messages);
        var command=new WhatsAppHistoryCommand(stage,"group",start,durable.Clock.Now,1,25,60);
        string lease=Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N"));
        using var output=new StringWriter();
        try
        {
            Assert.AreEqual(2,await (command with{Scope=foreign}).RunAsync(app.Services,output,lease,default));
            Assert.AreEqual(0,retained.Calls);Assert.IsNull(coverage.Watermark);
            using (var held=File.Open(lease,FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None))
                Assert.AreEqual(2,await command.RunAsync(app.Services,output,lease,default));
            Assert.AreEqual(0,retained.Calls);
            Assert.AreEqual(4,await command.RunAsync(app.Services,output,lease,default));
        }
        finally {File.Delete(lease);}
        Assert.AreEqual(1,retained.Calls);Assert.AreEqual(1,coverage.Attempt!.AlreadyKnown);Assert.AreEqual(1,coverage.Attempt.Captured);
        Assert.AreEqual(1,coverage.Attempt.UnresolvedItems);
        Assert.DoesNotContain("fiction recovered",output.ToString());
        var source=new SourceIdentity(SourceKind.WhatsApp,"group");
        Assert.HasCount(1,sink.Messages); // history creates durable original, no immediate queue send.
        var key=SourceObservation.Identity(source,"retained-new");
        Assert.AreEqual(PublicationIntent.Ready,durable.Rows[key].Intent.State);
        Assert.IsFalse(durable.Rows.ContainsKey(SourceObservation.Identity(source,"retained-photo")));
        Assert.AreEqual(start,coverage.Watermark!.CoveredThroughUtc);
    }

    private sealed class RawRetainedWire(DateTimeOffset at):DelegatingHandler
    {
        internal bool Working,WrongIdentity;
        internal List<string> Calls=[];
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Assert.AreEqual(HttpMethod.Get,request.Method);Assert.AreEqual("http://127.0.0.1:3000",request.RequestUri!.GetLeftPart(UriPartial.Authority));
            Assert.AreEqual(Api,request.Headers.GetValues("X-Api-Key").Single());
            string path=Uri.UnescapeDataString(request.RequestUri.PathAndQuery);Calls.Add(path);
            HttpContent body;
            if(path=="/api/server/version")body=JsonContent.Create(new{version="2026.11.1",engine="NOWEB"});
            else if(path=="/api/sessions/default")body=JsonContent.Create(new{name="default",status=Working?"WORKING":"STOPPED"});
            else if(path=="/api/sessions/default/me")body=JsonContent.Create(new{id=WrongIdentity?"333@c.us":"222@s.whatsapp.net"});
            else
            {
                StringAssert.StartsWith(path,"/api/default/chats/111@g.us/messages?limit=25&offset=0");
                StringAssert.Contains(path,"filter.fromMe=false");
                StringAssert.Contains(path,"merge=false&downloadMedia=false");
                body=JsonContent.Create(new[]{new{id="false_111@g.us_original_222@c.us",from="111@g.us",fromMe=false,
                    timestamp=at.ToUnixTimeSeconds(),body="fiction only",hasMedia=false,isGroupStatus=false,
                    _data=new{key=new{id="original",remoteJid="111@g.us",fromMe=false,participant="222@s.whatsapp.net"},
                    message=new{conversation="fiction only"}}}});
            }
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK){Content=body});
        }
    }
    [TestMethod]
    [DataRow(DeploymentEnvironment.Test,DeploymentEnvironment.Prod)]
    [DataRow(DeploymentEnvironment.Prod,DeploymentEnvironment.Test)]
    public async Task PrivateReaderCommandProvesWorkingSavedAccountBeforeAnyRetainedGroupRead(DeploymentEnvironment stage,DeploymentEnvironment foreign)
    {
        var settings=Settings();
        string account=$"example{stage.ToString().ToLowerInvariant()}";
        settings["Intelliman:Environment"]=stage.ToString();
        settings["Intelliman:Storage:Media"]=$"https://{account}.blob.core.windows.net";
        settings["Intelliman:Storage:ApplicationState"]=$"https://{account}.table.core.windows.net";
        var durable=new SourceOutboxFixture();var start=durable.Clock.Now.AddHours(-1);
        settings["Intelliman:Relay:PublicationOutbox:Enabled"]="true";
        settings["Intelliman:Relay:HistoryRecovery:WhatsAppEnabled"]="true";
        settings[Watch+"Runtime:AccountFingerprint"]=Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes("222@c.us")));
        settings[Watch+"Sources:group:HistoryRecovery:Enabled"]="true";
        settings[Watch+"Sources:group:WatchStartUtc"]=start.ToString("O");
        using var live=new LocalReader();using var tables=new DirectHostTests.TableTransport(account);using var wire=new RawRetainedWire(start.AddMinutes(1));
        var coverage=new CoverageFixture();var sink=new Sink();
        await using var root=new ScaffoldServerFactory("Staging",settings);
        await using var app=Start(root,live,tables,new MemoryFiles(),sink).WithWebHostBuilder(b=>b.ConfigureServices(services=>{
            durable.Register(services);services.AddSingleton<IHistoryCoverageStore>(coverage);
            services.AddHttpClient(typeof(IWahaRetainedReaderHistory).FullName!).AddHttpMessageHandler(()=>wire);
        }));
        using var client=app.CreateClient();Assert.HasCount(0,wire.Calls);
        var command=new WhatsAppHistoryCommand(stage,"group",start,durable.Clock.Now,1,25,60);
        string lease=Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N"));using var output=new StringWriter();
        try
        {
            Assert.AreEqual(2,await (command with{Scope=foreign}).RunAsync(app.Services,output,lease,default));
            Assert.IsNull(coverage.Watermark);Assert.HasCount(0,wire.Calls);
            Assert.AreEqual(2,await (command with{SourceAlias="other"}).RunAsync(app.Services,output,lease,default));
            Assert.HasCount(0,wire.Calls);
            Assert.AreEqual(4,await command.RunAsync(app.Services,output,lease,default));
            CollectionAssert.AreEqual(new[]{"/api/server/version","/api/sessions/default"},wire.Calls.ToArray());
            wire.Calls.Clear();wire.Working=true;wire.WrongIdentity=true;
            Assert.AreEqual(4,await command.RunAsync(app.Services,output,lease,default));
            CollectionAssert.AreEqual(new[]{"/api/server/version","/api/sessions/default","/api/sessions/default/me"},wire.Calls.ToArray());
            Assert.HasCount(0,durable.Rows);
            wire.Calls.Clear();wire.WrongIdentity=false;
            Assert.AreEqual(4,await command.RunAsync(app.Services,output,lease,default));
        }
        finally{File.Delete(lease);}
        Assert.HasCount(6,wire.Calls);Assert.IsTrue(wire.Calls[3].Contains("/chats/111@g.us/messages?",StringComparison.Ordinal));
        Assert.AreEqual("/api/sessions/default/me",wire.Calls[^1]);
        Assert.HasCount(1,durable.Rows);Assert.AreEqual(PublicationIntent.Ready,durable.Rows.Values.Single().Intent.State);
        Assert.HasCount(0,sink.Messages);Assert.DoesNotContain("fiction only",output.ToString());
    }
}
#endif
