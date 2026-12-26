using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Direct;
using Intelliman.Core.Hosting;
using Intelliman.Core.Recovery;
using Intelliman.Server.Direct;
using Niobium.Database.StorageTable;
using Microsoft.Extensions.DependencyInjection.Extensions;

namespace Intelliman.Server.Recovery;

// Existing private operator identity and same gate. New replay has its own
// durable row/receipt ledger; resume follows normal selected target path.
internal sealed class RecoveryReplayEndpoint(string key,RecoveryScope scope,RecoveryActor actor)
{
    internal const string Path="/operator/recovery/replay";
    private readonly byte[] authorization=Encoding.ASCII.GetBytes("Bearer "+key);
    private static readonly JsonSerializerOptions Json=new(JsonSerializerDefaults.Web)
    {UnmappedMemberHandling=JsonUnmappedMemberHandling.Disallow,AllowDuplicateProperties=false,
        RespectNullableAnnotations=true,RespectRequiredConstructorParameters=true,PropertyNameCaseInsensitive=false};

    internal static bool Register(WebApplicationBuilder builder,HostProfile profile,bool direct)
    {
        var root=builder.Configuration.GetSection("Intelliman");
        if(!root.GetValue<bool>("Relay:RecoveryControl:Enabled"))return false;
        string key=builder.Configuration["WHATSAPP_SENDER_OPERATOR_KEY"]??"";
        if(!direct||profile.Environment is not (DeploymentEnvironment.Test or DeploymentEnvironment.Prod)||profile.Role!=HostRole.Dispatcher
            ||!root.GetValue<bool>("Relay:DurableDispatch:Enabled")||!SessionOperator.IsSecret(key)
            ||builder.Services.Count(d=>d.ServiceType==typeof(RecoveryScope))!=1
            ||builder.Services.Count(d=>d.ServiceType==typeof(IDispatchAdmissionGate))!=1)
            throw new InvalidOperationException("Replay requires the owning configured gated Dispatcher.");
        var services=builder.Services;
        services.AddRepository<ReplayExecutionRecord>(ReplayExecutionRecord.Table);
        services.AddTransient<IReplayExecutionStore,TableReplayExecutionStore>();
        services.AddTransient<IReplayOriginalLocator,TableReplayOriginalLocator>();
        services.AddTransient<IReplayAuditStore,ReplayAuditStore>();
        services.TryAddScoped<IReplayAdmissionGate,TableReplayAdmissionGate>();
        services.AddScoped<ReplayOriginalReader>(sp=>new(sp.GetRequiredService<IReplayOriginalLocator>(),
            sp.GetRequiredService<IPublicationIntentStore>(),sp.GetRequiredService<IPublicationPayloadStore>(),
            sp.GetRequiredService<ITargetDeliveryStore>(),(command,plan)=>
            {
                var configured=sp.GetRequiredService<CatalogDispatchBindings>().ResolveConfigured(command).Route;
                TargetDeliveryLedger.RequireSamePlan(plan,TargetDeliveryLedger.FreezePlan(command,configured.Bindings[0].AccountAlias,
                    configured.Bindings.Select(b=>b.BindingSha256).ToArray()));
                return true;
            },sp.GetRequiredService<TimeProvider>(),sp.GetRequiredService<RecoveryScope>()));
        services.AddScoped<ReplayAdmission>();services.AddScoped<ReplayExecutionCoordinator>();services.AddScoped<OperatorJobResume>();
        services.AddSingleton(sp=>
        {
            var scope=sp.GetRequiredService<RecoveryScope>();var actor=scope.Operators.Single();OperatorRecovery.Authorize(scope,actor);
            if(scope.Environment!=profile.Environment.ToString().ToUpperInvariant()||scope.Role!=RecoveryRole.Sender)
                throw new InvalidOperationException("Replay requires the registered owning sender scope.");
            return new RecoveryReplayEndpoint(key,scope,actor);
        });
        return true;
    }
    internal void Map(WebApplication app)
    {
        app.MapPost(Path+"/preview",(HttpContext http,CancellationToken _)=>InvokeAsync(http,async token=>
        {
            var input=await BodyAsync<Choice>(http,token);
            return Results.Json(await http.RequestServices.GetRequiredService<ReplayAdmission>()
                .PreviewAsync(scope,actor,input.ReplayId,input.Reason,input.SourceKey,input.JobId,input.TargetKey,token));
        }));
        app.MapPost(Path+"/admit",(HttpContext http,CancellationToken _)=>InvokeAsync(http,async token=>
        {
            var input=await BodyAsync<Admit>(http,token);if(!input.Confirm)return Results.BadRequest();
            return Results.Json(await http.RequestServices.GetRequiredService<ReplayAdmission>().AdmitAsync(scope,actor,
                input.ReplayId,input.Reason,input.SourceKey,input.JobId,input.TargetKey,input.ExpectedEvidenceSha256,token),statusCode:201);
        }));
        app.MapPost(Path+"/status",(HttpContext http,CancellationToken _)=>InvokeAsync(http,async token=>
        {
            var input=await BodyAsync<Status>(http,token);
            var row=await http.RequestServices.GetRequiredService<ReplayAdmission>().ReadStatusAsync(scope,actor,input.ReplayId,token);
            return row==null?Results.NotFound():Results.Json(row);
        }));
        app.MapPost(Path+"/execute",(HttpContext http,CancellationToken _)=>InvokeAsync(http,async token=>
        {
            var input=await BodyAsync<Execute>(http,token);if(!input.Confirm)return Results.BadRequest();
            return Results.Json(await http.RequestServices.GetRequiredService<ReplayExecutionCoordinator>().RunAsync(scope,actor,input.ReplayId,token));
        }));
        app.MapPost("/operator/recovery/resume-job",(HttpContext http,CancellationToken _)=>InvokeAsync(http,async token=>
        {
            var input=await BodyAsync<Resume>(http,token);if(!input.Confirm)return Results.BadRequest();
            return Results.Json(await http.RequestServices.GetRequiredService<OperatorJobResume>().ResumeAsync(scope,actor,input.ActionId,
                input.Reason,input.SourceKey,input.JobId,input.TargetKey,token));
        }));
    }
    private async Task<IResult> InvokeAsync(HttpContext http,Func<CancellationToken,Task<IResult>> run)
    {
        if(!SessionOperator.PrivatePeer(http)||http.Request.Headers.ContainsKey("X-Forwarded-Host")
            ||http.Request.Host.Host is not("localhost" or "127.0.0.1" or "[::1]"))return Results.NotFound();
        if(!CryptographicOperations.FixedTimeEquals(authorization,Encoding.UTF8.GetBytes(http.Request.Headers.Authorization.ToString())))
            return Results.Unauthorized();
        if(http.Request.Headers["X-Intelliman-Operation"].ToString()!="recovery"||!http.Request.HasJsonContentType()
            ||http.Request.ContentLength is >4096)return Results.BadRequest();
        using var budget=CancellationTokenSource.CreateLinkedTokenSource(http.RequestAborted);budget.CancelAfter(TimeSpan.FromSeconds(110));
        try{return await run(budget.Token);}
        catch(JsonException){return Results.BadRequest();}
        catch(ArgumentException){return Results.BadRequest();}
        catch(InvalidOperationException){return Results.Conflict();}
        catch(Exception)when(!http.RequestAborted.IsCancellationRequested){return Results.StatusCode(503);}
    }
    private static async Task<T> BodyAsync<T>(HttpContext http,CancellationToken token)
    {
        byte[] data=new byte[4097];int used=0,read;
        while(used<data.Length&&(read=await http.Request.Body.ReadAsync(data.AsMemory(used),token))>0)used+=read;
        if(used>4096)throw new ArgumentException("Input exceeds bound.");
        return JsonSerializer.Deserialize<T>(data.AsSpan(0,used),Json)??throw new JsonException("Missing input.");
    }
    private sealed record Choice(Guid ReplayId,string Reason,string SourceKey,string JobId,string TargetKey);
    private sealed record Admit(Guid ReplayId,string Reason,string SourceKey,string JobId,string TargetKey,string ExpectedEvidenceSha256,bool Confirm);
    private sealed record Status(Guid ReplayId);
    private sealed record Execute(Guid ReplayId,bool Confirm);
    private sealed record Resume(Guid ActionId,string Reason,string SourceKey,string JobId,string TargetKey,bool Confirm);
}
