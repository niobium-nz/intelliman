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

internal sealed partial class OnboardingEndpoint(string key, string environment, string role, IReadOnlyList<LegacyLinkView> legacy)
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

        string stage = profile.Environment.ToString();
        IConfigurationSection target = options.GetSection(stage);
        string storage = target["TableEndpoint"] ?? "";
        string key = target["OperatorKey"] ?? "";
        string wahaKey = target["RuntimeKey"] ?? "";
        string clientId = target["ClientId"] ?? "";
        if (!TableUrl().IsMatch(storage) || !SessionOperator.IsSecret(key) || !SessionOperator.IsSecret(wahaKey)
            || key == wahaKey || !Guid.TryParseExact(clientId, "D", out Guid identity) || identity == Guid.Empty
            || options[profile.Environment == DeploymentEnvironment.Test ? "Prod:TableEndpoint" : "Test:TableEndpoint"] == storage)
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
        builder.Services.AddSingleton(new OnboardingEndpoint(key, stage.ToUpperInvariant(), role, snapshots));
        builder.Services.AddSingleton<IOnboardingStore>(_ =>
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
                environment, role, Accounts = await Ui(http).ListAsync(token), LegacyAccounts = legacy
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
                return Results.Json(await Ui(http).GroupsAsync(alias, token));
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
                    Dictionary<string, string> body = await BodyAsync(http.Request, ["aliases"], token, maximumValueLength: 1024);
                    SenderBindingExport binding = await Ui(http).ExportSenderBindingsAsync(alias, body["aliases"], token);
                    return Results.Json(new { environment, binding.AccountAlias, binding.Slot,
                        binding.AccountFingerprint, binding.DestinationGroups });
                }, token));
        }
        app.MapPost(Api + "/accounts/{alias}/groups", (HttpContext http, string alias, CancellationToken token) =>
            InvokeAsync(http, async () =>
            {
                Dictionary<string, string> body = await BodyAsync(http.Request, ["alias", "choice"], token);
                return Results.Json(await Ui(http).AddGroupAsync(alias, body["alias"], body["choice"], token));
            }, token));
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

    private static IResult Asset(HttpContext http, string name, string contentType)
    {
        if (!Private(http))
        {
            return Results.NotFound();
        }

        Stream? content = typeof(OnboardingEndpoint).Assembly.GetManifestResourceStream(Assets + name);
        return content is null ? Results.NotFound() : Results.Stream(content, contentType);
    }

    private async Task<IResult> InvokeAsync(HttpContext http, Func<Task<IResult>> run, CancellationToken token)
    {
        if (!Private(http))
        {
            return Results.NotFound();
        }

        if (!CryptographicOperations.FixedTimeEquals(authorization,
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
