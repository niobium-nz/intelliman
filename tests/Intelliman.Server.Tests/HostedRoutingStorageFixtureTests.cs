using System.Net;
using System.Text;
using System.Text.Json;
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

// This dedicated acceptance lane runs the actual checked Server assemblies
// and Azure Table SDK against the TLS, network-none ephemeral Azurite lab.
// No real account, provider, cloud credentials or queue can be reached.
// The same named alias deliberately belongs to different reader/sender slots
// and different group addresses. Physical Table readback is independent.
[TestClass]
public sealed class HostedRoutingStorageFixtureTests
{
    private const string Host = "test.intelliman.niobium.co.nz";
    private const string Principal = "db73ab01-91df-4260-8879-42cb7b7f3644";
    private const string Api = "/operator/whatsapp/onboarding/api/routing";
    private const string Section = "Intelliman:WhatsAppOnboarding:";
    private const string SenderSlot = "im-00000000000000000000000000000001";
    private const string ReaderSlot = "im-00000000000000000000000000000002";
    private const string TableEndpoint = "https://devstoreaccount1.table.localhost:10445";
    private static readonly string[] SafeNetworkInterfaces = ["lo"];
    private static readonly CancellationToken Token = CancellationToken.None;

    private static Dictionary<string, string?> Settings() => new()
    {
        ["Intelliman:Environment"] = "Test",
        ["Intelliman:Role"] = "Dispatcher",
        ["Intelliman:WhatsAppOnboarding:Enabled"] = "true",
        [Section + "TableEndpoint"] = "https://fixturecatalog.table.core.windows.net",
        [Section + "ClientId"] = "f1ca6422-8978-44fa-9109-dfd8695ea9d0",
        [Section + "OperatorKey"] = "fixture-operator-key-only-0123456789",
        [Section + "RuntimeKey"] = "fixture-wa-runtime-key-only-0123456789",
        [Section + "HostedAccess:Enabled"] = "true",
        [Section + "HostedAccess:Host"] = Host,
        [Section + "HostedAccess:OperatorPrincipals"] = Principal,
        [Section + "RoutingDrafts:Enabled"] = "true",
        [Section + "RoutingDrafts:ReaderCatalogEnabled"] = "true",
        [Section + "RoutingDrafts:PreprocessingEnabled"] = "true",
        [Section + "RoutingDrafts:RewriteProfiles:0:ProfileId"] = "brief",
        [Section + "RoutingDrafts:RewriteProfiles:0:Version"] = "v1"
    };

    private static TableServiceClient Tables(string key)
        => new(new Uri(TableEndpoint), new TableSharedKeyCredential("devstoreaccount1", key),
            new TableClientOptions { Retry = { MaxRetries = 0 } });

    private static WebApplicationFactory<global::Program> App(ScaffoldServerFactory origin,
        AzureOnboardingStore sender, AzureOnboardingStore reader, Runtime runtime)
        => origin.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            services.AddSingleton<IStartupFilter>(new PeerAddress(IPAddress.Parse("192.0.2.1")));
            services.RemoveAll<IOnboardingStore>();
            services.RemoveAll<IOnboardingRuntime>();
            services.RemoveAll<IRoutingDraftStore>();
            services.RemoveAll<IRoutingRevisionStore>();
            services.RemoveAll<IRoutingDraftCatalogReader>();
            services.AddSingleton<IOnboardingStore>(sender);
            services.AddSingleton<IOnboardingRuntime>(runtime);
            services.AddSingleton<IRoutingDraftStore>(sender);
            services.AddSingleton<IRoutingRevisionStore>(sender);
            services.AddSingleton<IRoutingDraftCatalogReader>(
                new RoutingDraftCatalogReader(DeploymentEnvironment.Test, sender, reader, true, [new("brief", "v1")]));
        }));

    private static async Task<string> Exchange(HttpClient client, HttpMethod method, string suffix, string? body = null,
        HttpStatusCode expected = HttpStatusCode.OK)
    {
        using HttpRequestMessage request = new(method, Api + suffix);
        request.Headers.Host = Host;
        request.Headers.Add("X-MS-CLIENT-PRINCIPAL-ID", Principal);
        if (body is not null)
        {
            request.Headers.Add("Origin", "https://" + Host);
            request.Headers.Add("Sec-Fetch-Site", "same-origin");
            request.Headers.Add("X-Intelliman-Operation", "routing-draft");
            request.Content = new StringContent(body, Encoding.UTF8, "application/json");
        }
        using HttpResponseMessage response = await client.SendAsync(request, Token);
        if (expected != response.StatusCode)
            await File.WriteAllTextAsync("/tmp/routing-storage-http", $"{(int)response.StatusCode} expected {(int)expected}", Token);
        Assert.AreEqual(expected, response.StatusCode, suffix);
        return await response.Content.ReadAsStringAsync(Token);
    }

    private static string ReadProperty(string json, string property)
    {
        using var parsed = JsonDocument.Parse(json);
        return parsed.RootElement.GetProperty(property).GetString()!;
    }

    private static void NoPrivateProjection(string value)
    {
        foreach (string privateValue in new[] { "@g.us", "@c.us", SenderSlot, ReaderSlot, "fixture-sender", "fixture-reader" })
            Assert.IsFalse(value.Contains(privateValue, StringComparison.Ordinal), "Private projection exposed.");
    }

    private static async Task<int> Count(TableClient table)
    {
        int count = 0;
        await foreach (var row in table.QueryAsync<TableEntity>(cancellationToken: Token)) count++;
        return count;
    }

    // Export only selected string columns of the six point-read fictional
    // rows, not credentials, arbitrary table contents or emulator metadata.
    private static async Task<object> HandoffRow(TableClient table, string role, string partition,
        string key, params string[] columns)
    {
        TableEntity row = (await table.GetEntityAsync<TableEntity>(partition, key, cancellationToken: Token)).Value;
        Assert.AreEqual(partition, row.PartitionKey);
        Assert.AreEqual(key, row.RowKey);
        Dictionary<string, string> values = new()
        {
            ["PartitionKey"] = row.PartitionKey,
            ["RowKey"] = row.RowKey
        };
        foreach (string column in columns)
            values.Add(column, row.GetString(column) ?? throw new InvalidOperationException("Missing fictional fixture column."));
        return new { role, values };
    }

    private static Task Stage(string stage) => File.WriteAllTextAsync("/tmp/routing-storage-stage", stage, Token);

    [TestMethod]
    public async Task ActualHostedRoutingAndPersistentRoleBoundTableReadback()
    {
        if (Environment.GetEnvironmentVariable("INTELLIMAN_ROUTING_STORAGE_FIXTURE") != "1")
        {
            Console.WriteLine("Dedicated network-none Azurite routing acceptance is required by check_page_album.sh; no backend proof in this ordinary invocation.");
            return;
        }
        await Stage("isolation");
        CollectionAssert.AreEqual(SafeNetworkInterfaces, Directory.GetDirectories("/sys/class/net")
            .Select(Path.GetFileName).OrderBy(x => x, StringComparer.Ordinal).ToArray());
        Assert.IsFalse(Environment.GetEnvironmentVariables().Keys.Cast<string>()
            .Any(x => x.StartsWith("AZURE_", StringComparison.Ordinal) || x.StartsWith("ARM_", StringComparison.Ordinal)
                || x.EndsWith("API_KEY", StringComparison.OrdinalIgnoreCase)));
        await Stage("table-create");
        string key = await File.ReadAllTextAsync("/run/azurite-key", Token);
        var lab = Tables(key);
        TableClient senderTable = lab.GetTableClient("WhatsAppSenderOnboarding");
        TableClient readerTable = lab.GetTableClient("WhatsAppReaderOnboarding");
        // Fresh tables only; this is the disposable emulator, not deployed Table Storage.
        await senderTable.CreateAsync(Token);
        await readerTable.CreateAsync(Token);
        await Stage("role-seed");
        var sender = new AzureOnboardingStore(senderTable, "Test-Sender");
        var reader = new AzureOnboardingStore(readerTable, "Test-Reader");
        await sender.InsertAccountAsync(new("shared", SenderSlot, LinkState.Linked, "fixture-sender@c.us"), Token);
        await reader.InsertAccountAsync(new("shared", ReaderSlot, LinkState.Linked, "fixture-reader@c.us"), Token);
        await sender.InsertGroupAsync(new("shared", "same", "100@g.us", "Fictional destination"), Token);
        await reader.InsertGroupAsync(new("shared", "same", "200@g.us", "Fictional source"), Token);

        var draft = new RoutingDraftRequest("shared", new("LurkApiPublic"),
            [new(SourceKind.FacebookPage, "page-news", PageId: "123", WatchStartUtc: "2026-12-25T00:00:00Z", IntervalSeconds: 720),
             new(SourceKind.WhatsApp, "inbox", AccountAlias: "shared", GroupAlias: "same")],
            [new("news-relay", SourceKind.FacebookPage, "page-news", "Destination", [new("shared", "same")]),
             new("inbox-relay", SourceKind.WhatsApp, "inbox", "Queue", [new("shared", "same")], "brief", "v1")]);
        string json = RoutingDraftWire.Json(draft);
        string saved, prepared, draftId, revision;
        Runtime runtime = new();
        await Stage("hosted-mapped-endpoints");
        await using (ScaffoldServerFactory origin = new("Production", Settings()))
        await using (var app = App(origin, sender, reader, runtime))
        using (HttpClient client = app.CreateClient(new WebApplicationFactoryClientOptions { BaseAddress = new Uri("https://" + Host) }))
        {
            await Stage("reader-groups");
            Assert.AreEqual("[\"same\"]", await Exchange(client, HttpMethod.Get, "/readers/shared/groups"));
            await Stage("unknown-reader");
            await Exchange(client, HttpMethod.Get, "/readers/unknown/groups", expected: HttpStatusCode.Conflict);
            await Stage("preview");
            string preview = await Exchange(client, HttpMethod.Post, "/preview", json);
            await Stage("preview-bytes");
            Assert.AreEqual(json, preview);
            NoPrivateProjection(preview);
            await Stage("preview-readback");
            Assert.AreEqual(2, await Count(senderTable));
            await Stage("save");
            saved = await Exchange(client, HttpMethod.Post, "/drafts", json);
            await Stage("save-receipt");
            draftId = ReadProperty(saved, "draftId");
            await Stage("duplicate-save");
            Assert.AreEqual(saved, await Exchange(client, HttpMethod.Post, "/drafts", json));
            NoPrivateProjection(saved);
            await Stage("prepare");
            prepared = await Exchange(client, HttpMethod.Post, $"/drafts/{draftId}/prepare", "{}");
            await Stage("prepare-receipt");
            revision = ReadProperty(prepared, "revision");
            Assert.AreEqual("Prepared", ReadProperty(prepared, "state"));
            NoPrivateProjection(prepared);
        }

        // Fresh SDK client and fresh hosted application, not the prior
        // application's caches or test store. Confirm exact immutable bytes.
        await Stage("independent-table-read");
        var freshLab = Tables(key);
        var freshSenderTable = freshLab.GetTableClient("WhatsAppSenderOnboarding");
        var freshReaderTable = freshLab.GetTableClient("WhatsAppReaderOnboarding");
        TableEntity raw = (await freshSenderTable.GetEntityAsync<TableEntity>(
            "Test-Sender-prepared-routing-revisions", revision, cancellationToken: Token)).Value;
        Assert.AreEqual("Prepared", raw.GetString("State"));
        Assert.AreEqual("Test", raw.GetString("Environment"));
        Assert.AreEqual(draftId, raw.GetString("DraftId"));
        var persisted = PreparedRoutingWire.Parse(raw.GetString("PayloadJson")!);
        Assert.AreEqual(revision, PreparedRoutingWire.Id(DeploymentEnvironment.Test, draftId, persisted));
        Assert.AreEqual(SenderSlot, persisted.Sender.Slot);
        Assert.AreEqual(ReaderSlot, persisted.Readers.Single().Slot);
        Assert.AreEqual("100@g.us", persisted.SenderGroups["same"]);
        Assert.AreEqual("200@g.us", persisted.WorkerSettings["Watchers:WhatsApp:Sources:inbox:GroupId"]);
        Assert.AreEqual("720", persisted.WorkerSettings["Watchers:FacebookPage:Sources:page-news:IntervalSeconds"]);
        Assert.AreEqual("preprocesspostcommand", persisted.WorkerSettings["Routes:WhatsApp:inbox-relay:NextHop:Queue"]);
        Assert.IsFalse(raw.GetString("PayloadJson")!.Contains("@c.us", StringComparison.Ordinal));
        Assert.IsNull(await new AzureOnboardingStore(freshSenderTable, "Prod-Sender").ReadRevisionAsync(revision, Token));

        await Stage("reopened-host");
        var reopenedSender = new AzureOnboardingStore(freshSenderTable, "Test-Sender");
        var reopenedReader = new AzureOnboardingStore(freshReaderTable, "Test-Reader");
        await using (ScaffoldServerFactory origin = new("Production", Settings()))
        await using (var app = App(origin, reopenedSender, reopenedReader, runtime))
        using (HttpClient client = app.CreateClient(new WebApplicationFactoryClientOptions { BaseAddress = new Uri("https://" + Host) }))
        {
            Assert.AreEqual(saved, await Exchange(client, HttpMethod.Get, $"/drafts/{draftId}"));
            Assert.AreEqual(prepared, await Exchange(client, HttpMethod.Get, $"/revisions/{revision}"));
            Assert.AreEqual(prepared, await Exchange(client, HttpMethod.Post, $"/drafts/{draftId}/prepare", "{}"));
        }
        await Stage("final-readback");
        TableEntity reread = (await freshSenderTable.GetEntityAsync<TableEntity>(
            "Test-Sender-prepared-routing-revisions", revision, cancellationToken: Token)).Value;
        Assert.AreEqual(raw.ETag, reread.ETag);
        Assert.AreEqual(raw.GetString("PayloadJson"), reread.GetString("PayloadJson"));
        Assert.AreEqual(4, await Count(freshSenderTable));
        Assert.AreEqual(2, await Count(freshReaderTable));
        Assert.AreEqual(0, runtime.NewStarts + runtime.ExistingStarts + runtime.PauseRequests + runtime.SlowGroupReads);
        Assert.IsEmpty(runtime.Accounts);
        // These point reads are from the real SDK/emulator after the hosted
        // endpoints and idempotent reopen. The isolated host feeds this exact
        // fixture wire data to the real deployment verifier/planner.
        await Stage("planner-handoff");
        object[] rows =
        [
            await HandoffRow(freshSenderTable, "Sender", "Test-Sender-prepared-routing-revisions",
                revision, "Environment", "State", "CreatedUtc", "DraftId", "PayloadJson"),
            await HandoffRow(freshSenderTable, "Sender", "Test-Sender-routing-drafts",
                draftId, "Environment", "State", "CreatedUtc", "DraftJson"),
            await HandoffRow(freshSenderTable, "Sender", "Test-Sender-accounts",
                "shared", "LinkState", "RuntimeSlot", "VerifiedAccountId"),
            await HandoffRow(freshReaderTable, "Reader", "Test-Reader-accounts",
                "shared", "LinkState", "RuntimeSlot", "VerifiedAccountId"),
            await HandoffRow(freshReaderTable, "Reader", "Test-Reader-groups-shared", "same", "GroupAddress"),
            await HandoffRow(freshSenderTable, "Sender", "Test-Sender-groups-shared", "same", "GroupAddress")
        ];
        string handoff = JsonSerializer.Serialize(new { revision, rows });
        Assert.IsTrue(Encoding.UTF8.GetByteCount(handoff) <= 16384);
        Assert.IsFalse(handoff.Contains('\n') || handoff.Contains('\r'));
        await File.WriteAllTextAsync("/tmp/routing-storage-handoff", handoff + "\n", Token);
        await File.WriteAllTextAsync("/tmp/routing-storage-result",
            "PASS hosted routing Table SDK: two roles, Page and WhatsApp, direct and queue, one immutable draft/revision, independent reopen, zero runtime operations.\n", Token);
    }
}
