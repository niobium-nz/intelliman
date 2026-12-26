using Intelliman.Contracts.Configuration;
using Intelliman.Core.Hosting;
using Intelliman.Server.Direct;
using Intelliman.Server.Poc;
using Intelliman.Server.Onboarding;
using Intelliman.Server.Recovery;
using Intelliman.Server.Dashboard;
using Intelliman.Server.Preprocessing;
using Intelliman.Server.Administration;
using Intelliman.Server.Invitations;
using Niobium.Platform;
using OpenTelemetry.Instrumentation.Http;

// Explicit history recovery is a one-shot private container command, not a
// new HTTP listener or another scheduled polling worker. Invalid command lines
// must not fall through to the ordinary host.
bool historyRequested = args.Any(arg => arg.StartsWith(PageHistoryCommand.Command, StringComparison.OrdinalIgnoreCase));
PageHistoryCommand? historyCommand = null;
if (historyRequested)
{
    historyCommand = PageHistoryCommand.Parse(args);
    if (historyCommand is null)
    {
        await Console.Out.WriteLineAsync(PageHistoryCommand.Usage);
        Environment.ExitCode = 2;
        return;
    }
}

// Separate one-shot WhatsApp history; an unsupported or malformed command
// must never fall through to any ordinary worker or other private command.
bool whatsappHistoryRequested = args.Any(arg => arg.StartsWith("--recover-whatsapp-history", StringComparison.OrdinalIgnoreCase));
#if INTELLIMAN_WAHA_HISTORY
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
if (whatsappHistoryRequested)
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

// The private dashboard command attaches only to an existing configured owning hosted worker. Reject malformed commands
// instead of falling through to normal host startup.
if (args.Any(arg => arg.StartsWith(DashboardConsoleBridge.Command, StringComparison.OrdinalIgnoreCase)))
{
    Environment.ExitCode = args.Length == 1 && args[0] == DashboardConsoleBridge.Command
        ? await DashboardConsoleBridge.RunAsync(Console.In, Console.Out, CancellationToken.None) : 2;
    return;
}

// Automated linked TEST acceptance uses only the existing isolated operator.
if (args.Any(arg => arg.StartsWith(OnboardingLinkedTestAcceptance.Command, StringComparison.OrdinalIgnoreCase)
    || arg.StartsWith(OnboardingLinkedTestAcceptance.GroupsCommand,StringComparison.OrdinalIgnoreCase)))
{
    Environment.ExitCode = args.Length == 2 && args[0] is OnboardingLinkedTestAcceptance.Command or OnboardingLinkedTestAcceptance.GroupsCommand
        ? await OnboardingLinkedTestAcceptance.RunAsync(Console.Out, CancellationToken.None, args[1],
            groupsOnly: args[0] == OnboardingLinkedTestAcceptance.GroupsCommand) : 2;
    return;
}

// A private role-local terminal bridge for the isolated TEST console.
if (args.Length == 1 && args[0] is OnboardingConsoleBridge.Command or OnboardingConsoleBridge.LegacyCommand)
{
    Environment.ExitCode = await OnboardingConsoleBridge.RunAsync(Console.In, Console.Out, CancellationToken.None,
        legacy: args[0] == OnboardingConsoleBridge.LegacyCommand);
    return;
}

// One deliberate deployment-time bootstrap on the already-configured TEST
// worker. A malformed command or wrong profile cannot start a normal host.
bool initializeGate = args.Any(arg => arg.StartsWith(RecoveryGateBootstrap.Command, StringComparison.OrdinalIgnoreCase));
if (initializeGate && (args.Length != 1 || args[0] != RecoveryGateBootstrap.Command
    || !RecoveryGateBootstrap.ExpectedHistoricalProfile(Environment.GetEnvironmentVariable)))
{
    await Console.Out.WriteLineAsync("Recovery gate initialization rejected: expected the owning TEST recovery Dispatcher.");
    Environment.ExitCode = 2;
    return;
}

WebApplicationBuilder builder = WebApplication.CreateBuilder(historyRequested || whatsappHistoryRequested || initializeGate ? [] : args);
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
// An explicit compatibility opt-in must never be silently shadowed by another role.
var roleRoot = builder.Configuration.GetSection(IntellimanOptions.SectionName);
if (roleRoot.GetValue<bool>("WhatsApp:LegacyCatalog:Enabled"))
    LegacySenderCatalogScope.RequireCompatibleRole(roleRoot, profile, roleRoot.GetValue<bool>("Dispatch:Enabled"));
if (roleRoot.GetValue<bool>("Relay:DurableDispatch:RepairExecution:Enabled"))
    _ = ConfiguredDeadLetterCustody.ReadExecution(roleRoot, profile);
if (historyRequested && !historyCommand!.IsAdmissible(profile, builder.Configuration))
{
    await Console.Out.WriteLineAsync("Page history recovery rejected: expected the owning opted-in Edge Page runtime and matching hosted scope.");
    Environment.ExitCode = 2;
    return;
}
#if INTELLIMAN_WAHA_HISTORY
if (whatsappHistoryRequested && !whatsappHistoryCommand!.IsAdmissible(profile, builder.Configuration))
{
    await Console.Out.WriteLineAsync("WhatsApp history recovery requires the owning opted-in Edge reader and matching hosted scope.");
    Environment.ExitCode = 2;
    return;
}
#endif
builder.Services.AddSingleton(profile);
bool invitation = InvitationWorkerRegistration.Register(builder,profile);
bool admin = !invitation && GroupAdminEndpoint.Register(builder,profile);
bool preprocessor = !invitation && !admin && PreprocessorHost.Register(builder,profile);
bool deadLetterOperator = !invitation && !admin && !preprocessor && DeadLetterOperatorEndpoint.Register(builder, profile);
bool onboarding = !invitation && !admin && !preprocessor && !deadLetterOperator && OnboardingEndpoint.Register(builder, profile);
bool direct = !invitation && !admin && !preprocessor && !deadLetterOperator && !onboarding && builder.AddDirect(profile);
bool repairExecution = !invitation && !admin && !preprocessor && DeadLetterRepairExecutionEndpoint.Register(builder, profile, direct);
bool replay = !invitation && !admin && !preprocessor && RecoveryReplayEndpoint.Register(builder,profile,direct);
bool dashboard = !invitation && !admin && !preprocessor && DashboardEndpoint.Register(builder, profile, direct);
if (!invitation && !admin && !preprocessor && !direct && !onboarding && !deadLetterOperator)
{
    builder.Services.AddProbeClient();
    builder.Services.AddOperatorClient();
    builder.AddSenderSignIn();
}

if (historyRequested)
{
    if (!direct)
    {
        await Console.Out.WriteLineAsync("Page history recovery rejected: expected the existing Direct Edge composition.");
        Environment.ExitCode = 2;
        return;
    }
    await using WebApplication commandApp = builder.Build();
    Environment.ExitCode = await historyCommand!.RunAsync(commandApp.Services, Console.Out,
        Path.Combine(Path.GetTempPath(), "intelliman-page-history.lock"), CancellationToken.None);
    return; // Never start hosted/background services or bind a web listener.
}

#if INTELLIMAN_WAHA_HISTORY
if (whatsappHistoryRequested)
{
    if (!direct)
    {
        await Console.Out.WriteLineAsync("WhatsApp history recovery rejected: expected the existing Direct Edge composition.");
        Environment.ExitCode = 2;
        return;
    }
    await using WebApplication commandApp = builder.Build();
    Environment.ExitCode = await whatsappHistoryCommand!.RunAsync(commandApp.Services, Console.Out,
        Path.Combine(Path.GetTempPath(), "intelliman-whatsapp-history.lock"), CancellationToken.None);
    return; // Never start hosted/background services or bind a web listener.
}
#endif

if (initializeGate)
{
    if (!direct || !RecoveryGateBootstrap.ExpectedStorage(builder.Configuration)
        || !builder.Services.Any(s => s.ServiceType == typeof(Intelliman.Core.Recovery.RecoveryScope)))
    {
        await Console.Out.WriteLineAsync("Recovery gate initialization rejected: expected the exact TEST storage and recovery scope.");
        Environment.ExitCode = 2;
        return;
    }
    await using WebApplication commandApp = builder.Build();
    Environment.ExitCode = await RecoveryGateBootstrap.RunAsync(commandApp.Services, Console.Out, CancellationToken.None);
    return; // No listener, scheduler or hosted worker is started by this command.
}

WebApplication app = builder.Build();

app.MapContainerHealthEndpoints();
if(invitation)
{
    InvitationWorkerRegistration.Map(app);
    app.Run();
    return;
}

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
