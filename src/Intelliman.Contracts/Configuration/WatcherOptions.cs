namespace Intelliman.Contracts.Configuration;

public sealed class WatcherOptions
{
    public WhatsAppWatcherOptions WhatsApp { get; set; } = new();

    public FacebookPageWatcherOptions FacebookPage { get; set; } = new();
}