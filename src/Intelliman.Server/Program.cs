using Intelliman.Contracts.Configuration;
using Intelliman.Core.Hosting;
using Intelliman.Server.Direct;
using Intelliman.Server.Poc;
using Niobium.Platform;
using OpenTelemetry.Instrumentation.Http;

WebApplicationBuilder builder = WebApplication.CreateBuilder(args);
builder.AddContainerServiceDefaults();
// WAHA file paths carry private message identifiers. Keep them out of HTTP traces.
builder.Services.PostConfigureAll<HttpClientTraceInstrumentationOptions>(options =>
{
    Func<HttpRequestMessage, bool>? previous = options.FilterHttpRequestMessage;
    options.FilterHttpRequestMessage = request =>
        !(request.RequestUri is { IsLoopback: true } && request.Headers.Contains("X-Api-Key"))
        && (previous?.Invoke(request) ?? true);
});
static HostProfile ReadProfile(IConfiguration configuration)
{
    IConfigurationSection section = configuration.GetSection(IntellimanOptions.SectionName);
    IntellimanOptions settings = new()
    {
        Environment = section.GetValue("Environment", DeploymentEnvironment.Local),
        Role = section.GetValue("Role", HostRole.Edge),
        PipelineMode = section.GetValue("PipelineMode", PipelineMode.Direct)
    };

    // Bind only this role's configuration. Stale settings for an inactive
    // watcher must not prevent a different role or provider from starting.
    if (settings.Role == HostRole.Edge)
    {
        IConfigurationSection watchers = section.GetSection("Watchers");
        settings.Watchers.WhatsApp.Enabled = watchers.GetValue("WhatsApp:Enabled", false);
        settings.Watchers.FacebookPage.Enabled = watchers.GetValue("FacebookPage:Enabled", false);

        if (settings.Watchers.FacebookPage.Enabled)
        {
            settings.Watchers.FacebookPage.AccessMode = watchers.GetValue(
                "FacebookPage:AccessMode", FacebookPageAccessMode.PublicThirdPartyPage);
            settings.Watchers.FacebookPage.ContentScope = watchers.GetValue(
                "FacebookPage:ContentScope", FacebookPageContentScope.PageAuthoredOnly);
        }
    }

    return HostProfile.Create(settings);
}

HostProfile profile = ReadProfile(builder.Configuration);
builder.Services.AddSingleton(profile);
bool direct = builder.AddDirect(profile);
if (!direct)
{
    builder.Services.AddProbeClient();
    builder.Services.AddOperatorClient();
    builder.AddSenderSignIn();
}

WebApplication app = builder.Build();

app.MapContainerHealthEndpoints();

if (!direct)
{
    if (app.MapSenderSignIn(profile))
    {
        app.Run();
        return;
    }

    bool observer = app.MapOperatorProbe(profile);
    if (app.MapTransportProbe(profile, observer) || observer)
    {
        app.Run();
        return;
    }
}

if (app.Environment.IsDevelopment())
{
    app.MapGet("/scaffold", () => new
    {
        Service = "intelliman",
        Stage = direct ? "Direct" : "Scaffold",
        Environment = profile.Environment.ToString().ToUpperInvariant(),
        Role = profile.Role.ToString(),
        PipelineMode = profile.PipelineMode.ToString(),
        ConfiguredWatchers = new
        {
            WhatsApp = profile.WhatsAppWatcherConfigured,
            FacebookPage = profile.FacebookPageWatcherConfigured
        },
        ActiveIntegrations = Array.Empty<string>()
    });
}

app.Logger.LogInformation(
    direct ? "intelliman Direct storage and routing configured for {Role} in {Environment}. Provider workers remain inactive."
    : "intelliman scaffold started for {Role} in {Environment}. External integrations are not implemented or active in this scaffold.",
    profile.Role,
    profile.Environment);

app.Run();

public partial class Program;