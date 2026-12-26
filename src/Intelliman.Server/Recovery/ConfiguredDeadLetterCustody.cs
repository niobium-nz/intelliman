using System.Text.RegularExpressions;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Hosting;

namespace Intelliman.Server.Recovery;

// One explicit configuration-owned dispatch custody projection. The immutable
// legacy scope key uses the existing label + namespace alias + queue, never a
// provider position, a different environment's endpoint, or a caller choice.
internal sealed record ConfiguredDeadLetterCustody(DeadLetterScope Scope, string Namespace, Uri Table, Uri Blob)
{
    public override string ToString() => nameof(ConfiguredDeadLetterCustody);

    internal static ConfiguredDeadLetterCustody Read(IConfiguration root, HostProfile profile)
    {
        var settings = root.GetSection("Relay:RecoveryControl");
        string stage = profile.Environment.ToString();
        if (profile.Environment == DeploymentEnvironment.Local || profile.Role != HostRole.Dispatcher
            || !string.Equals(root["Environment"], stage, StringComparison.OrdinalIgnoreCase)
            || !string.Equals(settings["CustodyEnvironment"], stage, StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Configure the exact hosted recovery custody label.");

        string? ns = settings["ServiceBusNamespace"];
        const string suffix = ".servicebus.windows.net";
        if (ns is null || !Regex.IsMatch(ns, @"\A[a-z][a-z0-9-]{4,48}[a-z0-9]\.servicebus\.windows\.net\z",
            RegexOptions.CultureInvariant))
            throw new InvalidOperationException("Configure the owning Service Bus namespace.");

        return new(new(profile.Environment, ns[..^suffix.Length], RelayQueue.Dispatch), ns,
            Endpoint(root["Storage:ApplicationState"], "table"), Endpoint(root["Storage:Media"], "blob"));
    }

    internal void RequireDedicatedProjection(IConfiguration config)
    {
        if (config["Namespace"] != Namespace || Endpoint(config["TableEndpoint"], "table") != Table
            || Endpoint(config["BlobEndpoint"], "blob") != Blob)
            throw new InvalidOperationException("Dedicated repair inspection must match the owning custody projection.");
    }

    private static Uri Endpoint(string? value, string service)
    {
        if (value is null || !Regex.IsMatch(value, $@"\Ahttps://[a-z0-9]{{3,24}}\.{service}\.core\.windows\.net/?\z",
            RegexOptions.CultureInvariant))
            throw new InvalidOperationException("Configure an exact owning Azure Storage endpoint.");
        return new Uri(value);
    }
}
