using System.Net.Mail;
using System.Security.Cryptography;
using System.Text.Encodings.Web;
using System.Text.Json;
using Intelliman.Core.Recovery;
using Intelliman.Server.Direct;
using Microsoft.Extensions.Http.Resilience;
using Niobium.Platform.Notification.Email;
using Niobium.Platform.Notification.Email.Resend;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Recovery;

internal sealed record SessionNoticeSettings(RecoveryScope Scope, string EmailFrom, string EmailTo,
    SessionMaintenancePolicy? Maintenance, IReadOnlyList<RecoveryScope> DeliveryScopes,
    string? ReaderAccountFingerprint = null)
{
    public override string ToString() => nameof(SessionNoticeSettings);
}

// The existing Niobium email client is the provider boundary. A true result
// establishes client handoff only, not recipient receipt. False or loss can
// be ambiguous; no email provider POST retry is configured or made here.
internal sealed class SessionNoticeEmailHandoff(IEmailNotificationClient client, SessionNoticeSettings settings) : ISessionNoticeHandoff
{
    public async Task<string?> HandoffAsync(SessionNotice notice, CancellationToken token)
    {
        var scope = settings.DeliveryScopes.SingleOrDefault(s=>s.Environment==notice.Environment && s.Role==notice.Role
            && s.AccountAlias==notice.AccountAlias);
        if (scope is null || notice.State != SessionNoticeState.Claimed)
            throw new NoticeNotSubmittedException();
        string subject = notice.Kind switch
        {
            SessionNoticeKind.AuthenticationNeeded => "Intelliman session needs authentication",
            SessionNoticeKind.AuthenticationRecovered => "Intelliman session authentication recovered",
            SessionNoticeKind.MaintenanceReminder => "Intelliman session maintenance reminder",
            _ => throw new NoticeNotSubmittedException()
        };
        string? observed = notice.ObservedAt is { } timestamp ? timestamp.ToUniversalTime().ToString("O") : null;
        string explanation = notice.Kind == SessionNoticeKind.MaintenanceReminder
            ? "This is a configured maintenance reminder, not a predicted authentication expiry."
            : "This state was observed on the role-local configured session.";
        string body = "<p>" + HtmlEncoder.Default.Encode(explanation) + "</p><p>Environment: "
            + HtmlEncoder.Default.Encode(scope.Environment) + "; role: " + HtmlEncoder.Default.Encode(scope.Role.ToString())
            + "; account: " + HtmlEncoder.Default.Encode(scope.AccountAlias)
            + "</p><p>Observed state: " + HtmlEncoder.Default.Encode(notice.ObservedState.ToString())
            + "; observed at: " + HtmlEncoder.Default.Encode(observed ?? "unavailable")
            + "</p><p>Reference: " + HtmlEncoder.Default.Encode(notice.NoticeId) + "</p>";
        token.ThrowIfCancellationRequested();
        bool handedOff = await client.SendAsync(new EmailAddress { Address = settings.EmailFrom },
            [new EmailAddress { Address = settings.EmailTo }], subject, body, token);
        return handedOff ? Convert.ToHexStringLower(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(
            new { notice.NoticeId, Handoff = "niobium-email-client-accepted-v1" }))) : null;
    }
}

internal interface IRecoverySessionObserver
{
    Task<RecoverySessionObservation?> ObserveAsync(CancellationToken token);
}

// The current named sender's successful private WAHA status and engine
// requests already require CatalogAccountProof and GuardProof. The Reader
// can use the optional typed own-account metadata proof from the same
// verified runtime/fingerprint as retained history, not a message read.
// Legacy/missing Reader account identity remains explicitly unavailable.
internal sealed class GuardedSessionObserver(IWahaSession session, SessionNoticeSettings settings, TimeProvider clock)
    : IRecoverySessionObserver
{
    public async Task<RecoverySessionObservation?> ObserveAsync(CancellationToken token)
    {
        var scope = settings.Scope;
        try
        {
            WahaSessionState state;
            if (scope.Role == RecoveryRole.Reader)
            {
#if INTELLIMAN_WAHA_HISTORY
                if (settings.ReaderAccountFingerprint is not { Length: 64 } fingerprint
                    || !fingerprint.All(char.IsAsciiHexDigitLower) || session is not IWahaReaderSessionEvidence metadata)
                    return new(scope.Environment, scope.Role, scope.AccountAlias, clock.GetUtcNow(), false, RecoveryObservedSession.Unavailable);
                var evidence = await metadata.ObserveAccountAsync(fingerprint, token);
                if (!evidence.AccountVerified)
                    return new(scope.Environment, scope.Role, scope.AccountAlias, clock.GetUtcNow(), false, RecoveryObservedSession.Unavailable);
                state = evidence.State;
#else
                return new(scope.Environment, scope.Role, scope.AccountAlias, clock.GetUtcNow(), false, RecoveryObservedSession.Unavailable);
#endif
            }
            else
            {
                await session.VerifyRuntimeAsync(token);
                state = await session.GetStatusAsync(token);
            }
            var observed = state switch
            {
                WahaSessionState.Working => RecoveryObservedSession.Working,
                WahaSessionState.Stopped => RecoveryObservedSession.Stopped,
                WahaSessionState.Starting => RecoveryObservedSession.Starting,
                WahaSessionState.ScanQrCode => RecoveryObservedSession.AuthenticationNeeded,
                _ => RecoveryObservedSession.Unavailable
            };
            return new(scope.Environment, scope.Role, scope.AccountAlias, clock.GetUtcNow(),
                observed != RecoveryObservedSession.Unavailable, observed);
        }
        catch (Exception) when (!token.IsCancellationRequested)
        { return new(scope.Environment, scope.Role, scope.AccountAlias, clock.GetUtcNow(), false, RecoveryObservedSession.Unavailable); }
    }
}

internal sealed class SessionNoticeHostedService(IServiceScopeFactory scopes, SessionNoticeSettings settings,
    TimeProvider clock, ILogger<SessionNoticeHostedService> logger) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        int lane = 0;
        try
        {
            while (!stoppingToken.IsCancellationRequested)
            {
                using (var budget = new CancellationTokenSource(TimeSpan.FromSeconds(110), clock))
                using (var combined = CancellationTokenSource.CreateLinkedTokenSource(budget.Token, stoppingToken))
                {
                    try
                    {
                        await using var scope = scopes.CreateAsyncScope();
                        var store = scope.ServiceProvider.GetRequiredService<TableSessionNoticeStore>();
                        await store.EnsureMonitorAsync(settings.Scope, combined.Token);
                        var observed = await scope.ServiceProvider.GetRequiredService<IRecoverySessionObserver>().ObserveAsync(combined.Token);
                        var coordinator = scope.ServiceProvider.GetRequiredService<SessionNoticeCoordinator>();
                        await coordinator.ObserveAsync(settings.Scope, observed, settings.Maintenance, clock.GetUtcNow(), combined.Token);
                        if (settings.DeliveryScopes.Count == 0)
                        {
                            // Edge persists only; no email provider key or send
                            // registration is required on the local reader.
                            await Task.Delay(TimeSpan.FromMinutes(1),clock,stoppingToken);
                            continue;
                        }
                        RecoveryScope deliveryScope = settings.DeliveryScopes[lane];
                        lane = (lane + 1) % settings.DeliveryScopes.Count;
                        var due = await store.ReadDueAsync(deliveryScope,clock.GetUtcNow(), 10, combined.Token);
                        int handed = 0, unresolved = 0;
                        var delivery = scope.ServiceProvider.GetRequiredService<SessionNoticeDelivery>();
                        foreach (string id in due.NoticeIds)
                        {
                            combined.Token.ThrowIfCancellationRequested();
                            try
                            {
                                var result = await delivery.RunAsync(deliveryScope,id,combined.Token);
                                if (result?.State == SessionNoticeState.HandedOff) handed++;
                                else unresolved++;
                            }
                            catch (OperationCanceledException) when (combined.IsCancellationRequested) { throw; }
                            catch (Exception) { unresolved++; }
                        }
                        _ = await store.AdvanceDueAsync(deliveryScope,due,combined.Token);
                        logger.LogInformation("Session notice sweep: {Count} due, {Handed} accepted handoffs, {Unresolved} unresolved.",
                            due.NoticeIds.Count, handed, unresolved);
                    }
                    catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested) { break; }
                    catch (Exception) { logger.LogWarning("Session notice sweep incomplete."); }
                }
                await Task.Delay(TimeSpan.FromMinutes(1),clock,stoppingToken);
            }
        }
        catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested) { }
    }
}

internal static class SessionNoticeRegistration
{
    internal static void Register(WebApplicationBuilder builder, IConfiguration root, RecoveryRole role, string account,
        IReadOnlyList<string> sourceKeys)
    {
        var options = root.GetSection("Relay:SessionNotices");
        if (!options.GetValue<bool>("Enabled")) return;
        // Keep the existing durable scope label, not an environment-specific
        // capability check. The same role, authority and provider configuration
        // admit the operation in either hosted deployment.
        string environment = root["Environment"]?.ToUpperInvariant() ?? "";
        if (environment is not ("TEST" or "PROD") || !Enum.IsDefined(role)
            || role == RecoveryRole.Sender && (!root.GetValue<bool>("Dispatch:Enabled") || !DurableDispatchRegistration.Enabled(root))
            || !Guid.TryParseExact(root["Relay:RecoveryControl:OperatorTenantId"],"D",out Guid tenant)
            || !Guid.TryParseExact(root["Relay:RecoveryControl:OperatorSubjectId"],"D",out Guid subject)
            || tenant == Guid.Empty || subject == Guid.Empty || sourceKeys.Count == 0)
            throw new InvalidOperationException("Configure the existing private session-notification owner for the configured deployment scope.");
        static string Address(string? input)
        {
            if (!MailAddress.TryCreate(input, out var address) || address.Address != input)
                throw new InvalidOperationException("Configure a scoped session notification email address.");
            return address.Address;
        }
        string from = "", to = "", key = "";
        if (role == RecoveryRole.Sender)
        {
            from = Address(options["From"]); to = Address(options["To"]); key = options["ResendApiKey"] ?? "";
            if (string.IsNullOrWhiteSpace(key)) throw new InvalidOperationException("Configure the sender email provider credential.");
        }
        SessionMaintenancePolicy? maintenance = null;
        if (options.GetSection("Maintenance").Exists())
        {
            var m = options.GetSection("Maintenance");
            maintenance = new(m["Revision"] ?? "",m.GetValue<DateTimeOffset>("AnchorUtc"),m.GetValue<int>("IntervalDays"));
        }
        var scope = new RecoveryScope(environment,role,Intelliman.Contracts.Direct.SourceIdentity.RequireAlias(account),
            [new(tenant,subject)], [..sourceKeys]);
        List<RecoveryScope> deliveryScopes = [];
        if (role == RecoveryRole.Sender)
        {
            deliveryScopes.Add(scope);
            // Deployment projects configured source-level reader aliases into
            // the cloud worker; the reader never receives email credentials.
            foreach (var item in options.GetSection("ReaderAccounts").GetChildren())
            {
                string alias = Intelliman.Contracts.Direct.SourceIdentity.RequireAlias(item.Key);
                string[] sources = item.GetSection("Sources").GetChildren().Select(s=>s.Value ?? "").ToArray();
                if (sources.Length == 0 || sources.Distinct(StringComparer.Ordinal).Count()!=sources.Length
                    || sources.Any(s=>!s.StartsWith("1-",StringComparison.Ordinal) || !sourceKeys.Contains(s,StringComparer.Ordinal)))
                    throw new InvalidOperationException("Reader notice scope must match existing configured WhatsApp sources.");
                deliveryScopes.Add(new(environment,RecoveryRole.Reader,alias,[new(tenant,subject)],[..sources]));
            }
        }
        var services = builder.Services;
        // Reuse the existing private source runtime fingerprint; never ask
        // for a second operator-maintained identity or infer it from an alias.
        string? fingerprint = role == RecoveryRole.Reader ? root["Watchers:WhatsApp:Runtime:AccountFingerprint"] : null;
        if (fingerprint is not { Length: 64 } || !fingerprint.All(char.IsAsciiHexDigitLower)) fingerprint = null;
        services.AddSingleton(new SessionNoticeSettings(scope,from,to,maintenance,deliveryScopes,fingerprint));
        services.AddSingleton(TimeProvider.System);
        if (role == RecoveryRole.Sender)
        {
            services.AddNotification(o => {o.GlobalAPIKey = key; o.DomainScopedAPIKeys = [];});
            // Generic Resend registration enables standard HTTP resilience; one
            // durable claim must not result in automatic repeated POST requests.
            // The shared module uses AddHttpClient<TClient,TImplementation>,
            // whose default name is the simple typed-client name.
            services.AddHttpClient(nameof(IEmailNotificationClient), client =>
            {
                client.Timeout = TimeSpan.FromSeconds(20);
                client.DefaultRequestHeaders.ExpectContinue = false;
            })
                .RemoveAllLoggers()
                .ConfigurePrimaryHttpMessageHandler((transport,_) =>
                {
                    if (transport is SocketsHttpHandler sockets) sockets.AllowAutoRedirect=false;
                    else if (transport is HttpClientHandler handler) handler.AllowAutoRedirect=false;
                    else throw new InvalidOperationException("Unexpected email HTTP transport.");
                })
                .ConfigureAdditionalHttpMessageHandlers((handlers, _) =>
                {
                    foreach (var retry in handlers.OfType<ResilienceHandler>().ToArray()) handlers.Remove(retry);
                    // The pinned service-discovery delegating handler is an
                    // internal type. Resend's fixed public HTTPS address is
                    // deliberately not an internal-discovery service name.
                    foreach (var discovery in handlers.Where(h=>h.GetType().FullName ==
                        "Microsoft.Extensions.ServiceDiscovery.Http.ResolvingHttpDelegatingHandler").ToArray()) handlers.Remove(discovery);
                });
            builder.Logging.AddFilter("Niobium.Platform.Notification.Email",LogLevel.None);
            services.AddScoped<ISessionNoticeHandoff,SessionNoticeEmailHandoff>();
            services.AddScoped<SessionNoticeDelivery>();
        }
        services.AddScoped<TableSessionNoticeStore>();
        services.AddScoped<ISessionNoticeStore>(sp=>sp.GetRequiredService<TableSessionNoticeStore>());
        services.AddScoped<IRecoverySessionObserver,GuardedSessionObserver>();
        services.AddScoped<SessionNoticeCoordinator>();
        services.AddHostedService<SessionNoticeHostedService>();
    }
}
