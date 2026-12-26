using System.Text.Json;
using Intelliman.Core.Recovery;
using Intelliman.Server.Dashboard;

namespace Intelliman.Server.Recovery;

// Deliberate TEST deployment bootstrap only. Existing gate/permit/audit state
// is never replaced, repaired or unpaused as a side effect of a restart.
internal static class RecoveryGateBootstrap
{
    internal const string Command = "--initialize-test-recovery-gate";

    // The original TEST-only maintenance action remains separately scoped.
    // Common console eligibility above must never authorize gate creation.
    internal static bool ExpectedHistoricalProfile(Func<string, string?> setting)
    {
        string? Get(string name) => setting("Intelliman__" + name);
        return DashboardConsoleBridge.ValidRoleProfile(setting)
            && string.Equals(Get("Environment"), "TEST", StringComparison.OrdinalIgnoreCase)
            && Get("Dapr__PubSubName") == "intelliman-sender-test-bus"
            && Get("Dapr__RecoveryPublisherAppId") == "intelliman-sender-test"
            && Get("Dapr__PublisherAppId") == "intelliman-edge-test"
            && Get("Dapr__PublisherComponent") == "intelliman-edge-queues";
    }

    internal static bool ExpectedStorage(IConfiguration configuration)
        => configuration["Intelliman:Storage:ApplicationState"] is
            "https://intellimanstdtest.table.core.windows.net" or "https://intellimanstdtest.table.core.windows.net/";

    internal static async Task<int> RunAsync(IServiceProvider services, TextWriter output, CancellationToken token)
    {
        RecoveryScope scope = services.GetRequiredService<RecoveryScope>();
        if (scope.Environment != "TEST" || scope.Role != RecoveryRole.Sender || scope.Operators.Length != 1)
        {
            await output.WriteLineAsync("Recovery gate initialization rejected.");
            return 2;
        }

        using var budget = CancellationTokenSource.CreateLinkedTokenSource(token);
        budget.CancelAfter(TimeSpan.FromSeconds(30));
        try
        {
            OperatorRecovery.Authorize(scope, scope.Operators.Single());
            var store = services.GetRequiredService<TableRecoveryControlStore>();
            var observed = await store.ReadGateAsync(scope, budget.Token);
            bool createConfirmed = false;
            if (observed == null)
            {
                try { createConfirmed = await store.TryInitializeAsync(scope, paused: true, budget.Token); }
                catch (Exception) when (!budget.IsCancellationRequested) { /* Unknown create: point-read once, never retry. */ }
                observed = await store.ReadGateAsync(scope, budget.Token);
            }
            if (observed == null)
            {
                await output.WriteLineAsync("Recovery gate initialization unconfirmed. Inspect durable state; no retry was issued.");
                return 3;
            }

            await output.WriteLineAsync(JsonSerializer.Serialize(new
            {
                createConfirmed, gateObserved = true, observed.Paused, observed.Version
            }, JsonSerializerOptions.Web));
            return 0;
        }
        catch(Exception) when (!token.IsCancellationRequested)
        {
            await output.WriteLineAsync("Recovery gate initialization unconfirmed. Inspect durable state; no retry was issued.");
            return 3;
        }
    }
}
