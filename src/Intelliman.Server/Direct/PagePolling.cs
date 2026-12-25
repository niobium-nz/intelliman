using System.Globalization;
using System.Text.RegularExpressions;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Hosting;
using Niobium.SNS.Facebook;

namespace Intelliman.Server.Direct;

internal static class PagePolling
{
    public static void AddPagePolling(this WebApplicationBuilder builder, HostProfile profile, IReadOnlyList<DirectRoute> routes)
    {
        IConfigurationSection watcher = builder.Configuration.GetSection("Intelliman:Watchers:FacebookPage");
        var (schedule, provider, keyName) = ReadConfiguration(watcher, profile.Environment,
            profile.WhatsAppWatcherConfigured, routes);
        IServiceCollection services = builder.Services;
        services.AddSingleton(schedule);
        services.AddFacebookPageReader(provider, builder.Configuration[keyName] ?? "");
        services.AddTransient<PagePoller>();
        services.AddHostedService<PageWatcher>();
    }

    // Shared by the actual runtime and the offline operator routing preview.
    // This validates settings without creating a provider client or starting a watcher.
    internal static (PageSchedule Schedule, FacebookPageProvider Provider, string KeyName) ReadConfiguration(
        IConfigurationSection watcher, DeploymentEnvironment environment, bool whatsappConfigured,
        IReadOnlyList<DirectRoute> routes)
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

        IConfigurationSection trialId = watcher.GetSection("TrialPostId");
        bool trialEnabled = watcher.GetValue<bool>("TrialEnabled");
        string? trialPostId = trialId.Value;
        if ((trialEnabled || trialId.Exists()) && (!trialEnabled || environment != DeploymentEnvironment.Test
            || whatsappConfigured || routes.Count != 1 || routes[0].Destinations.Count != 1
            || limit > 8 || trialPostId is null || trialId.GetChildren().Any()
            || !Regex.IsMatch(trialPostId, @"\A[A-Za-z0-9_.:-]{1,256}\z")))
        {
            throw new InvalidOperationException("A public Page trial requires TEST, one Page, one destination and a bounded post selection.");
        }

        List<ScheduledPage> pages = [];
        HashSet<string> configured = routes.Where(route => route.Source.Provider == SourceKind.FacebookPage)
            .Select(route => route.Source.SourceId).ToHashSet(StringComparer.Ordinal);
        foreach (IConfigurationSection source in watcher.GetSection("Sources").GetChildren())
        {
            bool matched = configured.Remove(source.Key);
            string? url = source["Url"];
            if (!matched || (url != null && !Regex.IsMatch(url, @"\Ahttps://www\.facebook\.com/[a-zA-Z0-9._-]{1,128}/?\z"))
                || !DateTimeOffset.TryParseExact(RelaySettings.RenamedValue(source, "WatchStartUtc", "StartUtc"), "yyyy-MM-dd'T'HH:mm:ss'Z'",
                    CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal, out DateTimeOffset start))
            {
                throw new InvalidOperationException("A routed Page and explicit WatchStartUtc are required.");
            }

            var selection = new PageSelection(source.Key, source["PageId"] ?? "", url, start, trialPostId);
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
                logger.LogError("Page {Source} stopped after an incomplete poll. Check the handoff before restarting.",
                    page.Source.SourceId);
                return;
            }

            if (page.TrialPostId is not null)
            {
                return;
            }

            await Task.Delay(entry.Interval, clock, token);
        }
    }
}
