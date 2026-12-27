using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Intelliman.Core.Recovery;
using Intelliman.Server.Recovery;
using Microsoft.AspNetCore.Builder;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Logging.Abstractions;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.Platform.Notification.Email;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class SessionNoticeHostedTests
{
    private static readonly DateTimeOffset Start = new(2026,12,25,0,0,0,TimeSpan.Zero);
    private static readonly RecoveryScope Sender=new("TEST",RecoveryRole.Sender,"sender",[new(Guid.NewGuid(),Guid.NewGuid())],["1-source"]);
    private static readonly RecoveryScope Reader=new("TEST",RecoveryRole.Reader,"reader",Sender.Operators,["1-source"]);
    private sealed class Clock : TimeProvider
    {
        public DateTimeOffset Now=Start;
        public TaskCompletionSource Idle=new(TaskCreationOptions.RunContinuationsAsynchronously);
        public override DateTimeOffset GetUtcNow()=>Now;
        public override ITimer CreateTimer(TimerCallback callback,object? state,TimeSpan due,TimeSpan period)
        {
            var timer=TimeProvider.System.CreateTimer(callback,state,due,period);
            if(due==TimeSpan.FromMinutes(1)) Idle.TrySetResult();
            return timer;
        }
    }
    // Watch one uninterrupted service lifetime. Only the first one-minute
    // inter-sweep delay is accelerated outside the real-clock CI run.
    private sealed class PeriodicClock(bool realTime) : TimeProvider
    {
        private int delays;
        public TaskCompletionSource SecondIdle { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public override ITimer CreateTimer(TimerCallback callback, object? state, TimeSpan dueTime, TimeSpan period)
        {
            if (dueTime == TimeSpan.FromMinutes(1) && period == Timeout.InfiniteTimeSpan)
            {
                int delay = Interlocked.Increment(ref delays);
                if (delay == 1 && !realTime) dueTime = TimeSpan.FromMilliseconds(20);
                if (delay == 2) SecondIdle.TrySetResult();
            }
            return TimeProvider.System.CreateTimer(callback, state, dueTime, period);
        }
    }
    private sealed class Session : IWahaSession
    {
        public WahaSessionState State=WahaSessionState.ScanQrCode;
        public bool Fail,Block;
        public TaskCompletionSource Entered=new(TaskCreationOptions.RunContinuationsAsynchronously);
        public async Task VerifyRuntimeAsync(CancellationToken token=default)
        {
            Entered.TrySetResult();
            if(Block)await Task.Delay(Timeout.InfiniteTimeSpan,token);
            if(Fail)throw new IOException("fixture unavailable");
        }
        public Task<WahaSessionState> GetStatusAsync(CancellationToken token=default)=>Task.FromResult(State);
        public Task<byte[]> GetQrPngAsync(CancellationToken token=default)=>throw new AssertFailedException("no QR");
        public Task CreateStoppedAsync(CancellationToken token=default)=>throw new AssertFailedException("no new session");
        public Task StartAsync(CancellationToken token=default)=>throw new AssertFailedException("no start");
        public Task StopAsync(CancellationToken token=default)=>throw new AssertFailedException("no stop");
    }
    private sealed class Handoff(string environment) : ISessionNoticeHandoff
    {
        public readonly List<SessionNotice> Calls=[];
        public bool Refuse,Unknown;
        public Task<string?> HandoffAsync(SessionNotice claim,CancellationToken token)
        {
            Assert.AreEqual(SessionNoticeState.Claimed,claim.State);
            Assert.AreEqual(environment,claim.Environment);
            Calls.Add(claim);
            if(Refuse)throw new NoticeNotSubmittedException();
            if(Unknown)throw new IOException("fictional possible acceptance");
            return Task.FromResult<string?>(new string('a',64));
        }
    }
    // Real Table SDK requests are intercepted in-process. Preserve actual
    // transaction JSON, ETags, partition queries and notice projections.
    private sealed class Database(TimeProvider clock, params RecoveryScope[] allowedScopes) : IAzureTableClientFactory
    {
        private sealed record Stored(Dictionary<string,JsonElement> Payload,int Version);
        private readonly Dictionary<(string Partition,string Row),Stored> rows=[];
        public int Batches,Queries,Replacements;
        public List<Exception> TransportErrors=[];
        public bool LoseAcceptedReceipt;
        public bool LoseObservationResponse;
        public string? CommittedNotice;
        static string Partition(RecoveryScope s)=>TableSessionNoticeStore.Partition(s.Environment,s.Role,s.AccountAlias);
        static string Tag(Stored saved)=>"W/\"version-"+saved.Version+"\"";
        private static readonly JsonSerializerOptions Json=new(JsonSerializerDefaults.Web);
        public SessionMonitor Monitor(RecoveryScope s)=>Decode<SessionMonitor>(rows[(Partition(s),"monitor")]);
        public SessionNotice[] Notices(RecoveryScope s)=>rows.Where(r=>r.Key.Partition==Partition(s)&&r.Key.Row.StartsWith("notice-",StringComparison.Ordinal)).Select(r=>Decode<SessionNotice>(r.Value)).ToArray();
        private static T Decode<T>(Stored value)=>JsonSerializer.Deserialize<T>(value.Payload["StateJson"].GetString()!,Json)!;
        public List<string> DuePartitions=[];
        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,string table,string? scope=null,CancellationToken cancellationToken=default)
        {
            Assert.AreEqual(TableSessionNoticeStore.Table,table);
            Assert.IsTrue(allowedScopes.Any(allowed=>scope==Partition(allowed)));
            return Task.FromResult(new TableServiceClient(new Uri("https://notice.fixture.invalid"),
                new TableSharedKeyCredential("fictional",Convert.ToBase64String(new byte[32])),
                new TableClientOptions{Transport=new HttpClientTransport(new HttpClient(new Wire(this,scope!))),Retry={MaxRetries=0}}));
        }
        private sealed class Wire(Database db,string partition):HttpMessageHandler
        {
            protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage r,CancellationToken t)
            {try{return await db.SendAsync(partition,r,t);}catch(Exception e){if(e is not IOException)db.TransportErrors.Add(e);throw;}}
        }
        private static Dictionary<string,JsonElement> Parse(string json)=>JsonSerializer.Deserialize<Dictionary<string,JsonElement>>(json)!;
        private static string Value(Dictionary<string,JsonElement> body,string key)=>body[key].GetString()!;
        private void Put(string partition,Dictionary<string,JsonElement> body,int version)
        {
            Assert.AreEqual(partition,Value(body,"PartitionKey"));rows[(partition,Value(body,"RowKey"))]=new(body,version);
        }
        private HttpResponseMessage Entity(Stored saved)
        {
            var values=saved.Payload.ToDictionary(x=>x.Key,x=>(object)x.Value);
            values["odata.etag"]=Tag(saved);
            var r=new HttpResponseMessage(HttpStatusCode.OK){Content=JsonContent.Create(values)};
            r.Headers.ETag=EntityTagHeaderValue.Parse(Tag(saved));return r;
        }
        private async Task<HttpResponseMessage> SendAsync(string partition,HttpRequestMessage request,CancellationToken token)
        {
            token.ThrowIfCancellationRequested();Assert.AreEqual("notice.fixture.invalid",request.RequestUri!.Host);
            string path=Uri.UnescapeDataString(request.RequestUri.AbsolutePath);
            if(request.Method==HttpMethod.Get)
            {
                if(path.Contains("RowKey=",StringComparison.Ordinal))
                {
                    StringAssert.Contains(path,"PartitionKey='"+partition+"'");
                    string row=path.Split("RowKey='",StringSplitOptions.None)[1].Split('\'')[0];
                    return rows.TryGetValue((partition,row),out var saved)?Entity(saved):new(HttpStatusCode.NotFound);
                }
                Queries++;DuePartitions.Add(partition);
                string query=Uri.UnescapeDataString(request.RequestUri.Query);
                StringAssert.Contains(query,partition);StringAssert.Contains(query,"RecoveryActive");StringAssert.Contains(query,"DueUtc");
                var found=rows.Where(r=>r.Key.Partition==partition&&r.Key.Row.StartsWith("notice-",StringComparison.Ordinal))
                    .Where(r=>r.Value.Payload["RecoveryActive"].GetBoolean()&&r.Value.Payload["DueUtc"].GetDateTimeOffset()<=clock.GetUtcNow())
                    .Select(r=>new Dictionary<string,string>{["PartitionKey"]=partition,["RowKey"]=r.Key.Row}).ToArray();
                return new(HttpStatusCode.OK){Content=JsonContent.Create(new {value=found})};
            }
            string body=await request.Content!.ReadAsStringAsync(token);
            if(path.EndsWith("/$batch",StringComparison.Ordinal))
            {
                Assert.AreEqual(HttpMethod.Post,request.Method);Batches++;
                var items=body.Split('\n').Select(l=>l.Trim()).Where(l=>l.StartsWith('{')).Select(Parse).ToArray();
                Assert.IsTrue(items.Length is >=1 and <=3);
                var old=rows[(partition,"monitor")];
                StringAssert.Contains(body,Tag(old));
                Assert.AreEqual("monitor",Value(items[0],"RowKey"));
                Assert.IsTrue(items.Skip(1).All(i=>!rows.ContainsKey((partition,Value(i,"RowKey")))));
                for(int i=0;i<items.Length;i++)Put(partition,items[i],i==0?old.Version+1:1);
                if (LoseObservationResponse)
                {
                    LoseObservationResponse = false;
                    CommittedNotice = Value(items.Single(i => Value(i, "RowKey") != "monitor"), "RowKey");
                    throw new IOException("Fictional observation committed before response loss.");
                }
                string response="--batchresponse\r\nContent-Type: multipart/mixed; boundary=changesetresponse\r\n\r\n";
                for(int i=0;i<items.Length;i++)response+="--changesetresponse\r\nContent-Type: application/http\r\nContent-Transfer-Encoding: binary\r\nContent-ID: "+i+"\r\n\r\nHTTP/1.1 204 No Content\r\nETag: W/\"fictional\"\r\n\r\n";
                response+="--changesetresponse--\r\n--batchresponse--\r\n";
                var result=new HttpResponseMessage(HttpStatusCode.Accepted){Content=new StringContent(response,Encoding.ASCII)};
                result.Content.Headers.ContentType=MediaTypeHeaderValue.Parse("multipart/mixed; boundary=batchresponse");return result;
            }
            var input=Parse(body);string key=Value(input,"RowKey");
            if(request.Method==HttpMethod.Post)
            {
                Assert.IsFalse(rows.ContainsKey((partition,key)));Put(partition,input,1);return new(HttpStatusCode.NoContent);
            }
            Assert.AreEqual(HttpMethod.Put,request.Method);
            var previous=rows[(partition,key)];
            Assert.AreEqual(Tag(previous),request.Headers.IfMatch.Single().ToString());
            Put(partition,input,previous.Version+1);Replacements++;
            if(LoseAcceptedReceipt&&Decode<SessionNotice>(rows[(partition,key)]).State==SessionNoticeState.HandedOff)
            {LoseAcceptedReceipt=false;throw new IOException("fictional commit response lost");}
            return new(HttpStatusCode.NoContent);
        }
    }

    private static ServiceProvider Host(TimeProvider clock,Database db,Session session,SessionNoticeSettings settings,Handoff? handoff)
    {
        var services=new ServiceCollection();
        services.AddSingleton<TimeProvider>(clock);services.AddSingleton(settings);services.AddSingleton<IWahaSession>(session);
        services.AddSingleton<IAzureTableClientFactory>(db);services.AddScoped<TableSessionNoticeStore>();
        services.AddScoped<ISessionNoticeStore>(sp=>sp.GetRequiredService<TableSessionNoticeStore>());
        services.AddScoped<IRecoverySessionObserver,GuardedSessionObserver>();services.AddScoped<SessionNoticeCoordinator>();
        services.AddSingleton<ILogger<SessionNoticeHostedService>>(NullLogger<SessionNoticeHostedService>.Instance);
        if(handoff!=null){services.AddSingleton<ISessionNoticeHandoff>(handoff);services.AddScoped<SessionNoticeDelivery>();}
        services.AddHostedService<SessionNoticeHostedService>();
        return services.BuildServiceProvider();
    }
    [TestMethod]
    public async Task PeriodicSweepRecoversCommittedObservationWithoutRestartOrDuplicate()
    {
        bool realTime = Environment.GetEnvironmentVariable("INTELLIMAN_NOTICE_REAL_CLOCK") == "1";
        await Task.WhenAll(Exercise("TEST"), Exercise("PROD"));
        if (realTime) Console.WriteLine("PASS notice-periodic real-clock TEST PROD");

        async Task Exercise(string environment)
        {
            var scope = Sender with { Environment = environment };
            var clock = new PeriodicClock(realTime);
            var db = new Database(clock, scope) { LoseObservationResponse = true };
            var output = new Handoff(environment);
            var settings = new SessionNoticeSettings(scope, "fixture@example.invalid", "operator@example.invalid", null, [scope]);
            await using var host = Host(clock, db, new Session(), settings, output);
            var worker = host.GetRequiredService<IHostedService>();
            long start = clock.GetTimestamp();
            await worker.StartAsync(default);
            try
            {
                await clock.SecondIdle.Task.WaitAsync(TimeSpan.FromSeconds(realTime ? 90 : 8));
            }
            finally
            {
                await worker.StopAsync(default).WaitAsync(TimeSpan.FromSeconds(8));
            }
            if (realTime) Assert.IsTrue(clock.GetElapsedTime(start) >= TimeSpan.FromSeconds(59));
            Assert.HasCount(0, db.TransportErrors);
            Assert.AreEqual(2, db.Batches);
            Assert.AreEqual(2L, db.Monitor(scope).Version);
            Assert.AreEqual(1L, db.Monitor(scope).IncidentSequence);
            Assert.AreEqual(1, db.Queries);
            var notice = db.Notices(scope).Single();
            Assert.AreEqual("notice-" + notice.NoticeId, db.CommittedNotice);
            Assert.AreEqual(notice.NoticeId, output.Calls.Single().NoticeId);
            Assert.AreEqual(SessionNoticeState.HandedOff, notice.State);
            Assert.AreEqual(1, notice.Attempts);
        }
    }
    private static async Task Sweep(Clock clock,Database db,Session observed,SessionNoticeSettings settings,Handoff? handoff)
    {
        clock.Idle=new(TaskCreationOptions.RunContinuationsAsynchronously);
        await using var host=Host(clock,db,observed,settings,handoff);
        var worker=host.GetRequiredService<IHostedService>();
        await worker.StartAsync(default);
        try{await clock.Idle.Task.WaitAsync(TimeSpan.FromSeconds(8));}
        finally{await worker.StopAsync(default).WaitAsync(TimeSpan.FromSeconds(8));}
        if(db.TransportErrors.Count!=0)Assert.Fail(string.Join("\n",db.TransportErrors));
        clock.Now=clock.Now.AddMinutes(1);
    }
    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task OwnedSenderTransitionsDurablyAndNeverResendsLostAcceptedReceipt(string environment)
    {
        var senderScope=Sender with{Environment=environment};var readerScope=Reader with{Environment=environment};
        var clock=new Clock();var db=new Database(clock,senderScope,readerScope){LoseAcceptedReceipt=true};var session=new Session();var output=new Handoff(environment);
        var settings=new SessionNoticeSettings(senderScope,"fiction@example.invalid","operator@example.invalid",null,[senderScope]);
        await Sweep(clock,db,session,settings,output);
        var first=db.Notices(senderScope).Single();
        Assert.IsTrue(db.Queries>0);
        Assert.IsTrue(db.Replacements>0);
        Assert.AreEqual(SessionNoticeKind.AuthenticationNeeded,first.Kind);Assert.AreEqual(SessionNoticeState.HandedOff,first.State);
        Assert.IsTrue(db.Monitor(senderScope).AuthenticationIncidentOpen);Assert.HasCount(1,output.Calls);
        session.Fail=true;
        await Sweep(clock,db,session,settings,output);
        Assert.AreEqual(RecoveryObservedSession.Unavailable,db.Monitor(senderScope).LastObservedState);
        Assert.IsTrue(db.Monitor(senderScope).AuthenticationIncidentOpen);Assert.HasCount(1,db.Notices(senderScope));Assert.HasCount(1,output.Calls);
        session.Fail=false;session.State=WahaSessionState.Working;
        await Sweep(clock,db,session,settings,output);
        Assert.IsFalse(db.Monitor(senderScope).AuthenticationIncidentOpen);
        Assert.IsTrue(db.Notices(senderScope).All(n=>n.State==SessionNoticeState.HandedOff));
        CollectionAssert.AreEqual(new[]{SessionNoticeKind.AuthenticationNeeded,SessionNoticeKind.AuthenticationRecovered},output.Calls.Select(x=>x.Kind).ToArray());
        await Sweep(clock,db,session,settings,output);
        Assert.HasCount(2,output.Calls);Assert.HasCount(2,db.Notices(senderScope));
        Assert.IsTrue(db.DuePartitions.All(p=>p==environment+"-sender-sender"));Assert.IsTrue(db.Batches>=3);Assert.AreEqual(4,db.Replacements);
    }
    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task ReaderPersistsReminderOnlyAndCloudRetriesOnlyKnownUnsubmittedNotice(string environment)
    {
        var senderScope=Sender with{Environment=environment};var readerScope=Reader with{Environment=environment};
        var clock=new Clock();var db=new Database(clock,senderScope,readerScope);var session=new Session();var output=new Handoff(environment){Refuse=true};
        var reader=new SessionNoticeSettings(readerScope,"","",new("weekly",Start,7),[]);
        await Sweep(clock,db,session,reader,null);
        Assert.AreEqual(RecoveryObservedSession.Unavailable,db.Monitor(readerScope).LastObservedState);
        var pending=db.Notices(readerScope).Single();Assert.AreEqual(SessionNoticeKind.MaintenanceReminder,pending.Kind);
        Assert.AreEqual(SessionNoticeState.Ready,pending.State);Assert.AreEqual(0,db.Queries);
        // Cloud delivering the configured reader lane can retry a proven refusal,
        // but an ambiguous failure becomes uncertain. No cross-role incident.
        session.State=WahaSessionState.Working;
        var sender=new SessionNoticeSettings(senderScope,"fiction@example.invalid","operator@example.invalid",null,[readerScope]);
        await Sweep(clock,db,session,sender,output);
        Assert.AreEqual(SessionNoticeState.Ready,db.Notices(readerScope).Single().State);
        output.Refuse=false;output.Unknown=true;
        await Sweep(clock,db,session,sender,output);
        Assert.AreEqual(SessionNoticeState.Uncertain,db.Notices(readerScope).Single().State);
        Assert.AreEqual(2,db.Notices(readerScope).Single().Attempts);
        await Sweep(clock,db,session,sender,output);
        Assert.HasCount(2,output.Calls);Assert.IsTrue(output.Calls.All(n=>n.Role==RecoveryRole.Reader&&n.AccountAlias=="reader"&&n.NoticeId==pending.NoticeId));
        Assert.HasCount(0,db.Notices(senderScope));Assert.IsTrue(db.DuePartitions.All(p=>p==environment+"-reader-reader"));
    }
    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task CancellationStopsObservationAndNeverDeliversOrStartsSession(string environment)
    {
        var senderScope=Sender with{Environment=environment};var readerScope=Reader with{Environment=environment};
        var clock=new Clock();var db=new Database(clock,senderScope,readerScope);var session=new Session{Block=true};var output=new Handoff(environment);
        var settings=new SessionNoticeSettings(senderScope,"fiction@example.invalid","operator@example.invalid",null,[senderScope]);
        await using var host=Host(clock,db,session,settings,output);
        var worker=host.GetRequiredService<IHostedService>();
        await worker.StartAsync(default);
        await session.Entered.Task.WaitAsync(TimeSpan.FromSeconds(8));
        await worker.StopAsync(default).WaitAsync(TimeSpan.FromSeconds(8));
        Assert.AreEqual(0,db.Batches);Assert.AreEqual(0,db.Queries);Assert.HasCount(0,output.Calls);
        Assert.IsFalse(db.Monitor(senderScope).AuthenticationIncidentOpen);
    }
    [TestMethod]
    public async Task SameAliasOnBothScopesNeverScansClaimsOrMutatesTheOtherNotice()
    {
        var clock=new Clock();
        var qaReader=Reader with{Environment="TEST"};var prodReader=Reader with{Environment="PROD"};
        var qaSender=Sender with{Environment="TEST"};var prodSender=Sender with{Environment="PROD"};
        var db=new Database(clock,qaReader,prodReader,qaSender,prodSender);
        var session=new Session{State=WahaSessionState.Working};
        foreach(var reader in new[]{qaReader,prodReader})
            await Sweep(clock,db,session,new SessionNoticeSettings(reader,"","",new("weekly",Start,7),[]),null);
        var qa=db.Notices(qaReader).Single();var prod=db.Notices(prodReader).Single();
        Assert.AreEqual(SessionNoticeState.Ready,qa.State);Assert.AreEqual(SessionNoticeState.Ready,prod.State);
        Assert.AreNotEqual(qa.NoticeId,prod.NoticeId);
        var store=new TableSessionNoticeStore(db);
        Assert.IsNull(await store.ReadNoticeAsync(qaReader,prod.NoticeId,default));
        Assert.IsNull(await store.ReadNoticeAsync(prodReader,qa.NoticeId,default));
        var qaOutput=new Handoff("TEST");
        await Sweep(clock,db,session,new SessionNoticeSettings(qaSender,"fixture@example.invalid","operator@example.invalid",null,[qaReader]),qaOutput);
        Assert.AreEqual(SessionNoticeState.HandedOff,db.Notices(qaReader).Single().State);
        Assert.AreEqual(prod,db.Notices(prodReader).Single());
        Assert.HasCount(1,qaOutput.Calls);
        Assert.AreEqual(qa.NoticeId,qaOutput.Calls[0].NoticeId);
        Assert.IsTrue(db.DuePartitions.All(p=>p=="TEST-reader-reader"));
        var qaCompleted=db.Notices(qaReader).Single();db.DuePartitions.Clear();
        var prodOutput=new Handoff("PROD");
        await Sweep(clock,db,session,new SessionNoticeSettings(prodSender,"fixture@example.invalid","operator@example.invalid",null,[prodReader]),prodOutput);
        Assert.AreEqual(SessionNoticeState.HandedOff,db.Notices(prodReader).Single().State);
        Assert.AreEqual(qaCompleted,db.Notices(qaReader).Single());
        Assert.HasCount(1,prodOutput.Calls);
        Assert.AreEqual(prod.NoticeId,prodOutput.Calls[0].NoticeId);
        Assert.IsTrue(db.DuePartitions.All(p=>p=="PROD-reader-reader"));
    }
    [TestMethod]
    public void RegistrationRejectsUnrecognizedScopeAndUnconfiguredRecipientOrReaderScope()
    {
        var valid=new Dictionary<string,string?>
        {
            ["Intelliman:Environment"]="TEST",["Intelliman:Dispatch:Enabled"]="true",
            ["Intelliman:Relay:DurableDispatch:Enabled"]="true",
            ["Intelliman:Relay:RecoveryControl:OperatorTenantId"]=Guid.NewGuid().ToString("D"),
            ["Intelliman:Relay:RecoveryControl:OperatorSubjectId"]=Guid.NewGuid().ToString("D"),
            ["Intelliman:Relay:SessionNotices:Enabled"]="true",
            ["Intelliman:Relay:SessionNotices:From"]="fixture@example.invalid",
            ["Intelliman:Relay:SessionNotices:To"]="operator@example.invalid",
            ["Intelliman:Relay:SessionNotices:ResendApiKey"]="fixture"
        };
        foreach(var (key,value) in new (string,string?)[]
        {
            ("Intelliman:Environment","LOCAL"),("Intelliman:Environment",""),("Intelliman:Dispatch:Enabled","false"),
            ("Intelliman:Relay:RecoveryControl:OperatorSubjectId",Guid.Empty.ToString("D")),
            ("Intelliman:Relay:SessionNotices:To","Other <other@example.invalid>"),
            ("Intelliman:Relay:SessionNotices:ResendApiKey",null),
            ("Intelliman:Relay:SessionNotices:ReaderAccounts:reader:Sources:0","1-unconfigured")
        })
        {
            var b=WebApplication.CreateSlimBuilder();var input=new Dictionary<string,string?>(valid){[key]=value};
            b.Configuration.AddInMemoryCollection(input);
            Assert.ThrowsExactly<InvalidOperationException>(()=>SessionNoticeRegistration.Register(b,b.Configuration.GetSection("Intelliman"),RecoveryRole.Sender,"sender",["1-source"]),key);
        }
        foreach (string environment in new[] { "TEST", "PROD" })
        {
            var reader=WebApplication.CreateSlimBuilder();
            reader.Configuration.AddInMemoryCollection(new Dictionary<string,string?>(valid)
            {
                ["Intelliman:Environment"]=environment,
                ["Intelliman:Relay:SessionNotices:From"]=null,
                ["Intelliman:Relay:SessionNotices:To"]=null,
                ["Intelliman:Relay:SessionNotices:ResendApiKey"]=null
            });
            SessionNoticeRegistration.Register(reader,reader.Configuration.GetSection("Intelliman"),RecoveryRole.Reader,"reader",["1-source"]);
            using var services=reader.Services.BuildServiceProvider();
            var settings=services.GetRequiredService<SessionNoticeSettings>();
            Assert.AreEqual(environment,settings.Scope.Environment);
            Assert.AreEqual(RecoveryRole.Reader,settings.Scope.Role);
            Assert.HasCount(0,settings.DeliveryScopes);
            Assert.IsNull(services.GetService<IEmailNotificationClient>());
            Assert.IsNull(services.GetService<ISessionNoticeHandoff>());
            Assert.IsNotNull(services.GetService<IHostedService>());
        }
    }

    private sealed class MailClient:IEmailNotificationClient
    {
        public List<(string From,string[] To,string Subject,string Body)> Calls=[];
        public Task<bool> SendAsync(EmailAddress from,IEnumerable<EmailAddress> recipients,string subject,string body,CancellationToken cancellationToken=default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            Calls.Add((from.Address,recipients.Select(r=>r.Address).ToArray(),subject,body));
            return Task.FromResult(true);
        }
    }

    [TestMethod]
    public async Task NoticeHandoffUsesOnlyConfiguredRecipientAndRejectsForeignOrUnclaimedIntent()
    {
        var mail=new MailClient();
        var settings=new SessionNoticeSettings(Sender,"fixture@example.invalid","operator@example.invalid",null,[Sender]);
        var handoff=new SessionNoticeEmailHandoff(mail,settings);
        var monitor=new SessionMonitor("TEST",RecoveryRole.Sender,"sender",0,0,false,RecoveryObservedSession.Unavailable,null);
        var (incident,intents)=SessionNotifications.Observe(Sender,monitor,new("TEST",RecoveryRole.Sender,"sender",Start,true,RecoveryObservedSession.AuthenticationNeeded),null,Start);
        var claim=SessionNotifications.Advance(intents.Single(),Guid.NewGuid(),Start);
        await Assert.ThrowsExactlyAsync<NoticeNotSubmittedException>(()=>handoff.HandoffAsync(intents.Single(),default));
        foreach(var wrong in new[]{claim with{Environment="PROD"},claim with{Role=RecoveryRole.Reader},claim with{AccountAlias="other"},
            claim with{Kind=(SessionNoticeKind)99}})
            await Assert.ThrowsExactlyAsync<NoticeNotSubmittedException>(()=>handoff.HandoffAsync(wrong,default));
        using(var cancelled=new CancellationTokenSource())
        {
            cancelled.Cancel();
            await Assert.ThrowsExactlyAsync<OperationCanceledException>(()=>handoff.HandoffAsync(claim,cancelled.Token));
        }
        Assert.HasCount(0,mail.Calls);
        Assert.IsNotNull(await handoff.HandoffAsync(claim,default));
        var (_,recovered)=SessionNotifications.Observe(Sender,incident,new("TEST",RecoveryRole.Sender,"sender",Start.AddMinutes(1),true,RecoveryObservedSession.Working),null,Start.AddMinutes(1));
        Assert.IsNotNull(await handoff.HandoffAsync(SessionNotifications.Advance(recovered.Single(),Guid.NewGuid(),Start.AddMinutes(1)),default));
        Assert.HasCount(2,mail.Calls);
        foreach(var call in mail.Calls)
        {
            Assert.AreEqual(settings.EmailFrom,call.From);CollectionAssert.AreEqual(new[]{settings.EmailTo},call.To);
            StringAssert.Contains(call.Body,"sender");
        }
        StringAssert.Contains(mail.Calls[0].Subject,"needs authentication");
        StringAssert.Contains(mail.Calls[1].Subject,"recovered");
    }
#if INTELLIMAN_WAHA_HISTORY
    private sealed class ReaderEvidenceSession : IWahaSession,IWahaReaderSessionEvidence
    {
        internal WahaReaderSessionObservation Result = new(WahaSessionState.ScanQrCode,true);
        internal int Reads;
        public Task<WahaReaderSessionObservation> ObserveAccountAsync(string expectedFingerprint,CancellationToken token=default)
        {
            Assert.IsTrue(expectedFingerprint == new string('e',64));
            Reads++;
            return Task.FromResult(Result);
        }
        public Task VerifyRuntimeAsync(CancellationToken token=default)=>throw new AssertFailedException("typed metadata only");
        public Task<WahaSessionState> GetStatusAsync(CancellationToken token=default)=>throw new AssertFailedException("typed metadata only");
        public Task<byte[]> GetQrPngAsync(CancellationToken token=default)=>throw new AssertFailedException("no QR");
        public Task CreateStoppedAsync(CancellationToken token=default)=>throw new AssertFailedException("no creation");
        public Task StartAsync(CancellationToken token=default)=>throw new AssertFailedException("no start");
        public Task StopAsync(CancellationToken token=default)=>throw new AssertFailedException("no stop");
    }

    [TestMethod]
    public async Task ReaderUsesOnlyExactExistingFingerprintAndNeverInfersReauthWithoutEvidence()
    {
        var clock = new Clock();
        var client = new ReaderEvidenceSession();
        var settings = new SessionNoticeSettings(Reader,"","",null,[],new string('e',64));
        var observer = new GuardedSessionObserver(client,settings,clock);
        var needs = await observer.ObserveAsync(default);
        Assert.IsTrue(needs!.OwningIdentityVerified);
        Assert.AreEqual(RecoveryObservedSession.AuthenticationNeeded,needs.State);
        var initial = new SessionMonitor("TEST",RecoveryRole.Reader,Reader.AccountAlias,0,0,false,
            RecoveryObservedSession.Unavailable,null);
        var (incident,opened) = SessionNotifications.Observe(Reader,initial,needs,null,clock.Now);
        Assert.AreEqual(SessionNoticeKind.AuthenticationNeeded,opened.Single().Kind);
        clock.Now=clock.Now.AddMinutes(1);
        client.Result = new(WahaSessionState.Working,false);
        var missing=await observer.ObserveAsync(default);
        Assert.IsFalse(missing!.OwningIdentityVerified);
        Assert.AreEqual(RecoveryObservedSession.Unavailable,missing.State);
        var (unchanged,none)=SessionNotifications.Observe(Reader,incident,missing,null,clock.Now);
        Assert.HasCount(0,none);
        clock.Now=clock.Now.AddMinutes(1);
        client.Result = new(WahaSessionState.Working,true);
        var recovered = await observer.ObserveAsync(default);
        Assert.IsTrue(recovered!.OwningIdentityVerified);
        var (_,closed)=SessionNotifications.Observe(Reader,unchanged,recovered,null,clock.Now);
        Assert.AreEqual(SessionNoticeKind.AuthenticationRecovered,closed.Single().Kind);
        var unauthenticated = new GuardedSessionObserver(client,settings with { ReaderAccountFingerprint=null },clock);
        Assert.AreEqual(RecoveryObservedSession.Unavailable,(await unauthenticated.ObserveAsync(default))!.State);
        Assert.AreEqual(3,client.Reads);
    }
#endif

    [TestMethod]
    public async Task GuardedObserverNeverInfersAuthenticationExpiryFromUnavailableOrStoppedRuntime()
    {
        var clock=new Clock();var session=new Session();
        var settings=new SessionNoticeSettings(Sender,"","",null,[]);
        var observer=new GuardedSessionObserver(session,settings,clock);
        foreach(var (state,expected,owned) in new[]
        {
            (WahaSessionState.Working,RecoveryObservedSession.Working,true),
            (WahaSessionState.Stopped,RecoveryObservedSession.Stopped,true),
            (WahaSessionState.Starting,RecoveryObservedSession.Starting,true),
            (WahaSessionState.ScanQrCode,RecoveryObservedSession.AuthenticationNeeded,true),
            (WahaSessionState.Failed,RecoveryObservedSession.Unavailable,false),
            (WahaSessionState.Missing,RecoveryObservedSession.Unavailable,false)
        })
        {
            session.State=state;
            var evidence=await observer.ObserveAsync(default);
            Assert.IsNotNull(evidence);Assert.AreEqual(expected,evidence.State);Assert.AreEqual(owned,evidence.OwningIdentityVerified);
            Assert.AreEqual(Sender.AccountAlias,evidence.AccountAlias);Assert.AreEqual(clock.Now,evidence.ObservedAt);
        }
    }
}
