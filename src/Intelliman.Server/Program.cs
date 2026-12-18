using Intelliman.Contracts.Configuration;
using Intelliman.Core.Hosting;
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
builder.Services.AddProbeClient();
builder.Services.AddOperatorClient();
builder.AddSenderSignIn();

builder.Services.AddSingleton(serviceProvider =>
{
    IConfiguration configuration = serviceProvider.GetRequiredService<IConfiguration>();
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
});

WebApplication app = builder.Build();
HostProfile profile = app.Services.GetRequiredService<HostProfile>();

app.MapContainerHealthEndpoints();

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

if (app.Environment.IsDevelopment())
{
    app.MapGet("/scaffold", () => new
    {
        Service = "intelliman",
        Stage = "Scaffold",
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
    "intelliman scaffold started for {Role} in {Environment}. External integrations are not implemented or active in this scaffold.",
    profile.Role,
    profile.Environment);

app.Run();

public partial class Program;