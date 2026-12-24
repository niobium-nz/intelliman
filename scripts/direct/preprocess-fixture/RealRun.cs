#if !FIXTURE_OFFLINE
using Azure.Core;
using Azure.Identity;
using Azure.Messaging.ServiceBus;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Preprocessing;
using Intelliman.Core.Direct;
using Intelliman.Core.Preprocessing;
using Intelliman.Server.Preprocessing;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.File;
using Niobium.Messaging.Dapr;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text.Json;

internal static class RealRun
{
    private const int EdgePort=35126,WorkerPort=35127;
    private static async Task<ManagedIdentityCredential> Credential(Manifest m,FixtureIdentity identity,CancellationToken token)
    {
        var cred=new ManagedIdentityCredential(ManagedIdentityId.FromUserAssignedClientId(identity.ClientId.ToString("D")));
        // Verify only claims of the explicitly selected fixture identity; never log or export tokens.
        foreach(var audience in new[]{"https://servicebus.azure.net/.default","https://storage.azure.com/.default"})
        {
            var access=await cred.GetTokenAsync(new TokenRequestContext([audience]),token);string part=access.Token.Split('.')[1].Replace('-','+').Replace('_','/');part=part.PadRight((part.Length+3)/4*4,'=');using var claims=JsonDocument.Parse(Convert.FromBase64String(part));FixtureProgram.Check(claims.RootElement.GetProperty("tid").GetGuid()==m.TenantId&&claims.RootElement.GetProperty("oid").GetGuid()==identity.PrincipalId,"fixture identity claims");
        }
        return cred;
    }
    internal static async Task Run(Manifest m,CancellationToken token)
    {
        m.Validate();FixtureProgram.Check(FixtureProgram.Hash(await File.ReadAllBytesAsync(m.DaprBinary,token))==Manifest.DaprDigest,"pinned dapr binary");
        foreach(int port in new[]{EdgePort,WorkerPort,50126,50127,50128,50129,9126,9127}){using var probe=new TcpListener(IPAddress.Loopback,port);probe.Start();}
        var edgeCred=await Credential(m,m.Edge,token);var workerCred=await Credential(m,m.Worker,token);var dispatcherCred=await Credential(m,m.Dispatcher,token);
        Console.WriteLine("STAGE exact fixture identity and scope verified");
        var edge=new FixtureStorage(m,edgeCred,"edge");var worker=new FixtureStorage(m,workerCred,"worker");var dispatcher=new FixtureStorage(m,dispatcherCred,"dispatcher");await dispatcher.RequireEmptyAsync(token);
        var options=new ServiceBusClientOptions {TransportType=ServiceBusTransportType.AmqpWebSockets,RetryOptions=new ServiceBusRetryOptions{MaxRetries=0,TryTimeout=TimeSpan.FromSeconds(15)}};
        await using var inputClient=new ServiceBusClient(m.FullyQualifiedNamespace,workerCred,options);await using var outputClient=new ServiceBusClient(m.FullyQualifiedNamespace,dispatcherCred,options);
        await using var inputReceiver=inputClient.CreateReceiver(Manifest.InputQueue,new ServiceBusReceiverOptions{ReceiveMode=ServiceBusReceiveMode.PeekLock,PrefetchCount=0});await using var outputReceiver=outputClient.CreateReceiver(Manifest.OutputQueue,new ServiceBusReceiverOptions{ReceiveMode=ServiceBusReceiveMode.PeekLock,PrefetchCount=0});
        await using var inputDlq=inputClient.CreateReceiver(Manifest.InputQueue,new ServiceBusReceiverOptions{SubQueue=SubQueue.DeadLetter,ReceiveMode=ServiceBusReceiveMode.PeekLock,PrefetchCount=0});await using var outputDlq=outputClient.CreateReceiver(Manifest.OutputQueue,new ServiceBusReceiverOptions{SubQueue=SubQueue.DeadLetter,ReceiveMode=ServiceBusReceiveMode.PeekLock,PrefetchCount=0});
        foreach(var receiver in new[]{inputReceiver,outputReceiver,inputDlq,outputDlq})FixtureProgram.Check((await receiver.PeekMessagesAsync(1,0,token)).Count==0,"initial fixture queue empty");
        await using var edgeDapr=await Sidecar.Start(m,m.Edge,m.EdgeApp,m.EdgeComponent,Manifest.InputQueue,EdgePort,50126,50127,9126,token);await using var workerDapr=await Sidecar.Start(m,m.Worker,PreprocessRegistration.AppId,PreprocessRegistration.Component,Manifest.OutputQueue,WorkerPort,50128,50129,9127,token);
        Console.WriteLine("STAGE empty isolated storage/queues and both Dapr publishers ready");
        using var edgeServices=new ServiceCollection().AddDaprQueuePublisher(new DaprQueue<PreprocessPostCommand>(m.EdgeComponent),EdgePort).BuildServiceProvider();var edgePublisher=edgeServices.GetRequiredService<IDaprQueuePublisher<PreprocessPostCommand>>();
        var clock=new FixtureProgram.Clock(new DateTimeOffset(2026,12,25,0,0,0,TimeSpan.Zero));var model=new FixtureProgram.ScriptedFactory();var fault=new KnownFailure();
        var setup=FixtureProgram.Host(m,WorkerPort,model);var root=setup.Configuration.GetSection("Intelliman");var routes=PreprocessRouteSettings.Read(root,Enum.GetValues<SourceKind>(),true,true);
        var good=FixtureProgram.Command(routes.Edge,routes.Preprocess,"valid-fixture");var bad=FixtureProgram.Command(routes.Edge,routes.Preprocess,"invalid-fixture");FixtureProgram.Check(good.JobId!=bad.JobId,"distinct fictional jobs");
        var source=new PreprocessSourceOutbox(edge.Inputs(),edge.Payloads(),(_,_)=>throw new InvalidOperationException("text-only fixture"),edgePublisher.PublishAsync,clock,routes.Preprocess);
        FixtureProgram.Check(await source.SignalAsync(good,token),"edge captures original and Dapr publish");var goodKey=SourceObservation.Identity(good.Original.Post.Source,good.Original.Post.ProviderPostId);var badKey=SourceObservation.Identity(bad.Original.Post.Source,bad.Original.Post.ProviderPostId);
        var captured=await edge.Inputs().ReadAsync(goodKey.Source,goodKey.Post,token)??throw new InvalidDataException("edge input missing");FixtureProgram.Check(captured.Intent.State==PublicationIntent.Ready&&captured.Intent.PayloadSha256==FixtureProgram.Hash(PreprocessSourceOutbox.Encode(good)),"input custody before consume");
        Console.WriteLine("STAGE original input/blob persisted and typed Dapr handoff confirmed");
        await using(var app=await StartHost(setup,worker,clock,fault,token))
        {
            using var callback=app.GetTestClient();var first=await Receive(inputReceiver,token);FixtureProgram.Check(await Deliver(callback,first.Body.ToMemory(),token)=="SUCCESS","actual host accepted input custody");await inputReceiver.CompleteMessageAsync(first,token);
            var input=await worker.Inputs().ReadAsync(goodKey.Source,goodKey.Post,token);var output=await worker.Dispatch().ReadAsync(goodKey.Source,goodKey.Post,token);var saved=await worker.Results().ReadAsync(good.JobId,token);FixtureProgram.Check(input?.Intent.State==PublicationIntent.Acknowledged&&input.Intent.Attempts==1&&output?.Intent.State==PublicationIntent.Publishing&&output.Intent.Attempts==1&&saved?.Dispatch.Post.Text=="Rewritten 15 NZD valid-fixture."&&model.Good==1&&fault.Attempts==1&&fault.Actual==0,"rewrite/dispatch persisted before known refused send");FixtureProgram.Check((await outputReceiver.PeekMessagesAsync(1,0,token)).Count==0,"no dispatch before recovery");
            // Deliberate duplicate of the exact already captured input; physical broker message, actual callback idempotence.
            await edgePublisher.PublishAsync(good,token);var duplicate=await Receive(inputReceiver,token);FixtureProgram.Check(await Deliver(callback,duplicate.Body.ToMemory(),token)=="SUCCESS","duplicate actual typed input acknowledged");await inputReceiver.CompleteMessageAsync(duplicate,token);FixtureProgram.Check(model.Good==1&&fault.Attempts==1,"duplicate never rewrites or sends");
            FixtureProgram.Check(await source.SignalAsync(bad,token),"invalid test input captured and handed off");var invalid=await Receive(inputReceiver,token);FixtureProgram.Check(await Deliver(callback,invalid.Body.ToMemory(),token)=="RETRY","actual invalid typed model output rejected");var blocked=await worker.Inputs().ReadAsync(badKey.Source,badKey.Post,token);FixtureProgram.Check(blocked?.Intent.State==PublicationIntent.ActionRequired&&blocked.Intent.Problem==PublicationIntent.InvalidPayload&&await worker.Results().ReadAsync(bad.JobId,token)==null&&await worker.Dispatch().ReadAsync(badKey.Source,badKey.Post,token)==null&&model.Invalid==1,"no rewrite or outbox on invalid result");
            // Fixture settlement only, not a claim that managed Dapr retry exhaustion ran.
            await inputReceiver.DeadLetterMessageAsync(invalid,"fixture-invalid-result",cancellationToken:token);var retained=await inputDlq.PeekMessagesAsync(2,0,token);FixtureProgram.Check(retained.Count==1&&retained[0].Body.ToMemory().Span.SequenceEqual(invalid.Body.ToMemory().Span),"preserved exact invalid original DLQ");
        }
        Console.WriteLine("STAGE actual callback persisted rewrite/outbox, duplicate idempotent, invalid result retained in DLQ");
        clock.Now=clock.Now.AddMinutes(3);
        // Actual DI host is reconstructed: no old worker, rewrite service or outbox object survives.
        await using(var restarted=await StartHost(FixtureProgram.Host(m,WorkerPort,model),worker,clock,fault,token))
        {
            await using var scope=restarted.Services.CreateAsyncScope();var outbox=scope.ServiceProvider.GetRequiredService<PublicationOutbox>();FixtureProgram.Check(await outbox.TryPublishAsync(goodKey.Source,goodKey.Post,TimeSpan.FromMinutes(2),token,routes.Edge.Admits),"recovered durable typed dispatch publication");FixtureProgram.Check(model.Calls==2&&fault.Attempts==2&&fault.Actual==1,"no second model invocation on recovery");FixtureProgram.Check(!await outbox.TryPublishAsync(goodKey.Source,goodKey.Post,TimeSpan.FromMinutes(2),token,routes.Edge.Admits),"acknowledged output cannot republish");
        }
        Console.WriteLine("STAGE restarted host recovered exactly one durable next-hop publication");
        var handoff=await Receive(outputReceiver,token);var rewritten=DeserializeEnvelope<DispatchPostCommand>(handoff.Body.ToMemory(),PreprocessRegistration.AppId,PreprocessRegistration.Component,Manifest.OutputQueue);
        var custody=new PreprocessDispatchCustody(routes.Preprocess,dispatcher.Inputs(),dispatcher.Payloads(),dispatcher.Results());await custody.VerifyAsync(rewritten,token);
        var sourceRead=await dispatcher.Inputs().ReadAsync(goodKey.Source,goodKey.Post,token)??throw new InvalidDataException("source row absent");var blockedRead=await dispatcher.Inputs().ReadAsync(badKey.Source,badKey.Post,token)??throw new InvalidDataException("blocked row absent");var result=await dispatcher.Results().ReadAsync(good.JobId,token)??throw new InvalidDataException("saved rewrite absent");var dispatch=await dispatcher.Dispatch().ReadAsync(goodKey.Source,goodKey.Post,token)??throw new InvalidDataException("dispatch row absent");
        byte[] dispatchBytes=await dispatcher.Payloads().ReadAsync(dispatch.Intent.PayloadSha256,dispatch.Intent.PayloadLength,token);var frozen=PublicationIntentTransitions.Decode(dispatch.Intent,dispatchBytes);FixtureProgram.Check(dispatch.Intent.State==PublicationIntent.Acknowledged&&dispatch.Intent.Attempts==2&&sourceRead.Intent.State==PublicationIntent.Acknowledged&&blockedRead.Intent.State==PublicationIntent.ActionRequired&&result.ProfileId==good.ProfileId&&result.ProfileVersion==good.ProfileVersion&&result.ProviderConfiguration?.StartsWith("OpenAI:fixture-model:",StringComparison.Ordinal)==true&&JsonSerializer.Serialize(frozen,FixtureProgram.Json)==JsonSerializer.Serialize(rewritten,FixtureProgram.Json)&&rewritten.JobId==good.JobId&&rewritten.Post.Text=="Rewritten 15 NZD valid-fixture.","dispatcher exact frozen typed result");
        var tampered=DispatchPostCommand.Create(rewritten.RouteId,rewritten.ConfigurationVersion,new(rewritten.Post.Source,rewritten.Post.ProviderPostId,rewritten.Post.CreatedAt,rewritten.Post.ObservedAt,"changed 15 NZD",rewritten.Post.Media,rewritten.Post.Permalink),rewritten.Destinations);bool denied=false;try{await custody.VerifyAsync(tampered,token);}catch(InvalidDataException){denied=true;}FixtureProgram.Check(denied,"dispatcher rejects changed rewritten contents");
        await outputReceiver.CompleteMessageAsync(handoff,token);FixtureProgram.Check((await inputReceiver.PeekMessagesAsync(1,0,token)).Count==0&&(await outputReceiver.PeekMessagesAsync(1,0,token)).Count==0&&(await outputDlq.PeekMessagesAsync(1,0,token)).Count==0&&(await inputDlq.PeekMessagesAsync(2,0,token)).Count==1,"exact final queue custody");
        byte[] goodBytes=PreprocessSourceOutbox.Encode(good),badBytes=PreprocessSourceOutbox.Encode(bad),resultBytes=JsonSerializer.SerializeToUtf8Bytes(result,JsonSerializerOptions.Web);
        await dispatcher.VerifyInventoryAsync(new(){[PreprocessInputRecord.Table]=[(goodKey.Source,goodKey.Post),(badKey.Source,badKey.Post)],[RewriteResultRecord.Table]=[(RewriteResultRecord.Partition,good.JobId)],[PublicationIntent.Table]=[(goodKey.Source,goodKey.Post)]},new(){[FixtureProgram.Hash(goodBytes)]=goodBytes,[FixtureProgram.Hash(badBytes)]=badBytes,[FixtureProgram.Hash(resultBytes)]=resultBytes,[FixtureProgram.Hash(dispatchBytes)]=dispatchBytes},token);
        Console.WriteLine("EVIDENCE inputs=2 rewrite=1 dispatch=1 blobs=4 preprocessCompleted=2 preprocessDLQ=1 dispatchCompleted=1 dispatchDLQ=0 modelCalls=2 valid=1 invalid=1 publisherAttempts=2 actualNextHopPublishes=1 duplicateNoRewrite=true beforeSendFailureRecovered=true exactDispatcherCustody=true");Console.WriteLine("PASS isolated actual Basic/Dapr preprocess-to-dispatch custody; scripted typed model only; no provider or sender");
    }
    private sealed class KnownFailure
    {
        internal int Attempts,Actual;
        internal async Task Publish(IDaprQueuePublisher<DispatchPostCommand> publisher,DispatchPostCommand cmd,CancellationToken token){Attempts++;if(Attempts==1)throw new IOException("fictional failure known before broker invocation");if(Attempts!=2)throw new InvalidOperationException("Unexpected extra dispatch attempt");Actual++;await publisher.PublishAsync(cmd,token);}
    }
    private static async Task<WebApplication> StartHost(WebApplicationBuilder b,FixtureStorage storage,FixtureProgram.Clock clock,KnownFailure fault,CancellationToken token)
    {
        var services=b.Services;services.RemoveAll<IAzureTableClientFactory>();services.AddSingleton(storage.Factory());services.RemoveAll<IFileService>();services.AddSingleton(storage.Files());services.RemoveAll<IRepository<PreprocessInputRecord>>();services.AddSingleton<IRepository<PreprocessInputRecord>>(storage.Repo<PreprocessInputRecord>(PreprocessInputRecord.Table));services.RemoveAll<IRepository<RewriteResultRecord>>();services.AddSingleton<IRepository<RewriteResultRecord>>(storage.Repo<RewriteResultRecord>(RewriteResultRecord.Table));services.RemoveAll<IRepository<PublicationIntent>>();services.AddSingleton<IRepository<PublicationIntent>>(storage.Repo<PublicationIntent>(PublicationIntent.Table));services.RemoveAll<IRepository<PreprocessInputCursor>>();services.AddSingleton<IRepository<PreprocessInputCursor>>(storage.Repo<PreprocessInputCursor>(PreprocessInputRecord.Table));services.RemoveAll<IPublicationPayloadStore>();services.AddSingleton<IPublicationPayloadStore>(storage.Payloads());services.RemoveAll<TimeProvider>();services.AddSingleton<TimeProvider>(clock);services.RemoveAll<Func<DispatchPostCommand,CancellationToken,Task>>();services.AddTransient<Func<DispatchPostCommand,CancellationToken,Task>>(sp=>(cmd,ct)=>fault.Publish(sp.GetRequiredService<IDaprQueuePublisher<DispatchPostCommand>>(),cmd,ct));
        var app=b.Build();app.Use(async(context,next)=>{context.Connection.RemoteIpAddress=IPAddress.Loopback;await next(context);});app.Services.GetRequiredService<PreprocessorSubscription>().Map(app);await app.StartAsync(token);return app;
    }
    private static async Task<ServiceBusReceivedMessage> Receive(ServiceBusReceiver r,CancellationToken token)=>await r.ReceiveMessageAsync(TimeSpan.FromSeconds(20),token)??throw new InvalidDataException("Expected fixture message missing");
    private static async Task<string?> Deliver(HttpClient client,ReadOnlyMemory<byte> body,CancellationToken token){FixtureProgram.Check(body.Length is >0 and <=256*1024,"bounded raw fixture callback");using var content=new ByteArrayContent(body.ToArray());content.Headers.ContentType=new("application/cloudevents+json");using var response=await client.PostAsync("/dapr/receive",content,token);response.EnsureSuccessStatusCode();using var json=JsonDocument.Parse(await response.Content.ReadAsByteArrayAsync(token));return json.RootElement.GetProperty("status").GetString();}
    private static T DeserializeEnvelope<T>(ReadOnlyMemory<byte> body,string app,string component,string topic)
    {FixtureProgram.Check(body.Length is >0 and <=256*1024,"bounded raw fixture envelope");using var json=JsonDocument.Parse(body);var e=json.RootElement;FixtureProgram.Check(e.GetProperty("specversion").GetString()=="1.0"&&e.GetProperty("type").GetString()=="com.dapr.event.sent"&&e.GetProperty("source").GetString()==app&&e.GetProperty("pubsubname").GetString()==component&&e.GetProperty("topic").GetString()==topic&&!e.TryGetProperty("data_base64",out _),"exact Dapr cloud event pair/topic");return e.GetProperty("data").Deserialize<T>(FixtureProgram.Json)??throw new InvalidDataException("typed event missing");}
    private sealed class Sidecar(Process process,string directory):IAsyncDisposable
    {
        internal static async Task<Sidecar> Start(Manifest m,FixtureIdentity id,string app,string component,string topic,int port,int grpc,int internalGrpc,int metrics,CancellationToken token)
        {
            string dir=Directory.CreateTempSubdirectory("im126-private-").FullName;Process? p=null;try{
                await File.WriteAllTextAsync(Path.Combine(dir,"component.yaml"),$"""
apiVersion: dapr.io/v1alpha1
kind: Component
metadata:
  name: {component}
spec:
  type: pubsub.azure.servicebus.queues
  version: v1
  metadata:
  - name: namespaceName
    value: "{m.FullyQualifiedNamespace}"
  - name: azureClientId
    value: "{id.ClientId:D}"
  - name: azureAuthMethods
    value: "managedidentity"
  - name: disableEntityManagement
    value: "true"
  - name: allowedTopics
    value: "{topic}"
scopes:
  - {app}
""",token);ProcessStartInfo start=new(m.DaprBinary){UseShellExecute=false,RedirectStandardOutput=true,RedirectStandardError=true};foreach(var arg in new[]{"--app-id",app,"--resources-path",dir,"--dapr-listen-addresses","127.0.0.1","--dapr-http-port",port.ToString(),"--dapr-grpc-port",grpc.ToString(),"--dapr-internal-grpc-port",internalGrpc.ToString(),"--metrics-port",metrics.ToString()})start.ArgumentList.Add(arg);p=Process.Start(start)??throw new InvalidOperationException("fixture Dapr failed");p.OutputDataReceived+=(_,_)=>{};p.ErrorDataReceived+=(_,_)=>{};p.BeginOutputReadLine();p.BeginErrorReadLine();using var health=new HttpClient(new HttpClientHandler{UseProxy=false,AllowAutoRedirect=false}){Timeout=TimeSpan.FromSeconds(2)};bool ready=false;for(int i=0;i<40&&!ready;i++){FixtureProgram.Check(!p.HasExited,"Dapr startup");try{using var response=await health.GetAsync($"http://127.0.0.1:{port}/v1.0/healthz/outbound",token);ready=response.IsSuccessStatusCode;}catch(HttpRequestException){}if(!ready)await Task.Delay(500,token);}FixtureProgram.Check(ready,"sidecar readiness");return new(p,dir);
            }catch{if(p!=null){if(!p.HasExited)p.Kill(true);await p.WaitForExitAsync();p.Dispose();}Directory.Delete(dir,true);throw;}
        }
        public async ValueTask DisposeAsync(){if(!process.HasExited)process.Kill(true);await process.WaitForExitAsync();process.Dispose();Directory.Delete(directory,true);}
    }
}
#endif
