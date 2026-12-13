namespace Intelliman.Contracts.Configuration;

public sealed class FacebookPageWatcherOptions
{
    public bool Enabled { get; set; }

    public FacebookPageAccessMode AccessMode { get; set; } = FacebookPageAccessMode.PublicThirdPartyPage;

    public FacebookPageContentScope ContentScope { get; set; } = FacebookPageContentScope.PageAuthoredOnly;
}