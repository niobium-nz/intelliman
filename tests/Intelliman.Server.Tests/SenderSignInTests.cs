using System.Net;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Azure.Core;
using Microsoft.AspNetCore.Authentication.Cookies;
using Microsoft.AspNetCore.Authentication.OpenIdConnect;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.AspNetCore.TestHost;
using Microsoft.AspNetCore.WebUtilities;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Options;
using Microsoft.IdentityModel.JsonWebTokens;
using Microsoft.IdentityModel.Protocols.OpenIdConnect;
using Microsoft.IdentityModel.Tokens;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class SenderSignInTests
{
    private sealed class TrialClock : TimeProvider
    {
        public TimeSpan Elapsed { get; set; }
        public override DateTimeOffset GetUtcNow() => DateTimeOffset.UtcNow + Elapsed;
    }

    private const string Section = "Intelliman:SenderSignIn:";
    private const string Host = "intelliman-sender-test.example.westus2.azurecontainerapps.io";
    private const string Sender = "/operator/whatsapp/sender";
    private const string Callback = "/operator/signin";
    private const string Login = "/operator/login";
    private const string Operation = "X-Intelliman-Operation";
    private static readonly string Tenant = Guid.NewGuid().ToString();
    private static readonly string Client = Guid.NewGuid().ToString();
    private static readonly string User = Guid.NewGuid().ToString();
    private static readonly string Issuer = $"https://login.microsoftonline.com/{Tenant}/v2.0";
    private static readonly string Key = Convert.ToHexString(RandomNumberGenerator.GetBytes(32));

    private static Dictionary<string, string?> Settings() => new()
    {
        ["Intelliman:Environment"] = "TEST",
        ["Intelliman:Role"] = "Dispatcher",
        [Section + "Enabled"] = "true",
        [Section + "Host"] = Host,
        [Section + "OperatorId"] = User,
        [Section + "ClientId"] = Client,
        [Section + "TenantId"] = Tenant,
        [Section + "ManagedIdentityClientId"] = Guid.NewGuid().ToString(),
        [Section + "WahaKey"] = Key
    };

    private static HttpClient Browser(WebApplicationFactory<Program> host) => host.CreateClient(new WebApplicationFactoryClientOptions
    {
        BaseAddress = new Uri("https://" + Host),
        AllowAutoRedirect = false
    });

    [TestMethod]
    [DataRow("Intelliman:Role", "Edge")]
    [DataRow("Intelliman:Role", "Preprocessor")]
    [DataRow("Intelliman:Environment", "PROD")]
    [DataRow("Intelliman:Environment", "LOCAL")]
    [DataRow("Intelliman:TransportProbeRunId", "other")]
    [DataRow("Intelliman:StartupProbeRunId", "other")]
    [DataRow("Intelliman:DirectProbe:RunId", "other")]
    [DataRow("Intelliman:OperatorProbe:Enabled", "true")]
    [DataRow(Section + "Host", Host + ".example.org")]
    [DataRow(Section + "OperatorId", "same")]
    [DataRow(Section + "TenantId", "common")]
    [DataRow(Section + "ClientId", null)]
    [DataRow(Section + "ManagedIdentityClientId", "00000000-0000-0000-0000-000000000000")]
    [DataRow(Section + "WahaKey", "short")]
    [DataRow(Section + "DeliveryTrial", "true")]
    [DataRow(Section + "QueueTrialRunId", "other")]
    [DataRow(Section + "QueueTrialRunId", "00000000-0000-0000-0000-000000000000")]
    [DataRow(Section + "QueueTrialRunId", "13BE5360-7224-476C-B308-F892EAE5F305")]
    public async Task RejectUnsafeSettingsAsync(string setting, string? value)
    {
        Dictionary<string, string?> settings = Settings();
        settings[setting] = value == "same" ? Client : value;
        await using ScaffoldServerFactory host = new("Production", settings);
        Assert.ThrowsExactly<InvalidOperationException>(() => Browser(host));
    }

    [TestMethod]
    public async Task RequireCorrectHostAndOperatorSessionAsync()
    {
        await using ScaffoldServerFactory off = new("Production", new Dictionary<string, string?>());
        using HttpClient disabled = Browser(off);
        Assert.AreEqual(HttpStatusCode.NotFound, (await disabled.GetAsync(Login)).StatusCode);
        await using ScaffoldServerFactory host = new("Production", Settings());
        using HttpClient client = Browser(host);
        client.DefaultRequestHeaders.Add("Authorization", "Bearer " + Key);
        client.DefaultRequestHeaders.Add(Operation, "qr");
        foreach (string path in new[] { Sender, Sender + "/status", Sender + "/qr", Login + "?returnUrl=other", Callback })
        {
            using HttpResponseMessage response = await client.GetAsync(path);
            Assert.AreEqual(HttpStatusCode.Forbidden, response.StatusCode, path);
            Assert.IsTrue(response.Headers.CacheControl!.NoStore);
            Assert.AreEqual("", await response.Content.ReadAsStringAsync());
        }

        client.DefaultRequestHeaders.Host = "localhost";
        Assert.AreEqual(HttpStatusCode.Forbidden, (await client.GetAsync(Login)).StatusCode);
        Assert.AreEqual(HttpStatusCode.OK, (await client.GetAsync("/health")).StatusCode);
    }

    [TestMethod]
    [DataRow("valid")]
    [DataRow("choose")]
    [DataRow("selection")]
    [DataRow("delivery")]
    [DataRow("queue")]
    [DataRow("user")]
    [DataRow("tenant")]
    [DataRow("audience")]
    [DataRow("issuer")]
    [DataRow("version")]
    [DataRow("app")]
    [DataRow("expired")]
    [DataRow("signature")]
    [DataRow("nonce")]
    [DataRow("state")]
    [DataRow("assertion")]
    public async Task ValidateRealMiddlewareAgainstSimulatedIdentityProviderAsync(string scenario)
    {
        using RSA rsa = RSA.Create(2048);
        using Provider provider = new(new RsaSecurityKey(rsa) { KeyId = "synthetic" }, scenario);
        OperatorProbeTests.Handler sidecar = new(Key) { Status = "SCAN_QR_CODE" };
        Dictionary<string, string?> settings = Settings();
        settings[Section + "ChooseDestination"] = (scenario == "choose").ToString();
        settings[Section + "SelectionTransfer"] = (scenario == "selection").ToString();
        settings[Section + "AdapterTrial"] = (scenario == "delivery").ToString();
        Guid? queueRun = scenario == "queue" ? Guid.NewGuid() : null;
        if (queueRun.HasValue) settings[Section + "QueueTrialRunId"] = queueRun.Value.ToString("D");
        await using ScaffoldServerFactory factory = new("Production", settings);
        DestinationFixture inventory = new(Key);
        SelectionTransferFixture transfer = new(Key);
        DeliveryFixture delivery = new(Key, queueRun);
        TrialClock clock = new();
        await using WebApplicationFactory<Program> host = factory.WithWebHostBuilder(builder => builder.ConfigureTestServices(services =>
        {
            services.AddKeyedSingleton("poc-waha", (_, _) => new HttpClient(sidecar));
            services.AddKeyedSingleton("poc-destinations", (_, _) => new HttpClient(scenario == "selection" ? transfer : inventory));
            services.AddKeyedSingleton("poc-trial", (_, _) => new HttpClient(delivery));
            if (scenario == "delivery")
            {
                services.AddSingleton<TimeProvider>(clock);
                services.AddHttpClient(typeof(Niobium.WhatsApp.Waha.IWahaSender).FullName!)
                    .AddHttpMessageHandler(() => delivery);
            }
            services.AddKeyedSingleton<TokenCredential>("SenderEntra", new Identity(scenario));
            services.Configure<OpenIdConnectOptions>("SenderEntra", options =>
            {
                options.Configuration = provider.Configuration;
                options.BackchannelHttpHandler = provider;
            });
        }));
        using HttpClient browser = Browser(host);
        browser.DefaultRequestHeaders.Add("X-Forwarded-Host", "other.example");
        using HttpResponseMessage challenge = await browser.GetAsync(Login);
        Assert.AreEqual(HttpStatusCode.Redirect, challenge.StatusCode);
        Uri location = challenge.Headers.Location!;
        Assert.AreEqual(provider.Configuration.AuthorizationEndpoint, location.GetLeftPart(UriPartial.Path));
        var parameters = QueryHelpers.ParseQuery(location.Query);
        Assert.AreEqual("code", parameters["response_type"].ToString());
        Assert.AreEqual("form_post", parameters["response_mode"].ToString());
        Assert.AreEqual("openid profile", parameters["scope"].ToString());
        Assert.AreEqual("https://" + Host + Callback, parameters["redirect_uri"].ToString());
        Assert.AreEqual("S256", parameters["code_challenge_method"].ToString());
        provider.Challenge = parameters["code_challenge"].ToString();
        provider.Nonce = parameters["nonce"].ToString();
        Dictionary<string, string> form = new()
        {
            ["state"] = scenario == "state" ? "wrong" : parameters["state"].ToString(),
            ["code"] = "code-value"
        };
        using HttpResponseMessage callback = await browser.PostAsync(Callback, new FormUrlEncodedContent(form));
        Assert.AreEqual(scenario is "state" or "assertion" ? 0 : 1, provider.Redemptions);
        if (scenario is not ("valid" or "choose" or "selection" or "delivery" or "queue"))
        {
            Assert.AreEqual(HttpStatusCode.Forbidden, callback.StatusCode);
            Assert.AreEqual("", await callback.Content.ReadAsStringAsync());
            Assert.AreEqual(HttpStatusCode.Forbidden, (await browser.GetAsync(Sender)).StatusCode);
            Assert.AreEqual(0, sidecar.Calls);
            return;
        }

        Assert.AreEqual(HttpStatusCode.Redirect, callback.StatusCode);
        Assert.AreEqual(Sender, callback.Headers.Location!.OriginalString);
        string cookie = callback.Headers.GetValues("Set-Cookie").Single(value => value.StartsWith("__Host-IntellimanSender="));
        foreach (string required in new[] { "secure", "httponly", "samesite=lax", "path=/" })
        {
            StringAssert.Contains(cookie.ToLowerInvariant(), required);
        }

        using HttpResponseMessage page = await browser.GetAsync(Sender);
        Assert.AreEqual(HttpStatusCode.OK, page.StatusCode);
        Assert.IsTrue(page.Headers.CacheControl!.NoStore);
        StringAssert.Contains(page.Headers.GetValues("Content-Security-Policy").Single(), "frame-ancestors 'none'");
        string html = await page.Content.ReadAsStringAsync();
        Assert.IsFalse(new[] { User, Tenant, Client, Key, provider.Nonce }.Any(html.Contains));
        using HttpClient outsider = Browser(host);
        Assert.AreEqual(HttpStatusCode.Forbidden, (await outsider.GetAsync(Sender)).StatusCode);
        var cookieOptions = host.Services.GetRequiredService<IOptionsMonitor<CookieAuthenticationOptions>>().Get("SenderSession");
        Assert.AreEqual(TimeSpan.FromMinutes(scenario == "delivery" ? 15 : 10), cookieOptions.ExpireTimeSpan);
        Assert.IsFalse(cookieOptions.SlidingExpiration);
        if (scenario is "delivery" or "queue")
        {
            if (scenario == "delivery")
            {
                clock.Elapsed = TimeSpan.FromMinutes(5);
                using HttpRequestMessage stale = new(HttpMethod.Post, Sender + "/preview");
                stale.Headers.Add("Origin", "https://" + Host);
                stale.Headers.Add(Operation, "preview");
                stale.Headers.Add("X-Intelliman-Fixture", DeliveryFixture.CurrentFixture);
                stale.Content = new StringContent(JsonSerializer.Serialize(new { reference = "test-sender-v1." + new string('a', 64) }),
                    Encoding.UTF8, "application/json");
                using HttpResponseMessage rejected = await browser.SendAsync(stale);
                Assert.AreEqual(HttpStatusCode.OK, rejected.StatusCode);
                Assert.AreEqual("""{"stage":"short-login"}""", await rejected.Content.ReadAsStringAsync());
                Assert.IsFalse(rejected.Headers.Contains("Set-Cookie"));
                clock.Elapsed = TimeSpan.FromMinutes(3);
            }
            await delivery.CheckAsync(browser, outsider, html);
            return;
        }
        Assert.AreEqual(HttpStatusCode.NotFound, (await browser.PostAsync(Sender + "/deliver", null)).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound, (await browser.PostAsync(Sender + "/preview", null)).StatusCode);
        Assert.AreEqual(HttpStatusCode.Forbidden, (await browser.GetAsync(Sender + "/qr")).StatusCode);
        browser.DefaultRequestHeaders.Add(Operation, "status");
        Assert.AreEqual(HttpStatusCode.Forbidden, (await browser.GetAsync(Sender + "/qr")).StatusCode);
        Assert.AreEqual(HttpStatusCode.Forbidden, (await browser.GetAsync(Sender + "/status?raw=true")).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound, (await browser.GetAsync("/operator/whatsapp/reader/status")).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound, (await browser.GetAsync(Sender + "/send")).StatusCode);
        Assert.AreEqual(HttpStatusCode.MethodNotAllowed, (await browser.PostAsync(Sender + "/status", null)).StatusCode);
        Assert.AreEqual(0, sidecar.Calls);
        Assert.AreEqual("{\"status\":\"SCAN_QR_CODE\"}", await browser.GetStringAsync(Sender + "/status"));
        browser.DefaultRequestHeaders.Remove(Operation);
        browser.DefaultRequestHeaders.Add(Operation, "qr");
        using HttpResponseMessage qr = await browser.GetAsync(Sender + "/qr");
        Assert.IsTrue(qr.Headers.CacheControl!.NoStore);
        if (scenario == "selection")
        {
            Assert.AreEqual(HttpStatusCode.Forbidden, qr.StatusCode);
            Assert.AreEqual(0, sidecar.Images);
            Assert.AreEqual(HttpStatusCode.NotFound, (await browser.GetAsync(Sender + "/groups")).StatusCode);
        }
        else
        {
            CollectionAssert.AreEqual(sidecar.Image, await qr.Content.ReadAsByteArrayAsync());
            Assert.AreEqual(1, sidecar.Images);
        }

        browser.DefaultRequestHeaders.Remove(Operation);
        if (scenario == "choose")
        {
            sidecar.Status = "WORKING";
            await inventory.ExerciseAsync(browser, outsider);
            Assert.AreEqual(HttpStatusCode.NotFound, (await browser.GetAsync(Sender + "/selection")).StatusCode);
        }
        else if (scenario == "selection")
        {
            StringAssert.Contains(html, Sender + "/selection");
            using HttpResponseMessage transferPage = await browser.GetAsync(Sender + "/selection");
            Assert.AreEqual(HttpStatusCode.OK, transferPage.StatusCode);
            Assert.IsTrue(transferPage.Headers.CacheControl!.NoStore);
            Assert.AreEqual(HttpStatusCode.Forbidden, (await outsider.GetAsync(Sender + "/selection")).StatusCode);
            await transfer.CheckAsync(browser, outsider);
        }
        else
        {
            Assert.AreEqual(HttpStatusCode.NotFound, (await browser.GetAsync(Sender + "/groups")).StatusCode);
        }

        using HttpResponseMessage replay = await browser.PostAsync(Callback, new FormUrlEncodedContent(form));
        Assert.AreEqual(HttpStatusCode.Forbidden, replay.StatusCode);
        Assert.AreEqual(1, provider.Redemptions);
        if (scenario == "choose")
        {
            using HttpClient another = Browser(host);
            using HttpResponseMessage next = await another.GetAsync(Login);
            var second = QueryHelpers.ParseQuery(next.Headers.Location!.Query);
            provider.Challenge = second["code_challenge"].ToString();
            provider.Nonce = second["nonce"].ToString();
            form["state"] = second["state"].ToString();
            using HttpResponseMessage result = await another.PostAsync(Callback, new FormUrlEncodedContent(form));
            Assert.AreEqual(HttpStatusCode.Redirect, result.StatusCode);
            Assert.AreEqual(2, provider.Redemptions);
            await inventory.RejectPreviousLoginAsync(another);
        }
    }

    [TestMethod]
    [DataRow("ChooseDestination", "AdapterTrial")]
    [DataRow("ChooseDestination", "QueueTrialRunId")]
    [DataRow("AdapterTrial", "QueueTrialRunId")]
    [DataRow("ChooseDestination", "SelectionTransfer")]
    [DataRow("AdapterTrial", "SelectionTransfer")]
    [DataRow("SelectionTransfer", "QueueTrialRunId")]
    public async Task RejectCombiningTrialModesAsync(string first, string second)
    {
        Dictionary<string, string?> settings = Settings();
        settings[Section + first] = "true";
        settings[Section + second] = second == "QueueTrialRunId" ? Guid.NewGuid().ToString("D") : "true";
        await using ScaffoldServerFactory host = new("Production", settings);
        Assert.ThrowsExactly<InvalidOperationException>(() => Browser(host));
    }

    private sealed class Identity(string scenario) : TokenCredential
    {
        public override AccessToken GetToken(TokenRequestContext requestContext, CancellationToken cancellationToken)
            => throw new NotSupportedException();

        public override ValueTask<AccessToken> GetTokenAsync(TokenRequestContext requestContext, CancellationToken cancellationToken)
        {
            Assert.AreEqual("api://AzureADTokenExchange/.default", requestContext.Scopes.Single());
            if (scenario == "assertion")
            {
                throw new InvalidOperationException("sensitive failure");
            }

            return ValueTask.FromResult(new AccessToken("synthetic-assertion", DateTimeOffset.UtcNow.AddMinutes(5)));
        }
    }

    private sealed class Provider(RsaSecurityKey signingKey, string scenario) : HttpMessageHandler
    {
        public OpenIdConnectConfiguration Configuration { get; } = new()
        {
            Issuer = Issuer,
            AuthorizationEndpoint = "https://login.example/authorize",
            TokenEndpoint = "https://login.example/token",
            SigningKeys = { signingKey }
        };
        public int Redemptions { get; private set; }
        public string Nonce { get; set; } = "";
        public string Challenge { get; set; } = "";

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Assert.AreEqual(this.Configuration.TokenEndpoint, request.RequestUri!.AbsoluteUri);
            var form = QueryHelpers.ParseQuery(await request.Content!.ReadAsStringAsync(cancellationToken));
            Assert.AreEqual("urn:ietf:params:oauth:client-assertion-type:jwt-bearer", form["client_assertion_type"].ToString());
            Assert.AreEqual("synthetic-assertion", form["client_assertion"].ToString());
            Assert.IsFalse(form.ContainsKey("client_secret"));
            Assert.AreEqual("code-value", form["code"].ToString());
            Assert.AreEqual(Client, form["client_id"].ToString());
            Assert.AreEqual("https://" + Host + Callback, form["redirect_uri"].ToString());
            byte[] verifier = Encoding.ASCII.GetBytes(form["code_verifier"].ToString());
            Assert.AreEqual(this.Challenge, Base64UrlEncoder.Encode(SHA256.HashData(verifier)));
            using RSA other = RSA.Create(2048);
            SecurityTokenDescriptor token = new()
            {
                SigningCredentials = new SigningCredentials(scenario == "signature" ? new RsaSecurityKey(other) : signingKey,
                    SecurityAlgorithms.RsaSha256),
                Issuer = scenario == "issuer" ? "https://other.example" : Issuer,
                Audience = scenario == "audience" ? "another-app" : Client,
                NotBefore = DateTime.UtcNow.AddMinutes(-5),
                Expires = DateTime.UtcNow.AddMinutes(scenario == "expired" ? -1 : 5),
                Claims = new Dictionary<string, object>
                {
                    ["sub"] = "synthetic",
                    ["nonce"] = scenario == "nonce" ? "wrong" : this.Nonce,
                    ["oid"] = scenario == "user" ? Guid.NewGuid().ToString() : User,
                    ["tid"] = scenario == "tenant" ? Guid.NewGuid().ToString() : Tenant,
                    ["idtyp"] = scenario == "app" ? "app" : "user",
                    ["ver"] = scenario == "version" ? "1.0" : "2.0"
                }
            };
            string id = new JsonWebTokenHandler().CreateToken(token);
            this.Redemptions++;
            return new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = JsonContent.Create(new { id_token = id, access_token = "synthetic", token_type = "Bearer", expires_in = 300 })
            };
        }
    }
}