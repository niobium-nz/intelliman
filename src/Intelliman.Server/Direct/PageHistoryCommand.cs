using System.Globalization;
using System.Text.Json;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Hosting;

namespace Intelliman.Server.Direct;

// The authority is access to the existing private Edge container exec.
// Read the existing routed source configuration; no provider/account/route,
// key, post ID, or arbitrary destination is accepted through command input.
internal sealed record PageHistoryCommand(DeploymentEnvironment Scope, string SourceAlias, DateTimeOffset FromUtc,
    DateTimeOffset ThroughUtc, int Pages, int Items, int Seconds)
{
    internal const string Command = "--recover-page-history";
    internal const string Usage =
        "Usage: --recover-page-history <TEST|PROD> <source-alias> <from-UTC> <through-UTC> <max-pages:1-8> <max-items:1-1000> <seconds:1-120>. UTC format yyyy-MM-ddTHH:mm:ssZ.";

    internal static PageHistoryCommand? Parse(string[] args)
    {
        if (args is not [Command, string scope, string alias, string from, string through,
            string pages, string items, string seconds] || scope is not ("TEST" or "PROD")) return null;
        try { _ = SourceIdentity.RequireAlias(alias); }
        catch (ArgumentException) { return null; }

        const string format = "yyyy-MM-dd'T'HH:mm:ss'Z'";
        const DateTimeStyles styles = DateTimeStyles.AssumeUniversal | DateTimeStyles.AdjustToUniversal;
        if (!DateTimeOffset.TryParseExact(from, format, CultureInfo.InvariantCulture, styles, out var start)
            || !DateTimeOffset.TryParseExact(through, format, CultureInfo.InvariantCulture, styles, out var end)
            || start == default || end <= start
            || !TryBound(pages, 8, out int p) || !TryBound(items, 1000, out int i)
            || !TryBound(seconds, 120, out int s)) return null;
        return new(Enum.Parse<DeploymentEnvironment>(scope, ignoreCase: true), alias, start, end, p, i, s);
    }

    private static bool TryBound(string input, int maximum, out int value)
        => int.TryParse(input, NumberStyles.None, CultureInfo.InvariantCulture, out value)
            && value >= 1 && value <= maximum;

    internal bool IsAdmissible(HostProfile profile, IConfiguration config)
    {
        var root = config.GetSection("Intelliman");
        return Scope != DeploymentEnvironment.Local && Scope == profile.Environment && profile.Role == HostRole.Edge
            && profile.FacebookPageWatcherConfigured && RelaySettings.Enabled(root)
            && root.GetValue<bool>("Watchers:FacebookPage:Polling:Enabled")
            && root.GetValue<bool>("Relay:PublicationOutbox:Enabled")
            && root.GetValue<bool>("Relay:HistoryRecovery:Enabled");
    }

    // Return 0 only on a verified complete retained interval, 4 for a
    // durable attempt with unresolved coverage, 2 for preflight rejection,
    // 3 for unknown/incomplete persistence. The provider's normal Page feed
    // currently never proves a retained interval completely.
    internal async Task<int> RunAsync(IServiceProvider services, TextWriter output,
        string leasePath, CancellationToken token)
    {
        bool started = false;
        try
        {
            var profile = services.GetRequiredService<HostProfile>();
            if (!IsAdmissible(profile, services.GetRequiredService<IConfiguration>()))
                throw new ArgumentException("History recovery not enabled.");
            PageSchedule schedule = services.GetRequiredService<PageSchedule>();
            PageSelection page = schedule.Pages.Single(p => p.Selection.Source.SourceId == SourceAlias).Selection;
            var clock = services.GetRequiredService<TimeProvider>();
            if (page.TrialPostId is not null || ThroughUtc > clock.GetUtcNow())
                throw new ArgumentException("Expected a normal configured Page and past interval.");
            var duration = TimeSpan.FromSeconds(Seconds);
            if (Pages > schedule.Limit || duration > schedule.Timeout)
                throw new ArgumentException("Requested recovery exceeds the configured Page polling limit.");
            var window = new HistoryWindow(page.WatchStartUtc, FromUtc, ThroughUtc, Pages, Items, duration);

            // An explicit command can run only once at a time in this container.
            // Do not unlink the lock while other exec processes could hold it.
            using FileStream lease = File.Open(leasePath, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
            using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
            deadline.CancelAfter(window.MaxDuration + TimeSpan.FromSeconds(30));
            await using var scope = services.CreateAsyncScope();
            var recovery = scope.ServiceProvider.GetRequiredService<PageHistoryRecovery>();
            started = true;
            HistoryCoverageReceipt receipt = await recovery.RecoverAsync(page, window, deadline.Token);
            SourceHistoryCoverage attempt = receipt.Attempt;
            await output.WriteLineAsync(JsonSerializer.Serialize(new
            {
                attempt.Attempt, attempt.WindowStartUtc, attempt.WindowEndUtc, attempt.CompletedAtUtc,
                attempt.Pages, attempt.Inspected, attempt.AlreadyKnown, attempt.Captured,
                attempt.SkippedUnsupported, attempt.UnresolvedItems, attempt.UnverifiedTimes,
                attempt.GapFlags, attempt.VerifiedRetainedWindow, receipt.CoveredThroughUtc, receipt.WatermarkAdvanced
            }));
            return attempt.VerifiedRetainedWindow && attempt.GapFlags == 0
                && attempt.UnresolvedItems == 0 && attempt.UnverifiedTimes == 0 ? 0 : 4;
        }
        catch (Exception)
        {
            await output.WriteLineAsync(started
                ? "Page history outcome incomplete or unconfirmed. Inspect durable attempt and publication state; do not blindly retry."
                : "Page history recovery rejected. Check the configured source, watch start, UTC bounds and recovery limits. No scan started.");
            return started ? 3 : 2;
        }
    }
}
