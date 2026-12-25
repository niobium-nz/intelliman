using System.Net;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Server.Onboarding;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Runtime = Intelliman.Server.Tests.WhatsAppOnboardingTests.Runtime;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class RoutingDraftEndpointTests
{
    private const string Api = "/operator/whatsapp/onboarding/api/routing";
    private const string Key = "synthetic-operator-key-knows-no-real-account";
    private static readonly CancellationToken Token = CancellationToken.None;
    private static readonly RoutingDraftRequest Draft = new("north", null,
        [new(SourceKind.WhatsApp, "reader-inbox", AccountAlias: "reader", GroupAlias: "inbox")],
        [new("relay", SourceKind.WhatsApp, "reader-inbox", "Destination", [new("north", "sales")])]);

    private static Dictionary<string, string?> Settings(bool enabled = true)
        => new()
        {
            ["Intelliman:Environment"] = "Test", ["Intelliman:Role"] = "Dispatcher",
            ["Intelliman:WhatsAppOnboarding:Enabled"] = "true",
            ["Intelliman:WhatsAppOnboarding:Test:TableEndpoint"] = "https://onboardingtest.table.core.windows.net",
            ["Intelliman:WhatsAppOnboarding:Test:ClientId"] = "f1ca6422-8978-44fa-9109-dfd8695ea9d0",
            ["Intelliman:WhatsAppOnboarding:Test:OperatorKey"] = Key,
            ["Intelliman:WhatsAppOnboarding:Test:RuntimeKey"] = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32)),
            ["Intelliman:WhatsAppOnboarding:Test:RoutingDrafts:Enabled"] = enabled.ToString(),
            ["Intelliman:WhatsAppOnboarding:Test:RoutingDrafts:ReaderCatalogEnabled"] = enabled.ToString()
        };

    [TestMethod]
    public async Task PrivateEndpointsUseLogicalChoicesPreviewAndRepeatSaveWithoutWakingRuntime()
    {
        Runtime runtime = new();
        DraftStore store = new();
        await using ScaffoldServerFactory origin = new("Production", Settings());
        await using WebApplicationFactory<Program> app = origin.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            services.AddSingleton<IStartupFilter>(new PeerAddress(IPAddress.Loopback));
            services.RemoveAll<IOnboardingStore>();
            services.RemoveAll<IOnboardingRuntime>();
            services.RemoveAll<IRoutingDraftCatalogReader>();
            services.RemoveAll<IRoutingDraftStore>();
            services.RemoveAll<IRoutingRevisionStore>();
            services.AddSingleton<IOnboardingStore>(new CatalogStore("north", "sales"));
            services.AddSingleton<IOnboardingRuntime>(runtime);
            services.AddSingleton<IRoutingDraftStore>(store);
            services.AddSingleton<IRoutingRevisionStore>(store);
            services.AddSingleton<IRoutingDraftCatalogReader>(services => new RoutingDraftCatalogReader(
                DeploymentEnvironment.Test, services.GetRequiredService<IOnboardingStore>(),
                new CatalogStore("reader", "inbox"), false, []));
        }));
        using HttpClient browser = app.CreateClient();
        using (var unauthorized = await browser.GetAsync(Api + "/choices", Token))
            Assert.AreEqual(HttpStatusCode.Unauthorized, unauthorized.StatusCode);
        browser.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", Key);
        using (var choices = JsonDocument.Parse(await browser.GetStringAsync(Api + "/choices", Token)))
        {
            Assert.AreEqual("reader", choices.RootElement.GetProperty("linkedReaders")[0].GetString());
            Assert.HasCount(0, choices.RootElement.GetProperty("rewriteProfiles").EnumerateArray().ToArray());
        }
        string groups = await browser.GetStringAsync(Api + "/readers/reader/groups", Token);
        Assert.AreEqual("[\"inbox\"]", groups);
        string json = RoutingDraftWire.Json(Draft);
        using (var missingMarker = await Post(browser, "/preview", json, operation: "onboarding"))
            Assert.AreEqual(HttpStatusCode.BadRequest, missingMarker.StatusCode);
        using (var extra = await Post(browser, "/drafts", json.Insert(1, "\"activate\":true,")))
            Assert.AreEqual(HttpStatusCode.BadRequest, extra.StatusCode);
        using (var duplicate = await Post(browser, "/drafts", json.Replace("\"groupAlias\":\"inbox\"",
            "\"groupAlias\":\"inbox\",\"groupAlias\":\"inbox\"", StringComparison.Ordinal)))
            Assert.AreEqual(HttpStatusCode.BadRequest, duplicate.StatusCode);
        using (var badEnum = await Post(browser, "/drafts", json.Replace("\"WhatsApp\"", "99", StringComparison.Ordinal)))
            Assert.AreEqual(HttpStatusCode.BadRequest, badEnum.StatusCode);
        using (var oversized = await Post(browser, "/drafts", json + new string(' ', RoutingDraftWire.MaximumJsonLength)))
            Assert.AreEqual(HttpStatusCode.BadRequest, oversized.StatusCode);
        using (var preview = await Post(browser, "/preview", json))
        {
            Assert.AreEqual(HttpStatusCode.OK, preview.StatusCode);
            Assert.AreEqual(json, await preview.Content.ReadAsStringAsync(Token));
        }
        Assert.AreEqual(0, store.Inserts);
        using var first = await Post(browser, "/drafts", json);
        using var again = await Post(browser, "/drafts", json);
        Assert.AreEqual(HttpStatusCode.OK, first.StatusCode);
        Assert.AreEqual(HttpStatusCode.OK, again.StatusCode);
        string body = await first.Content.ReadAsStringAsync(Token);
        Assert.AreEqual(body, await again.Content.ReadAsStringAsync(Token));
        using var receipt = JsonDocument.Parse(body);
        string id = receipt.RootElement.GetProperty("draftId").GetString()!;
        Assert.AreEqual("Test", receipt.RootElement.GetProperty("environment").GetString());
        Assert.AreEqual(body, await browser.GetStringAsync(Api + "/drafts/" + id, Token));
        using var list = JsonDocument.Parse(await browser.GetStringAsync(Api + "/drafts", Token));
        Assert.AreEqual(id, list.RootElement[0].GetProperty("draftId").GetString());
        Assert.AreEqual(1, store.Inserts);
        using (var invalidPrepare = await Post(browser, "/drafts/" + id + "/prepare", "{\"activate\":true}"))
            Assert.AreEqual(HttpStatusCode.BadRequest, invalidPrepare.StatusCode);
        using (var wrongMarker = await Post(browser, "/drafts/" + id + "/prepare", "{}", operation: "onboarding"))
            Assert.AreEqual(HttpStatusCode.BadRequest, wrongMarker.StatusCode);
        using var prepared = await Post(browser, "/drafts/" + id + "/prepare", "{}");
        Assert.AreEqual(HttpStatusCode.OK, prepared.StatusCode);
        string preparedBody = await prepared.Content.ReadAsStringAsync(Token);
        using var preparedJson = JsonDocument.Parse(preparedBody);
        Assert.AreEqual("Prepared", preparedJson.RootElement.GetProperty("state").GetString());
        string revision = preparedJson.RootElement.GetProperty("revision").GetString()!;
        Assert.AreEqual(preparedBody, await browser.GetStringAsync(Api + "/revisions/" + revision, Token));
        Assert.IsFalse(preparedBody.Contains("@g.us", StringComparison.Ordinal));
        Assert.IsFalse(preparedBody.Contains("fixture-private", StringComparison.Ordinal));
        Assert.AreEqual(1, store.RevisionInserts);
        Assert.AreEqual(0, runtime.NewStarts);
        Assert.IsFalse(body.Contains("fixture-private", StringComparison.Ordinal));
        Assert.IsFalse(body.Contains("@g.us", StringComparison.Ordinal));
        Assert.IsFalse(body.Contains("@c.us", StringComparison.Ordinal));
    }

    [TestMethod]
    public async Task DisabledDraftRoutesAreAbsentFromOrdinaryOperator()
    {
        await using ScaffoldServerFactory origin = new("Production", Settings(enabled: false));
        await using WebApplicationFactory<Program> app = origin.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            services.AddSingleton<IStartupFilter>(new PeerAddress(IPAddress.Loopback));
        }));
        using HttpClient browser = app.CreateClient();
        browser.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", Key);
        using var response = await browser.GetAsync(Api + "/choices", Token);
        Assert.AreEqual(HttpStatusCode.NotFound, response.StatusCode);
    }

    private static async Task<HttpResponseMessage> Post(HttpClient browser, string path, string json, string operation = "routing-draft")
    {
        using HttpRequestMessage request = new(HttpMethod.Post, Api + path);
        request.Content = new StringContent(json, Encoding.UTF8, "application/json");
        request.Headers.Add("X-Intelliman-Operation", operation);
        return await browser.SendAsync(request, Token);
    }

    internal sealed class DraftStore : IRoutingDraftStore, IRoutingRevisionStore
    {
        private readonly Dictionary<string, RoutingDraftRecord> rows = new();
        internal int Inserts { get; private set; }
        internal int RevisionInserts { get; private set; }
        private readonly Dictionary<string, PreparedRoutingRevision> revisions = new();
        public Task<PreparedRoutingRevision?> ReadRevisionAsync(string revision, CancellationToken token)
            => Task.FromResult<PreparedRoutingRevision?>(revisions.GetValueOrDefault(revision));
        public Task InsertRevisionAsync(PreparedRoutingRevision record, CancellationToken token)
        {
            RevisionInserts++;
            revisions.Add(record.Revision, record);
            return Task.CompletedTask;
        }
        public Task<RoutingDraftRecord?> ReadDraftAsync(string id, CancellationToken token)
            => Task.FromResult<RoutingDraftRecord?>(rows.GetValueOrDefault(id));
        public Task<IReadOnlyList<RoutingDraftRecord>> ListDraftsAsync(CancellationToken token)
            => Task.FromResult<IReadOnlyList<RoutingDraftRecord>>(rows.Values.ToArray());
        public Task InsertDraftAsync(RoutingDraftRecord record, CancellationToken token)
        {
            Inserts++;
            rows.Add(record.DraftId, record);
            return Task.CompletedTask;
        }
    }

    internal sealed class CatalogStore(string alias, string group) : IOnboardingStore
    {
        private AccountBinding Account => new(alias, alias == "north" ? "im-00000000000000000000000000000001" : "im-00000000000000000000000000000002", LinkState.Linked, "fixture-private@c.us");
        public Task<IReadOnlyList<AccountBinding>> AccountsAsync(CancellationToken token)
            => Task.FromResult<IReadOnlyList<AccountBinding>>([Account]);
        public Task<AccountBinding?> AccountAsync(string name, CancellationToken token)
            => Task.FromResult<AccountBinding?>(name == alias ? Account : null);
        public Task<IReadOnlyList<GroupBinding>> GroupsAsync(string name, CancellationToken token)
            => Task.FromResult<IReadOnlyList<GroupBinding>>([new(name, group, alias == "north" ? "101@g.us" : "202@g.us", "fixture-private")]);
        public Task InsertAccountAsync(AccountBinding account, CancellationToken token) => throw new InvalidOperationException("Unexpected account write.");
        public Task UpdateAccountAsync(AccountBinding current, AccountBinding next, CancellationToken token) => throw new InvalidOperationException("Unexpected account write.");
        public Task InsertGroupAsync(GroupBinding binding, CancellationToken token) => throw new InvalidOperationException("Unexpected group write.");
    }
}
