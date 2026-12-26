using System.Security.Cryptography;
using System.Text;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Hosting;
using Intelliman.Core.Recovery;
using Intelliman.Server.Direct;
using Intelliman.Server.Onboarding;

namespace Intelliman.Server.Recovery;

// Reuses the current role-local private operator credential, mapped to the
// existing verified actor in configuration. No actor or account supplied by
// a browser can grant itself access. This path controls send admission, not
// provider login/logout or the running worker.
internal sealed class RecoveryAdmissionEndpoint(string operatorKey, RecoveryScope scope,
    RecoveryActor actor, TimeProvider clock)
{
    private readonly byte[] authorization = Encoding.ASCII.GetBytes("Bearer " + operatorKey);

    internal static void Register(IServiceCollection services, IConfiguration root, string key, HostProfile profile, DispatchSubscription subscription)
    {
        if (!root.GetValue<bool>("Relay:RecoveryControl:Enabled"))
            return;
        var settings = root.GetSection("Relay:RecoveryControl");
        string stage = profile.Environment.ToString().ToUpperInvariant();
        if (profile.Environment is not (DeploymentEnvironment.Test or DeploymentEnvironment.Prod)
            || profile.Role != HostRole.Dispatcher || !string.Equals(root["Environment"], stage, StringComparison.OrdinalIgnoreCase)
            || !RelaySettings.Enabled(root) || !DurableDispatchRegistration.Enabled(root)
            || !root.GetValue<bool>("Relay:PublicationRecovery:Enabled") || !root.GetValue<bool>("Dispatch:Enabled")
            || !root.GetValue<bool>("WhatsApp:Runtime:Enabled") || root.GetValue<bool>("WhatsApp:LegacyCatalog:Enabled")
            || !subscription.MatchesVerifiedRecoveryOwner(root)
            || services.Any(descriptor => descriptor.ServiceType == typeof(RecoveryScope)
                || descriptor.ServiceType == typeof(IRecoveryGateControl)
                || descriptor.ServiceType == typeof(IDispatchAdmissionGate))
            || !SessionOperator.IsSecret(key) || !Guid.TryParseExact(settings["OperatorTenantId"], "D", out Guid tenant)
            || !Guid.TryParseExact(settings["OperatorSubjectId"], "D", out Guid subject) || tenant == Guid.Empty || subject == Guid.Empty)
            throw new InvalidOperationException("Recovery control requires the exact private owning hosted Dispatcher, verified publisher and actor.");
        var principal = new RecoveryActor(tenant, subject);
        var grant = new RecoveryScope(stage, RecoveryRole.Sender, SourceIdentity.RequireAlias(root["WhatsApp:AccountAlias"] ?? ""),
            [principal], [.. Enum.GetValues<SourceKind>().SelectMany(kind => root.GetSection($"Routes:{kind}").GetChildren()
                .Select(r => $"{(int)kind}-{SourceIdentity.RequireAlias(r["SourceId"] ?? "")}")).Distinct(StringComparer.Ordinal)]);
        if (grant.SourceKeys.IsEmpty)
            throw new InvalidOperationException("Recovery control has no configured source routes.");
        OperatorRecovery.Authorize(grant, principal);
        services.AddSingleton(grant);
        services.AddSingleton(new RecoveryAdmissionEndpoint(key, grant, principal, TimeProvider.System));
        services.AddTransient<TableRecoveryControlStore>();
        services.AddTransient<IRecoveryGateControl>(sp => sp.GetRequiredService<TableRecoveryControlStore>());
        services.AddScoped<IDispatchAdmissionGate, TableDispatchAdmissionGate>();
    }

    // A later optional endpoint must reuse this exact composed scope and
    // credential, not bind a second value read from changed configuration.
    internal bool MatchesOwner(RecoveryScope owner, string key) => ReferenceEquals(owner, scope)
        && owner.Operators.Length == 1 && owner.Operators[0] == actor && SessionOperator.IsSecret(key)
        && CryptographicOperations.FixedTimeEquals(authorization, Encoding.ASCII.GetBytes("Bearer " + key));

    internal void Map(WebApplication app)
    {
        const string path = "/operator/recovery/admission";
        app.MapGet(path, async (HttpContext http, IRecoveryGateControl store, CancellationToken token) =>
        {
            if (!Authorized(http)) return Results.NotFound();
            try
            {
                var gate = await store.ReadGateAsync(scope, token);
                return gate is null ? Results.StatusCode(503) : Results.Json(new { gate.Paused, gate.Version });
            }
            catch (Exception) when (!token.IsCancellationRequested) { return Results.StatusCode(503); }
        });
        app.MapPost(path + "/{operation}", async (HttpContext http, string operation, IRecoveryGateControl store, CancellationToken token) =>
        {
            if (!Authorized(http) || !http.Request.Headers.TryGetValue("X-Intelliman-Operation", out var purpose)
                || purpose.Count != 1 || purpose[0] != operation || operation is not ("pause" or "resume"))
                return Results.NotFound();
            try
            {
                Dictionary<string, string> input = await OnboardingEndpoint.BodyAsync(http.Request, ["actionId", "reason"], token, 512, operation);
                if (!Guid.TryParseExact(input["actionId"], "D", out Guid id) || id == Guid.Empty)
                    return Results.BadRequest();
                var command = new RecoveryAction(id, scope.Environment, scope.AccountAlias, actor,
                    operation == "pause" ? RecoveryActionKind.PauseAdmission : RecoveryActionKind.ResumeAdmission, input["reason"]);
                var prior = await store.ReadAuditAsync(scope, id, token);
                if (prior != null)
                {
                    OperatorRecovery.RequireSameAction(prior, command, scope, actor);
                    return Results.Json(new { Applied = true, prior.GateVersion });
                }
                var gate = await store.ReadGateAsync(scope, token);
                if (gate is null) return Results.StatusCode(503);
                var (next, audit) = OperatorRecovery.Apply(scope, actor, gate, command, null, clock.GetUtcNow());
                try { _ = await store.TryApplyAsync(gate, next, audit, token); }
                catch (Exception) when (!token.IsCancellationRequested) { /* independently read the exact audit */ }
                var readback = await store.ReadAuditAsync(scope, id, token);
                if (readback is null) return Results.Conflict();
                OperatorRecovery.RequireSameAction(readback, command, scope, actor);
                return Results.Json(new { Applied = true, readback.GateVersion });
            }
            catch (OnboardingException) { return Results.BadRequest(); }
            catch (InvalidOperationException) { return Results.Conflict(); }
            catch (Exception) when (!token.IsCancellationRequested) { return Results.StatusCode(503); }
        });
    }

    private bool Authorized(HttpContext http) => SessionOperator.PrivateLoopbackAuthority(http)
        && CryptographicOperations.FixedTimeEquals(authorization, Encoding.UTF8.GetBytes(http.Request.Headers.Authorization.ToString()));
}
