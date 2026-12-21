using System.Security.Claims;
using System.Text.RegularExpressions;
using Azure.Core;
using Azure.Identity;
using Intelliman.Contracts.Configuration;
using Intelliman.Core.Hosting;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Authentication.OpenIdConnect;
using Microsoft.AspNetCore.DataProtection;
using Microsoft.AspNetCore.Mvc;
using Microsoft.IdentityModel.Protocols.OpenIdConnect;
using Microsoft.IdentityModel.Tokens;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Poc;

// IM-102 #8. An opt-in TEST web client. No Edge, deployment credential or bearer-token fallback.
internal static class SenderSignIn
{
    private const string Section = "Intelliman:SenderSignIn";
    private const string Cookie = "SenderSession";
    private const string Login = "SenderEntra";
    private const string Callback = "/operator/signin";
    private const string Sender = "/operator/whatsapp/sender";

    public static void AddSenderSignIn(this WebApplicationBuilder builder)
    {
        IConfigurationSection settings = builder.Configuration.GetSection(Section);
        if (!settings.GetValue<bool>("Enabled"))
        {
            return;
        }

        string tenant = Identifier(settings, "TenantId");
        string client = Identifier(settings, "ClientId");
        string user = Identifier(settings, "OperatorId");
        string identity = Identifier(settings, "ManagedIdentityClientId");
        string host = settings["Host"] ?? "";
        string? key = settings["WahaKey"];
        if (new[] { tenant, client, user, identity }.Distinct().Count() != 4 || !OperatorProbe.IsKey(key)
            || !Regex.IsMatch(host, @"\Aintelliman-sender-test\.[a-z0-9-]{1,63}\.westus2\.azurecontainerapps\.io\z"))
        {
            throw new InvalidOperationException("Invalid TEST sender configuration.");
        }

        // Never persist operator cookies, state keys or protocol diagnostics on the session share.
        builder.Logging.AddFilter("Microsoft.AspNetCore.Authentication", LogLevel.None);
        builder.Logging.AddFilter("Microsoft.IdentityModel", LogLevel.None);
        builder.Services.AddDataProtection().UseEphemeralDataProtectionProvider();
        bool choose = settings.GetValue<bool>("ChooseDestination");
        if (settings.GetValue<bool>("DeliveryTrial"))
        {
            throw new InvalidOperationException("The original TEST delivery trial has ended.");
        }
        bool delivery = settings.GetValue<bool>("AdapterTrial");
        Guid? queueRun = null;
        if (settings["QueueTrialRunId"] is string value)
        {
            if (delivery || choose || !Guid.TryParseExact(value, "D", out Guid run) || run == Guid.Empty || run.ToString("D") != value)
            {
                throw new InvalidOperationException("Queue consent requires one isolated TEST run.");
            }
            queueRun = run;
        }
        bool transfer = settings.GetValue<bool>("TransferSelection");
        if (transfer && (delivery || choose || queueRun.HasValue))
        {
            throw new InvalidOperationException("A TEST selection transfer requires an isolated operator.");
        }
        if (delivery && choose)
        {
            throw new InvalidOperationException("A TEST delivery must use the previously saved destination.");
        }
        if (delivery)
        {
            builder.Services.AddWahaSender(key!);
        }
        bool trial = delivery || queueRun.HasValue;
        builder.Services.AddSingleton(new Access(host, key!, choose, trial, queueRun, transfer));
        if (trial)
        {
            builder.Services.AddTrialClient();
        }
        if (transfer) builder.Services.AddTransferClient();
        if (choose)
        {
            builder.Services.AddDestinationClient();
        }
        builder.Services.AddKeyedSingleton<TokenCredential>(Login, (_, _) =>
            new ManagedIdentityCredential(ManagedIdentityId.FromUserAssignedClientId(identity)));
        builder.Services.AddAuthentication(Cookie)
            .AddCookie(Cookie, options =>
            {
                options.Cookie.Name = "__Host-IntellimanSender";
                options.Cookie.SecurePolicy = CookieSecurePolicy.Always;
                options.Cookie.HttpOnly = true;
                options.Cookie.Path = "/";
                options.Cookie.SameSite = SameSiteMode.Lax;
                // IM-106 needs time to reconnect and choose the file before the ten-minute comparison.
                options.ExpireTimeSpan = TimeSpan.FromMinutes(delivery || transfer ? 15 : 10);
                options.SlidingExpiration = false;
            })
            .AddOpenIdConnect(Login, options =>
            {
                string authority = $"https://login.microsoftonline.com/{tenant}/v2.0";
                options.Authority = authority;
                options.ClientId = client;
                options.SignInScheme = Cookie;
                options.CallbackPath = Callback;
                options.RemoteSignOutPath = PathString.Empty;
                options.SignedOutCallbackPath = PathString.Empty;
                options.ResponseType = OpenIdConnectResponseType.Code;
                options.ResponseMode = OpenIdConnectResponseMode.FormPost;
                options.UsePkce = true;
                options.MapInboundClaims = false;
                options.SaveTokens = false;
                options.Scope.Clear();
                options.Scope.Add("openid");
                options.Scope.Add("profile");
                options.RemoteAuthenticationTimeout = TimeSpan.FromMinutes(5);
                options.TokenValidationParameters = new TokenValidationParameters
                {
                    ValidIssuer = authority,
                    ValidAudience = client,
                    ValidAlgorithms = [SecurityAlgorithms.RsaSha256],
                    ValidateIssuerSigningKey = true,
                    ClockSkew = TimeSpan.FromSeconds(30)
                };
                options.Events.OnRedirectToIdentityProvider = context =>
                {
                    // ACA terminates TLS. Never build a redirect URI from forwarding headers.
                    context.ProtocolMessage.RedirectUri = $"https://{host}{Callback}";
                    return Task.CompletedTask;
                };
                options.Events.OnAuthorizationCodeReceived = RedeemAsync;
                options.Events.OnTokenValidated = context =>
                {
                    ClaimsPrincipal principal = context.Principal!;
                    if (!Single(principal, "iss", authority) || !Single(principal, "aud", client)
                        || !Single(principal, "tid", tenant) || !Single(principal, "oid", user)
                        || !Single(principal, "ver", "2.0") || principal.HasClaim("idtyp", "app"))
                    {
                        context.Fail("Wrong TEST operator.");
                    }

                    return Task.CompletedTask;
                };
                options.Events.OnTicketReceived = context =>
                {
                    ClaimsIdentity grant = new([new Claim("observe", "sender")], Cookie);
                    if (transfer)
                    {
                        grant.AddClaim(new Claim("transfer", Convert.ToHexStringLower(System.Security.Cryptography.RandomNumberGenerator.GetBytes(32))));
                    }
                    if (trial)
                    {
                        grant.AddClaim(new Claim("trial", Convert.ToHexStringLower(System.Security.Cryptography.RandomNumberGenerator.GetBytes(32))));
                    }
                    if (choose)
                    {
                        grant.AddClaim(new Claim("choose", Convert.ToHexString(System.Security.Cryptography.RandomNumberGenerator.GetBytes(32))));
                    }

                    context.Principal = new ClaimsPrincipal(grant);
                    return Task.CompletedTask;
                };
                options.Events.OnRemoteFailure = context =>
                {
                    context.HandleResponse();
                    context.Response.StatusCode = 403;
                    return Task.CompletedTask;
                };
            });
    }

    public static bool MapSenderSignIn(this WebApplication app, HostProfile profile)
    {
        Access? access = app.Services.GetService<Access>();
        if (access is null)
        {
            return false;
        }

        if (profile.Environment != DeploymentEnvironment.Test || profile.Role != HostRole.Dispatcher
            || app.Configuration.GetValue<bool>("Intelliman:OperatorProbe:Enabled")
            || app.Configuration.GetSection("Intelliman:DirectProbe").Exists()
            || app.Configuration["Intelliman:StartupProbeRunId"] is not null
            || app.Configuration["Intelliman:TransportProbeRunId"] is not null)
        {
            throw new InvalidOperationException("Sender sign-in requires an isolated TEST Dispatcher.");
        }

        app.Use(async (context, next) =>
        {
            HttpRequest request = context.Request;
            if (request.Path.StartsWithSegments("/operator"))
            {
                IHeaderDictionary headers = context.Response.Headers;
                headers.CacheControl = "private, no-store";
                headers.Pragma = "no-cache";
                headers.XContentTypeOptions = "nosniff";
                headers["Referrer-Policy"] = "no-referrer";
                headers["Cross-Origin-Resource-Policy"] = "same-origin";
                headers.ContentSecurityPolicy = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'";
                if (request.Host.Value != access.Host || request.QueryString.HasValue
                    || (request.Path.Equals(Callback) && (!HttpMethods.IsPost(request.Method) || !request.HasFormContentType)))
                {
                    context.Response.StatusCode = 403;
                    return;
                }
            }

            await next(context);
        });
        app.UseAuthentication();
        app.MapGet("/operator/login", () => Results.Challenge(new AuthenticationProperties { RedirectUri = Sender }, [Login]));
        app.MapGet(Sender, (HttpContext context) => !Authorized(context) ? Results.StatusCode(403)
            : access.Transfer ? TransferPage.Display(context)
            : access.Trial ? TrialPage.Display(context, access.QueueRun) : SenderPage.Display(context, access.Choose));
        if (access.Transfer)
        {
            app.MapSelectionTransfer(Sender, access.Host, access.Key, Authorized);
        }
        if (access.Trial)
        {
            app.MapDeliveryTrial(Sender, access.Host, access.Key, Authorized, access.QueueRun);
        }
        if (access.Choose)
        {
            app.MapDestinationChoice(Sender, access.Host, access.Key, Authorized);
        }

        foreach (string operation in new[] { "status", "qr" })
        {
            app.MapGet($"{Sender}/{operation}", async (HttpContext context,
                [FromKeyedServices("poc-waha")] HttpClient client, CancellationToken token) =>
            {
                if (((access.Trial || access.Transfer) && operation == "qr") || !Authorized(context)
                    || context.Request.Headers["X-Intelliman-Operation"].ToString() != operation)
                {
                    return Results.StatusCode(403);
                }

                return await OperatorProbe.ObserveAsync(client, access.Key, operation, token);
            });
        }

        return true;
    }

    private static bool Authorized(HttpContext context)
        => context.User.Identity is { IsAuthenticated: true, AuthenticationType: Cookie }
            && context.User.HasClaim("observe", "sender");

    private static string Identifier(IConfiguration settings, string name)
        => Guid.TryParseExact(settings[name], "D", out Guid id) && id != Guid.Empty
            ? id.ToString() : throw new InvalidOperationException("Invalid TEST sender identity.");

    private static bool Single(ClaimsPrincipal principal, string name, string expected)
        => principal.FindAll(name).Select(claim => claim.Value).SequenceEqual([expected]);

    private static async Task RedeemAsync(AuthorizationCodeReceivedContext context)
    {
        TokenCredential credential = context.HttpContext.RequestServices.GetRequiredKeyedService<TokenCredential>(Login);
        AccessToken assertion = await credential.GetTokenAsync(
            new TokenRequestContext(["api://AzureADTokenExchange/.default"]), context.HttpContext.RequestAborted);
        OpenIdConnectMessage request = context.TokenEndpointRequest!;
        request.ClientAssertionType = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer";
        request.ClientAssertion = assertion.Token;
    }

    private sealed class Access(string host, string key, bool choose, bool trial, Guid? queueRun, bool transfer)
    {
        public string Host { get; } = host;
        public string Key { get; } = key;
        public bool Choose { get; } = choose;
        public bool Trial { get; } = trial;
        public bool Transfer { get; } = transfer;
        public Guid? QueueRun { get; } = queueRun;
    }
}