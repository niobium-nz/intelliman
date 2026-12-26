using System.Net;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Azure.Core;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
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
public sealed class AzureOnboardingStoreTests
{
    private const string Host = "fixtures.invalid";
    private const string Table = "WhatsAppSenderOnboarding";
    private const string Slot = "im-0000000000000000000000000000000a";
    private const string Tag = "W/\"datetime'2026-12-23T00%3A00%3A00.0000000Z'\"";
    private const string Key = "synthetic-operator-key-knows-no-real-account";
    private static readonly CancellationToken Token = CancellationToken.None;

    [TestMethod]
    public void HostingUsesTwoPhysicallySeparateRoleCatalogs()
    {
        Assert.AreEqual("WhatsAppReaderOnboarding", OnboardingEndpoint.CatalogTable(true));
        Assert.AreEqual("WhatsAppSenderOnboarding", OnboardingEndpoint.CatalogTable(false));
    }

    [TestMethod]
    public async Task HostedReadUsesOnlyTheSelectedPartitionAndDoesNotWakeAnyAccount()
    {
        using var scripts = new TableWire([
            Query("Test-Sender-accounts", () => Page(AccountRow("Test-Sender-accounts", "north", "Pending")))
        ]);
        using HttpClient offline = new(scripts);
        var runtime = new Runtime();
        await using ScaffoldServerFactory origin = new("Production", new Dictionary<string, string?>
        {
            ["Intelliman:Environment"] = "Test", ["Intelliman:Role"] = "Dispatcher",
            ["Intelliman:WhatsAppOnboarding:Enabled"] = "true",
            ["Intelliman:WhatsAppOnboarding:TableEndpoint"] = "https://onboardingtest.table.core.windows.net",
            ["Intelliman:WhatsAppOnboarding:ClientId"] = "f1ca6422-8978-44fa-9109-dfd8695ea9d0",
            ["Intelliman:WhatsAppOnboarding:OperatorKey"] = Key,
            ["Intelliman:WhatsAppOnboarding:RuntimeKey"] = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32))
        });
        await using WebApplicationFactory<Program> app = origin.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            services.AddSingleton<IStartupFilter>(new PeerAddress(IPAddress.Loopback));
            services.RemoveAll<IOnboardingStore>();
            services.RemoveAll<IOnboardingRuntime>();
            services.AddSingleton<IOnboardingStore>(Store(offline, "Test-Sender"));
            services.AddSingleton<IOnboardingRuntime>(runtime);
        }));
        using HttpClient browser = app.CreateClient();
        browser.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", Key);
        string body = await browser.GetStringAsync("/operator/whatsapp/onboarding/api/accounts", Token);
        using JsonDocument json = JsonDocument.Parse(body);
        Assert.AreEqual("TEST", json.RootElement.GetProperty("environment").GetString());
        Assert.AreEqual("Sender", json.RootElement.GetProperty("role").GetString());
        Assert.AreEqual("north", json.RootElement.GetProperty("accounts")[0].GetProperty("alias").GetString());
        Assert.AreEqual("Pending", json.RootElement.GetProperty("accounts")[0].GetProperty("status").GetString());
        Assert.IsFalse(body.Contains(Slot, StringComparison.Ordinal));
        Assert.AreEqual(0, runtime.NewStarts);
        scripts.Complete();
    }

    [TestMethod]
    public async Task AliasAndRawValuesRoundTripThroughTheSdkWithoutMixingEnvironmentRoleOrAccountPartitions()
    {
        Dictionary<string, JsonElement>? linked = null;
        Dictionary<string, JsonElement>? group = null;
        string PendingRow() => AccountRow("Test-Sender-accounts", "north", "Pending");
        using var scripts = new TableWire([
            Add("Test-Sender-accounts", "north", body =>
            {
                Assert.AreEqual(Slot, body["RuntimeSlot"].GetString());
                Assert.AreEqual("Pending", body["LinkState"].GetString());
            }),
            Entity("Test-Sender-accounts", "north", PendingRow),
            Replace("Test-Sender-accounts", "north", body => linked = body, HttpStatusCode.NoContent),
            Entity("Test-Sender-accounts", "north", () => JsonSerializer.Serialize(linked)),
            Add("Test-Sender-groups-north", "sales", body => group = body),
            Query("Test-Sender-groups-north", () => Page(JsonSerializer.Serialize(group))),
            Query("Test-Sender-groups-south", () => Page()),
            Query("Test-Reader-accounts", () => Page(AccountRow("Test-Reader-accounts", "north", "Cancelled"))),
            Query("Prod-Sender-accounts", () => Page()),
            Query("Prod-Reader-groups-north", () => Page())
        ]);
        using HttpClient offline = new(scripts);
        AzureOnboardingStore sender = Store(offline, "Test-Sender");
        AccountBinding pending = new("north", Slot, LinkState.Pending, null);
        AccountBinding selected = pending with { State = LinkState.Linked, Identity = "123@c.us" };
        GroupBinding sales = new("north", "sales", "987@g.us", "Sales group");

        await sender.InsertAccountAsync(pending, Token);
        await sender.UpdateAccountAsync(pending, selected, Token);
        Assert.AreEqual(selected, await sender.AccountAsync("north", Token));
        await sender.InsertGroupAsync(sales, Token);
        Assert.AreEqual(sales, (await sender.GroupsAsync("north", Token)).Single());
        Assert.HasCount(0, await sender.GroupsAsync("south", Token));
        Assert.AreEqual(LinkState.Cancelled, (await Store(offline, "Test-Reader").AccountsAsync(Token)).Single().State);
        Assert.HasCount(0, await Store(offline, "Prod-Sender").AccountsAsync(Token));
        Assert.HasCount(0, await Store(offline, "Prod-Reader").GroupsAsync("north", Token));
        scripts.Complete();
    }

    [TestMethod]
    public async Task DuplicateWritesAndBothKindsOfStaleReadsNeverReplaceADifferentRow()
    {
        string PendingRow() => AccountRow("Test-Sender-accounts", "north", "Pending");
        using var scripts = new TableWire([
            Add("Test-Sender-accounts", "north", _ => { }, HttpStatusCode.Conflict),
            Add("Test-Sender-groups-north", "sales", _ => { }, HttpStatusCode.Conflict),
            Entity("Test-Sender-accounts", "north", PendingRow),
            Entity("Test-Sender-accounts", "north", PendingRow),
            Replace("Test-Sender-accounts", "north", _ => { }, HttpStatusCode.PreconditionFailed),
            Entity("Test-Sender-accounts", "north", PendingRow)
        ]);
        using HttpClient offline = new(scripts);
        AzureOnboardingStore sender = Store(offline, "Test-Sender");
        AccountBinding pending = new("north", Slot, LinkState.Pending, null);
        AccountBinding next = pending with { State = LinkState.Cancelled };

        await Problem(OnboardingProblem.Conflict, () => sender.InsertAccountAsync(pending, Token));
        await Problem(OnboardingProblem.Conflict, () => sender.InsertGroupAsync(new("north", "sales", "987@g.us", "Sales"), Token));
        await Problem(OnboardingProblem.Conflict, () => sender.UpdateAccountAsync(pending, next with { Alias = "south" }, Token));
        await Problem(OnboardingProblem.Conflict, () => sender.UpdateAccountAsync(pending, next, Token));
        await Problem(OnboardingProblem.Conflict,
            () => sender.UpdateAccountAsync(pending with { Slot = Slot[..^1] + "b" }, next, Token));
        scripts.Complete();
    }

    [TestMethod]
    public async Task MissingRowsAreDifferentFromMalformedWrongPartitionAndUnavailableProviderData()
    {
        using var scripts = new TableWire([
            Entity("Test-Sender-accounts", "north", () => Error("ResourceNotFound"), HttpStatusCode.NotFound),
            Entity("Test-Sender-accounts", "north", () => Error("FixtureDenied"), HttpStatusCode.Forbidden),
            Entity("Test-Sender-accounts", "north", () => AccountRow("Test-Sender-accounts", "north", "999")),
            Entity("Test-Sender-accounts", "north", () => AccountRow("Test-Sender-accounts", "north", "Linked")),
            Query("Test-Sender-accounts", () => Page(AccountRow("Prod-Sender-accounts", "north", "Pending"))),
            Query("Test-Sender-groups-north", () => Page(JsonSerializer.Serialize(new
            {
                PartitionKey = "Test-Sender-groups-north", RowKey = "sales", GroupAddress = "987@g.us"
            })))
        ]);
        using HttpClient offline = new(scripts);
        AzureOnboardingStore sender = Store(offline, "Test-Sender");

        Assert.IsNull(await sender.AccountAsync("north", Token));
        await Problem(OnboardingProblem.Unavailable, () => sender.AccountAsync("north", Token));
        await Problem(OnboardingProblem.Unavailable, () => sender.AccountAsync("north", Token));
        await Problem(OnboardingProblem.Unavailable, () => sender.AccountAsync("north", Token));
        await Problem(OnboardingProblem.Unavailable, () => sender.AccountsAsync(Token));
        await Problem(OnboardingProblem.Unavailable, () => sender.GroupsAsync("north", Token));
        scripts.Complete();
    }

    [TestMethod]
    public async Task RoutingDraftRoundTripUsesOneSenderPartitionAndImmutableInsertOnly()
    {
        const string partition = "Test-Sender-routing-drafts";
        var draft = new RoutingDraftRequest("north", new("LurkApiPublic"),
            [new(SourceKind.FacebookPage, "news", PageId: "123", WatchStartUtc: "2026-12-25T00:00:00Z")],
            [new("route", SourceKind.FacebookPage, "news", "Destination", [new("north", "sales")])]);
        string id = RoutingDraftWire.Id(DeploymentEnvironment.Test, draft);
        var created = new DateTimeOffset(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);
        var item = new RoutingDraftRecord(id, DeploymentEnvironment.Test, created, draft);
        Dictionary<string, JsonElement>? saved = null;
        string Row() => JsonSerializer.Serialize(saved);
        using var scripts = new TableWire([
            Add(partition, id, body =>
            {
                saved = body;
                Assert.AreEqual("Draft", body["State"].GetString());
                Assert.AreEqual("Test", body["Environment"].GetString());
                Assert.AreEqual(RoutingDraftWire.Created(created), body["CreatedUtc"].GetString());
                Assert.AreEqual(RoutingDraftWire.Json(draft), body["DraftJson"].GetString());
                Assert.HasCount(6, body);
            }),
            Entity(partition, id, Row),
            Query(partition, () => Page(Row())),
            Add(partition, id, _ => { }, HttpStatusCode.Conflict),
            Entity("Prod-Sender-routing-drafts", id, () => Error("ResourceNotFound"), HttpStatusCode.NotFound),
            Query(partition, () => Page(JsonSerializer.Serialize(new
            {
                PartitionKey = partition, RowKey = id, State = "Draft", Environment = "Prod",
                CreatedUtc = RoutingDraftWire.Created(created), DraftJson = RoutingDraftWire.Json(draft)
            })))
        ]);
        using HttpClient offline = new(scripts);
        IRoutingDraftStore sender = Store(offline, "Test-Sender");
        await sender.InsertDraftAsync(item, Token);
        var read = await sender.ReadDraftAsync(id, Token);
        Assert.IsNotNull(read);
        Assert.AreEqual(id, read.DraftId);
        Assert.AreEqual(created, read.CreatedUtc);
        Assert.AreEqual(RoutingDraftWire.Json(draft), RoutingDraftWire.Json(read.Draft));
        Assert.AreEqual(id, (await sender.ListDraftsAsync(Token)).Single().DraftId);
        await Problem(OnboardingProblem.Conflict, () => sender.InsertDraftAsync(item, Token));
        Assert.IsNull(await Store(offline, "Prod-Sender").ReadDraftAsync(id, Token));
        await Problem(OnboardingProblem.Invalid, () => Store(offline, "Test-Reader").ReadDraftAsync(id, Token));
        await Problem(OnboardingProblem.Invalid, () => Store(offline, "Prod-Sender").InsertDraftAsync(item, Token));
        await Problem(OnboardingProblem.Unavailable, () => sender.ListDraftsAsync(Token));
        scripts.Complete();
    }

    [TestMethod]
    public async Task PreparedRevisionUsesPrivateSenderPartitionAndChecksDigestBeforeReopening()
    {
        const string partition = "Test-Sender-prepared-routing-revisions";
        string draftId = "draft-" + new string('a', 64);
        var payload = new PreparedRoutingPayload(new("north", Slot, new string('b', 64)), [],
            new(StringComparer.Ordinal) { ["sales"] = "987@g.us" },
            new(StringComparer.Ordinal) { ["Routes:FacebookPage:news-relay:SourceId"] = "news" });
        string id = PreparedRoutingWire.Id(DeploymentEnvironment.Test, draftId, payload);
        Assert.AreEqual("r-988cd1147900c172a2606012286da7220ce39ac09f904599892ea74fe4452d3c", id);
        var created = new DateTimeOffset(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);
        var revision = new PreparedRoutingRevision(id, draftId, DeploymentEnvironment.Test, created, payload);
        Dictionary<string, JsonElement>? saved = null;
        string Row() => JsonSerializer.Serialize(saved);
        using var scripts = new TableWire([
            Add(partition, id, body =>
            {
                saved = body;
                Assert.AreEqual("Prepared", body["State"].GetString());
                Assert.AreEqual("Test", body["Environment"].GetString());
                Assert.AreEqual(draftId, body["DraftId"].GetString());
                Assert.AreEqual(PreparedRoutingWire.Json(payload), body["PayloadJson"].GetString());
                Assert.HasCount(7, body);
            }),
            Entity(partition, id, Row),
            Add(partition, id, _ => { }, HttpStatusCode.Conflict),
            Entity("Prod-Sender-prepared-routing-revisions", id, () => Error("ResourceNotFound"), HttpStatusCode.NotFound),
            Entity(partition, id, () => Row().Replace("987@g.us", "988@g.us", StringComparison.Ordinal))
        ]);
        using HttpClient offline = new(scripts);
        IRoutingRevisionStore sender = Store(offline, "Test-Sender");
        await sender.InsertRevisionAsync(revision, Token);
        var read = await sender.ReadRevisionAsync(id, Token);
        Assert.IsNotNull(read);
        Assert.AreEqual(id, read.Revision);
        Assert.AreEqual(PreparedRoutingWire.Json(payload), PreparedRoutingWire.Json(read.Payload));
        await Problem(OnboardingProblem.Conflict, () => sender.InsertRevisionAsync(revision, Token));
        Assert.IsNull(await Store(offline, "Prod-Sender").ReadRevisionAsync(id, Token));
        await Problem(OnboardingProblem.Invalid, () => Store(offline, "Test-Reader").ReadRevisionAsync(id, Token));
        await Problem(OnboardingProblem.Invalid, () => Store(offline, "Prod-Sender").InsertRevisionAsync(revision, Token));
        await Problem(OnboardingProblem.Unavailable, () => sender.ReadRevisionAsync(id, Token));
        scripts.Complete();
    }

    private static async Task Problem(OnboardingProblem expected, Func<Task> run)
    {
        var error = await Assert.ThrowsAsync<OnboardingException>(run);
        Assert.AreEqual(expected, error.Problem);
        Assert.IsFalse(error.Message.Contains("FixtureDenied", StringComparison.Ordinal));
    }

    private static AzureOnboardingStore Store(HttpClient transport, string scope)
    {
        var options = new TableClientOptions { Transport = new HttpClientTransport(transport) };
        options.Retry.MaxRetries = 0;
        return new AzureOnboardingStore(new TableClient(new Uri("https://" + Host), Table,
            new FixtureToken(), options), scope);
    }

    private sealed class FixtureToken : TokenCredential
    {
        public override AccessToken GetToken(TokenRequestContext requestContext, CancellationToken cancellationToken)
            => new("fixture-only", DateTimeOffset.UtcNow.AddHours(1));

        public override ValueTask<AccessToken> GetTokenAsync(TokenRequestContext requestContext,
            CancellationToken cancellationToken) => ValueTask.FromResult(GetToken(requestContext, cancellationToken));
    }

    private static string Page(params string[] rows) => "{\"value\":[" + string.Join(',', rows) + "]}";
    private static string AccountRow(string partition, string row, string state) => JsonSerializer.Serialize(
        new Dictionary<string, string>
        {
            ["PartitionKey"] = partition, ["RowKey"] = row, ["odata.etag"] = Tag,
            ["RuntimeSlot"] = Slot, ["LinkState"] = state
        });

    private static string Error(string code) =>
        JsonSerializer.Serialize(new { error = new { code, message = "Fixture-only storage error" } });

    private static Step Query(string partition, Func<string> result) =>
        new("GET", partition, null, HttpStatusCode.OK, result);

    private static Step Entity(string partition, string row, Func<string> result, HttpStatusCode status = HttpStatusCode.OK) =>
        new("GET", partition, row, status, result);

    private static Step Add(string partition, string row, Action<Dictionary<string, JsonElement>> capture,
        HttpStatusCode status = HttpStatusCode.NoContent) =>
        new("POST", partition, row, status, () => status == HttpStatusCode.Conflict ? Error("EntityAlreadyExists") : "", capture);

    private static Step Replace(string partition, string row, Action<Dictionary<string, JsonElement>> capture, HttpStatusCode status) =>
        new("PUT", partition, row, status, () => status == HttpStatusCode.PreconditionFailed
            ? Error("UpdateConditionNotSatisfied") : "", capture);

    private sealed record Step(string Method, string Partition, string? Row, HttpStatusCode Status,
        Func<string> Result, Action<Dictionary<string, JsonElement>>? Capture = null);

    // This handler is the Azure SDK's entire transport; there is no fallback or real network path.
    private sealed class TableWire(IEnumerable<Step> steps) : HttpMessageHandler
    {
        private readonly Queue<Step> remaining = new(steps);

        public void Complete() => Assert.HasCount(0, remaining);

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Assert.IsTrue(remaining.TryDequeue(out Step? next), "Unexpected Azure SDK request.");
            Assert.IsNotNull(next);
            Uri url = request.RequestUri!;
            Assert.AreEqual(Host, url.Host);
            Assert.AreEqual("https", url.Scheme);
            Assert.AreEqual(next.Method, request.Method.Method);
            string path = Uri.UnescapeDataString(url.AbsolutePath);
            StringAssert.StartsWith(path, "/" + Table);
            if (next.Row is null)
            {
                StringAssert.Contains(Uri.UnescapeDataString(url.Query.Replace('+', ' ')),
                    "$filter=PartitionKey eq '" + next.Partition + "'");
            }
            else if (next.Method != "POST")
            {
                StringAssert.Contains(path, "PartitionKey='" + next.Partition + "'");
                StringAssert.Contains(path, "RowKey='" + next.Row + "'");
            }

            if (next.Method == "PUT")
            {
                Assert.AreEqual(Tag, request.Headers.GetValues("If-Match").Single());
            }

            if (next.Capture is not null)
            {
                Assert.IsNotNull(request.Content);
                var row = JsonSerializer.Deserialize<Dictionary<string, JsonElement>>(
                    await request.Content.ReadAsStringAsync(token));
                Assert.IsNotNull(row);
                Assert.AreEqual(next.Partition, row["PartitionKey"].GetString());
                Assert.AreEqual(next.Row, row["RowKey"].GetString());
                next.Capture(row);
            }

            var response = new HttpResponseMessage(next.Status);
            response.Headers.TryAddWithoutValidation("ETag", Tag);
            if (next.Status != HttpStatusCode.NoContent)
            {
                response.Content = new StringContent(next.Result(), Encoding.UTF8, "application/json");
            }

            return response;
        }
    }
}
