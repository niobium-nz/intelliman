#if INTELLIMAN_WAHA_HISTORY
using System.Net;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Microsoft.AspNetCore.Hosting;
using Microsoft.Extensions.DependencyInjection;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Tests;

public sealed partial class ReaderCaptureTests
{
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
    public async Task ExplicitRetainedRecoveryUsesSameLiveDurableSourceIdentityAndKeepsPhotosUnresolved()
    {
        var settings=Settings();
        var durable=new SourceOutboxFixture();
        var start=durable.Clock.Now.AddHours(-1);
        var at=start.AddMinutes(1);
        settings["Intelliman:Relay:PublicationOutbox:Enabled"]="true";
        settings["Intelliman:Relay:HistoryRecovery:WhatsAppEnabled"]="true";
        settings[Watch+"Runtime:AccountFingerprint"]=new string('a',64);
        settings[Watch+"Sources:group:HistoryRecovery:Enabled"]="true";
        settings[Watch+"Sources:group:WatchStartUtc"]=start.ToString("O");
        using var live=new LocalReader();using var tables=new DirectHostTests.TableTransport();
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
        var command=new Intelliman.Server.Direct.WhatsAppHistoryCommand("group",start,durable.Clock.Now,1,25,60);
        string lease=Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N"));
        using var output=new StringWriter();
        try
        {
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
}
#endif
