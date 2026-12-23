using System.Globalization;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;

namespace Intelliman.Server.Direct;

internal static class RelaySettings
{
    internal static bool Enabled(IConfiguration root)
    {
        bool? Parse(string key)
        {
            IConfigurationSection section = root.GetSection(key);
            if (!section.Exists())
            {
                return null;
            }

            if (section.GetChildren().Any() || !bool.TryParse(section.Value, out bool value))
            {
                throw new InvalidOperationException("Relay:Enabled must be true or false.");
            }

            return value;
        }

        bool? current = Parse("Relay:Enabled");
        bool? previous = Parse("Direct:Enabled");
        if (current.HasValue && previous.HasValue && current != previous)
        {
            throw new InvalidOperationException("Provide one consistent value for Relay:Enabled.");
        }

        return current ?? previous ?? false;
    }

    internal static string RoutingRevision(IConfiguration root)
        => SourceIdentity.RequireAlias(RenamedValue(root, "RoutingRevision", "ConfigurationVersion") ?? "");

    internal static string? RenamedValue(IConfiguration settings, string name, string legacy)
    {
        IConfigurationSection current = settings.GetSection(name);
        IConfigurationSection previous = settings.GetSection(legacy);
        if (current.GetChildren().Any() || previous.GetChildren().Any()
            || (current.Value is not null && previous.Value is not null && current.Value != previous.Value))
        {
            throw new InvalidOperationException($"Provide one consistent value for {name}.");
        }

        return current.Value ?? previous.Value;
    }

    internal static DirectRoute ReadRoute(IConfigurationSection route, SourceKind kind)
    {
        IConfigurationSection nextHop = route.GetSection("NextHop");
        IConfigurationSection legacyTargets = route.GetSection("Destinations");
        IConfigurationSection targets = legacyTargets;
        if (nextHop.Exists())
        {
            // A layered host can supply an empty legacy section placeholder.
            // Only an actual legacy scalar or entries compete with an explicit hop.
            if (!string.IsNullOrEmpty(legacyTargets.Value) || legacyTargets.GetChildren().Any()
                || !string.IsNullOrEmpty(nextHop.Value))
            {
                throw new InvalidOperationException("Provide one route next hop.");
            }

            KeyValuePair<string, string?>[] settings = nextHop.GetChildren()
                .Select(s => KeyValuePair.Create(s.Key, s.Value)).ToArray();
            bool Only(string field) => settings.Length == 2
                && settings.Any(s => s.Key.Equals(field, StringComparison.OrdinalIgnoreCase))
                && settings.Any(s => s.Key.Equals("Kind", StringComparison.OrdinalIgnoreCase))
                && !nextHop.GetSection("Kind").GetChildren().Any();

            if (nextHop["Kind"] == "Queue" && Only("Queue") && nextHop["Queue"] == "preprocesspostcommand"
                && !nextHop.GetSection("Queue").GetChildren().Any())
            {
                throw new NotSupportedException("Queue next hops require the Intelliman Preprocessor, which is not enabled.");
            }

            if (nextHop["Kind"] != "Destination" || !Only("Destinations"))
            {
                throw new InvalidOperationException("Select a valid Destination or Queue next hop.");
            }

            targets = nextHop.GetSection("Destinations");
        }

        IConfigurationSection[] entries = targets.GetChildren().ToArray();
        if (nextHop.Exists() && (!string.IsNullOrEmpty(targets.Value)
            || entries.Where((child, index) => child.Key != index.ToString(CultureInfo.InvariantCulture)).Any()))
        {
            throw new InvalidOperationException("Supply destination aliases as an array.");
        }



        SourceIdentity source = new(kind, route["SourceId"] ?? "");
        if (!nextHop.Exists())
        {
            return new DirectRoute(source, route.Key, entries.Select(child => child.Value ?? ""));
        }

        DestinationReference[] selected = entries.Select(ReadDestination).ToArray();
        if (selected.Select(d => d.AccountAlias).Distinct(StringComparer.Ordinal).Count() > 1)
        {
            throw new InvalidOperationException("The current Dispatcher route must target one sender account.");
        }

        return DirectRoute.ForReferences(source, route.Key, selected);
    }

    private static DestinationReference ReadDestination(IConfigurationSection entry)
    {
        IConfigurationSection[] fields = entry.GetChildren().ToArray();
        if (fields.Length == 0 && !string.IsNullOrEmpty(entry.Value))
        {
            return new DestinationReference(entry.Value);
        }

        if (!string.IsNullOrEmpty(entry.Value) || fields.Length != 2 || fields.Any(f => f.GetChildren().Any())
            || entry["GroupAlias"] is not { Length: > 0 } group || entry["AccountAlias"] is not { Length: > 0 } account)
        {
            throw new InvalidOperationException("A scoped destination needs its account and group aliases.");
        }

        return new DestinationReference(group, account);
    }
}
