using System.Net;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Intelliman.Server.Onboarding;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Runtime = Intelliman.Server.Tests.WhatsAppOnboardingTests.Runtime;
using Store = Intelliman.Server.Tests.WhatsAppOnboardingTests.Store;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class OnboardingEndpointTests
{
    private const string Section = "Intelliman:WhatsAppOnboarding:";
    private const string Page = "/operator/whatsapp/onboarding";
    private const string Accounts = Page + "/api/accounts";
    private readonly string key = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32));

    [TestMethod]
    public async Task UsesThePrivateOperatorPageAndNeverChoosesAnEnvironmentFromTheBrowser()
    {
        Runtime runtime = new();
        await using ScaffoldServerFactory origin = new("Production", Settings());
        await using WebApplicationFactory<Program> app = WithFakes(origin, new Store(), runtime);
        using HttpClient client = app.CreateClient();
        using HttpResponseMessage shell = await client.GetAsync(Page);
        Assert.AreEqual(HttpStatusCode.OK, shell.StatusCode);
        StringAssert.Contains(await shell.Content.ReadAsStringAsync(), "WhatsApp accounts");
        Assert.IsTrue(shell.Headers.CacheControl!.NoStore);
        StringAssert.Contains(shell.Headers.GetValues("Content-Security-Policy").Single(), "frame-ancestors 'none'");
        Assert.AreEqual(HttpStatusCode.OK, (await client.GetAsync(Page + "/style.css")).StatusCode);
        Assert.AreEqual(HttpStatusCode.OK, (await client.GetAsync(Page + "/app.js")).StatusCode);
        Assert.AreEqual(HttpStatusCode.Unauthorized, (await client.GetAsync(Accounts)).StatusCode);
        Assert.AreEqual(HttpStatusCode.Unauthorized, (await client.GetAsync(Accounts + "/new/qr")).StatusCode);
        Assert.AreEqual(0, runtime.NewStarts);

        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", key);
        using JsonDocument body = JsonDocument.Parse(await client.GetStringAsync(Accounts));
        Assert.AreEqual("TEST", body.RootElement.GetProperty("environment").GetString());
        Assert.AreEqual("Sender", body.RootElement.GetProperty("role").GetString());
        Assert.AreEqual(0, body.RootElement.GetProperty("accounts").GetArrayLength());
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync(Accounts + "?environment=prod")).StatusCode);
        using HttpRequestMessage otherHost = new(HttpMethod.Get, Accounts);
        otherHost.Headers.Host = "spoof.invalid";
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.SendAsync(otherHost)).StatusCode);
        using HttpRequestMessage forwarded = new(HttpMethod.Get, Accounts);
        forwarded.Headers.Add("X-Forwarded-For", "127.0.0.1");
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.SendAsync(forwarded)).StatusCode);
        await using WebApplicationFactory<Program> another = WithFakes(origin, new Store(), new Runtime(), "192.0.2.1");
        using HttpClient nonLocal = another.CreateClient();
        Assert.AreEqual(HttpStatusCode.NotFound, (await nonLocal.GetAsync(Page)).StatusCode);
    }

    [TestMethod]
    public async Task ExecutesTheRealBrowserProtocolWithoutSendingOrExposingPrivateAddresses()
    {
        Runtime runtime = new();
        Store store = new();
        await using ScaffoldServerFactory origin = new("Production", Settings());
        await using WebApplicationFactory<Program> app = WithFakes(origin, store, runtime);
        using HttpClient client = app.CreateClient();
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", key);

        Assert.AreEqual(HttpStatusCode.BadRequest, (await PostAsync(client, Accounts, """{"alias":"team"}""", false)).StatusCode);
        foreach (string bad in new[] { "null", "{", "[]", """{"alias":"not valid"}""", """{"alias":"first","alias":"again"}""",
            """{"alias":"first","group":"second"}""", """{"alias":7}""", "{}" })
        {
            Assert.AreEqual(HttpStatusCode.BadRequest, (await PostAsync(client, Accounts, bad)).StatusCode, bad);
        }

        Assert.AreEqual(HttpStatusCode.NoContent, (await PostAsync(client, Accounts, """{"alias":"team"}""")).StatusCode);
        string account = Accounts + "/team";
        string slot = runtime.LastStarted!;
        using HttpResponseMessage qr = await client.GetAsync(account + "/qr");
        Assert.AreEqual("image/png", qr.Content.Headers.ContentType!.MediaType);
        Assert.IsTrue(qr.Headers.CacheControl!.NoStore);
        Assert.AreEqual(HttpStatusCode.MethodNotAllowed, (await client.GetAsync(account + "/status")).StatusCode);
        Assert.AreEqual(HttpStatusCode.MethodNotAllowed, (await client.GetAsync(account + "/refresh")).StatusCode);
        Assert.AreEqual(HttpStatusCode.BadRequest, (await PostAsync(client, account + "/refresh", """{"slot":"different"}""")).StatusCode);
        Assert.AreEqual(HttpStatusCode.NoContent, (await PostAsync(client, account + "/refresh", "{}")).StatusCode);
        Assert.AreEqual(1, runtime.NewStarts);
        Assert.AreEqual(0, runtime.ExistingStarts);
        Assert.AreEqual(HttpStatusCode.Conflict, (await client.GetAsync(account + "/groups")).StatusCode);
        runtime.Accounts[slot] = new(RuntimeState.Working, "fixture-identity");
        using HttpResponseMessage status = await PostAsync(client, account + "/status", "{}");
        StringAssert.Contains(await status.Content.ReadAsStringAsync(), "Linked");
        Assert.AreEqual(HttpStatusCode.Conflict, (await PostAsync(client, account + "/cancel", "{}")).StatusCode);
        Assert.AreEqual(HttpStatusCode.Conflict, (await PostAsync(client, account + "/refresh", "{}")).StatusCode);
        runtime.Groups[slot] = [new("123456789@g.us", "Example group", 3, null)];
        runtime.Accounts[slot] = new(RuntimeState.Stopped, "fixture-identity");
        runtime.ExistingStartingReads = 10000;
        using HttpResponseMessage connecting = await PostAsync(client, account + "/groups/check", "{}");
        Assert.AreEqual(HttpStatusCode.ServiceUnavailable, connecting.StatusCode);
        using JsonDocument connectingBody = JsonDocument.Parse(await connecting.Content.ReadAsStringAsync());
        Assert.AreEqual("account-starting", connectingBody.RootElement.GetProperty("code").GetString());
        Assert.AreEqual(1, runtime.ExistingStarts);
        runtime.ExistingStartingReads = 0;
        using HttpResponseMessage inventory = await PostAsync(client, account + "/groups/check", "{}");
        Assert.AreEqual(1, runtime.ExistingStarts);
        string choices = await inventory.Content.ReadAsStringAsync();
        Assert.IsFalse(choices.Contains("@g.us", StringComparison.Ordinal));
        Assert.IsFalse(choices.Contains(slot, StringComparison.Ordinal));
        using JsonDocument data = JsonDocument.Parse(choices);
        string choice = data.RootElement.GetProperty("available")[0].GetProperty("choice").GetString()!;
        using HttpResponseMessage save = await PostAsync(client, account + "/groups", JsonSerializer.Serialize(new { alias = "news", choice }));
        Assert.AreEqual(HttpStatusCode.OK, save.StatusCode);
        StringAssert.Contains(await save.Content.ReadAsStringAsync(), "news");
        StringAssert.Contains(await client.GetStringAsync(account + "/groups"), "news");

        using HttpResponseMessage verified = await PostAsync(client, account + "/groups/news/reference", "{}");
        string reference = await verified.Content.ReadAsStringAsync();
        StringAssert.Contains(reference, "\"accountAlias\":\"team\"");
        StringAssert.Contains(reference, "\"groupAlias\":\"news\"");
        Assert.IsFalse(reference.Contains("@g.us", StringComparison.Ordinal));
        using HttpResponseMessage exported = await PostAsync(client, account + "/groups/export", """{"aliases":"news"}""");
        Assert.AreEqual(HttpStatusCode.OK, exported.StatusCode);
        Assert.IsTrue(exported.Headers.CacheControl!.NoStore);
        using JsonDocument export = JsonDocument.Parse(await exported.Content.ReadAsStringAsync());
        Assert.AreEqual("TEST", export.RootElement.GetProperty("environment").GetString());
        Assert.AreEqual("team", export.RootElement.GetProperty("accountAlias").GetString());
        Assert.AreEqual(slot, export.RootElement.GetProperty("slot").GetString());
        Assert.AreEqual("123456789@g.us", export.RootElement.GetProperty("destinationGroups").GetProperty("news").GetString());
        Assert.IsFalse(export.RootElement.TryGetProperty("identity", out _));
        Assert.AreEqual(HttpStatusCode.BadRequest, (await PostAsync(client, account + "/groups/export", """{"aliases":"news,NEWS"}""")).StatusCode);
        runtime.Groups[slot] = [];
        Assert.AreEqual(HttpStatusCode.Conflict, (await PostAsync(client, account + "/groups/news/reference", "{}")).StatusCode);
        Assert.AreEqual(HttpStatusCode.Conflict, (await PostAsync(client, account + "/groups/export", """{"aliases":"news"}""")).StatusCode);
        using HttpResponseMessage paused = await PostAsync(client, account + "/pause", "{}");
        Assert.AreEqual(HttpStatusCode.OK, paused.StatusCode);
        StringAssert.Contains(await paused.Content.ReadAsStringAsync(), "Stopped");
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync(Page + "/api/sendText")).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync("/dapr/subscribe")).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync("/operator/whatsapp/sender/status")).StatusCode);
        Assert.AreEqual(HttpStatusCode.NoContent, (await PostAsync(client, Accounts, """{"alias":"second"}""")).StatusCode);
        Assert.AreEqual(HttpStatusCode.NoContent, (await PostAsync(client, Accounts + "/second/cancel", "{}")).StatusCode);
        Assert.AreEqual(2, runtime.Stopped.Count);
    }

    [TestMethod]
    public async Task ListsLegacyOwnerHistoryWithoutStartingOrRelinkingTheAccount()
    {
        Runtime runtime = new();
        Dictionary<string, string?> settings = Settings();
        settings[Section + "Test:LegacyLinksJson"] =
            """{"old-sender":{"VerifiedAtUtc":"2026-12-22T00:00:00.0000000+00:00","GroupAliases":["LegacyNews"]}}""";
        await using ScaffoldServerFactory origin = new("Production", settings);
        await using WebApplicationFactory<Program> app = WithFakes(origin, new Store(), runtime);
        using HttpClient client = app.CreateClient();
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", key);
        using JsonDocument result = JsonDocument.Parse(await client.GetStringAsync(Accounts));
        JsonElement prior = result.RootElement.GetProperty("legacyAccounts")[0];
        Assert.AreEqual("old-sender", prior.GetProperty("alias").GetString());
        Assert.AreEqual("LegacyNews", prior.GetProperty("drafts")[0].GetProperty("groupAlias").GetString());
        Assert.AreEqual(HttpStatusCode.Conflict,
            (await PostAsync(client, Accounts, """{"alias":"Old-Sender"}""")).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound,
            (await client.GetAsync(Accounts + "/old-sender/qr")).StatusCode);
        Assert.AreEqual(0, runtime.NewStarts);
    }

    [TestMethod]
    [DataRow("Intelliman:Role", "Preprocessor")]
    [DataRow("Intelliman:Environment", "Local")]
    [DataRow("Intelliman:Environment", "Prod")]
    [DataRow("Intelliman:Relay:Enabled", "true")]
    [DataRow("Intelliman:OperatorProbe:Enabled", "true")]
    [DataRow("Intelliman:Dispatch:Enabled", "true")]
    [DataRow(Section + "Test:TableEndpoint", "https://wrong.blob.core.windows.net")]
    [DataRow(Section + "Prod:TableEndpoint", "https://onboardingtest.table.core.windows.net")]
    [DataRow(Section + "Test:OperatorKey", "weak")]
    public async Task RefusesNonOwningCoHostedOrCrossEnvironmentSettings(string option, string value)
    {
        Dictionary<string, string?> settings = Settings();
        settings[option] = value;
        await using ScaffoldServerFactory origin = new("Production", settings);
        Assert.ThrowsExactly<InvalidOperationException>(() => origin.CreateClient());
    }

    private Dictionary<string, string?> Settings() => new()
    {
        ["Intelliman:Environment"] = "Test",
        ["Intelliman:Role"] = "Dispatcher",
        [Section + "Enabled"] = "true",
        [Section + "Test:TableEndpoint"] = "https://onboardingtest.table.core.windows.net",
        [Section + "Test:ClientId"] = "f1ca6422-8978-44fa-9109-dfd8695ea9d0",
        [Section + "Test:OperatorKey"] = key,
        [Section + "Test:RuntimeKey"] = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32))
    };

    private static WebApplicationFactory<Program> WithFakes(ScaffoldServerFactory origin, Store store, Runtime runtime,
        string ip = "127.0.0.1") => origin.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            services.AddSingleton<IStartupFilter>(new PeerAddress(IPAddress.Parse(ip)));
            services.RemoveAll<IOnboardingStore>();
            services.RemoveAll<IOnboardingRuntime>();
            services.AddSingleton<IOnboardingStore>(store);
            services.AddSingleton<IOnboardingRuntime>(runtime);
        }));

    private static async Task<HttpResponseMessage> PostAsync(HttpClient client, string path, string json, bool operation = true)
    {
        using HttpRequestMessage request = new(HttpMethod.Post, path) { Content = new StringContent(json, Encoding.UTF8, "application/json") };
        request.Content.Headers.ContentLength = Encoding.UTF8.GetByteCount(json);
        if (operation)
        {
            request.Headers.Add("X-Intelliman-Operation", "onboarding");
        }

        return await client.SendAsync(request);
    }
}
