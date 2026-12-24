using Intelliman.Contracts.Configuration;
using Intelliman.Core.Hosting;
using Intelliman.Server.Direct;
using Intelliman.Server.Poc;
using Intelliman.Server.Onboarding;
using Intelliman.Server.Recovery;
using Intelliman.Server.Dashboard;
using Intelliman.Server.Preprocessing;
using Intelliman.Server.Administration;
using Niobium.Platform;
using OpenTelemetry.Instrumentation.Http;

#if INTELLIMAN_WAHA_HISTORY
bool whatsappHistoryRequested = args.Any(arg => arg.StartsWith(WhatsAppHistoryCommand.Command, StringComparison.OrdinalIgnoreCase));
WhatsAppHistoryCommand? whatsappHistoryCommand = null;
if (whatsappHistoryRequested)
{
    whatsappHistoryCommand = WhatsAppHistoryCommand.Parse(args);
    if (whatsappHistoryCommand is null)
    {
        await Console.Out.WriteLineAsync(WhatsAppHistoryCommand.Usage);
        Environment.ExitCode = 2;
        return;
    }
}
#else
if (args.Any(arg => arg.StartsWith("--recover-whatsapp-history", StringComparison.OrdinalIgnoreCase)))
{
    await Console.Out.WriteLineAsync("WhatsApp history is unavailable in this build.");
    Environment.ExitCode = 2;
    return;
}
#endif

// Private commands run inside existing containers without starting another host or workers.
if (args.Any(arg => arg.StartsWith("--edge-identity", StringComparison.OrdinalIgnoreCase)))
{
    Environment.ExitCode = await EdgeIdentityCommand.ExecuteAsync(args);
    return;
}

if (args.Any(arg => arg.StartsWith("--sender-session", StringComparison.OrdinalIgnoreCase)))
{
    Environment.ExitCode = await SenderStatusCommand.ExecuteAsync(args);
    return;
}

if (args.Any(arg => arg.StartsWith("--reader-session", StringComparison.OrdinalIgnoreCase)))
{
    Environment.ExitCode = await ReaderSessionCommand.ExecuteAsync(args);
    return;
}

// A private role-local terminal bridge for the isolated TEST console.
if (args.Length == 1 && args[0] is OnboardingConsoleBridge.Command or OnboardingConsoleBridge.LegacyCommand)
{
    Environment.ExitCode = await OnboardingConsoleBridge.RunAsync(Console.In, Console.Out, CancellationToken.None,
        legacy: args[0] == OnboardingConsoleBridge.LegacyCommand);
    return;
}

#if INTELLIMAN_WAHA_HISTORY
WebApplicationBuilder builder = WebApplication.CreateBuilder(whatsappHistoryRequested ? [] : args);
#else
WebApplicationBuilder builder = WebApplication.CreateBuilder(args);
#endif
builder.AddContainerServiceDefaults();
// Keep WAHA message identifiers, provider credentials, cursors and signed CDN paths out of HTTP traces.
builder.Services.PostConfigureAll<HttpClientTraceInstrumentationOptions>(options =>
{
    Func<HttpRequestMessage, bool>? previous = options.FilterHttpRequestMessage;
    options.FilterHttpRequestMessage = request =>
        !request.Headers.Contains("X-Api-Key")
        && request.RequestUri?.IdnHost != "api.scrapecreators.com"
        && request.RequestUri?.IdnHost != "api.resend.com"
        && request.RequestUri?.IdnHost.EndsWith(".fbcdn.net", StringComparison.Ordinal) != true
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
#if INTELLIMAN_WAHA_HISTORY
if (whatsappHistoryRequested && !WhatsAppHistoryCommand.IsAdmissible(profile, builder.Configuration))
{
    await Console.Out.WriteLineAsync("WhatsApp history recovery requires the opted-in TEST Edge reader.");
    Environment.ExitCode = 2;
    return;
}
#endif
builder.Services.AddSingleton(profile);
bool admin = GroupAdminEndpoint.Register(builder,profile);
bool preprocessor = !admin && PreprocessorHost.Register(builder,profile);
bool deadLetterOperator = !admin && !preprocessor && DeadLetterOperatorEndpoint.Register(builder, profile);
bool onboarding = !admin && !preprocessor && !deadLetterOperator && OnboardingEndpoint.Register(builder, profile);
bool direct = !admin && !preprocessor && !deadLetterOperator && !onboarding && builder.AddDirect(profile);
bool repairExecution = !admin && !preprocessor && DeadLetterRepairExecutionEndpoint.Register(builder, profile, direct);
bool replay = !admin && !preprocessor && RecoveryReplayEndpoint.Register(builder,profile,direct);
bool dashboard = !admin && !preprocessor && DashboardEndpoint.Register(builder, profile, direct);
if (!admin && !preprocessor && !direct && !onboarding && !deadLetterOperator)
{
    builder.Services.AddProbeClient();
    builder.Services.AddOperatorClient();
    builder.AddSenderSignIn();
}

WebApplication app = builder.Build();

#if INTELLIMAN_WAHA_HISTORY
if (whatsappHistoryCommand != null)
{
    await using (app)
    {
        Environment.ExitCode = await whatsappHistoryCommand.RunAsync(app.Services, Console.Out,
            "/tmp/intelliman-whatsapp-history.lock", CancellationToken.None);
    }
    return;
}
#endif
app.MapContainerHealthEndpoints();

if(admin)
{
    app.Services.GetRequiredService<GroupAdminEndpoint>().Map(app);
    app.Run();
    return;
}
if(preprocessor)
{
    app.Services.GetRequiredService<PreprocessorSubscription>().Map(app);
    app.Run();
    return;
}

if (deadLetterOperator)
{
    app.Services.GetRequiredService<DeadLetterOperatorEndpoint>().Map(app);
    app.Run();
    return;
}

if (onboarding)
{
    app.Services.GetRequiredService<OnboardingEndpoint>().Map(app);
    app.Run();
    return;
}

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

SessionOperator? control = app.Services.GetService<SessionOperator>();
control?.Map(app);
app.Services.GetService<RecoveryAdmissionEndpoint>()?.Map(app);
if (repairExecution) app.Services.GetRequiredService<DeadLetterRepairExecutionEndpoint>().Map(app);
if (replay) app.Services.GetRequiredService<RecoveryReplayEndpoint>().Map(app);
if (dashboard) app.Services.GetRequiredService<DashboardEndpoint>().Map(app);
DispatchSubscription? subscription = app.Services.GetService<DispatchSubscription>();
subscription?.Map(app);
List<string> integrations = [];
ReaderCapture? reader = app.Services.GetService<ReaderCapture>();
if (reader != null)
{
    reader.Map(app);
    integrations.Add("WhatsApp");
}

PageSchedule? schedule = app.Services.GetService<PageSchedule>();
if (schedule != null)
{
    integrations.Add("FacebookPage");
}

if (profile.Role == HostRole.Dispatcher && control != null)
{
    integrations.Add(subscription == null ? "SenderOperator" : "Dispatch");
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
        ActiveIntegrations = integrations
    });
}

app.Logger.LogInformation(
    integrations.Count > 0 ? "intelliman Direct integrations configured for {Role} in {Environment}."
    : direct ? "intelliman Direct storage and routing configured for {Role} in {Environment}. Provider workers remain inactive."
    : "intelliman scaffold started for {Role} in {Environment}. External integrations are not implemented or active in this scaffold.",
    profile.Role,
    profile.Environment);

app.Run();

public partial class Program;
