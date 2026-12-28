using System.Text.RegularExpressions;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;

namespace Intelliman.Server.Direct;

internal sealed record ReaderSources(string AccountAlias, IReadOnlyDictionary<string, SourceIdentity> Groups)
{
    internal static ReaderSources Select(IConfiguration watcher, IReadOnlyList<DirectRoute> routes)
    => SelectOwnSources(watcher, routes.Select(route => route.Source).ToArray());

    internal static ReaderSources SelectOwnSources(IConfiguration watcher, IReadOnlyList<SourceIdentity> sources)
    {
        string? legacyAccount = watcher["AccountAlias"];
        Dictionary<string, SourceIdentity> expected = sources
            .Where(source => source.Provider == SourceKind.WhatsApp)
            .ToDictionary(source => source.SourceId, StringComparer.Ordinal);
        Dictionary<string, Dictionary<string, SourceIdentity>> accounts = new(StringComparer.Ordinal);

        foreach (IConfigurationSection item in watcher.GetSection("Sources").GetChildren())
        {
            string account = SourceIdentity.RequireAlias(item["AccountAlias"] ?? legacyAccount ?? "");
            string group = item["GroupId"] ?? "";
            bool matched = expected.Remove(item.Key, out SourceIdentity? source);
            if (!matched || !Regex.IsMatch(group, @"\A[0-9]{1,32}(-[0-9]{1,32})?@g\.us\z"))
            {
                throw new InvalidOperationException("Expected an owned WhatsApp reader group.");
            }

            if (!accounts.TryGetValue(account, out var accountGroups))
            {
                accountGroups = new(StringComparer.Ordinal);
                accounts.Add(account, accountGroups);
            }

            bool added = accountGroups.TryAdd(group, source!);
            if (!added)
            {
                throw new InvalidOperationException("Duplicate reader group within one account.");
            }
        }

        if (expected.Count > 0 || accounts.Count == 0)
        {
            throw new InvalidOperationException("Configure one approved group per reader source.");
        }

        // A pod owns one local reader identity and private session. A shared source
        // catalog may be projected into multiple isolated pods without key sharing.
        string? selected = watcher["Runtime:AccountAlias"] ?? legacyAccount;
        if (selected is null && accounts.Count == 1)
        {
            selected = accounts.Keys.Single();
        }

        if (selected is null || !accounts.TryGetValue(selected, out var groups))
        {
            throw new InvalidOperationException("This reader runtime must select a configured account alias.");
        }

        return new ReaderSources(selected, groups);
    }
}
