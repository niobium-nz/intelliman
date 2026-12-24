using Azure.Core;
using Azure.Identity;
using Azure.Messaging.ServiceBus;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Recovery;
using Microsoft.Extensions.DependencyInjection;
using Niobium.Messaging.Dapr;
using Niobium.Messaging.ServiceBus;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text.Json;
using System.Text.Json.Serialization;

internal static class Program
{
    private const int Port=35116;
    private static readonly JsonSerializerOptions Json=new(JsonSerializerDefaults.Web)
    {
        RespectNullableAnnotations=true,RespectRequiredConstructorParameters=true,AllowDuplicateProperties=false,
        PropertyNameCaseInsensitive=false,UnmappedMemberHandling=JsonUnmappedMemberHandling.Disallow
    };
    private static string ComponentYaml(Manifest manifest)=>$"""
apiVersion: dapr.io/v1alpha1
kind: Component
metadata:
  name: {Scenario.Component}
spec:
  type: pubsub.azure.servicebus.queues
  version: v1
  metadata:
  - name: namespaceName
    value: "{manifest.FullyQualifiedNamespace}"
  - name: azureClientId
    value: "{manifest.Publisher.ClientId:D}"
  - name: azureAuthMethods
    value: "managedidentity"
  - name: disableEntityManagement
    value: "true"
  - name: allowedTopics
    value: "{Manifest.Queue}"
scopes:
  - {manifest.AppId}
""";
    private static async Task<ManagedIdentityCredential> Credential(Manifest manifest,FixtureIdentity identity,string audience,CancellationToken token)
    {
        var cred=new ManagedIdentityCredential(ManagedIdentityId.FromUserAssignedClientId(identity.ClientId.ToString("D")));
        var access=await cred.GetTokenAsync(new TokenRequestContext([audience]),token);
        var part=access.Token.Split('.')[1].Replace('-','+').Replace('_','/');
        part=part.PadRight((part.Length+3)/4*4,'=');
        using var doc=JsonDocument.Parse(Convert.FromBase64String(part));
        Scenario.Require(doc.RootElement.GetProperty("tid").GetGuid()==manifest.TenantId&&doc.RootElement.GetProperty("oid").GetGuid()==identity.PrincipalId);
        return cred;
    }
    private static async Task Run(Manifest manifest,CancellationToken token)
    {
        // Strict scope before any credential lookup or data operation.
        manifest.Validate();
        Scenario.Require(Scenario.Hash(await File.ReadAllBytesAsync(manifest.DaprBinary,token))==Manifest.DaprDigest);
        foreach(int port in new[]{Port,50116,50117,9116})
        { using var probe=new TcpListener(IPAddress.Loopback,port);probe.Start(); }
        var senderCred=await Credential(manifest,manifest.Publisher,"https://servicebus.azure.net/.default",token);
        var workerCred=await Credential(manifest,manifest.Worker,"https://servicebus.azure.net/.default",token);
        _=await Credential(manifest,manifest.Worker,"https://storage.azure.com/.default",token);
        var options=new ServiceBusClientOptions{TransportType=ServiceBusTransportType.AmqpWebSockets,RetryOptions=new ServiceBusRetryOptions{MaxRetries=0}};
        await using var senderClient=new ServiceBusClient(manifest.FullyQualifiedNamespace,senderCred,options);
        await using var workerClient=new ServiceBusClient(manifest.FullyQualifiedNamespace,workerCred,options);
        await using var sender=senderClient.CreateSender(Manifest.Queue);
        await using var receiver=workerClient.CreateReceiver(Manifest.Queue,new ServiceBusReceiverOptions{ReceiveMode=ServiceBusReceiveMode.PeekLock,PrefetchCount=0});
        var inspector=new ServiceBusDeadLetterInspector(workerClient,manifest.FullyQualifiedNamespace,Manifest.Queue);
        Scenario.Require((await receiver.PeekMessagesAsync(1,0,token)).Count==0&&(await inspector.PeekAsync(0,1,token)).Count==0);
        var storage=new FixtureStorage(manifest,workerCred);
        await storage.RequireEmptyAsync(token);
        string dir=Directory.CreateTempSubdirectory("im116b-private-").FullName;
        Process? sidecar=null;
        try
        {
            await File.WriteAllTextAsync(Path.Combine(dir,"component.yaml"),ComponentYaml(manifest),token);
            ProcessStartInfo start=new(manifest.DaprBinary){UseShellExecute=false,RedirectStandardOutput=true,RedirectStandardError=true};
            foreach(string arg in new[]{"--app-id",manifest.AppId,"--resources-path",dir,"--dapr-listen-addresses","127.0.0.1",
                "--dapr-http-port",Port.ToString(),"--dapr-grpc-port","50116","--dapr-internal-grpc-port","50117","--metrics-port","9116"})
                start.ArgumentList.Add(arg);
            sidecar=Process.Start(start)??throw new InvalidOperationException("Fixture Dapr failed.");
            sidecar.OutputDataReceived+=(_,_)=>{};sidecar.ErrorDataReceived+=(_,_)=>{};
            sidecar.BeginOutputReadLine();sidecar.BeginErrorReadLine();
            using var health=new HttpClient(new HttpClientHandler{UseProxy=false,AllowAutoRedirect=false});
            bool ready=false;
            for(int i=0;i<40&&!ready;i++)
            {
                Scenario.Require(!sidecar.HasExited);
                try{using var r=await health.GetAsync($"http://127.0.0.1:{Port}/v1.0/healthz/outbound",token);ready=r.IsSuccessStatusCode;}
                catch(HttpRequestException){}
                if(!ready)await Task.Delay(500,token);
            }
            Scenario.Require(ready);
            using var services=new ServiceCollection().AddDaprQueuePublisher(new DaprQueue<DispatchPostCommand>(Scenario.Component,Manifest.Queue),Port).BuildServiceProvider();
            await new Scenario(storage,manifest,receiver,sender,inspector,services.GetRequiredService<IDaprQueuePublisher<DispatchPostCommand>>()).Run(token);
        }
        finally
        {
            if(sidecar!=null){if(!sidecar.HasExited)sidecar.Kill(entireProcessTree:true);await sidecar.WaitForExitAsync();sidecar.Dispose();}
            Directory.Delete(dir,true);
        }
    }
    private static void SelfTest()
    {
        const string nonce="0123456789abcdef";Guid sub=Guid.NewGuid();var ns=Manifest.NamespaceId(sub,nonce);
        var m=new Manifest(Guid.NewGuid(),sub,nonce,ns,ns+"/queues/"+Manifest.Queue,"im116b-"+nonce,
            "Im116bPub"+nonce,"Im116bTarget"+nonce,"Im116bRepair"+nonce,new(Guid.NewGuid(),Guid.NewGuid()),
            new(Guid.NewGuid(),Guid.NewGuid()),"/tmp/im116b/bin/daprd",Manifest.DaprDigest);
        m.Validate();
        Scenario.Require(m.FullyQualifiedNamespace=="im116b-"+nonce+".servicebus.windows.net"&&m.Tables.Distinct().Count()==3);
        foreach(var bad in new[]{m with{NamespaceResourceId=ns.Replace("im116b-"+nonce,"intelliman-sb-test")},
            m with{QueueResourceId=ns+"/queues/im116-"+nonce},m with{Container="intelliman-media"},m with{PublicationTable=PublicationIntent.Table},
            m with{Worker=m.Publisher},m with{DaprBinary="/tmp/other/daprd"}})
        {
            bool refused=false;try{bad.Validate();}catch(InvalidOperationException){refused=true;}Scenario.Require(refused);
        }
        bool reject=false;try{_=m.Table("SourceObservations");}catch(InvalidOperationException){reject=true;}Scenario.Require(reject);
        var t=DateTimeOffset.UnixEpoch.AddDays(1);
        var cmd=DispatchPostCommand.Create("fixture-route",m.NamespaceName,new(new(SourceKind.FacebookPage,"fictional"),"fictional",t,t,"synthetic",[]),
            [new("fictional-fixture-target","fictional-fixture-account")]);
        byte[] Wrap(string topic)=>JsonSerializer.SerializeToUtf8Bytes(new{specversion="1.0",id="fictional",source=m.AppId,type="com.dapr.event.sent",
            topic,pubsubname=Scenario.Component,data=cmd},Json);
        var decoder=new DaprDispatchDeadLetterDecoder(m.AppId,Scenario.Component);
        Scenario.Require(decoder.DecodeJobId(Scenario.Scope,Wrap(Manifest.Queue))==cmd.JobId);
        Scenario.Require(decoder.DecodeJobId(Scenario.Scope,Wrap("im116-"+nonce))==null);
        Scenario.Require(ComponentYaml(m).Contains(m.FullyQualifiedNamespace,StringComparison.Ordinal)&&!ComponentYaml(m).Contains("intelliman-sb-test",StringComparison.Ordinal));
        Console.WriteLine("PASS offline Phase B scope, canonical original topic, nonce maps and denial checks; no Azure calls.");
    }
    public static async Task<int> Main(string[] args)
    {
        try
        {
            if(args.Length==1&&args[0]=="--self-test"){SelfTest();return 0;}
            if(args.Length!=2||args[0]!="--execute")return 2;
            var manifest=JsonSerializer.Deserialize<Manifest>(await File.ReadAllTextAsync(args[1]),Json)??throw new InvalidDataException();
            using var budget=new CancellationTokenSource(TimeSpan.FromMinutes(4));
            await Run(manifest,budget.Token);return 0;
        }
        catch(Exception e){Console.Error.WriteLine("Phase B fixture refused or failed: "+e.GetType().Name);return 1;}
    }
}
