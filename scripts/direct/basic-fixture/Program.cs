using Azure.Core;
using Azure.Identity;
using Azure.Messaging.ServiceBus;
using Intelliman.Contracts.Direct;
using Microsoft.Extensions.DependencyInjection;
using Niobium.Messaging.Dapr;
using Niobium.Messaging.ServiceBus;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

internal static class Program
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    {
        RespectNullableAnnotations = true, RespectRequiredConstructorParameters = true,
        AllowDuplicateProperties = false, PropertyNameCaseInsensitive = false
    };
    private const string Namespace = "intelliman-sb-test.servicebus.windows.net";
    private const int Port = 35116;
    private const string Component = "im116-fixture-bus";

    private sealed record Identity(Guid ClientId, Guid PrincipalId);
    private sealed record Manifest(Guid TenantId, Guid SubscriptionId, string Queue, string QueueResourceId,
        Identity Publisher, Identity Receiver, string DaprBinary, string DaprBinarySha256);
    private sealed record Envelope(string Specversion, string Id, string Source, string Type, string Topic,
        string Pubsubname, JsonElement Data,
        [property: System.Text.Json.Serialization.JsonPropertyName("data_base64")] JsonElement DataBase64 = default,
        string? Datacontenttype = null);
    private static void Require(bool valid) { if (!valid) throw new InvalidOperationException("Fixture assertion failed."); }
    private static string Hash(ReadOnlySpan<byte> bytes) => Convert.ToHexStringLower(SHA256.HashData(bytes));
    private static string QueueId(Guid subscription, string queue) =>
        $"/subscriptions/{subscription:D}/resourceGroups/rg-intelliman-test/providers/Microsoft.ServiceBus/namespaces/intelliman-sb-test/queues/{queue}";
    private static void Validate(Manifest m)
    {
        Require(m.TenantId != Guid.Empty && m.SubscriptionId != Guid.Empty &&
            Regex.IsMatch(m.Queue, @"\Aim116-[a-f0-9]{16}\z") &&
            m.QueueResourceId == QueueId(m.SubscriptionId, m.Queue) &&
            m.Publisher.ClientId != Guid.Empty && m.Receiver.ClientId != Guid.Empty &&
            m.Publisher.PrincipalId != Guid.Empty && m.Receiver.PrincipalId != Guid.Empty &&
            m.Publisher != m.Receiver && m.Publisher.PrincipalId != m.Receiver.PrincipalId &&
            m.Publisher.ClientId != m.Receiver.ClientId && Path.IsPathFullyQualified(m.DaprBinary) &&
            Regex.IsMatch(m.DaprBinarySha256, @"\A[a-f0-9]{64}\z"));
    }

    private static string FixtureTable(Manifest m, string table) => table switch
    {
        "PublicationIntents" => "Im116Pub" + m.Queue[6..],
        "TargetDeliveries" => "Im116Target" + m.Queue[6..],
        "DeadLetterRepairIntents" => "Im116Repair" + m.Queue[6..],
        _ => throw new InvalidOperationException("Fixture table scope denied.")
    };
    private static string[] FixtureTables(Manifest m) => new[] {"PublicationIntents","TargetDeliveries","DeadLetterRepairIntents"}.Select(t=>FixtureTable(m,t)).ToArray();

    private static DispatchPostCommand Command(string queue, string label)
    {
        DateTimeOffset time = new(2026, 1, 1, 0, 0, 0, TimeSpan.Zero);
        return DispatchPostCommand.Create("fixture-route", queue,
            new RelayPost(new SourceIdentity(SourceKind.FacebookPage, "fictional-fixture"), label,
                time,time,"synthetic-only",[]), [new DestinationReference("fictional-target")]);
    }
    private static bool Match(ReadOnlyMemory<byte> bytes, Manifest m, DispatchPostCommand expected)
    {
        try
        {
            if (bytes.Length > ServiceBusDeadLetterInspector.MaximumBodyBytes) return false;
            var e = JsonSerializer.Deserialize<Envelope>(bytes.Span, Json);
            if (e is null || e.Specversion != "1.0" || e.Source != m.Queue || e.Topic != m.Queue ||
                e.Pubsubname != Component || e.Type != "com.dapr.event.sent" ||
                string.IsNullOrWhiteSpace(e.Id) || e.Id.Length > 128 || e.DataBase64.ValueKind != JsonValueKind.Undefined ||
                e.Data.ValueKind != JsonValueKind.Object || (e.Datacontenttype != null &&
                (!System.Net.Http.Headers.MediaTypeHeaderValue.TryParse(e.Datacontenttype, out var media) ||
                 !string.Equals(media.MediaType,"application/json",StringComparison.OrdinalIgnoreCase)))) return false;
            var command = e.Data.Deserialize<DispatchPostCommand>(new JsonSerializerOptions(Json)
            { UnmappedMemberHandling = System.Text.Json.Serialization.JsonUnmappedMemberHandling.Disallow });
            return command != null && JsonSerializer.Serialize(command,Json) == JsonSerializer.Serialize(expected,Json);
        }
        catch (Exception e) when (e is JsonException or ArgumentException or InvalidOperationException) { return false; }
    }
    private static byte[] Malformed(Manifest m) => Encoding.UTF8.GetBytes("{\"fixture\":\"" + m.Queue + "\"}");
    private static string ComponentYaml(Manifest m) => $"""
        apiVersion: dapr.io/v1alpha1
        kind: Component
        metadata:
          name: {Component}
        spec:
          type: pubsub.azure.servicebus.queues
          version: v1
          metadata:
          - name: namespaceName
            value: "{Namespace}"
          - name: azureClientId
            value: "{m.Publisher.ClientId:D}"
          - name: azureAuthMethods
            value: "managedidentity"
          - name: disableEntityManagement
            value: "true"
          - name: allowedTopics
            value: "{m.Queue}"
        scopes:
          - {m.Queue}
        """;

    private static async Task<ManagedIdentityCredential> Credential(Manifest m, Identity i, CancellationToken token)
    {
        var cred = new ManagedIdentityCredential(ManagedIdentityId.FromUserAssignedClientId(i.ClientId.ToString("D")));
        var access = await cred.GetTokenAsync(new TokenRequestContext(["https://servicebus.azure.net/.default"]), token);
        var part = access.Token.Split('.')[1].Replace('-', '+').Replace('_', '/');
        part = part.PadRight((part.Length + 3) / 4 * 4, '=');
        using var doc = JsonDocument.Parse(Convert.FromBase64String(part));
        Require(doc.RootElement.GetProperty("tid").GetGuid() == m.TenantId &&
                doc.RootElement.GetProperty("oid").GetGuid() == i.PrincipalId);
        return cred;
    }

    private static async Task Run(Manifest m, CancellationToken token)
    {
        Validate(m);
        Require(Hash(await File.ReadAllBytesAsync(m.DaprBinary, token)) == m.DaprBinarySha256);
        // Refuse pre-existing local listeners. Never use a pre-existing Dapr session.
        foreach(int port in new[] {Port,50116,50117,9116}) { using var listener = new TcpListener(IPAddress.Loopback, port); listener.Start(); }
        var senderCredential = await Credential(m,m.Publisher,token);
        var receiverCredential = await Credential(m,m.Receiver,token);
        var options = new ServiceBusClientOptions { TransportType = ServiceBusTransportType.AmqpWebSockets };
        await using var senderClient = new ServiceBusClient(Namespace,senderCredential,options);
        await using var receiverClient = new ServiceBusClient(Namespace,receiverCredential,options);
        await using var receiver = receiverClient.CreateReceiver(m.Queue,new ServiceBusReceiverOptions
        { ReceiveMode = ServiceBusReceiveMode.PeekLock, PrefetchCount = 0 });
        var inspector = new ServiceBusDeadLetterInspector(receiverClient,Namespace,m.Queue);
        Require((await receiver.PeekMessagesAsync(1,0,token)).Count == 0 &&
                (await inspector.PeekAsync(0,1,token)).Count == 0);
        string dir = Directory.CreateTempSubdirectory("im116-private-").FullName;
        Process? sidecar = null;
        try
        {
            await File.WriteAllTextAsync(Path.Combine(dir,"component.yaml"),ComponentYaml(m),token);
            ProcessStartInfo start = new(m.DaprBinary) { UseShellExecute = false, RedirectStandardOutput = true, RedirectStandardError = true };
            foreach(string arg in new[] {"--app-id",m.Queue,"--resources-path",dir,"--dapr-listen-addresses","127.0.0.1",
                "--dapr-http-port",Port.ToString(),"--dapr-grpc-port","50116","--dapr-internal-grpc-port","50117","--metrics-port","9116"}) start.ArgumentList.Add(arg);
            // Suppress provider/runtime output; never persist credentials, message bodies or raw identifiers.
            sidecar = Process.Start(start) ?? throw new InvalidOperationException("Dapr startup failed.");
            sidecar.OutputDataReceived += (_,_) => {}; sidecar.ErrorDataReceived += (_,_) => {};
            sidecar.BeginOutputReadLine(); sidecar.BeginErrorReadLine();
            using var health = new HttpClient(new HttpClientHandler {UseProxy=false,AllowAutoRedirect=false});
            bool ready = false;
            for(int i=0;i<40&&!ready;i++)
            {
                Require(!sidecar.HasExited);
                try { using var r=await health.GetAsync($"http://127.0.0.1:{Port}/v1.0/healthz/outbound",token); ready=r.IsSuccessStatusCode; }
                catch(HttpRequestException) {}
                if(!ready) await Task.Delay(500,token);
            }
            Require(ready);
            using var services = new ServiceCollection().AddDaprQueuePublisher(new DaprQueue<DispatchPostCommand>(Component,m.Queue),Port).BuildServiceProvider();
            var publisher = services.GetRequiredService<IDaprQueuePublisher<DispatchPostCommand>>();
            var success=Command(m.Queue,"success"); await publisher.PublishAsync(success,token);
            var first=await Receive(receiver,token); Require(Match(first.Body.ToMemory(),m,success));
            await receiver.CompleteMessageAsync(first,token);
            var transient=Command(m.Queue,"transient"); await publisher.PublishAsync(transient,token);
            first=await Receive(receiver,token); Require(Match(first.Body.ToMemory(),m,transient) && first.DeliveryCount==1);
            await receiver.AbandonMessageAsync(first,cancellationToken:token);
            var second=await Receive(receiver,token);
            Require(second.SequenceNumber==first.SequenceNumber && second.DeliveryCount==2 && Match(second.Body.ToMemory(),m,transient));
            await receiver.CompleteMessageAsync(second,token);
            await using var sender=senderClient.CreateSender(m.Queue);
            await sender.SendMessageAsync(new ServiceBusMessage(Malformed(m)) { MessageId="im116-malformed-"+m.Queue },token);
            var invalid=await Receive(receiver,token); Require(invalid.Body.ToMemory().Span.SequenceEqual(Malformed(m)));
            await receiver.DeadLetterMessageAsync(invalid,"FixtureMalformed","Synthetic malformed fixture only",token);
            var exhausted=Command(m.Queue,"exhausted"); await publisher.PublishAsync(exhausted,token);
            long sequence=-1;
            for(int attempt=1;attempt<=3;attempt++)
            {
                var msg=await Receive(receiver,token);
                Require(Match(msg.Body.ToMemory(),m,exhausted) && msg.DeliveryCount==attempt && (sequence<0 || sequence==msg.SequenceNumber));
                sequence=msg.SequenceNumber;
                await receiver.AbandonMessageAsync(msg,cancellationToken:token);
            }
            IReadOnlyList<ServiceBusDeadLetter> rows=[];
            for(int i=0;i<20 && rows.Count!=2;i++)
            {
                rows=await inspector.PeekAsync(0,3,token);
                Require(rows.Count<=2);
                if(rows.Count!=2) await Task.Delay(500,token);
            }
            Require(rows.Count==2);
            var malformed=rows.Single(r=>r.Body.Span.SequenceEqual(Malformed(m)));
            var delivery=rows.Single(r=>Match(r.Body,m,exhausted));
            Require(malformed.Reason=="FixtureMalformed" && delivery.Reason=="MaxDeliveryCountExceeded" && delivery.SequenceNumber==sequence && delivery.DeliveryCount>=3);
            foreach(var row in rows)
            {
                var repeated=await inspector.PeekAsync(row.SequenceNumber,1,token);
                Require(repeated.Count==1 && repeated[0].SequenceNumber==row.SequenceNumber &&
                    repeated[0].MessageIdSha256==row.MessageIdSha256 && Hash(repeated[0].Body.Span)==Hash(row.Body.Span));
                Console.WriteLine(JsonSerializer.Serialize(new {row.SequenceNumber,row.MessageIdSha256,
                    BodySha256=Hash(row.Body.Span),Length=row.Body.Length,row.DeliveryCount,
                    Classification=row==delivery?"delivery-limit":"fixture-malformed"}));
            }
            Require((await inspector.PeekAsync(0,3,token)).Count==2 && (await receiver.PeekMessagesAsync(1,0,token)).Count==0);
            Console.WriteLine("PASS fixture broker/Dapr-publisher/native inspector; DLQ preserved; separate admin counts and cleanup required.");
        }
        finally
        {
            if(sidecar!=null) { if(!sidecar.HasExited) sidecar.Kill(entireProcessTree:true); await sidecar.WaitForExitAsync(); sidecar.Dispose(); }
            Directory.Delete(dir,true);
        }
    }
    private static async Task<ServiceBusReceivedMessage> Receive(ServiceBusReceiver receiver,CancellationToken token) =>
        await receiver.ReceiveMessageAsync(TimeSpan.FromSeconds(15),token) ?? throw new InvalidOperationException("Fixture receive timed out.");

    private static void SelfTest()
    {
        Guid t=Guid.NewGuid(),s=Guid.NewGuid(); string q="im116-0123456789abcdef";
        var m=new Manifest(t,s,q,QueueId(s,q),new(Guid.NewGuid(),Guid.NewGuid()),new(Guid.NewGuid(),Guid.NewGuid()),"/fixture/daprd",new('0',64));
        Validate(m);
        var command=Command(q,"exhausted");
        byte[] envelope=JsonSerializer.SerializeToUtf8Bytes(new {specversion="1.0",id="fictional-id",source=q,type="com.dapr.event.sent",topic=q,pubsubname=Component,data=command},Json);
        Require(Match(envelope,m,command)); Require(!Match(envelope,m,Command(q,"success")));
        Require(!Match(Malformed(m),m,command));
        Require(!Match(Encoding.UTF8.GetBytes(Encoding.UTF8.GetString(envelope).Replace("\"topic\":\""+q+"\"","\"topic\":\"dispatchpostcommand\"")),m,command));
        foreach(var bad in new[] {m with {Queue="dispatchpostcommand"},m with {QueueResourceId=QueueId(s,"dispatchpostcommand")},m with {Receiver=m.Publisher}})
        { bool rejected=false;try{Validate(bad);}catch(InvalidOperationException){rejected=true;}Require(rejected); }
        Require(FixtureTables(m).Distinct().Count()==3 && FixtureTables(m).All(n=>n.EndsWith(q[6..]) && !n.Contains('-')));
        bool denied=false;try{FixtureTable(m,"SourceObservations");}catch(InvalidOperationException){denied=true;}Require(denied);
        Require(ComponentYaml(m).Contains(q) && !ComponentYaml(m).Contains("dispatchpostcommand"));
        Console.WriteLine("PASS offline fixture scope, exact command/topic, malformed refusal and resource alias tests; no Azure calls.");
    }
    public static async Task<int> Main(string[] args)
    {
        try
        {
            if(args.Length==1 && args[0]=="--self-test") { SelfTest(); return 0; }
            if(args.Length!=2 || args[0]!="--execute") return 2;
            var m=JsonSerializer.Deserialize<Manifest>(await File.ReadAllTextAsync(args[1]),Json) ?? throw new InvalidDataException();
            using var budget=new CancellationTokenSource(TimeSpan.FromMinutes(3));
            await Run(m,budget.Token); return 0;
        }
        catch(Exception e) { Console.Error.WriteLine("Fixture refused or failed: "+e.GetType().Name); return 1; }
    }
}
