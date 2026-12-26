using System.Collections.Concurrent;
using System.Diagnostics;
using System.Net;
using System.Text;
using System.Text.Json;
using Intelliman.Contracts.Configuration;
using Intelliman.Server.Onboarding;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Hosting.Server;
using Microsoft.AspNetCore.Hosting.Server.Features;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Microsoft.Extensions.Logging;
using Runtime = Intelliman.Server.Tests.WhatsAppOnboardingTests.Runtime;
using Store = Intelliman.Server.Tests.WhatsAppOnboardingTests.Store;
using CatalogStore = Intelliman.Server.Tests.RoutingDraftEndpointTests.CatalogStore;
using DraftStore = Intelliman.Server.Tests.RoutingDraftEndpointTests.DraftStore;

namespace Intelliman.Server.Tests;

// Real application, mapped hosted HTTP endpoints, actual assets, coordinator
// and routing services. Only the account/provider and persistence edges are
// fictional. The dedicated hosted CI lane also runs Chrome through a fixture
// platform (no real Entra principal, WAHA or Azure storage is used).
[TestClass]
public sealed class HostedOnboardingIntegrationTests
{
    private const string Page = "/operator/whatsapp/onboarding";
    private const string Api = Page + "/api";
    private const string North = "im-11111111111111111111111111111111";
    private const string Other = "im-22222222222222222222222222222222";
    private const string Section = "Intelliman:WhatsAppOnboarding:";
    private static readonly CancellationToken Token = CancellationToken.None;
    private static readonly byte[] SyntheticQr = Convert.FromBase64String(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC");

    private sealed class Fixture(DeploymentEnvironment environment)
    {
        internal DeploymentEnvironment Environment { get; } = environment;
        internal string Label => Environment.ToString().ToUpperInvariant();
        internal string Host => $"fixture-{Environment.ToString().ToLowerInvariant()}.example.invalid";
        internal string Principal => Environment == DeploymentEnvironment.Test
            ? "11111111-1111-4111-8111-111111111111" : "22222222-2222-4222-8222-222222222222";
        internal string ClientId => Environment == DeploymentEnvironment.Test
            ? "33333333-3333-4333-8333-333333333333" : "44444444-4444-4444-8444-444444444444";
        internal string TableEndpoint => $"https://fixtureonboarding{Environment.ToString().ToLowerInvariant()}.table.core.windows.net";
        internal readonly Store Store = new();
        internal readonly Runtime Runtime = new() { QrBytes = SyntheticQr };
        internal readonly DraftStore Drafts = new();
        internal readonly ConcurrentQueue<string> Calls = new();

        internal async Task Seed()
        {
            await Store.InsertAccountAsync(new("north", North, LinkState.Linked, "fixture-north"), Token);
            await Store.InsertAccountAsync(new("other", Other, LinkState.Linked, "fixture-other"), Token);
            await Store.InsertGroupAsync(new("north", "news", "123456789@g.us", "Example group"), Token);
            Runtime.Accounts[North] = new(RuntimeState.Working, "fixture-north");
            Runtime.Accounts[Other] = new(RuntimeState.Stopped, "fixture-other");
            Runtime.Groups[North] = [new("123456789@g.us", "Example group", 3, null)];
        }
    }

    private static Dictionary<string, string?> Settings(Fixture fixture) => new()
    {
        ["Intelliman:Environment"] = fixture.Environment.ToString(), ["Intelliman:Role"] = "Dispatcher",
        ["Intelliman:WhatsAppOnboarding:Enabled"] = "true",
        [Section + "TableEndpoint"] = fixture.TableEndpoint,
        [Section + "ClientId"] = fixture.ClientId,
        [Section + "OperatorKey"] = "fixture-operator-key-only-0123456789",
        [Section + "RuntimeKey"] = "fixture-wa-runtime-key-only-0123456789",
        [Section + "HostedAccess:Enabled"] = "true",
        [Section + "HostedAccess:Host"] = fixture.Host,
        [Section + "HostedAccess:OperatorPrincipals"] = fixture.Principal,
        [Section + "LegacyLinksJson"] =
            """{"historical":{"VerifiedAtUtc":"2026-12-22T00:00:00.0000000+00:00","GroupAliases":["Original-News"]}}""",
        [Section + "RoutingDrafts:Enabled"] = "true",
        [Section + "RoutingDrafts:ReaderCatalogEnabled"] = "true",
        [Section + "RoutingDrafts:PreprocessingEnabled"] = "true",
        [Section + "RoutingDrafts:RewriteProfiles:0:ProfileId"] = "brief",
        [Section + "RoutingDrafts:RewriteProfiles:0:Version"] = "v1"
    };

    private static WebApplicationFactory<global::Program> Application(ScaffoldServerFactory origin, Fixture fixture)
        => origin.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            services.AddSingleton<IStartupFilter>(new PeerAddress(IPAddress.Parse("192.0.2.1")));
            services.RemoveAll<IOnboardingStore>();
            services.RemoveAll<IOnboardingRuntime>();
            services.RemoveAll<IRoutingDraftStore>();
            services.RemoveAll<IRoutingRevisionStore>();
            services.RemoveAll<IRoutingDraftCatalogReader>();
            services.AddSingleton<IOnboardingStore>(fixture.Store);
            services.AddSingleton<IOnboardingRuntime>(fixture.Runtime);
            services.AddSingleton<IRoutingDraftStore>(fixture.Drafts);
            services.AddSingleton<IRoutingRevisionStore>(fixture.Drafts);
            services.AddSingleton<IRoutingDraftCatalogReader>(sp => new RoutingDraftCatalogReader(
                fixture.Environment, sp.GetRequiredService<IOnboardingStore>(),
                new CatalogStore("reader-a", "source-news"), true, [new("brief", "v1")]));
        }));

    private static HttpRequestMessage Hosted(Fixture fixture, HttpMethod method, string path, string? body = null, string? operation = null)
    {
        var request = new HttpRequestMessage(method, path);
        request.Headers.Host = fixture.Host;
        request.Headers.Add("X-MS-CLIENT-PRINCIPAL-ID", fixture.Principal);
        if (body is not null)
        {
            request.Headers.Add("Origin", "https://" + fixture.Host);
            request.Headers.Add("Sec-Fetch-Site", "same-origin");
            request.Headers.Add("X-Intelliman-Operation", operation ?? "onboarding");
            request.Content = new StringContent(body, Encoding.UTF8, "application/json");
        }
        return request;
    }

    private static async Task<JsonDocument> Json(HttpClient client, Fixture fixture, HttpMethod method, string path,
        string? body = null, HttpStatusCode expected = HttpStatusCode.OK)
    {
        using HttpRequestMessage request = Hosted(fixture, method, path, body);
        using HttpResponseMessage response = await client.SendAsync(request, Token);
        Assert.AreEqual(expected, response.StatusCode, path);
        return JsonDocument.Parse(await response.Content.ReadAsStringAsync(Token));
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test)]
    [DataRow(DeploymentEnvironment.Prod)]
    [DoNotParallelize]
    public async Task ActualHostedEndpointsReconcileNamedPauseAndExposeOnlySupportedLegacyControls(DeploymentEnvironment environment)
    {
        Fixture fixture = new(environment);
        await fixture.Seed();
        await using ScaffoldServerFactory origin = new("Production", Settings(fixture));
        await using WebApplicationFactory<global::Program> app = Application(origin, fixture);
        using HttpClient client = app.CreateClient(new WebApplicationFactoryClientOptions { BaseAddress = new Uri("https://" + fixture.Host) });

        // Crossed fictional hostname, verified principal and origin must refuse in both
        // configured deployments before the account/provider can receive an operation.
        var other = new Fixture(environment == DeploymentEnvironment.Test ? DeploymentEnvironment.Prod : DeploymentEnvironment.Test);
        using (var foreignHost = Hosted(fixture, HttpMethod.Post, Api + "/accounts", """{"alias":"denied-host"}"""))
        {
            foreignHost.Headers.Host = other.Host;
            using var response = await client.SendAsync(foreignHost, Token);
            Assert.AreEqual(HttpStatusCode.NotFound, response.StatusCode);
        }
        using (var foreignActor = Hosted(fixture, HttpMethod.Post, Api + "/accounts", """{"alias":"denied-actor"}"""))
        {
            foreignActor.Headers.Remove("X-MS-CLIENT-PRINCIPAL-ID");
            foreignActor.Headers.Add("X-MS-CLIENT-PRINCIPAL-ID", other.Principal);
            using var response = await client.SendAsync(foreignActor, Token);
            Assert.AreEqual(HttpStatusCode.NotFound, response.StatusCode);
        }
        using (var foreignOrigin = Hosted(fixture, HttpMethod.Post, Api + "/accounts", """{"alias":"denied-origin"}"""))
        {
            foreignOrigin.Headers.Remove("Origin");
            foreignOrigin.Headers.Add("Origin", "https://" + other.Host);
            using var response = await client.SendAsync(foreignOrigin, Token);
            Assert.AreEqual(HttpStatusCode.Forbidden, response.StatusCode);
        }
        Assert.AreEqual(0, fixture.Runtime.NewStarts);
        Assert.AreEqual(0, fixture.Runtime.PauseRequests);
        Assert.AreEqual(0, fixture.Drafts.Inserts);
        Assert.AreEqual(0, fixture.Drafts.RevisionInserts);
        foreach (string denied in new[] { "denied-host", "denied-actor", "denied-origin" })
            Assert.IsNull(await fixture.Store.AccountAsync(denied, Token));
        using (var accounts = await Json(client, fixture, HttpMethod.Get, Api + "/accounts"))
        {
            Assert.AreEqual(fixture.Label, accounts.RootElement.GetProperty("environment").GetString());
            Assert.IsFalse(accounts.RootElement.GetProperty("legacyGroupChecks").GetBoolean());
            Assert.AreEqual("historical", accounts.RootElement.GetProperty("legacyAccounts")[0].GetProperty("alias").GetString());
        }
        using (var noLegacy = Hosted(fixture, HttpMethod.Get, Api + "/legacy/historical/groups"))
        using (var unavailable = await client.SendAsync(noLegacy, Token))
            Assert.AreEqual(HttpStatusCode.NotFound, unavailable.StatusCode);

        using (var groups = await Json(client, fixture, HttpMethod.Post, Api + "/accounts/north/groups/check", "{}"))
            Assert.IsTrue(groups.RootElement.GetProperty("saved")[0].GetProperty("selectable").GetBoolean());
        fixture.Runtime.RefusePause = true;
        fixture.Runtime.PauseStatusRead = new(TaskCreationOptions.RunContinuationsAsynchronously);
        using (var pause = await Json(client, fixture, HttpMethod.Post, Api + "/accounts/north/pause", "{}"))
            Assert.AreEqual("Pausing", pause.RootElement.GetProperty("status").GetString());
        for (int i = 0; i < 3; i++)
        {
            using var status = await Json(client, fixture, HttpMethod.Post, Api + "/accounts/north/status", "{}");
            Assert.AreEqual("Pausing", status.RootElement.GetProperty("status").GetString());
        }
        Assert.AreEqual(1, fixture.Runtime.PauseRequests);
        Assert.AreEqual(1, fixture.Runtime.PauseReads);
        using (var fenced = await Json(client, fixture, HttpMethod.Post, Api + "/accounts/north/groups/check", "{}", HttpStatusCode.Conflict))
            Assert.AreEqual("pause-not-confirmed", fenced.RootElement.GetProperty("code").GetString());
        fixture.Runtime.Accounts[North] = new(RuntimeState.Stopped, "fixture-north");
        fixture.Runtime.PauseStatusRead.SetResult(fixture.Runtime.Accounts[North]);
        bool stopped = false;
        for (int i = 0; i < 100 && !stopped; i++)
        {
            using var status = await Json(client, fixture, HttpMethod.Post, Api + "/accounts/north/status", "{}");
            stopped = status.RootElement.GetProperty("status").GetString() == "Stopped";
            if (!stopped) await Task.Delay(10);
        }
        Assert.IsTrue(stopped);
        Assert.AreEqual(1, fixture.Runtime.PauseRequests);
        Assert.AreEqual(RuntimeState.Stopped, fixture.Runtime.Accounts[Other].State);
        Assert.AreEqual(LinkState.Linked, (await fixture.Store.AccountAsync("north", Token))!.State);
        fixture.Runtime.ExistingStartReplyLost = true;
        fixture.Runtime.ExistingStartingReads = 1;
        bool restored = false;
        for (int i=0; i<100 && !restored; i++)
        {
            using var request = Hosted(fixture, HttpMethod.Post, Api + "/accounts/north/groups/check", "{}");
            using var reply = await client.SendAsync(request, Token);
            using var groups = JsonDocument.Parse(await reply.Content.ReadAsStringAsync(Token));
            if (reply.StatusCode == HttpStatusCode.ServiceUnavailable)
            {
                Assert.AreEqual("groups-loading", groups.RootElement.GetProperty("code").GetString());
                await Task.Delay(50);
                continue;
            }
            Assert.AreEqual(HttpStatusCode.OK, reply.StatusCode);
            Assert.IsTrue(groups.RootElement.GetProperty("saved")[0].GetProperty("selectable").GetBoolean());
            restored = true;
        }
        Assert.IsTrue(restored, "Cold restore after lost start acknowledgement must preserve the selected link.");
        Assert.AreEqual(1, fixture.Runtime.ExistingStarts);
        Assert.AreEqual(0, fixture.Runtime.NewStarts);

        // The exact hosted CI verification jobs explicitly enable this real
        // browser second layer. The always-executed mapped API assertions
        // above remain useful in ordinary local .NET-only test invocations.
        if (Environment.GetEnvironmentVariable("INTELLIMAN_REAL_HOSTED_BROWSER") == "1")
        {
            await RunChrome(client, fixture);
            Assert.AreEqual(2, fixture.Runtime.PauseRequests, "Browser must make exactly one additional named pause.");
            Assert.AreEqual(RuntimeState.Stopped, fixture.Runtime.Accounts[Other].State);
            Assert.AreEqual(1, fixture.Drafts.Inserts);
            Assert.AreEqual(1, fixture.Drafts.RevisionInserts);
            Assert.IsFalse(fixture.Calls.Any(c => c.Contains("/legacy/", StringComparison.Ordinal)
                || c.Contains("/send", StringComparison.Ordinal) || c.Contains("/history", StringComparison.Ordinal)));
            Console.WriteLine($"PASS HOSTED_REAL_BROWSER: {fixture.Label} actual mapped app, legacy capability, saved group checks/alias/reference, named pause/status/restore, synthetic link/cancel, drafts/prepare; no actual provider.");
        }
        else
        {
            Console.WriteLine("PASS actual hosted endpoint integration; Chrome is required in the dedicated hosted CI environment.");
        }
    }

    private static async Task RunChrome(HttpClient product, Fixture fixture)
    {
        fixture.Runtime.PauseStatusRead = new(TaskCreationOptions.RunContinuationsAsynchronously);
        fixture.Runtime.SlowGroupRead = new(TaskCreationOptions.RunContinuationsAsynchronously);
        var builder = WebApplication.CreateSlimBuilder(new WebApplicationOptions { Args = [] });
        builder.Logging.ClearProviders();
        builder.WebHost.ConfigureKestrel(k => k.Listen(IPAddress.Loopback, 0));
        await using WebApplication bridge = builder.Build();
        string? address = null;
        Task? settle = null;
        Task? groupsSettle = null;
        bridge.Run(async context =>
        {
            string path = context.Request.Path.Value ?? "";
            if (path == "/fixture/scan" && HttpMethods.IsPost(context.Request.Method))
            {
                // Synthetic phone event only, never part of the actual product routing.
                string? slot = fixture.Runtime.LastStarted;
                if (slot is null || fixture.Runtime.Accounts[slot].State != RuntimeState.ScanQrCode)
                {
                    context.Response.StatusCode = 409;
                    return;
                }
                fixture.Runtime.Accounts[slot] = new(RuntimeState.Working, "fictional-new-link");
                context.Response.StatusCode = 204;
                return;
            }
            if (path == "/.auth/logout")
            {
                context.Response.ContentType = "text/plain";
                await context.Response.WriteAsync("Synthetic platform sign-out");
                return;
            }
            if (!context.Request.Path.StartsWithSegments(Page)
                || context.Request.QueryString.HasValue
                || !HttpMethods.IsGet(context.Request.Method) && !HttpMethods.IsPost(context.Request.Method))
            {
                context.Response.StatusCode = 404;
                return;
            }

            string? body = null, operation = null;
            if (HttpMethods.IsPost(context.Request.Method))
            {
                // A real Chrome original same-origin request is required before
                // the fixture translates to the exact synthetic HTTPS platform.
                if (context.Request.Headers.Origin.ToString() != address
                    || context.Request.Headers["Sec-Fetch-Site"].ToString() != "same-origin")
                {
                    context.Response.StatusCode = 403;
                    return;
                }
                using StreamReader reader = new(context.Request.Body, Encoding.UTF8);
                body = await reader.ReadToEndAsync(context.RequestAborted);
                operation = context.Request.Headers["X-Intelliman-Operation"].ToString();
            }
            fixture.Calls.Enqueue(context.Request.Method + " " + path);
            using HttpRequestMessage request = Hosted(fixture, new HttpMethod(context.Request.Method), path, body, operation);
            using HttpResponseMessage response = await product.SendAsync(request, context.RequestAborted);
            if (path == Api + "/accounts/north/groups/check" && HttpMethods.IsPost(context.Request.Method) && groupsSettle is null)
            {
                // The real product responds with typed groups-loading while
                // the provider is pending. A second browser poll must not
                // submit another lifecycle or membership operation.
                groupsSettle = Task.Run(async () =>
                {
                    await Task.Delay(2500);
                    var gate=fixture.Runtime.SlowGroupRead!;
                    fixture.Runtime.SlowGroupRead=null;
                    gate.TrySetResult(fixture.Runtime.Groups[North]);
                });
            }
            if (path == Api + "/accounts/north/pause" && HttpMethods.IsPost(context.Request.Method) && settle is null)
            {
                // The scripted provider returns an ambiguous stop. Keep its
                // single read pending while real browser polls the actual app.
                settle = Task.Run(async () =>
                {
                    await Task.Delay(3000);
                    fixture.Runtime.Accounts[North] = new(RuntimeState.Stopped, "fixture-north");
                    fixture.Runtime.PauseStatusRead!.TrySetResult(fixture.Runtime.Accounts[North]);
                });
            }
            context.Response.StatusCode = (int)response.StatusCode;
            foreach (var header in response.Headers.Concat(response.Content.Headers))
            {
                if (header.Key is not ("Transfer-Encoding" or "Connection" or "Content-Length"))
                    context.Response.Headers[header.Key] = header.Value.ToArray();
            }
            await response.Content.CopyToAsync(context.Response.Body, context.RequestAborted);
        });
        using CancellationTokenSource deadline = new(TimeSpan.FromSeconds(115));
        await bridge.StartAsync(deadline.Token);
        address = bridge.Services.GetRequiredService<IServer>().Features.Get<IServerAddressesFeature>()!.Addresses.Single();
        try
        {
            string directory = Directory.GetCurrentDirectory();
            while (!File.Exists(Path.Combine(directory, "Intelliman.slnx")))
                directory = Path.GetDirectoryName(directory) ?? throw new InvalidOperationException("Repository root not found.");
            ProcessStartInfo start = new("node") { RedirectStandardError = true, RedirectStandardOutput = true, UseShellExecute = false };
            start.ArgumentList.Add(Path.Combine(directory, "scripts/ci/onboarding-hosted-real-browser.mjs"));
            start.Environment["INTELLIMAN_REAL_BROWSER_ORIGIN"] = address;
            start.Environment["INTELLIMAN_FIXTURE_CUSTODY_LABEL"] = fixture.Label;
            using Process process = Process.Start(start) ?? throw new InvalidOperationException("Cannot start Chrome fixture.");
            Task<string> stdout = process.StandardOutput.ReadToEndAsync(deadline.Token);
            Task<string> stderr = process.StandardError.ReadToEndAsync(deadline.Token);
            try { await process.WaitForExitAsync(deadline.Token); }
            catch (OperationCanceledException) { if (!process.HasExited) process.Kill(entireProcessTree: true); throw; }
            string output = await stdout, errors = await stderr;
            Console.WriteLine(output);
            Assert.AreEqual(0, process.ExitCode, errors);
            StringAssert.Contains(output, "PASS actual hosted browser workflow");
            if (settle is not null) await settle;
            if (groupsSettle is not null) await groupsSettle;
        }
        finally
        {
            await bridge.StopAsync(CancellationToken.None);
        }
    }
}
