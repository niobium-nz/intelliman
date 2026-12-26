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
// belongs only to the normal explicitly configured owning Dispatcher and its existing operator
// credential. It accepts a durable repair lookup, never a post or raw target.
internal sealed class DeadLetterRepairExecutionEndpoint(string operatorKey,DeadLetterExecutionAuthority authority)
{
    internal const string Path = "/operator/dead-letter/execute";
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    { AllowDuplicateProperties = false, UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
        RespectRequiredConstructorParameters = true, PropertyNameCaseInsensitive = false };

    internal static bool Register(WebApplicationBuilder builder,HostProfile profile,bool direct)
    {
        var root = builder.Configuration.GetSection("Intelliman");
        var settings = root.GetSection("Relay:DurableDispatch:RepairExecution");
        if (!settings.GetValue<bool>("Enabled")) return false;
        string key = builder.Configuration["WHATSAPP_SENDER_OPERATOR_KEY"] ?? "";
        if (!direct || !SessionOperator.IsSecret(key))
            throw new InvalidOperationException("Explicit repair execution requires the gated configured owning Dispatcher.");

        var custody = ConfiguredDeadLetterCustody.ReadExecution(root, profile);
        var services = builder.Services;
        var custodyRegistrations = services.Where(d=>d.ServiceType==typeof(ConfiguredDeadLetterCustody)).ToArray();
        var registrations = services.Where(d => d.ServiceType == typeof(DispatchSubscription)).ToArray();
        var scopes = services.Where(d => d.ServiceType == typeof(RecoveryScope)).ToArray();
        var gates = services.Where(d => d.ServiceType == typeof(IDispatchAdmissionGate)).ToArray();
        var admissions = services.Where(d => d.ServiceType == typeof(RecoveryAdmissionEndpoint)).ToArray();
        var sessions = services.Where(d => d.ServiceType == typeof(SessionOperator)).ToArray();
        if (custodyRegistrations.Length != 1 || custodyRegistrations[0].ImplementationInstance is not ConfiguredDeadLetterCustody admittedCustody
            || admittedCustody != custody
            || registrations.Length != 1 || registrations[0].ImplementationInstance is not DispatchSubscription subscription
            || !subscription.MatchesVerifiedRecoveryOwner(root)
            || scopes.Length != 1 || scopes[0].ImplementationInstance is not RecoveryScope owner
            || gates.Length != 1 || gates[0].ImplementationType != typeof(TableDispatchAdmissionGate)
            || admissions.Length != 1 || admissions[0].ImplementationInstance is not RecoveryAdmissionEndpoint admission
            || !admission.MatchesOwner(owner, key)
            || sessions.Length != 1 || sessions[0].ImplementationInstance is not SessionOperator session
            || !session.MatchesOwner(owner.AccountAlias, key)
            || services.Any(d => d.ServiceType == typeof(DeadLetterExecutionAuthority)
                || d.ServiceType == typeof(IDeadLetterRepairIntentStore)
                || d.ServiceType == typeof(DeadLetterRepairExecutionEndpoint))
            || owner.Environment != profile.Environment.ToString().ToUpperInvariant() || owner.Role != RecoveryRole.Sender
            || owner.AccountAlias != root["WhatsApp:AccountAlias"] || owner.Operators.Length != 1)
            throw new InvalidOperationException("Explicit repair execution requires one verified native owner and real conditional gate.");
        var actor = owner.Operators.Single();
        OperatorRecovery.Authorize(owner,actor);
        var configured = root.GetSection("Relay:RecoveryControl");
        if (!Guid.TryParseExact(configured["OperatorTenantId"],"D",out var tenant) || tenant != actor.TenantId
            || !Guid.TryParseExact(configured["OperatorSubjectId"],"D",out var subject) || subject != actor.SubjectId)
            throw new InvalidOperationException("Repair actor must match the registered owning recovery scope.");

        var authority = new DeadLetterExecutionAuthority(custody.Scope, actor.TenantId, actor.SubjectId);
        services.AddSingleton(authority);
        services.AddRepository<DeadLetterRepairIntent>(DeadLetterRepairIntent.Table);
        services.AddTransient<IDeadLetterRepairIntentStore,TableDeadLetterRepairIntentStore>();
        services.AddSingleton(new DeadLetterRepairExecutionEndpoint(key,authority));
        return true;
    }

    internal void Map(WebApplication app)
        => app.MapPost(Path,(HttpContext context,CancellationToken token) => ExecuteAsync(context,token));

    private async Task<IResult> ExecuteAsync(HttpContext context,CancellationToken token)
    {
        if (!SessionOperator.PrivateLoopbackAuthority(context))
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
                .RunRepairAsync(authority.Scope,input.OwnershipKey,input.RepairId,authority.ActorTenant,authority.ActorSubject,budget.Token);
            return Results.Json(result);
        }
        catch (JsonException) { return Results.BadRequest(); }
        catch (ArgumentException) { return Results.BadRequest(); }
        catch (InvalidOperationException) { return Results.Conflict(); }
        catch (Exception) when (!token.IsCancellationRequested) { return Results.StatusCode(503); }
    }

    private sealed record ExecuteInput(string OwnershipKey,Guid RepairId,bool Confirm);
}
