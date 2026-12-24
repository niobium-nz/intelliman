using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Threading.Channels;
using Azure.Data.Tables;
using Intelliman.Core.Recovery;
using Intelliman.Server.Recovery;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using Niobium.Database.StorageTable;

internal static class Program
{
    private static readonly RecoveryScope Sender=new("TEST",RecoveryRole.Sender,"fixture-sender",
        [new(Guid.Parse("11111111-1111-1111-1111-111111111111"),Guid.Parse("22222222-2222-2222-2222-222222222222"))],["2-fixture-page"]);
    internal static readonly string Partition=TableSessionNoticeStore.Partition(Sender.Environment,Sender.Role,Sender.AccountAlias);
    private static readonly JsonSerializerOptions Json=new(JsonSerializerDefaults.Web);
    internal static void Check(bool condition,string label){if(!condition)throw new InvalidDataException(label);}
    internal static string Receipt(string id)=>Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes("fictional-handoff-"+id)));
    public static async Task<int> Main(string[] args)
    {
        try
        {
            if(args is ["--self-test"] or ["--self-test-real-clock"])
            {
                Check(FixtureManifest.TableName("0123456789abcdef")=="im124h0123456789abcdef","fixture name");
                try{FixtureManifest.Parse("anotheraccount","0123456789abcdef","11111111-1111-1111-1111-111111111111");throw new InvalidDataException("foreign account accepted");}catch(InvalidOperationException){}
                bool wallClock=args[0]=="--self-test-real-clock";
                using var budget=new CancellationTokenSource(TimeSpan.FromSeconds(wallClock?100:20));
                using var wire=new OfflineWire();
                await RunAsync(wire,wire.Physical,budget.Token,wallClock?null:new ManualClock());
                Console.WriteLine("PASS offline hosted notice startup/periodic with SDK transport; no Azure or provider");return 0;
            }
#if FIXTURE_OFFLINE
            throw new InvalidOperationException("Offline build supports only --self-test");
#else
            if(args is not ["--execute",var account,var nonce,var client])throw new InvalidOperationException("Explicit fixture manifest required");
            using var deadline=new CancellationTokenSource(TimeSpan.FromMinutes(4));
            await RealRun.RunAsync(FixtureManifest.Parse(account,nonce,client),deadline.Token);
            Console.WriteLine("PASS actual isolated cloud sender hosted notice startup/periodic; fictional handoff only");return 0;
#endif
        }
        catch(Exception e){Console.Error.WriteLine($"FAIL {e.GetType().Name}: fixture not verified");return 1;}
    }

    internal static async Task RunAsync(IAzureTableClientFactory factory,TableClient physical,CancellationToken token,ManualClock? offline=null)
    {
        await foreach(var _ in physical.QueryAsync<TableEntity>(maxPerPage:1,cancellationToken:token))throw new InvalidOperationException("Fixture not empty");
        TimeProvider clock=offline??TimeProvider.System;
        var observer=new ScriptedObserver(clock);var handoff=new Handoff();var logs=new SweepLog();
        var settings=new SessionNoticeSettings(Sender,"","",null,[Sender]);
        var services=new ServiceCollection();services.AddSingleton<TimeProvider>(clock);services.AddSingleton(settings);
        services.AddSingleton<IAzureTableClientFactory>(factory);services.AddScoped<TableSessionNoticeStore>();
        services.AddScoped<ISessionNoticeStore>(sp=>sp.GetRequiredService<TableSessionNoticeStore>());
        services.AddScoped<IRecoverySessionObserver>(_=>observer);services.AddScoped<SessionNoticeCoordinator>();
        services.AddScoped<ISessionNoticeHandoff>(_=>handoff);services.AddScoped<SessionNoticeDelivery>();
        services.AddSingleton<ILogger<SessionNoticeHostedService>>(logs);services.AddHostedService<SessionNoticeHostedService>();
        await using var provider=services.BuildServiceProvider(new ServiceProviderOptions{ValidateScopes=true,ValidateOnBuild=true});
        var worker=provider.GetServices<IHostedService>().Single();Check(worker is SessionNoticeHostedService,"single exact hosted service");
        var start=Stopwatch.StartNew();await worker.StartAsync(token);
        try
        {
            Check(await logs.Events.Reader.ReadAsync(token)=="Session notice sweep: 1 due, 1 accepted handoffs, 0 unresolved.","startup sweep marker");
            var first=await Snapshot(physical,token);var elapsed1=start.Elapsed;
            var need=first.Notices.Single();Check(first.Monitor is {Version:1,IncidentSequence:1,AuthenticationIncidentOpen:true,LastObservedState:RecoveryObservedSession.AuthenticationNeeded}
                && need is {Kind:SessionNoticeKind.AuthenticationNeeded,State:SessionNoticeState.HandedOff,Attempts:1}
                && need.ObservedAt==first.Monitor.LastObservedAt&&need.HandoffReceiptDigest==Receipt(need.NoticeId),"startup stored auth notice");
            Check(handoff.Calls==1&&observer.Calls==1,"exact startup count");
            Console.WriteLine($"EVIDENCE startup elapsedMs={elapsed1.TotalMilliseconds:F0} monitorVersion={first.Monitor.Version} notices=1 handedOff=1");
            if(offline!=null)await offline.AdvanceAsync(token);
            Check(await logs.Events.Reader.ReadAsync(token)=="Session notice sweep: 1 due, 1 accepted handoffs, 0 unresolved.","periodic sweep marker");
            var second=await Snapshot(physical,token);var elapsed2=start.Elapsed;
            Check(second.Monitor is {Version:2,IncidentSequence:1,AuthenticationIncidentOpen:false,LastObservedState:RecoveryObservedSession.Working}
                &&second.Monitor.LastObservedAt-first.Monitor.LastObservedAt>=TimeSpan.FromMinutes(1)
                &&second.Monitor.StoreETag!=first.Monitor.StoreETag,"periodic stored verified recovery");
            var recovered=second.Notices.Single(n=>n.Kind==SessionNoticeKind.AuthenticationRecovered);
            Check(second.Notices.Length==2&&second.Notices.Single(n=>n.NoticeId==need.NoticeId)==need
                &&recovered.State==SessionNoticeState.HandedOff&&recovered.Attempts==1&&recovered.ObservedAt==second.Monitor.LastObservedAt
                &&recovered.HandoffReceiptDigest==Receipt(recovered.NoticeId),"periodic stored recovery and unchanged startup evidence");
            Check(handoff.Calls==2&&observer.Calls==2&&ReferenceEquals(worker,provider.GetServices<IHostedService>().Single()),"same running worker and exact two calls");
            Check(offline!=null||elapsed2>=TimeSpan.FromMinutes(1),"real periodic interval");
            Console.WriteLine($"EVIDENCE periodic elapsedMs={elapsed2.TotalMilliseconds:F0} observedGapMs={(second.Monitor.LastObservedAt!.Value-first.Monitor.LastObservedAt!.Value).TotalMilliseconds:F0} monitorVersion=2 notices=2 handedOff=2 priorETagUnchanged=true sameWorker=true noReader=true");
        }
        finally
        {
            using var stop=new CancellationTokenSource(TimeSpan.FromSeconds(10));await worker.StopAsync(stop.Token);
        }
        Check(handoff.Calls==2&&observer.Calls==2&&!logs.Events.Reader.TryRead(out _),"worker stopped without additional sweep");
    }

    private static async Task<(SessionMonitor Monitor,SessionNotice[] Notices)> Snapshot(TableClient physical,CancellationToken token)
    {
        var rows=new List<TableEntity>();await foreach(var row in physical.QueryAsync<TableEntity>(maxPerPage:5,cancellationToken:token))
        {Check(rows.Count<3&&row.PartitionKey==Partition&&row.GetInt32("SchemaVersion")==1&&row.ETag.ToString() is {Length:>0} tag&&tag!="*","exact physical row scope/schema/tag");rows.Add(row);}
        var monitor=rows.Single(r=>r.RowKey=="monitor");var decoded=JsonSerializer.Deserialize<SessionMonitor>(monitor.GetString("StateJson")!,Json)! with {StoreETag=monitor.ETag.ToString()};
        var notices=rows.Where(r=>r.RowKey.StartsWith("notice-",StringComparison.Ordinal)).Select(row=>
        {var notice=JsonSerializer.Deserialize<SessionNotice>(row.GetString("StateJson")!,Json)! with {StoreETag=row.ETag.ToString()};Check(row.RowKey=="notice-"+notice.NoticeId&&row.GetBoolean("RecoveryActive")==false&&row.GetDateTimeOffset("DueUtc")==notice.NextAttemptAt,"physical notice identity/due inactive");return notice;}).ToArray();
        Check(rows.Count==1+notices.Length&&decoded.Environment==Sender.Environment&&decoded.Role==Sender.Role&&decoded.AccountAlias==Sender.AccountAlias,"only fictional sender monitor/notice rows");return(decoded,notices);
    }
    private sealed class ScriptedObserver(TimeProvider clock):IRecoverySessionObserver
    {
        public int Calls{get;private set;}
        public Task<RecoverySessionObservation?> ObserveAsync(CancellationToken token)
        {token.ThrowIfCancellationRequested();var state=++Calls switch {1=>RecoveryObservedSession.AuthenticationNeeded,2=>RecoveryObservedSession.Working,_=>throw new InvalidOperationException("unexpected sweep")};return Task.FromResult<RecoverySessionObservation?>(new(Sender.Environment,Sender.Role,Sender.AccountAlias,clock.GetUtcNow(),true,state));}
    }
    private sealed class Handoff:ISessionNoticeHandoff
    {
        public int Calls{get;private set;}
        public Task<string?> HandoffAsync(SessionNotice notice,CancellationToken token)
        {token.ThrowIfCancellationRequested();Check(notice.State==SessionNoticeState.Claimed&&notice.Environment==Sender.Environment&&notice.Role==Sender.Role&&notice.AccountAlias==Sender.AccountAlias&&notice.Kind==(++Calls==1?SessionNoticeKind.AuthenticationNeeded:SessionNoticeKind.AuthenticationRecovered)&&Calls<=2,"exact fictional handoff");return Task.FromResult<string?>(Receipt(notice.NoticeId));}
    }
    private sealed class SweepLog:ILogger<SessionNoticeHostedService>
    {
        public Channel<string> Events{get;}=Channel.CreateUnbounded<string>();
        public IDisposable? BeginScope<TState>(TState state) where TState:notnull=>null;
        public bool IsEnabled(LogLevel level)=>true;
        public void Log<TState>(LogLevel level,EventId eventId,TState state,Exception? e,Func<TState,Exception?,string> formatter)=>Events.Writer.TryWrite(formatter(state,e));
    }
    internal sealed class ManualClock:TimeProvider
    {
        private long ticks=new DateTimeOffset(2026,12,25,0,0,0,TimeSpan.Zero).Ticks;
        private readonly TaskCompletionSource<ITimer> idle=new(TaskCreationOptions.RunContinuationsAsynchronously);
        public override DateTimeOffset GetUtcNow()=>new(Interlocked.Read(ref ticks),TimeSpan.Zero);
        public override ITimer CreateTimer(TimerCallback callback,object? state,TimeSpan due,TimeSpan period)
        {if(due!=TimeSpan.FromMinutes(1))return TimeProvider.System.CreateTimer(callback,state,due,period);var timer=TimeProvider.System.CreateTimer(callback,state,Timeout.InfiniteTimeSpan,period);idle.TrySetResult(timer);return timer;}
        public async Task AdvanceAsync(CancellationToken token){var timer=await idle.Task.WaitAsync(token);Interlocked.Add(ref ticks,TimeSpan.FromMinutes(1).Ticks);Check(timer.Change(TimeSpan.Zero,Timeout.InfiniteTimeSpan),"offline timer advancement");}
    }
}
