using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
using Azure.Data.Tables;
using Azure.Identity;
using Azure.Messaging.ServiceBus;
using Azure.Storage.Blobs;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Direct;
using Intelliman.Core.Hosting;
using Intelliman.Core.Recovery;
using Intelliman.Server.Direct;
using Intelliman.Server.Preprocessing;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.File;
using Niobium.Messaging.ServiceBus;

namespace Intelliman.Server.Recovery;

internal sealed record DeadLetterOperatorOptions(string OperatorKey, byte[] ReceiptKey, Guid Tenant, Guid Subject,
    Guid ClientId, string PublisherApp, string PublisherComponent, string Fingerprint, string? RecoveryPublisherApp, string? RecoveryPublisherComponent)
{
    public override string ToString() => nameof(DeadLetterOperatorOptions);
}

// A scoped approval verifier is armed only after the authenticated private
// endpoint receives explicit confirmation. Preview receipts use a short-lived
// process-owned HMAC key bound to exact actor, selection, repair ID and reason.
internal sealed class DeadLetterOperatorAuthorization(DeadLetterOperatorOptions options, TimeProvider clock)
    : IDeadLetterReceiptVerifier, IConfirmedDeadLetterRepairVerifier
{
    private ConfirmedDeadLetterRepair? confirmed;
    private Guid repairId;
    private string? reason;
    private string? ownershipSha256;

    private void Select(Guid id,string selectedReason)
    {
        if (id == Guid.Empty || string.IsNullOrWhiteSpace(selectedReason) || selectedReason.Length > 512 || selectedReason.Any(char.IsControl))
            throw new ArgumentException("Invalid repair selection.");
        repairId = id;
        reason = selectedReason;
    }
    internal void Approve(ConfirmedDeadLetterRepair repair)
    {
        Select(repair.RepairId,repair.Reason);
        ownershipSha256 = repair.ExpectedOwnershipSha256;
        confirmed = repair;
    }
    internal DeadLetterRepairRequest Issue(DeadLetterEvidence evidence, RepairAction action,Guid id,string selectedReason,string? targetKey)
    {
        Select(id,selectedReason);
        ownershipSha256 = null;
        long until = clock.GetUtcNow().AddMinutes(5).ToUnixTimeSeconds();
        return new(evidence, action, until + "." + Sign(evidence, action, until,targetKey),targetKey);
    }

    internal DeadLetterRepairRequest Seal(DeadLetterRepairRequest request,string? ownership)
    {
        // Only the server's freshly verified preview supplies this digest.
        // The client cannot replace it while keeping the signed receipt.
        ownershipSha256 = ownership;
        long until = clock.GetUtcNow().AddMinutes(5).ToUnixTimeSeconds();
        return request with { ReceiptReference = until + "." + Sign(request.Evidence,request.Action,until,request.TargetKey) };
    }

    public Task<bool> AuthorizesAsync(DeadLetterRepairRequest request, CancellationToken token)
    {
        if (repairId == Guid.Empty || reason == null || request.ReceiptReference is not { Length: > 0 and <= 96 }) return Task.FromResult(false);
        string[] parts = request.ReceiptReference.Split('.');
        if (parts.Length != 2 || !long.TryParse(parts[0], out long until)) return Task.FromResult(false);
        long now = clock.GetUtcNow().ToUnixTimeSeconds();
        return Task.FromResult(until > now && until <= now + 300
            && CryptographicOperations.FixedTimeEquals(Encoding.ASCII.GetBytes(parts[1]),
                Encoding.ASCII.GetBytes(Sign(request.Evidence, request.Action, until,request.TargetKey))));
    }

    public async Task<bool> AuthorizesAsync(ConfirmedDeadLetterRepair repair, CancellationToken token)
        => confirmed == repair && repair.ActorTenant == options.Tenant && repair.ActorSubject == options.Subject
            && await AuthorizesAsync(repair.Request, token);

    private string Sign(DeadLetterEvidence evidence, RepairAction action, long until,string? targetKey)
        => Convert.ToHexStringLower(HMACSHA256.HashData(options.ReceiptKey,
            JsonSerializer.SerializeToUtf8Bytes(new { evidence, action, until, options.Tenant, options.Subject, repairId, reason, ownershipSha256, targetKey })));
}

internal sealed class DeadLetterOperatorEndpoint(DeadLetterOperatorOptions options, DeadLetterScope scope)
{
    internal const string Path = "/operator/dead-letter";
    private const int MaximumInputBytes = 16 * 1024;
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    { UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow, AllowDuplicateProperties = false,
        RespectNullableAnnotations = true, RespectRequiredConstructorParameters = true, PropertyNameCaseInsensitive = false };
    // The browser lane serializes all exact numeric values as decimal strings,
    // including the obsolete legacy sequence sentinel and durable versions.
    private static readonly JsonSerializerOptions BrowserJson = new(Json)
    { NumberHandling = JsonNumberHandling.AllowReadingFromString | JsonNumberHandling.WriteAsString };

    internal static bool Register(WebApplicationBuilder builder, HostProfile profile)
    {
        var root = builder.Configuration.GetSection("Intelliman");
        var config = root.GetSection("DeadLetterOperator");
        if (!config.GetValue<bool>("Enabled")) return false;
        string[] competing = ["Dispatch:Enabled", "WhatsApp:Runtime:Enabled", "WhatsAppOnboarding:Enabled",
            "SenderSignIn:Enabled", "OperatorProbe:Enabled", "Invitation:Enabled", "GroupAdministration:Enabled",
            "Preprocessing:Enabled", "Watchers:WhatsApp:Enabled", "Watchers:FacebookPage:Enabled",
            "WhatsApp:LegacyCatalog:Enabled", "Relay:PublicationRecovery:Enabled", "Relay:DurableDispatch:Enabled",
            "Relay:RecoveryControl:Enabled", "Relay:DurableDispatch:RepairExecution:Enabled",
            "Relay:SessionNotices:Enabled", "Relay:PublicationOutbox:Enabled", "Relay:HistoryRecovery:Enabled",
            "Relay:HistoryRecovery:TargetEnabled", "Relay:HistoryRecovery:WhatsAppEnabled",
            "Relay:PreprocessSource:Enabled", "Relay:PreprocessorDispatch:Enabled"];
        if (profile.Environment == DeploymentEnvironment.Local || profile.Role != HostRole.Dispatcher
            || profile.WhatsAppWatcherConfigured || profile.FacebookPageWatcherConfigured || RelaySettings.Enabled(root)
            || competing.Any(flag => root.GetValue<bool>(flag))
            || root.GetSection("DirectProbe").Exists() || root["TransportProbeRunId"] is not null || root["StartupProbeRunId"] is not null)
            throw new InvalidOperationException("Dead-letter operator requires the dedicated isolated configured hosted Dispatcher profile.");

        var custody = ConfiguredDeadLetterCustody.Read(root, profile);
        custody.RequireDedicatedProjection(config);
        // Match actual platform process metadata, not a merged configuration
        // imitation of native identity. The approved deployment must separately
        // bind this exact role, existing identity and least-privilege resources.
        string? expectedApp = config["OwningAppName"];
        if (expectedApp is null || !Regex.IsMatch(expectedApp, @"\A[a-z][a-z0-9-]{0,30}[a-z0-9]\z", RegexOptions.CultureInvariant)
            || expectedApp.Contains("--", StringComparison.Ordinal)
            || Environment.GetEnvironmentVariable("CONTAINER_APP_NAME") != expectedApp)
            throw new InvalidOperationException("Configure the owning native inspection app.");
        string key = builder.Configuration["WHATSAPP_SENDER_OPERATOR_KEY"] ?? "";
        var actorConfig = root.GetSection("Relay:RecoveryControl");
        if (!SessionOperator.IsSecret(key)
            || !Identity(actorConfig["OperatorTenantId"], out Guid tenant) || !Identity(actorConfig["OperatorSubjectId"], out Guid subject)
            || !Identity(config["ClientId"], out Guid clientId)
            || !Identity(builder.Configuration["AZURE_CLIENT_ID"], out Guid selected) || selected != clientId
            || !Identity(Environment.GetEnvironmentVariable("AZURE_CLIENT_ID"), out Guid nativeClient) || nativeClient != clientId)
            throw new InvalidOperationException("Configure a private operator credential and exact owning actor/identity.");
        string fingerprint = config["CatalogAccountFingerprint"] ?? "";
        if (!Digest(fingerprint)) throw new InvalidOperationException("Verified configured sender binding required.");
        string publisherApp = SourceIdentity.RequireAlias(config["PublisherApp"] ?? "");
        string publisherComponent = SourceIdentity.RequireAlias(config["PublisherComponent"] ?? "");
        string? recoveryApp = config["RecoveryPublisherApp"], recoveryComponent = config["RecoveryPublisherComponent"];
        if (publisherApp != root["Dapr:PublisherAppId"] || publisherComponent != root["Dapr:PublisherComponent"]
            || (recoveryApp == null) != (recoveryComponent == null)
            || recoveryApp != root["Dapr:RecoveryPublisherAppId"] || recoveryComponent != root["Dapr:PubSubName"])
            throw new InvalidOperationException("Configure only the exact owning publisher pairs.");
        if (recoveryApp is not null)
        {
            _ = SourceIdentity.RequireAlias(recoveryApp);
            _ = SourceIdentity.RequireAlias(recoveryComponent!);
            if (string.Equals(recoveryApp, publisherApp, StringComparison.OrdinalIgnoreCase)
                || string.Equals(recoveryComponent, publisherComponent, StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("Configure an independent owning recovery publisher.");
        }
        var settings = new DeadLetterOperatorOptions(key, RandomNumberGenerator.GetBytes(32), tenant, subject, clientId,
            publisherApp, publisherComponent, fingerprint,recoveryApp,recoveryComponent);

        // The route projection is configuration only; this profile starts no
        // WAHA, Dapr, sender or watcher. The actual sender must verify live identity
        // before any future repair execution.
        bool preprocessing=config.GetValue<bool>("PreprocessorPublisherEnabled");
        PreprocessorAuthority? preprocess=null;
        if(preprocessing)
        {
            if(recoveryApp is null)
                throw new InvalidOperationException("Configure the independently owned recovery publisher for preprocessing inspection.");
            preprocess=PreprocessorAuthority.Require(config["PreprocessorPublisherApp"],config["PreprocessorPublisherComponent"]);
            if (preprocess.AppId != root["Dapr:PreprocessorPublisherAppId"]
                || preprocess.Component != root["Dapr:PreprocessorPublisherComponent"])
                throw new InvalidOperationException("Configure the exact owning Preprocessor publisher.");
            preprocess.RequireIndependent(settings.PublisherApp,settings.PublisherComponent);
            preprocess.RequireIndependent(recoveryApp,recoveryComponent);
        }
        else if (config["PreprocessorPublisherApp"] is not null || config["PreprocessorPublisherComponent"] is not null
            || root["Dapr:PreprocessorPublisherAppId"] is not null || root["Dapr:PreprocessorPublisherComponent"] is not null)
            throw new InvalidOperationException("Remove inactive Preprocessor publisher metadata.");
        var configuredRoutes = Enum.GetValues<SourceKind>().SelectMany(kind => config.GetSection($"Routes:{kind}").GetChildren()
                .Select(route => PreprocessRouteSettings.Read(route,kind,preprocessing).Projection)).ToArray();
        if (configuredRoutes.Length == 0)
            throw new InvalidOperationException("Provide the owning route projection.");
        var routes = new EdgeRoutes(RelaySettings.RoutingRevision(config),configuredRoutes);
        var destinations = new SenderDestinations(config["AccountAlias"] ?? "",
            config.GetSection("Destinations").GetChildren().Select(d => KeyValuePair.Create(d.Key,d["GroupId"] ?? "")));
        var services = builder.Services;
        services.AddSingleton(settings);
        services.AddSingleton(new DeadLetterOperatorEndpoint(settings, custody.Scope));
        services.AddSingleton(custody.Scope);
        services.AddSingleton(TimeProvider.System);
        services.AddSingleton(new DaprDispatchDeadLetterDecoder(settings.PublisherApp, settings.PublisherComponent,
            settings.RecoveryPublisherApp,settings.RecoveryPublisherComponent,
            preprocess?.AppId,preprocess?.Component));
        services.AddSingleton(new DeadLetterConfiguredRoute(routes, destinations, fingerprint));
        services.AddSingleton(_ => new ManagedIdentityCredential(ManagedIdentityId.FromUserAssignedClientId(clientId.ToString("D"))));
        services.AddSingleton(sp => new ServiceBusClient(custody.Namespace, sp.GetRequiredService<ManagedIdentityCredential>(),
            new ServiceBusClientOptions { RetryOptions = new ServiceBusRetryOptions { MaxRetries = 0, TryTimeout = TimeSpan.FromSeconds(20) } }));
        services.AddSingleton(sp => new ServiceBusDeadLetterInspector(
            sp.GetRequiredService<ServiceBusClient>(), custody.Namespace, custody.Scope.QueueName));
        services.AddSingleton<IDeadLetterPeekTransport>(sp =>
        {
            var inspector = sp.GetRequiredService<ServiceBusDeadLetterInspector>();
            return new ServiceBusDeadLetterTransport(custody.Scope, custody.Namespace, inspector, inspector, inspector.ReadLegacyEvidenceAsync);
        });
        services.AddSingleton<IAzureTableClientFactory>(sp => new DeadLetterOperatorTableFactory(new TableServiceClient(
            custody.Table, sp.GetRequiredService<ManagedIdentityCredential>(), new TableClientOptions
            { Retry = { MaxRetries = 0 }, Diagnostics = { IsLoggingContentEnabled = false } })));
        services.AddSingleton<IFileService>(sp => new DeadLetterOperatorFiles(new BlobServiceClient(custody.Blob,
            sp.GetRequiredService<ManagedIdentityCredential>(), new BlobClientOptions
            { Retry = { MaxRetries = 0 }, Diagnostics = { IsLoggingContentEnabled = false } })));
        Repository<PublicationIntent>(services, PublicationIntent.Table);
        Repository<DispatchTargetManifest>(services, TargetDeliveryRecord.Table);
        Repository<TargetDeliveryRecord>(services, TargetDeliveryRecord.Table);
        Repository<DeadLetterRepairIntent>(services, DeadLetterRepairIntent.Table);
        services.AddTransient<IPublicationIntentStore, TablePublicationIntentStore>();
        services.AddTransient<IPublicationPayloadStore, BlobPublicationPayloadStore>();
        services.AddTransient<ITargetDeliveryStore, TableTargetDeliveryStore>();
        services.AddTransient<IDeadLetterRepairIntentStore, TableDeadLetterRepairIntentStore>();
        services.AddScoped<DeadLetterOperatorAuthorization>();
        services.AddScoped<IDeadLetterReceiptVerifier>(sp => sp.GetRequiredService<DeadLetterOperatorAuthorization>());
        services.AddScoped<IConfirmedDeadLetterRepairVerifier>(sp => sp.GetRequiredService<DeadLetterOperatorAuthorization>());
        services.AddScoped<IDeadLetterRecoveryState>(sp => new DurableDeadLetterRecoveryState(custody.Scope,
            sp.GetRequiredService<DaprDispatchDeadLetterDecoder>(), sp.GetRequiredService<IPublicationIntentStore>(),
            sp.GetRequiredService<IPublicationPayloadStore>(), sp.GetRequiredService<ITargetDeliveryStore>(),
            sp.GetRequiredService<DeadLetterConfiguredRoute>().Owns, sp.GetRequiredService<TimeProvider>()));
        services.AddScoped<DeadLetterInspection>(sp => new(custody.Scope, sp.GetRequiredService<IDeadLetterPeekTransport>(),
            sp.GetRequiredService<DaprDispatchDeadLetterDecoder>(), sp.GetRequiredService<IDeadLetterRecoveryState>(),
            sp.GetRequiredService<IDeadLetterReceiptVerifier>()));
        services.AddScoped<DeadLetterRepairAdmission>();
        return true;
    }

    private static void Repository<T>(IServiceCollection services, string table) where T : class, new()
        => services.AddTransient<IRepository<T>>(sp => new CloudTableRepository<T>(
            sp.GetRequiredService<IAzureTableClientFactory>(), Microsoft.Extensions.Logging.Abstractions.NullLogger<CloudTableRepository<T>>.Instance)
            { TableName = table });

    internal void Map(WebApplication app)
    {
        app.MapGet(Path, (HttpContext http) => Asset(http, DeadLetterBrowserAssets.HtmlFor(scope.Environment),"text/html; charset=utf-8"));
        app.MapGet(Path + "/app.js", (HttpContext http) => Asset(http, DeadLetterBrowserAssets.Js,"text/javascript; charset=utf-8"));
        app.MapGet(Path + "/style.css", (HttpContext http) => Asset(http, DeadLetterBrowserAssets.Css,"text/css; charset=utf-8"));
        MapOperations(app,Path,Json,null);
        MapOperations(app,Path + "/ui",BrowserJson,BrowserJson);
    }

    private void MapOperations(WebApplication app,string prefix,JsonSerializerOptions json,JsonSerializerOptions? output)
    {
        app.MapPost(prefix + "/inspect", (HttpContext http, CancellationToken _) => InvokeAsync(http, async token =>
        {
            var input = await BodyAsync<InspectInput>(http, token,json);
            if (input.FromSequenceNumber != null && input.Continuation != null) return Results.BadRequest();
            var inspection = http.RequestServices.GetRequiredService<DeadLetterInspection>();
            return Results.Json(input.FromSequenceNumber is long legacy
                ? await inspection.InspectAsync(legacy,input.MaximumMessages,token)
                : await inspection.InspectAsync(input.Continuation,input.MaximumMessages,token),output);
        }));
        app.MapPost(prefix + "/preview", (HttpContext http, CancellationToken _) => InvokeAsync(http, async token =>
        {
            var input = await BodyAsync<PreviewInput>(http, token,json);
            var auth = http.RequestServices.GetRequiredService<DeadLetterOperatorAuthorization>();
            var request = auth.Issue(input.Evidence,input.Action,input.RepairId,input.Reason,input.TargetKey);
            var preview = await http.RequestServices.GetRequiredService<DeadLetterInspection>().PreviewRepairAsync(request, token);
            request = auth.Seal(request,preview.OwnershipSha256);
            return Results.Json(new { request, preview, executionAvailable = false },output);
        }));
        app.MapPost(prefix + "/status", (HttpContext http, CancellationToken _) => InvokeAsync(http, async token =>
        {
            var input = await BodyAsync<StatusInput>(http, token,json);
            if (input.Evidence.Scope != scope) return Results.NotFound();
            var row = await http.RequestServices.GetRequiredService<DeadLetterRepairAdmission>()
                .ReadRecordedAsync(input.Evidence,input.ExpectedOwnershipSha256,input.RepairId,options.Tenant,options.Subject,token);
            return row == null ? Results.NotFound() : Results.Json(new { repairId = row.RepairId, jobId = row.JobId,
                recorded = true, ownershipKey = row.OwnershipKey, targetKey = row.TargetKey, operationIndex = row.OperationIndex,
                grantAttempt = row.GrantedAttempt, executableGrant = row.TargetKey != null,
                executionAvailable = false, originalNotSettledByOperator = true },output);
        }));
        app.MapPost(prefix + "/admit", (HttpContext http, CancellationToken _) => InvokeAsync(http, async token =>
        {
            var input = await BodyAsync<AdmitInput>(http, token,json);
            if (!input.Confirm) return Results.BadRequest();
            var repair = new ConfirmedDeadLetterRepair(input.RepairId,options.Tenant,options.Subject,input.Reason,
                input.Request,input.ExpectedOwnershipSha256);
            http.RequestServices.GetRequiredService<DeadLetterOperatorAuthorization>().Approve(repair);
            var stored = await http.RequestServices.GetRequiredService<DeadLetterRepairAdmission>().RecordAsync(repair, token);
            return Results.Json(new { repairId = stored.RepairId, jobId = stored.JobId, recorded = true, ownershipKey = stored.OwnershipKey,
                targetKey = stored.TargetKey, operationIndex = stored.OperationIndex, grantAttempt = stored.GrantedAttempt,
                executableGrant = stored.TargetKey != null, executionAvailable = false, originalNotSettledByOperator = true },output,statusCode: 201);
        }));
    }

    private static bool Private(HttpContext context) => SessionOperator.PrivateLoopbackAuthority(context);

    private static IResult Asset(HttpContext context,string content,string type)
    {
        if (!Private(context)) return Results.NotFound();
        context.Response.Headers.ContentSecurityPolicy = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'";
        context.Response.Headers["Referrer-Policy"] = "no-referrer";
        return Results.Text(content,type);
    }

    private async Task<IResult> InvokeAsync(HttpContext context, Func<CancellationToken,Task<IResult>> run)
    {
        if (!Private(context))
            return Results.NotFound();
        if (!EqualsSecret(context.Request.Headers.Authorization.ToString(), "Bearer " + options.OperatorKey))
            return Results.Unauthorized();
        if (context.Request.Headers["X-Intelliman-Operation"].ToString() != "dead-letter")
            return Results.BadRequest();
        using var budget = new CancellationTokenSource(TimeSpan.FromSeconds(45));
        using var linked = CancellationTokenSource.CreateLinkedTokenSource(context.RequestAborted,budget.Token);
        try { return await run(linked.Token); }
        catch (JsonException) { return Results.BadRequest(); }
        catch (ArgumentException) { return Results.BadRequest(); }
        catch (UnauthorizedAccessException) { return Results.Unauthorized(); }
        catch (InvalidOperationException) { return Results.Conflict(); }
        catch (Exception) when (!context.RequestAborted.IsCancellationRequested) { return Results.StatusCode(503); }
    }

    private static async Task<T> BodyAsync<T>(HttpContext context, CancellationToken token,JsonSerializerOptions json)
    {
        if (!context.Request.HasJsonContentType() || context.Request.ContentLength is > MaximumInputBytes)
            throw new ArgumentException("Invalid input.");
        byte[] buffer = new byte[MaximumInputBytes + 1];
        int used = 0, read;
        while (used < buffer.Length && (read = await context.Request.Body.ReadAsync(buffer.AsMemory(used),token)) > 0)
            used += read;
        if (used > MaximumInputBytes) throw new ArgumentException("Oversize input.");
        return JsonSerializer.Deserialize<T>(buffer.AsSpan(0,used),json) ?? throw new JsonException("Missing input.");
    }

    private static bool EqualsSecret(string value, string expected)
        => CryptographicOperations.FixedTimeEquals(Encoding.UTF8.GetBytes(value), Encoding.UTF8.GetBytes(expected));
    private static bool Identity(string? value,out Guid id) => Guid.TryParseExact(value,"D",out id) && id != Guid.Empty;
    private static bool Digest(string value) => value is { Length:64 } && value.All(char.IsAsciiHexDigitLower);
    private sealed record InspectInput(int MaximumMessages, string? Continuation = null, long? FromSequenceNumber = null);
    private sealed record PreviewInput(DeadLetterEvidence Evidence,RepairAction Action,Guid RepairId,string Reason,string? TargetKey = null);
    private sealed record StatusInput(Guid RepairId,DeadLetterEvidence Evidence,string ExpectedOwnershipSha256);
    private sealed record AdmitInput(Guid RepairId,string Reason,DeadLetterRepairRequest Request,string ExpectedOwnershipSha256,bool Confirm);
}

// Exact same canonical configured binding formula as CatalogDispatchBindings
// on the durable Dispatcher. This is a read-only configuration projection,
// not a live WAHA ownership check or authorization to send.
internal sealed class DeadLetterConfiguredRoute(EdgeRoutes routes, SenderDestinations destinations,string fingerprint)
{
    internal bool Owns(DispatchPostCommand command,FrozenDispatchPlan plan)
    {
        try
        {
            if (!routes.Admits(command)) return false;
            var addresses = destinations.Resolve(command);
            var bindings = command.Destinations.Select((d,i) =>
                CatalogDispatchBindings.BindingDigest(destinations.AccountAlias, d.DestinationId, addresses[i], fingerprint)).ToArray();
            TargetDeliveryLedger.RequireSamePlan(plan,TargetDeliveryLedger.FreezePlan(command,destinations.AccountAlias,bindings));
            return true;
        }
        catch (ArgumentException) { return false; }
        catch (InvalidOperationException) { return false; }
    }
}
