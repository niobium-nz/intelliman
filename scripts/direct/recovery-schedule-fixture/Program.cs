global using Microsoft.Extensions.DependencyInjection;
global using Microsoft.Extensions.Hosting;
global using Microsoft.Extensions.Logging;
using Azure.Core;
using Azure.Identity;
using Azure.Messaging.ServiceBus;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Server.Direct;
using Niobium.Messaging.Dapr;
using System.Diagnostics;
using System.Collections.Concurrent;
using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;

internal static class Program
{
    internal const string Component="im117-fixture-pubsub";
    private const int Port=35117;
    private static readonly JsonSerializerOptions Json=new(JsonSerializerDefaults.Web){
        RespectNullableAnnotations=true,RespectRequiredConstructorParameters=true,AllowDuplicateProperties=false,
        PropertyNameCaseInsensitive=false,UnmappedMemberHandling=JsonUnmappedMemberHandling.Disallow};
    private static void Need(bool condition)=>_ = condition?true:throw new InvalidOperationException("Fixture assertion failed.");
    private static string Hash(byte[] bytes)=>Convert.ToHexStringLower(SHA256.HashData(bytes));
    private static byte[] Bytes(DispatchPostCommand c)=>JsonSerializer.SerializeToUtf8Bytes(c,JsonSerializerOptions.Web);
    internal static DispatchPostCommand Command(Manifest m,string suffix)
    {
        var t=m.WindowStartUtc.AddHours(-1);
        return DispatchPostCommand.Create("fixture-route",m.Name,new(new(SourceKind.FacebookPage,"fictional-fixture-source"),
            m.Name+"-"+suffix,t,t,"synthetic fixture "+suffix,[]),[new("fictional-fixture-target","fictional-fixture-account")]);
    }
    private static bool Owns(Manifest m,DispatchPostCommand c)=>new[]{"startup","periodic"}.Any(s=>Bytes(Command(m,s)).AsSpan().SequenceEqual(Bytes(c)));
    private static PublicationKey Key(DispatchPostCommand c)
    {
        var k=SourceObservation.Identity(c.Post.Source,c.Post.ProviderPostId);return new(k.Source,k.Post);
    }
    private static async Task<ManagedIdentityCredential> Credential(Manifest m,FixtureIdentity identity,string audience,CancellationToken token)
    {
        var cred=new ManagedIdentityCredential(ManagedIdentityId.FromUserAssignedClientId(identity.ClientId.ToString("D")));
        var access=await cred.GetTokenAsync(new TokenRequestContext([audience]),token);
        var part=access.Token.Split('.')[1].Replace('-','+').Replace('_','/');part=part.PadRight((part.Length+3)/4*4,'=');
        using var doc=JsonDocument.Parse(Convert.FromBase64String(part));
        Need(doc.RootElement.GetProperty("tid").GetGuid()==m.TenantId&&doc.RootElement.GetProperty("oid").GetGuid()==identity.PrincipalId);
        return cred;
    }
    // One actual Dapr invocation per fictional job in this one-shot trial. The
    // ordinary product outbox may later choose a bounded retry; this fixture
    // refuses that second transport call if the first outcome became ambiguous.
    private sealed class OncePublisher(Manifest m,Func<DispatchPostCommand,CancellationToken,Task> inner)
    {
        private readonly ConcurrentDictionary<string,byte> attempts=new();
        public int Count=>attempts.Count;
        public Task PublishAsync(DispatchPostCommand command,CancellationToken token)
        {
            Need(Owns(m,command)&&attempts.TryAdd(command.JobId,0));
            return inner(command,token);
        }
    }
    private sealed class KnownBeforePublish : Exception {}
    private static PublicationOutbox Outbox(FixtureStorage storage,Func<DispatchPostCommand,CancellationToken,Task> publish)
        =>new(storage.Publications(),storage.Payloads(),(_,_)=>throw new InvalidOperationException("Fixture media denied."),publish,TimeProvider.System);
    private static async Task<StoredPublicationIntent> Read(FixtureStorage s,DispatchPostCommand c,CancellationToken t)
    {
        var k=Key(c);var saved=await s.Publications().ReadAsync(k.Source,k.Post,t)??throw new InvalidDataException("Fixture intent absent.");
        var bytes=await s.Payloads().ReadAsync(saved.Intent.PayloadSha256,saved.Intent.PayloadLength,t);
        Need(bytes.AsSpan().SequenceEqual(Bytes(c))&&Hash(bytes)==saved.Intent.PayloadSha256&&saved.Intent.JobId==c.JobId&&saved.ETag!="*");
        return saved;
    }
    private static HashSet<(string,string)> Keys(DispatchPostCommand[] commands,bool cursor=false)
    {
        var k=commands.Select(Key).Select(x=>(x.Source,x.Post)).ToHashSet();
        if(cursor)k.Add((PublicationScanCursor.Partition,PublicationScanCursor.Row));return k;
    }
    private static async Task Seed(Manifest m,CancellationToken t)
    {
        m.ValidateWindow(true,DateTimeOffset.UtcNow);
        var cred=await Credential(m,m.Seed,"https://storage.azure.com/.default",t);
        var storage=new FixtureStorage(m,cred);
        await storage.CheckInventoryAsync([],[],t);
        DispatchPostCommand[] commands=[Command(m,"startup"),Command(m,"periodic")];
        // Seed job has no broker role and never calls a real publisher.
        int injected=0;
        var outbox=Outbox(storage,(_,_)=>{injected++;throw new KnownBeforePublish();});
        var first=await outbox.CaptureAsync(commands[0],t);
        var second=await outbox.CaptureAsync(commands[1],t);
        Need(first.State==PublicationIntent.Ready&&second.State==PublicationIntent.Ready&&injected==0);
        try
        {
            // Fixed UTC due time with durable claim/backoff; known pre-submit failure.
            var lease=m.SecondDue-DateTimeOffset.UtcNow;
            Need(lease>TimeSpan.FromMinutes(10)&&lease<TimeSpan.FromHours(2));
            _=await outbox.TryPublishAsync(second.Source,second.Post,lease,t,c=>Owns(m,c));
            throw new InvalidOperationException("Missing synthetic pre-Dapr failure.");
        }
        catch(KnownBeforePublish){Need(injected==1);}
        var r1=await Read(storage,commands[0],t);var r2=await Read(storage,commands[1],t);
        Need(r1.Intent.State==PublicationIntent.Ready&&r1.Intent.Attempts==0&&r2.Intent.State==PublicationIntent.Publishing&&
            r2.Intent.Attempts==1&&r2.Intent.ClaimExpiresAt>=m.SecondDue&&r2.Intent.ClaimExpiresAt<m.SecondDue.AddSeconds(3));
        await storage.CheckInventoryAsync(Keys(commands),[r1.Intent.PayloadSha256,r2.Intent.PayloadSha256],t);
        Console.WriteLine("PASS seed: two exact durable immutable intents; zero real broker calls; startup due now, periodic due after cron end.");
    }
    private static string ComponentYaml(Manifest m)=>$"""
apiVersion: dapr.io/v1alpha1
kind: Component
metadata:
  name: {Component}
spec:
  type: pubsub.azure.servicebus.queues
  version: v1
  metadata:
  - name: namespaceName
    value: "{Manifest.Namespace}"
  - name: azureClientId
    value: "{m.Recovery.ClientId:D}"
  - name: azureAuthMethods
    value: "managedidentity"
  - name: disableEntityManagement
    value: "true"
  - name: allowedTopics
    value: "{m.Name}"
scopes:
  - {m.Name}
""";
    internal static DispatchPostCommand Decode(Manifest m,ReadOnlyMemory<byte> raw)
    {
        using var doc=JsonDocument.Parse(raw);var e=doc.RootElement;
        Need(e.GetProperty("source").GetString()==m.Name&&e.GetProperty("topic").GetString()==m.Name&&
             e.GetProperty("pubsubname").GetString()==Component&&e.GetProperty("type").GetString()=="com.dapr.event.sent"&&
             e.GetProperty("specversion").GetString()=="1.0");
        var command=e.GetProperty("data").Deserialize<DispatchPostCommand>(JsonSerializerOptions.Web)??throw new InvalidDataException();
        Need(Owns(m,command));return command;
    }
    private static async Task Run(Manifest m,CancellationToken t)
    {
        m.ValidateWindow(false,DateTimeOffset.UtcNow);
        Need(Hash(await File.ReadAllBytesAsync(m.DaprBinary,t))==Manifest.DaprDigest);
        foreach(int port in new[]{Port,50117,50118,9117}){using var probe=new TcpListener(IPAddress.Loopback,port);probe.Start();}
        var cred=await Credential(m,m.Recovery,"https://storage.azure.com/.default",t);
        _=await Credential(m,m.Recovery,"https://servicebus.azure.net/.default",t);
        var storage=new FixtureStorage(m,cred);
        DispatchPostCommand[] commands=[Command(m,"startup"),Command(m,"periodic")];
        var before1=await Read(storage,commands[0],t);var before2=await Read(storage,commands[1],t);
        Need(before1.Intent.State==PublicationIntent.Ready&&before2.Intent.State==PublicationIntent.Publishing&&
            before2.Intent.Attempts==1&&DateTimeOffset.UtcNow<m.SecondDue);
        await storage.CheckInventoryAsync(Keys(commands),[before1.Intent.PayloadSha256,before2.Intent.PayloadSha256],t);
        await using var bus=new ServiceBusClient(Manifest.Namespace,cred,new ServiceBusClientOptions{
            TransportType=ServiceBusTransportType.AmqpWebSockets,RetryOptions=new ServiceBusRetryOptions{MaxRetries=0}});
        await using var receiver=bus.CreateReceiver(m.Name,new ServiceBusReceiverOptions{ReceiveMode=ServiceBusReceiveMode.PeekLock,PrefetchCount=0});
        Need((await receiver.PeekMessagesAsync(1,0,t)).Count==0);
        string dir=Directory.CreateTempSubdirectory("im117-private-").FullName;
        Process? sidecar=null;
        try
        {
            await File.WriteAllTextAsync(Path.Combine(dir,"component.yaml"),ComponentYaml(m),t);
            var start=new ProcessStartInfo(m.DaprBinary){UseShellExecute=false,RedirectStandardOutput=true,RedirectStandardError=true};
            foreach(var a in new[]{"--app-id",m.Name,"--resources-path",dir,"--dapr-listen-addresses","127.0.0.1",
                "--dapr-http-port",Port.ToString(),"--dapr-grpc-port","50117","--dapr-internal-grpc-port","50118","--metrics-port","9117"})start.ArgumentList.Add(a);
            sidecar=Process.Start(start)??throw new InvalidOperationException("Fixture Dapr failed.");
            sidecar.OutputDataReceived+=(_,_)=>{};sidecar.ErrorDataReceived+=(_,_)=>{};sidecar.BeginOutputReadLine();sidecar.BeginErrorReadLine();
            using var health=new HttpClient(new HttpClientHandler{UseProxy=false,AllowAutoRedirect=false});
            bool ready=false;
            for(int i=0;i<40&&!ready;i++)
            {
                Need(!sidecar.HasExited);
                try{using var r=await health.GetAsync($"http://127.0.0.1:{Port}/v1.0/healthz/outbound",t);ready=r.IsSuccessStatusCode;}catch(HttpRequestException){}
                if(!ready)await Task.Delay(500,t);
            }
            Need(ready);
            HostApplicationBuilder b=Host.CreateApplicationBuilder();
            b.Services.AddDaprQueuePublisher(new DaprQueue<DispatchPostCommand>(Component,m.Name),Port);
            b.Services.AddSingleton(TimeProvider.System);
            b.Services.AddSingleton(sp=>new OncePublisher(m,sp.GetRequiredService<IDaprQueuePublisher<DispatchPostCommand>>().PublishAsync));
            b.Services.AddScoped(sp=>new PublicationRecovery(storage.Scanner(),
                Outbox(storage,sp.GetRequiredService<OncePublisher>().PublishAsync),c=>Owns(m,c)));
            b.Services.AddHostedService<PublicationRecoveryHostedService>();
            using var host=b.Build();
            await host.StartAsync(t);
            // No direct SweepAsync call: only the real hosted service can move rows.
            var startup=await AwaitAck(storage,commands[0],m.WindowStartUtc.AddMinutes(8),t);
            Need(startup.Intent.Attempts==1&&startup.Intent.AcknowledgedAt< m.SecondDue&&startup.Intent.PayloadSha256==before1.Intent.PayloadSha256);
            var first=await receiver.PeekMessagesAsync(3,0,t);Need(first.Count==1&&Decode(m,first[0].Body.ToMemory()).JobId==commands[0].JobId);
            Console.WriteLine("PASS startup hosted sweep: due durable row acknowledged; one actual fixture broker message retained active for queue scaling.");
            // Keep first message active rather than locking/settling it. It keeps queue
            // scaling asserted through the UTC cron end at +15.
            var second=await AwaitAck(storage,commands[1],m.WindowStartUtc.AddMinutes(19),t);
            Need(second.Intent.Attempts==2&&second.Intent.AcknowledgedAt>=m.SecondDue&&second.Intent.PayloadSha256==before2.Intent.PayloadSha256);
            var messages=await receiver.PeekMessagesAsync(3,0,t);
            Need(messages.Count==2&&messages.Any(x=>x.SequenceNumber==first[0].SequenceNumber)&&
                messages.Select(x=>Decode(m,x.Body.ToMemory()).JobId).ToHashSet().SetEquals(commands.Select(x=>x.JobId)));
            var cursor=await storage.Scanner().ReadCursorAsync(t);Need(cursor is { Version:>1 }&&cursor.ETag!="*");
            await storage.CheckInventoryAsync(Keys(commands,true),[startup.Intent.PayloadSha256,second.Intent.PayloadSha256],t);
            Console.WriteLine("PASS periodic hosted sweep after cron end with retained first actual queue message; same immutable second job acknowledged at attempt two.");
            for(int i=0;i<2;i++)
            {
                var msg=await receiver.ReceiveMessageAsync(TimeSpan.FromSeconds(15),t)??throw new InvalidDataException();
                Need(messages.Any(x=>x.SequenceNumber==msg.SequenceNumber&&x.Body.ToMemory().Span.SequenceEqual(msg.Body.ToMemory().Span)));
                _=Decode(m,msg.Body.ToMemory());
                await receiver.CompleteMessageAsync(msg,t);
            }
            Need((await receiver.PeekMessagesAsync(1,0,t)).Count==0&&host.Services.GetRequiredService<OncePublisher>().Count==2);
            Console.WriteLine("PASS fixture queue drained exactly two original synthetic messages; no provider action; await ACA scale-down.");
            // Stay alive for the actual scaler's cooldown, not a fabricated shutdown
            // receipt. Management observes the real one->zero transition.
            await host.WaitForShutdownAsync(t);
        }
        finally
        {
            if(sidecar!=null){if(!sidecar.HasExited)sidecar.Kill(entireProcessTree:true);await sidecar.WaitForExitAsync();sidecar.Dispose();}
            Directory.Delete(dir,true);
        }
    }
    private static async Task<StoredPublicationIntent> AwaitAck(FixtureStorage storage,DispatchPostCommand c,DateTimeOffset deadline,CancellationToken token)
    {
        while(DateTimeOffset.UtcNow<deadline)
        {
            var key=Key(c);
            var stored=await storage.Publications().ReadAsync(key.Source,key.Post,token)??throw new InvalidDataException("Fixture intent absent.");
            Need(stored.Intent.JobId==c.JobId&&stored.ETag!="*");
            if(stored.Intent.State==PublicationIntent.Acknowledged)return await Read(storage,c,token);
            Need(stored.Intent.State is PublicationIntent.Ready or PublicationIntent.Publishing);
            await Task.Delay(TimeSpan.FromSeconds(15),token);
        }
        throw new TimeoutException("Fixture hosted sweep missed deadline.");
    }
    private sealed class NeverToken : TokenCredential
    {
        public override AccessToken GetToken(TokenRequestContext requestContext,CancellationToken cancellationToken)=>throw new InvalidOperationException("No token permitted.");
        public override ValueTask<AccessToken> GetTokenAsync(TokenRequestContext requestContext,CancellationToken cancellationToken)=>throw new InvalidOperationException("No token permitted.");
    }
    private static void SelfTest()
    {
        const string nonce="0123456789abcdef";var sub=Guid.NewGuid();var m=new Manifest(sub,Guid.NewGuid(),nonce,Manifest.QueueId(sub,nonce),
            "Im117Pub"+nonce,"im117-"+nonce,DateTimeOffset.UnixEpoch.AddHours(1),new(Guid.NewGuid(),Guid.NewGuid()),new(Guid.NewGuid(),Guid.NewGuid()),
            "/tmp/im117/bin/daprd",Manifest.DaprDigest);
        m.Validate();m.ValidateWindow(true,m.WindowStartUtc.AddMinutes(-10));m.ValidateWindow(false,m.WindowStartUtc.AddMinutes(2));
        Need(m.SecondDue==m.WindowStartUtc.AddMinutes(16));
        foreach(var bad in new[]{m with{QueueResourceId=m.QueueResourceId.Replace(m.Name,"dispatchpostcommand")},
            m with{PublicationTable=PublicationIntent.Table},m with{Recovery=m.Seed},m with{WindowStartUtc=m.WindowStartUtc.AddMinutes(1)}})
        {bool refused=false;try{bad.Validate();}catch(InvalidOperationException){refused=true;}Need(refused);}
        var tables=new FixtureStorage.MappedTables(m,new NeverToken());
        Need(tables.GetTableClient(PublicationIntent.Table).Name==m.PublicationTable&&tables.GetTableClient(m.PublicationTable).Name==m.PublicationTable);
        bool denied=false;try{_=tables.GetTableClient("OriginalTable");}catch(InvalidOperationException){denied=true;}Need(denied);
        var command=Command(m,"startup");
        byte[] envelope=JsonSerializer.SerializeToUtf8Bytes(new{source=m.Name,topic=m.Name,pubsubname=Component,type="com.dapr.event.sent",specversion="1.0",data=command},Json);
        Need(Decode(m,envelope).JobId==command.JobId);
        int calls=0;var once=new OncePublisher(m,(_,_)=>{calls++;return Task.CompletedTask;});
        once.PublishAsync(command,CancellationToken.None).GetAwaiter().GetResult();
        bool duplicate=false;try{once.PublishAsync(command,CancellationToken.None).GetAwaiter().GetResult();}catch(InvalidOperationException){duplicate=true;}
        Need(duplicate&&calls==1&&once.Count==1);
        Console.WriteLine("PASS offline exact nonce manifest, scoped Table mapping, UTC interval, fictional queue decode; no token/network.");
    }
    public static async Task<int> Main(string[] args)
    {
        try
        {
            if(args.Length==1&&args[0]=="--self-test"){SelfTest();return 0;}
            if(args.Length!=2||args[0] is not("--seed" or "--run"))return 2;
            var m=JsonSerializer.Deserialize<Manifest>(await File.ReadAllTextAsync(args[1]),Json)??throw new InvalidDataException();
            var seed=args[0]=="--seed";m.ValidateWindow(seed,DateTimeOffset.UtcNow);
            using var budget=new CancellationTokenSource(seed?TimeSpan.FromMinutes(3):m.WindowStartUtc.AddMinutes(24)-DateTimeOffset.UtcNow);
            if(seed)await Seed(m,budget.Token);else await Run(m,budget.Token);
            return 0;
        }
        catch(Exception e){Console.Error.WriteLine("Fixture refused or failed: "+e.GetType().Name);return 1;}
    }
}
