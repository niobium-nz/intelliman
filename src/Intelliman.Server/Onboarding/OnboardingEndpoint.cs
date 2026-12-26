using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using Azure.Core;
using Azure.Data.Tables;
using Azure.Identity;
using Intelliman.Contracts.Configuration;
using Intelliman.Core.Hosting;
using Intelliman.Server.Direct;

namespace Intelliman.Server.Onboarding;

internal sealed partial class OnboardingEndpoint(string key, string environment, string role, IReadOnlyList<LegacyLinkView> legacy,
    bool routingDrafts = false, HostedOperatorAccess? hostedAccess = null)
{
    internal const string Page = "/operator/whatsapp/onboarding";
    private const string Api = Page + "/api";
    private const string Section = "Intelliman:WhatsAppOnboarding";
    private const string Assets = "Intelliman.Onboarding.";
    private readonly byte[] authorization = Encoding.ASCII.GetBytes("Bearer " + key);

    internal static bool Register(WebApplicationBuilder builder, HostProfile profile)
    {
        IConfiguration root = builder.Configuration;
        IConfigurationSection options = root.GetSection(Section);
        if (!options.GetValue<bool>("Enabled"))
        {
            return false;
        }

        IConfigurationSection app = root.GetSection("Intelliman");
        if (profile.Environment == DeploymentEnvironment.Local || profile.Role == HostRole.Preprocessor
            || profile.WhatsAppWatcherConfigured || profile.FacebookPageWatcherConfigured || RelaySettings.Enabled(app)
            || app.GetValue<bool>("Dispatch:Enabled") || app.GetValue<bool>("WhatsApp:Runtime:Enabled")
            || app.GetValue<bool>("SenderSignIn:Enabled") || app.GetValue<bool>("OperatorProbe:Enabled")
            || app.GetSection("DirectProbe").Exists() || app["TransportProbeRunId"] is not null
            || app["StartupProbeRunId"] is not null)
        {
            throw new InvalidOperationException("Use a dedicated TEST or PROD WhatsApp operator host, with all routes and probes disabled.");
        }

        // Each deployment receives only its own injected onboarding settings.
        // Preserve the established label in persisted catalog scope, but never
        // use it to select a configuration section or another deployment's resources.
        string stage = profile.Environment.ToString();
        HashSet<string> fields = new(StringComparer.OrdinalIgnoreCase)
        {
            "Enabled", "TableEndpoint", "ClientId", "OperatorKey", "RuntimeKey", "TenantId", "TokenFile",
            "LegacyLinksJson", "LegacyLinks", "RoutingDrafts", "HostedAccess"
        };
        if (options.GetChildren().Any(child => !fields.Contains(child.Key)))
            throw new InvalidOperationException("Configure one onboarding settings namespace; legacy or mixed deployment sections are not accepted.");
        IConfigurationSection target = options;
        string storage = target["TableEndpoint"] ?? "";
        string key = target["OperatorKey"] ?? "";
        string wahaKey = target["RuntimeKey"] ?? "";
        string clientId = target["ClientId"] ?? "";
        if (!TableUrl().IsMatch(storage) || !SessionOperator.IsSecret(key) || !SessionOperator.IsSecret(wahaKey)
            || key == wahaKey || !Guid.TryParseExact(clientId, "D", out Guid identity) || identity == Guid.Empty)
        {
            throw new InvalidOperationException("Configure a private onboarding catalog and independent operator credentials for the selected environment.");
        }

        bool reader = profile.Role == HostRole.Edge;
        string role = reader ? "Reader" : "Sender";
        string tenant = target["TenantId"] ?? "";
        string tokenFile = target["TokenFile"] ?? "";
        if (reader && (!Guid.TryParseExact(tenant, "D", out Guid tenantId) || tenantId == Guid.Empty || !Path.IsPathFullyQualified(tokenFile)))
        {
            throw new InvalidOperationException("Configure the owning reader's standard Azure workload identity.");
        }

        IReadOnlyList<LegacyLinkView> snapshots = LegacyOnboardingSettings.Read(target, profile.Environment,
            profile.Role, DateTimeOffset.UtcNow);
        IConfigurationSection drafts = target.GetSection("RoutingDrafts");
        bool routingEnabled = drafts.GetValue<bool>("Enabled");
        bool readerCatalog = drafts.GetValue<bool>("ReaderCatalogEnabled");
        bool preprocessingEnabled = drafts.GetValue<bool>("PreprocessingEnabled");
        RoutingDraftRewriteProfile[] profiles = drafts.GetSection("RewriteProfiles").GetChildren().Select(item =>
            new RoutingDraftRewriteProfile(Intelliman.Contracts.Direct.SourceIdentity.RequireAlias(item["ProfileId"] ?? ""),
                Intelliman.Contracts.Direct.SourceIdentity.RequireAlias(item["Version"] ?? ""))).ToArray();
        if (routingEnabled && reader || !routingEnabled && (readerCatalog || preprocessingEnabled || profiles.Length > 0)
            || preprocessingEnabled != (profiles.Length > 0) || profiles.Distinct().Count() != profiles.Length)
            throw new InvalidOperationException("Configure routing drafts only on the stopped sender operator with explicit catalog and rewrite capability.");

        HostedOperatorAccess? hosted = HostedOperatorAccess.Read(target.GetSection("HostedAccess"), reader);
        builder.Services.AddSingleton(new OnboardingEndpoint(key, stage.ToUpperInvariant(), role, snapshots, routingEnabled, hosted));
        builder.Services.AddSingleton<AzureOnboardingStore>(_ =>
        {
            TokenCredential credential = reader
                ? new WorkloadIdentityCredential(new WorkloadIdentityCredentialOptions
                {
                    ClientId = clientId, TenantId = tenant, TokenFilePath = tokenFile
                })
                : new ManagedIdentityCredential(ManagedIdentityId.FromUserAssignedClientId(clientId));
            TableClientOptions client = new();
            client.Diagnostics.IsLoggingContentEnabled = false;
            return new AzureOnboardingStore(new TableClient(new Uri(storage), CatalogTable(reader), credential, client),
                stage + "-" + role);
        });
        builder.Services.AddSingleton<IOnboardingStore>(services => services.GetRequiredService<AzureOnboardingStore>());
        if (routingEnabled)
        {
            builder.Services.AddSingleton<IRoutingDraftStore>(services => services.GetRequiredService<AzureOnboardingStore>());
            builder.Services.AddSingleton<IRoutingRevisionStore>(services => services.GetRequiredService<AzureOnboardingStore>());
            builder.Services.AddSingleton<IRoutingDraftCatalogReader>(services =>
            {
                // Optional reader-table access is explicitly installed as a separate, read-only
                // role in this same environment. This app never owns a reader runtime.
                IOnboardingStore? readCatalog = readerCatalog
                    ? new AzureOnboardingStore(new TableClient(new Uri(storage), CatalogTable(true),
                        new ManagedIdentityCredential(ManagedIdentityId.FromUserAssignedClientId(clientId)),
                        new TableClientOptions { Diagnostics = { IsLoggingContentEnabled = false } }), stage + "-Reader")
                    : null;
                return new RoutingDraftCatalogReader(profile.Environment,
                    services.GetRequiredService<IOnboardingStore>(), readCatalog, preprocessingEnabled, profiles);
            });
            builder.Services.AddSingleton(services => new RoutingDraftService(profile.Environment,
                services.GetRequiredService<IRoutingDraftCatalogReader>(), services.GetRequiredService<IRoutingDraftStore>(),
                TimeProvider.System));
            builder.Services.AddSingleton(services => new RoutingRevisionService(profile.Environment,
                services.GetRequiredService<RoutingDraftService>(), services.GetRequiredService<IRoutingDraftCatalogReader>(),
                services.GetRequiredService<IRoutingRevisionStore>(), TimeProvider.System));
        }
        builder.Services.AddSingleton<IOnboardingRuntime>(_ => new WahaOnboardingRuntime(wahaKey, 3108));
        builder.Services.AddSingleton<WhatsAppOnboarding>();
        return true;
    }

    internal static string CatalogTable(bool reader) => reader ? "WhatsAppReaderOnboarding" : "WhatsAppSenderOnboarding";

    internal void Map(WebApplication app)
    {
        app.MapGet(Page, (HttpContext http) => Asset(http, "index.html", "text/html; charset=utf-8"));
        app.MapGet(Page + "/style.css", (HttpContext http) => Asset(http, "onboarding.css", "text/css; charset=utf-8"));
        app.MapGet(Page + "/app.js", (HttpContext http) => Asset(http, "onboarding.js", "text/javascript; charset=utf-8"));

        app.MapGet(Api + "/accounts", (HttpContext http, CancellationToken token) =>
            InvokeAsync(http, async () => Results.Json(new
            {
                environment, role, Accounts = await Ui(http).ListAsync(token), LegacyAccounts = legacy,
                // The real Server has no live legacy bridge. Only the explicitly
                // opted-in local TEST proxy can advertise that independent capability.
                LegacyGroupChecks = false, RoutingDrafts = routingDrafts
            }), token));
        app.MapPost(Api + "/accounts", (HttpContext http, CancellationToken token) =>
            InvokeAsync(http, async () =>
            {
                Dictionary<string, string> body = await BodyAsync(http.Request, ["alias"], token);
                if (legacy.Any(a => a.Alias.Equals(body["alias"], StringComparison.OrdinalIgnoreCase)))
                {
                    throw new OnboardingException(OnboardingProblem.Conflict);
                }

                await Ui(http).BeginAsync(body["alias"], token);
                return Results.NoContent();
            }, token));
        app.MapPost(Api + "/accounts/{alias}/status", (HttpContext http, string alias, CancellationToken token) =>
            InvokeAsync(http, async () =>
            {
                _ = await BodyAsync(http.Request, [], token);
                return Results.Json(await Ui(http).CheckAsync(alias, token));
            }, token));
        app.MapPost(Api + "/accounts/{alias}/refresh", (HttpContext http, string alias, CancellationToken token) =>
            InvokeAsync(http, async () =>
            {
                _ = await BodyAsync(http.Request, [], token);
                await Ui(http).RefreshPendingAsync(alias, token);
                return Results.NoContent();
            }, token));
        app.MapGet(Api + "/accounts/{alias}/qr", (HttpContext http, string alias, CancellationToken token) =>
            InvokeAsync(http, async () => Results.Bytes(await Ui(http).QrAsync(alias, token), "image/png"), token));
        app.MapPost(Api + "/accounts/{alias}/cancel", (HttpContext http, string alias, CancellationToken token) =>
            InvokeAsync(http, async () =>
            {
                _ = await BodyAsync(http.Request, [], token);
                await Ui(http).CancelAsync(alias, token);
                return Results.NoContent();
            }, token));
        app.MapPost(Api + "/accounts/{alias}/pause", (HttpContext http, string alias, CancellationToken token) =>
            InvokeAsync(http, async () =>
            {
                _ = await BodyAsync(http.Request, [], token);
                return Results.Json(await Ui(http).PauseAsync(alias, token));
            }, token));
        app.MapGet(Api + "/accounts/{alias}/groups", (HttpContext http, string alias, CancellationToken token) =>
            InvokeAsync(http, async () => Results.Json(await Ui(http).SavedGroupsAsync(alias, token)), token));
        app.MapPost(Api + "/accounts/{alias}/groups/check", (HttpContext http, string alias, CancellationToken token) =>
            InvokeAsync(http, async () =>
            {
                _ = await BodyAsync(http.Request, [], token);
                return Results.Json(await Ui(http).PollGroupsAsync(alias, token));
            }, token));
        app.MapPost(Api + "/accounts/{alias}/groups/{groupAlias}/reference", (HttpContext http, string alias,
            string groupAlias, CancellationToken token) =>
            InvokeAsync(http, async () =>
            {
                _ = await BodyAsync(http.Request, [], token);
                GroupBinding group = await Ui(http).ResolveAsync(alias, groupAlias, token);
                return Results.Json(new { group.AccountAlias, GroupAlias = group.Alias });
            }, token));
        if (role == "Sender")
        {
            // Only the operator's explicit export includes selected private addresses.
            // Lists, saved aliases and route references remain logical-only.
            app.MapPost(Api + "/accounts/{alias}/groups/export", (HttpContext http, string alias, CancellationToken token) =>
                InvokeAsync(http, async () =>
                {
                    // Raw private binding export is retained only for the emergency loopback console.
                    if (hostedAccess?.Matches(http.Request) == true) return Results.NotFound();
                    Dictionary<string, string> body = await BodyAsync(http.Request, ["aliases"], token, maximumValueLength: 1024);
                    SenderBindingExport binding = await Ui(http).ExportSenderBindingsAsync(alias, body["aliases"], token);
                    return Results.Json(new { environment, binding.AccountAlias, binding.Slot,
                        binding.AccountFingerprint, binding.DestinationGroups });
                }, token));
        }
        if (routingDrafts)
        {
            app.MapGet(Api + "/routing/choices", (HttpContext http, CancellationToken token) =>
                InvokeAsync(http, async () => Results.Json(await Routing(http).ChoicesAsync(token), RoutingDraftWire.Options), token));
            app.MapGet(Api + "/routing/readers/{alias}/groups", (HttpContext http, string alias, CancellationToken token) =>
                InvokeAsync(http, async () => Results.Json(await Routing(http).ReaderGroupsAsync(alias, token), RoutingDraftWire.Options), token));
            app.MapGet(Api + "/routing/drafts", (HttpContext http, CancellationToken token) =>
                InvokeAsync(http, async () => Results.Json(await Routing(http).ListAsync(token), RoutingDraftWire.Options), token));
            app.MapGet(Api + "/routing/drafts/{id}", (HttpContext http, string id, CancellationToken token) =>
                InvokeAsync(http, async () => Results.Json(await Routing(http).GetAsync(id, token), RoutingDraftWire.Options), token));
            app.MapPost(Api + "/routing/preview", (HttpContext http, CancellationToken token) =>
                InvokeAsync(http, async () => Results.Json(await Routing(http).PreviewAsync(await DraftBodyAsync(http.Request, token), token),
                    RoutingDraftWire.Options), token));
            app.MapPost(Api + "/routing/drafts", (HttpContext http, CancellationToken token) =>
                InvokeAsync(http, async () => Results.Json(await Routing(http).SaveAsync(await DraftBodyAsync(http.Request, token), token),
                    RoutingDraftWire.Options), token));
            app.MapPost(Api + "/routing/drafts/{id}/prepare", (HttpContext http, string id, CancellationToken token) =>
                InvokeAsync(http, async () =>
                {
                    _ = await BodyAsync(http.Request, [], token, requiredOperation: "routing-draft");
                    return Results.Json(await Revisions(http).PrepareAsync(id, token), RoutingDraftWire.Options);
                }, token));
            app.MapGet(Api + "/routing/revisions/{revision}", (HttpContext http, string revision, CancellationToken token) =>
                InvokeAsync(http, async () => Results.Json(await Revisions(http).GetAsync(revision, token), RoutingDraftWire.Options), token));
        }
        app.MapPost(Api + "/accounts/{alias}/groups", (HttpContext http, string alias, CancellationToken token) =>
            InvokeAsync(http, async () =>
            {
                Dictionary<string, string> body = await BodyAsync(http.Request, ["alias", "choice"], token);
                return Results.Json(await Ui(http).AddGroupAsync(alias, body["alias"], body["choice"], token));
            }, token));
    }

    private static RoutingDraftService Routing(HttpContext context)
        => context.RequestServices.GetRequiredService<RoutingDraftService>();

    private static RoutingRevisionService Revisions(HttpContext context)
        => context.RequestServices.GetRequiredService<RoutingRevisionService>();

    internal static async Task<RoutingDraftRequest> DraftBodyAsync(HttpRequest request, CancellationToken token)
    {
        if (!request.HasJsonContentType() || request.ContentLength is not (>= 2 and <= RoutingDraftWire.MaximumJsonLength)
            || request.Headers["X-Intelliman-Operation"].ToString() != "routing-draft")
            throw new OnboardingException(OnboardingProblem.Invalid);
        try
        {
            using JsonDocument json = await JsonDocument.ParseAsync(request.Body,
                new JsonDocumentOptions { MaxDepth = 16 }, token);
            if (json.RootElement.ValueKind != JsonValueKind.Object || !UniqueProperties(json.RootElement))
                throw new OnboardingException(OnboardingProblem.Invalid);
            return json.RootElement.Deserialize<RoutingDraftRequest>(RoutingDraftWire.Options)
                ?? throw new OnboardingException(OnboardingProblem.Invalid);
        }
        catch (JsonException) { throw new OnboardingException(OnboardingProblem.Invalid); }
    }

    private static bool UniqueProperties(JsonElement value)
    {
        if (value.ValueKind == JsonValueKind.Array) return value.EnumerateArray().All(UniqueProperties);
        if (value.ValueKind != JsonValueKind.Object) return true;
        HashSet<string> seen = new(StringComparer.Ordinal);
        return value.EnumerateObject().All(item => seen.Add(item.Name) && UniqueProperties(item.Value));
    }

    private static WhatsAppOnboarding Ui(HttpContext context)
        => context.RequestServices.GetRequiredService<WhatsAppOnboarding>();

    private static bool Private(HttpContext http)
    {
        http.Response.Headers["Content-Security-Policy"] =
            "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; form-action 'none'; base-uri 'none'";
        http.Response.Headers["Referrer-Policy"] = "no-referrer";
        return SessionOperator.PrivatePeer(http) && (http.Request.Host.Host.Equals("localhost", StringComparison.OrdinalIgnoreCase)
            || IPAddress.TryParse(http.Request.Host.Host, out IPAddress? host) && IPAddress.IsLoopback(host));
    }

    private IResult Asset(HttpContext http, string name, string contentType)
    {
        bool local = Private(http);
        bool hosted = hostedAccess?.Matches(http.Request) == true;
        if (!local && !hosted) return Results.NotFound();
        Stream? content = typeof(OnboardingEndpoint).Assembly.GetManifestResourceStream(Assets + name);
        if (content is null) return Results.NotFound();
        if (hosted && name == "index.html")
        {
            using var reader = new StreamReader(content, Encoding.UTF8);
            return Results.Text(reader.ReadToEnd().Replace("data-operator-access=\"loopback\"",
                "data-operator-access=\"hosted\"", StringComparison.Ordinal), contentType);
        }
        return Results.Stream(content, contentType);
    }

    private async Task<IResult> InvokeAsync(HttpContext http, Func<Task<IResult>> run, CancellationToken token)
    {
        bool local = Private(http);
        bool hosted = hostedAccess?.Matches(http.Request) == true;
        if (!local && !hosted) return Results.NotFound();
        if (hosted)
        {
            if (!hostedAccess!.AllowsOperation(http.Request)) return Results.StatusCode(403);
        }
        else if (!CryptographicOperations.FixedTimeEquals(authorization,
            Encoding.UTF8.GetBytes(http.Request.Headers.Authorization.ToString())))
        {
            return Results.Unauthorized();
        }

        try
        {
            return await run();
        }
        catch (OnboardingException error)
        {
            return Problem(error);
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested)
        {
            return Results.StatusCode(503);
        }
    }

    internal static IResult Problem(OnboardingException error) => error.Problem == OnboardingProblem.Connecting
        ? Results.Json(new { code = "account-starting" }, statusCode: 503)
        : error.Problem == OnboardingProblem.GroupsLoading
            ? Results.Json(new { code = "groups-loading" }, statusCode: 503)
        : error.Problem is OnboardingProblem.GroupIdentityUnavailable or OnboardingProblem.GroupInventoryRead
            or OnboardingProblem.GroupCountRead or OnboardingProblem.GroupInventoryContract
            or OnboardingProblem.GroupResumeStateRead or OnboardingProblem.GroupResumePreflight
            or OnboardingProblem.GroupResumeSubmission or OnboardingProblem.GroupResumeConnection
            or OnboardingProblem.GroupResumeIdentity or OnboardingProblem.GroupWindowTimeout or OnboardingProblem.GroupCatalogRead
            ? Results.Json(new { code = error.Problem switch
            {
                OnboardingProblem.GroupIdentityUnavailable => "group-provider-identity",
                OnboardingProblem.GroupInventoryRead => "group-provider-inventory-read",
                OnboardingProblem.GroupCountRead => "group-provider-count-read",
                OnboardingProblem.GroupInventoryContract => "group-provider-contract",
                OnboardingProblem.GroupResumeStateRead => "group-resume-state-read",
                OnboardingProblem.GroupResumePreflight => "group-resume-preflight",
                OnboardingProblem.GroupResumeSubmission => "group-resume-submission",
                OnboardingProblem.GroupResumeConnection => "group-resume-connection",
                OnboardingProblem.GroupResumeIdentity => "group-resume-identity",
                OnboardingProblem.GroupCatalogRead => "group-catalog-read",
                _ => "group-window-timeout"
            } }, statusCode: 503)
        : error.Problem == OnboardingProblem.PausePending
            ? Results.Json(new { code = "pause-not-confirmed" }, statusCode: 409)
        : Results.StatusCode(error.Problem switch
    {
        OnboardingProblem.Invalid => 400,
        OnboardingProblem.Missing => 404,
        OnboardingProblem.Conflict => 409,
        _ => 503
    });

    internal static async Task<Dictionary<string, string>> BodyAsync(HttpRequest request, string[] keys, CancellationToken token, int maximumValueLength = 128, string requiredOperation = "onboarding")
    {
        if (!request.HasJsonContentType() || request.ContentLength is not (>= 2 and <= 1024)
            || request.Headers["X-Intelliman-Operation"].ToString() != requiredOperation)
        {
            throw new OnboardingException(OnboardingProblem.Invalid);
        }

        try
        {
            using JsonDocument json = await JsonDocument.ParseAsync(request.Body, cancellationToken: token);
            if (json.RootElement.ValueKind != JsonValueKind.Object)
            {
                throw new OnboardingException(OnboardingProblem.Invalid);
            }

            Dictionary<string, string> body = new(StringComparer.Ordinal);
            foreach (JsonProperty item in json.RootElement.EnumerateObject())
            {
                if (!keys.Contains(item.Name, StringComparer.Ordinal) || item.Value.ValueKind != JsonValueKind.String
                    || item.Value.GetString() is not { Length: > 0 } value || value.Length > maximumValueLength || !body.TryAdd(item.Name, value))
                {
                    throw new OnboardingException(OnboardingProblem.Invalid);
                }
            }

            return body.Count == keys.Length ? body : throw new OnboardingException(OnboardingProblem.Invalid);
        }
        catch (JsonException)
        {
            throw new OnboardingException(OnboardingProblem.Invalid);
        }
    }

    [GeneratedRegex(@"\Ahttps://[a-z0-9]{3,24}\.table\.core\.windows\.net/?\z")]
    private static partial Regex TableUrl();
}
