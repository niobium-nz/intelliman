using Intelliman.Contracts.Configuration;

namespace Intelliman.Core.Hosting;

public sealed record HostProfile
{
    private HostProfile(IntellimanOptions options, bool whatsAppWatcherConfigured, bool facebookPageWatcherConfigured)
    {
        this.Environment = options.Environment;
        this.Role = options.Role;
        this.PipelineMode = options.PipelineMode;
        this.WhatsAppWatcherConfigured = whatsAppWatcherConfigured;
        this.FacebookPageWatcherConfigured = facebookPageWatcherConfigured;
    }

    public DeploymentEnvironment Environment { get; }

    public HostRole Role { get; }

    public PipelineMode PipelineMode { get; }

    public bool WhatsAppWatcherConfigured { get; }

    public bool FacebookPageWatcherConfigured { get; }

    public static HostProfile Create(IntellimanOptions options)
    {
        ArgumentNullException.ThrowIfNull(options);

        bool environmentKnown = Enum.IsDefined(options.Environment);
        if (!environmentKnown)
        {
            throw new ArgumentException("Intelliman:Environment must be LOCAL, TEST or PROD.", nameof(options));
        }

        bool roleKnown = Enum.IsDefined(options.Role);
        if (!roleKnown)
        {
            throw new ArgumentException("Intelliman:Role must be Edge, Dispatcher or Preprocessor.", nameof(options));
        }

        bool directMode = options.PipelineMode == PipelineMode.Direct;
        if (!directMode)
        {
            throw new ArgumentException("The initial scaffold supports Intelliman:PipelineMode=Direct.", nameof(options));
        }

        if (options.Role != HostRole.Edge)
        {
            return new HostProfile(options, false, false);
        }

        WatcherOptions watchers = options.Watchers ?? throw new ArgumentException("The Edge watcher configuration is missing.", nameof(options));
        WhatsAppWatcherOptions whatsApp = watchers.WhatsApp ?? throw new ArgumentException("The WhatsApp watcher switch is missing.", nameof(options));
        FacebookPageWatcherOptions facebook = watchers.FacebookPage ?? throw new ArgumentException("The Facebook Page watcher switch is missing.", nameof(options));

        bool facebookScopeSupported = facebook.AccessMode == FacebookPageAccessMode.PublicThirdPartyPage
            && facebook.ContentScope == FacebookPageContentScope.PageAuthoredOnly;
        if (facebook.Enabled && !facebookScopeSupported)
        {
            throw new ArgumentException("Facebook watching is limited to public third-party Pages and Page-authored posts.", nameof(options));
        }

        return new HostProfile(options, whatsApp.Enabled, facebook.Enabled);
    }
}