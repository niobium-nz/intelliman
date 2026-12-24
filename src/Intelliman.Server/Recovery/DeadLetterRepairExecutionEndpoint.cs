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

namespace Intelliman.Server.Recovery;

// The dedicated DLQ operator host never submits. This separate opt-in endpoint
// belongs only to the normal named TEST Dispatcher and its existing operator
// credential. It accepts a durable repair lookup, never a post or raw target.
internal sealed class DeadLetterRepairExecutionEndpoint(string operatorKey,Guid actorTenant,Guid actorSubject)
{
    internal const string Path = "/operator/dead-letter/execute";
    private static readonly DeadLetterScope Scope = new(DeploymentEnvironment.Test,"intelliman-sb-test",RelayQueue.Dispatch);
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    { AllowDuplicateProperties = false, UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
        RespectRequiredConstructorParameters = true, PropertyNameCaseInsensitive = false };

    internal static bool Register(WebApplicationBuilder builder,HostProfile profile,bool direct)
    {
        var root = builder.Configuration.GetSection("Intelliman");
        var settings = root.GetSection("Relay:DurableDispatch:RepairExecution");
        if (!settings.GetValue<bool>("Enabled")) return false;
        string key = builder.Configuration["WHATSAPP_SENDER_OPERATOR_KEY"] ?? "";
        if (!direct || profile.Environment != DeploymentEnvironment.Test || profile.Role != HostRole.Dispatcher
            || !root.GetValue<bool>("Relay:PublicationRecovery:Enabled") || !root.GetValue<bool>("Relay:DurableDispatch:Enabled")
            || !root.GetValue<bool>("Dispatch:Enabled") || !root.GetValue<bool>("Relay:RecoveryControl:Enabled")
            || !SessionOperator.IsSecret(key) || !builder.Services.Any(d => d.ServiceType == typeof(RecoveryScope))
            || !builder.Services.Any(d => d.ServiceType == typeof(IDispatchAdmissionGate)))
            throw new InvalidOperationException("Explicit repair execution requires the gated owning TEST Dispatcher.");
        builder.Services.AddRepository<DeadLetterRepairIntent>(DeadLetterRepairIntent.Table);
        builder.Services.AddTransient<IDeadLetterRepairIntentStore,TableDeadLetterRepairIntentStore>();
        builder.Services.AddSingleton(sp =>
        {
            var scope = sp.GetRequiredService<RecoveryScope>();
            var actor = scope.Operators.Single();
            OperatorRecovery.Authorize(scope,actor);
            if (scope.Environment != "TEST" || scope.Role != RecoveryRole.Sender)
                throw new InvalidOperationException("Repair execution requires owning TEST sender scope.");
            return new DeadLetterRepairExecutionEndpoint(key,actor.TenantId,actor.SubjectId);
        });
        return true;
    }

    internal void Map(WebApplication app)
        => app.MapPost(Path,(HttpContext context,CancellationToken token) => ExecuteAsync(context,token));

    private async Task<IResult> ExecuteAsync(HttpContext context,CancellationToken token)
    {
        if (!SessionOperator.PrivatePeer(context) || context.Request.Headers.ContainsKey("X-Forwarded-Host")
            || (context.Request.Host.Host != "localhost" && context.Request.Host.Host != "127.0.0.1" && context.Request.Host.Host != "[::1]"))
            return Results.NotFound();
        if (!CryptographicOperations.FixedTimeEquals(Encoding.UTF8.GetBytes("Bearer "+operatorKey),
            Encoding.UTF8.GetBytes(context.Request.Headers.Authorization.ToString())))
            return Results.Unauthorized();
        if (context.Request.Headers["X-Intelliman-Operation"].ToString() != "dead-letter" || !context.Request.HasJsonContentType()
            || context.Request.ContentLength is > 1024)
            return Results.BadRequest();
        using var budget = CancellationTokenSource.CreateLinkedTokenSource(token);
        budget.CancelAfter(TimeSpan.FromSeconds(110));
        try
        {
            byte[] buffer = new byte[1025];
            int count=0, read;
            while (count<buffer.Length && (read=await context.Request.Body.ReadAsync(buffer.AsMemory(count),budget.Token))>0) count+=read;
            if (count>1024) return Results.BadRequest();
            var input = JsonSerializer.Deserialize<ExecuteInput>(buffer.AsSpan(0,count),Json);
            if (input == null || !input.Confirm) return Results.BadRequest();
            var result = await context.RequestServices.GetRequiredService<DurableDispatchCoordinator>()
                .RunRepairAsync(Scope,input.OwnershipKey,input.RepairId,actorTenant,actorSubject,budget.Token);
            return Results.Json(result);
        }
        catch (JsonException) { return Results.BadRequest(); }
        catch (ArgumentException) { return Results.BadRequest(); }
        catch (InvalidOperationException) { return Results.Conflict(); }
        catch (Exception) when (!token.IsCancellationRequested) { return Results.StatusCode(503); }
    }

    private sealed record ExecuteInput(string OwnershipKey,Guid RepairId,bool Confirm);
}
