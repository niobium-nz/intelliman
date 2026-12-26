using System.Text.RegularExpressions;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Hosting;
using Intelliman.Server.Direct;

namespace Intelliman.Server.Onboarding;

// Explicit existing-account compatibility scope, not ordinary sender admission.
// The environment label is persisted custody. Never choose storage or provider
// configuration by label. No credentials/session material are migrated here.
internal sealed record LegacySenderCatalogScope(Uri TableEndpoint, string Partition, Guid ClientId,
    string AccountAlias, string Fingerprint)
{
    public override string ToString() => nameof(LegacySenderCatalogScope);

    internal static void RequireCompatibleRole(IConfiguration root, HostProfile profile, bool consuming)
    {
        var config = root.GetSection("WhatsApp:LegacyCatalog");
        string stage = profile.Environment.ToString();
        string[] competing = ["Dispatch:Enabled", "WhatsAppOnboarding:Enabled", "SenderSignIn:Enabled",
            "OperatorProbe:Enabled", "Invitation:Enabled", "GroupAdministration:Enabled", "DeadLetterOperator:Enabled",
            "Preprocessing:Enabled", "Relay:PublicationRecovery:Enabled", "Relay:DurableDispatch:Enabled",
            "Relay:RecoveryControl:Enabled", "Relay:DurableDispatch:RepairExecution:Enabled", "Relay:PreprocessSource:Enabled", "Relay:PreprocessorDispatch:Enabled",
            "Relay:HistoryRecovery:Enabled", "Relay:HistoryRecovery:TargetEnabled", "Relay:HistoryRecovery:WhatsAppEnabled",
            "Relay:SessionNotices:Enabled", "Relay:PublicationOutbox:Enabled", "Watchers:WhatsApp:Enabled", "Watchers:FacebookPage:Enabled"];
        if (consuming || profile.Environment == DeploymentEnvironment.Local || profile.Role != HostRole.Dispatcher
            || !string.Equals(root["Environment"], stage, StringComparison.OrdinalIgnoreCase)
            || !string.Equals(config["Environment"], stage, StringComparison.OrdinalIgnoreCase)
            || !config.GetValue<bool>("Enabled") || !RelaySettings.Enabled(root)
            || !root.GetValue<bool>("WhatsApp:Runtime:Enabled") || competing.Any(flag => root.GetValue<bool>(flag))
            || root.GetSection("DirectProbe").Exists() || root["StartupProbeRunId"] is not null
            || root["TransportProbeRunId"] is not null)
            throw new InvalidOperationException("Legacy catalog requires the isolated configured existing sender role.");
    }

    internal static LegacySenderCatalogScope Read(IConfiguration root, HostProfile profile, bool consuming,
        string? nativeApp, string? selectedClientId)
    {
        RequireCompatibleRole(root, profile, consuming);
        var config = root.GetSection("WhatsApp:LegacyCatalog");
        string stage = profile.Environment.ToString();
        string? app = config["OwningAppName"];
        if (app is null || !Regex.IsMatch(app, @"\A[a-z][a-z0-9-]{0,30}[a-z0-9]\z", RegexOptions.CultureInvariant)
            || app.Contains("--", StringComparison.Ordinal) || nativeApp != app
            || !Guid.TryParseExact(selectedClientId, "D", out var selected) || selected == Guid.Empty
            || !Guid.TryParseExact(config["ClientId"], "D", out var expected) || expected != selected)
            throw new InvalidOperationException("Verified configured owning app and identity are required.");

        Uri table = Endpoint(config["TableEndpoint"]);
        if (table != Endpoint(root["Storage:ApplicationState"]))
            throw new InvalidOperationException("Conflicting owning catalog storage configuration.");

        try
        {
            return new(table, stage + "-Sender", selected, SourceIdentity.RequireAlias(root["WhatsApp:AccountAlias"] ?? ""),
                CatalogAccountProof.RequireFingerprint(root["WhatsApp:CatalogAccountFingerprint"]));
        }
        catch (ArgumentException) { throw new InvalidOperationException("Configure the exact existing sender binding."); }
    }

    private static Uri Endpoint(string? value)
    {
        if (value is null || !Regex.IsMatch(value, @"\Ahttps://[a-z0-9]{3,24}\.table\.core\.windows\.net/?\z",
            RegexOptions.CultureInvariant))
            throw new InvalidOperationException("Configure the exact owning catalog Table endpoint.");
        return new Uri(value);
    }
}
