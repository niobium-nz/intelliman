using System.Globalization;
using System.Text.RegularExpressions;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Niobium.Facebook.ScrapeCreators;
using Niobium.Messaging.Dapr;

namespace Intelliman.Server.Direct;

internal static class PagePolling
{
    public static void AddPagePolling(this WebApplicationBuilder builder, IReadOnlyList<DirectRoute> routes)
    {
        IConfigurationSection root = builder.Configuration.GetSection("Intelliman");
        IConfigurationSection watcher = root.GetSection("Watchers:FacebookPage");
        IConfigurationSection poll = watcher.GetSection("Polling");
        if (!poll.GetValue<bool>("Enabled"))
        {
            return;
        }

        int interval = poll.GetValue<int>("IntervalSeconds");
        int limit = poll.GetValue<int>("BatchLimit");
        int timeout = poll.GetValue<int>("TimeoutSeconds");
        if (watcher["Backend"] != "ScrapeCreatorsPublic" || interval <= 0 || limit <= 0 || timeout <= 0
            || interval > 86400 || timeout > 86400)
        {
            throw new InvalidOperationException("Select a supported public Page backend and bounded polling settings.");
        }

        List<PageSelection> pages = [];
        HashSet<string> configured = routes.Where(route => route.Source.Provider == SourceKind.FacebookPage)
            .Select(route => route.Source.SourceId).ToHashSet(StringComparer.Ordinal);
        foreach (IConfigurationSection source in watcher.GetSection("Sources").GetChildren())
        {
            bool matched = configured.Remove(source.Key);
            string? url = source["Url"];
            if (!matched || (url != null && !Regex.IsMatch(url, @"\Ahttps://www\.facebook\.com/[a-zA-Z0-9._-]{1,128}/?\z"))
                || !DateTimeOffset.TryParseExact(source["StartUtc"], "yyyy-MM-dd'T'HH:mm:ss'Z'",
                    CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal, out DateTimeOffset start))
            {
                throw new InvalidOperationException("A routed Page and explicit UTC start time are required.");
            }

            pages.Add(new PageSelection(source.Key, source["PageId"] ?? "", url, start));
        }

        if (pages.Count == 0 || configured.Count > 0 || pages.Select(p => p.PageId).Distinct().Count() != pages.Count)
        {
            throw new InvalidOperationException("Expected one unique Page per enabled route.");
        }

        IServiceCollection services = builder.Services;
        services.AddSingleton(new PageSchedule(pages.AsReadOnly(), limit, TimeSpan.FromSeconds(interval),
            TimeSpan.FromSeconds(timeout)));
        services.AddScrapeCreatorsFacebook(builder.Configuration["SCRAPECREATORS_API_KEY"] ?? "");
        services.AddDaprQueuePublisher(new DaprQueue<DispatchPostCommand>(root["Dapr:PubSubName"] ?? ""),
            builder.Configuration.GetValue("DAPR_HTTP_PORT", 3500));
        services.AddTransient<Func<DispatchPostCommand, CancellationToken, Task>>(sp =>
            sp.GetRequiredService<IDaprQueuePublisher<DispatchPostCommand>>().PublishAsync);
        services.AddSingleton(TimeProvider.System);
        services.AddTransient<PagePoller>();
        services.AddHostedService<PageWatcher>();
    }
}

internal sealed record PageSchedule(IReadOnlyList<PageSelection> Pages, int Limit, TimeSpan Interval, TimeSpan Timeout);

internal sealed class PageWatcher(PageSchedule schedule, IServiceScopeFactory scopes, ILogger<PageWatcher> logger)
    : BackgroundService
{
    protected override Task ExecuteAsync(CancellationToken stoppingToken)
        => Task.WhenAll(schedule.Pages.Select(page => WatchAsync(page, stoppingToken)));

    private async Task WatchAsync(PageSelection page, CancellationToken token)
    {
        while (!token.IsCancellationRequested)
        {
            try
            {
                await using AsyncServiceScope scope = scopes.CreateAsyncScope();
                using CancellationTokenSource deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
                deadline.CancelAfter(schedule.Timeout);
                PagePoller poller = scope.ServiceProvider.GetRequiredService<PagePoller>();
                PagePollResult result = await poller.PollAsync(page, schedule.Limit, deadline.Token);
                logger.LogInformation("Page {Source} polled {Batches} batches, published {Published}, already known {Known}.",
                    page.Source.SourceId, result.Batches, result.Published, result.Known);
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

            await Task.Delay(schedule.Interval, token);
        }
    }
}
