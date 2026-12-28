using System.Globalization;
using System.Text.RegularExpressions;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Niobium.SNS;
using Niobium.SNS.Facebook;

namespace Intelliman.Server.Direct;

internal static class PagePolling
{
    public static void AddPagePolling(this WebApplicationBuilder builder, IReadOnlyList<DirectRoute> routes)
        => RegisterSources(builder, routes.Select(route => route.Source).ToArray(), independent: false);

    internal static void AddMonitorPagePolling(this WebApplicationBuilder builder, IReadOnlyList<SourceIdentity> sources)
        => RegisterSources(builder, sources, independent: true);

    private static void RegisterSources(WebApplicationBuilder builder, IReadOnlyList<SourceIdentity> sources, bool independent)
    {
        IConfigurationSection watcher = builder.Configuration.GetSection("Intelliman:Watchers:FacebookPage");
        var (schedule, provider, keyName) = ReadOwnConfiguration(watcher, sources);
        IServiceCollection services = builder.Services;
        services.AddSingleton(schedule);
        services.AddFacebookSocialFeed(provider, builder.Configuration[keyName] ?? "");
        if (independent)
            services.AddTransient(sp => new PagePoller(sp.GetRequiredService<ISocialFeedReader>(),
                sp.GetRequiredService<MonitorPublication>(), sp.GetRequiredService<ImageWriter>(),
                sp.GetRequiredService<SourceTracking>(), sp.GetRequiredService<TimeProvider>()));
        else
            services.AddTransient<PagePoller>();
        services.AddHostedService<PageWatcher>();
    }

    // Shared by the actual runtime and the offline operator routing preview.
    // This validates settings without creating a provider client or starting a watcher.
    internal static (PageSchedule Schedule, FacebookPageProvider Provider, string KeyName) ReadConfiguration(
        IConfigurationSection watcher, IReadOnlyList<DirectRoute> routes)
        => ReadOwnConfiguration(watcher, routes.Select(route => route.Source).ToArray());

    internal static (PageSchedule Schedule, FacebookPageProvider Provider, string KeyName) ReadOwnConfiguration(
        IConfigurationSection watcher, IReadOnlyList<SourceIdentity> sources)
    {
        IConfigurationSection poll = watcher.GetSection("Polling");
        TimeSpan interval = ReadInterval(poll.GetSection("IntervalSeconds"), TimeSpan.FromMinutes(30));
        int limit = poll.GetValue<int>("BatchLimit");
        int timeout = poll.GetValue<int>("TimeoutSeconds");
        (FacebookPageProvider provider, string keyName) = watcher["Backend"] switch
        {
            "ScrapeCreatorsPublic" => (FacebookPageProvider.ScrapeCreators, "SCRAPECREATORS_API_KEY"),
            "LurkApiPublic" => (FacebookPageProvider.LurkApi, "LURKAPI_API_KEY"),
            _ => throw new InvalidOperationException("Select a supported public Page backend.")
        };
        if (limit <= 0 || timeout <= 0 || timeout > 86400)
        {
            throw new InvalidOperationException("Select a supported public Page backend and bounded polling settings.");
        }

        // The old live one-post trial was a distinct historical rehearsal,
        // not a product capability. Refuse old enabled/selected settings in
        // any owning environment; never convert a bounded old trial to an
        // ordinary continuous watch. Explicit legacy false remains compatible.
        var children = watcher.GetChildren().ToArray();
        IConfigurationSection? trial = children.SingleOrDefault(child =>
            string.Equals(child.Key, "TrialEnabled", StringComparison.OrdinalIgnoreCase));
        if (children.Any(child => string.Equals(child.Key, "TrialPostId", StringComparison.OrdinalIgnoreCase))
            || trial is not null && (trial.GetChildren().Any() || !bool.TryParse(trial.Value, out bool enabled) || enabled))
        {
            throw new InvalidOperationException("Historical Page trial settings are not admitted in the continuous watcher.");
        }

        List<ScheduledPage> pages = [];
        HashSet<string> configured = sources.Where(source => source.Provider == SourceKind.FacebookPage)
            .Select(source => source.SourceId).ToHashSet(StringComparer.Ordinal);
        foreach (IConfigurationSection source in watcher.GetSection("Sources").GetChildren())
        {
            bool matched = configured.Remove(source.Key);
            string? url = source["Url"];
            if (!matched || (url != null && !Regex.IsMatch(url, @"\Ahttps://www\.facebook\.com/[a-zA-Z0-9._-]{1,128}/?\z"))
                || !DateTimeOffset.TryParseExact(RelaySettings.RenamedValue(source, "WatchStartUtc", "StartUtc"), "yyyy-MM-dd'T'HH:mm:ss'Z'",
                    CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal, out DateTimeOffset start))
            {
                throw new InvalidOperationException("An owned Page and explicit WatchStartUtc are required.");
            }

            var selection = new PageSelection(source.Key, source["PageId"] ?? "", url, start);
            pages.Add(new ScheduledPage(selection, ReadInterval(source.GetSection("IntervalSeconds"), interval)));
        }

        if (pages.Count == 0 || configured.Count > 0 || pages.Select(p => p.Selection.PageId).Distinct().Count() != pages.Count)
        {
            throw new InvalidOperationException("Expected one unique Page per enabled route.");
        }

        return (new PageSchedule(pages.AsReadOnly(), limit, TimeSpan.FromSeconds(timeout)), provider, keyName);
    }

    private static TimeSpan ReadInterval(IConfigurationSection setting, TimeSpan fallback)
    {
        if (!setting.Exists())
        {
            return fallback;
        }

        if (setting.GetChildren().Any() || !int.TryParse(setting.Value, NumberStyles.None,
                CultureInfo.InvariantCulture, out int seconds) || seconds is < 1 or > 86400)
        {
            throw new InvalidOperationException("Page polling intervals must be whole seconds between 1 and 86400.");
        }

        return TimeSpan.FromSeconds(seconds);
    }
}

internal sealed record ScheduledPage(PageSelection Selection, TimeSpan Interval);

internal sealed record PageSchedule(IReadOnlyList<ScheduledPage> Pages, int Limit, TimeSpan Timeout);

internal sealed class PageWatcher(PageSchedule schedule, IServiceScopeFactory scopes, ILogger<PageWatcher> logger,
    TimeProvider clock)
    : BackgroundService
{
    protected override Task ExecuteAsync(CancellationToken stoppingToken)
        => Task.WhenAll(schedule.Pages.Select(page => WatchAsync(page, stoppingToken)));

    private async Task WatchAsync(ScheduledPage entry, CancellationToken token)
    {
        PageSelection page = entry.Selection;
        while (!token.IsCancellationRequested)
        {
            try
            {
                await using AsyncServiceScope scope = scopes.CreateAsyncScope();
                using CancellationTokenSource deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
                deadline.CancelAfter(schedule.Timeout);
                PagePoller poller = scope.ServiceProvider.GetRequiredService<PagePoller>();
                PagePollResult result = await poller.PollAsync(page, schedule.Limit, deadline.Token);
                logger.LogInformation("Page {Source} polled {Batches} batches, published {Published}, persisted pending {Pending}, already known {Known}.",
                    page.Source.SourceId, result.Batches, result.Published, result.PersistedPending, result.Known);
                if (result.Unsupported != 0 || result.UnverifiedTimes != 0)
                {
                    logger.LogWarning("Page {Source} had {Unsupported} unsupported items and {Unverified} unverified publication times.",
                        page.Source.SourceId, result.Unsupported, result.UnverifiedTimes);
                }
            }
            catch (OperationCanceledException) when (token.IsCancellationRequested)
            {
                return;
            }
            catch (Exception)
            {
                // Never log provider bodies, signed locations or post contents. A failed
                // publish may already have succeeded. Stop this source for manual review.
                logger.LogError("Page {Source} stopped after an incomplete poll. Check the publication and source checkpoint before restarting.",
                    page.Source.SourceId);
                return;
            }

            await Task.Delay(entry.Interval, clock, token);
        }
    }
}
