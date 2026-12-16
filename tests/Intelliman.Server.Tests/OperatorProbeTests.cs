using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Security.Cryptography;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class OperatorProbeTests
{
    private const string Status = "/operator/whatsapp/sender/status";
    private const string Qr = "/operator/whatsapp/sender/qr";
    private const string Access = "Intelliman:OperatorProbe:AccessToken";
    private const string Key = "Intelliman:OperatorProbe:WahaKey";
    private readonly string access = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32));
    private readonly string key = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32));

    private Dictionary<string, string?> Settings() => new()
    {
        ["Intelliman:Environment"] = "TEST",
        ["Intelliman:Role"] = "Dispatcher",
        ["Intelliman:OperatorProbe:Enabled"] = "true",
        [Access] = this.access,
        [Key] = this.key
    };

    [TestMethod]
    [DataRow("Intelliman:Environment", "PROD")]
    [DataRow("Intelliman:Role", "Preprocessor")]
    [DataRow("Intelliman:Role", "Edge")]
    [DataRow("Intelliman:TransportProbeRunId", "unrelated")]
    [DataRow(Access, "")]
    [DataRow(Key, "short")]
    [DataRow(Access, "same")]
    public async Task RejectUnexpectedProfilesOrSecretsAsync(string setting, string change)
    {
        Dictionary<string, string?> settings = this.Settings();
        settings[setting] = change == "same" ? this.key : change;
        await using ScaffoldServerFactory factory = new("Production", settings);
        Assert.ThrowsExactly<InvalidOperationException>(() => factory.CreateClient());
    }

    [TestMethod]
    public async Task DisabledAndUnauthorizedRoutesNeverRevealSessionAsync()
    {
        await using ScaffoldServerFactory off = new("Production", new Dictionary<string, string?>());
        using HttpClient disabled = off.CreateClient();
        Assert.AreEqual(HttpStatusCode.NotFound, (await disabled.GetAsync(Status)).StatusCode);

        await using ScaffoldServerFactory factory = new("Production", this.Settings());
        Handler handler = new(this.key);
        await using WebApplicationFactory<Program> host = WithPeer(factory, handler);
        using HttpClient client = host.CreateClient();
        Assert.AreEqual(HttpStatusCode.Forbidden, (await client.GetAsync(Qr)).StatusCode);
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", this.key);
        Assert.AreEqual(HttpStatusCode.Forbidden, (await client.GetAsync(Status)).StatusCode);
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", this.access);
        Assert.AreEqual(HttpStatusCode.Forbidden, (await client.GetAsync(Qr + "?param=1")).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync("/operator/whatsapp/reader/status")).StatusCode);
        Assert.AreEqual(HttpStatusCode.MethodNotAllowed, (await client.PostAsync(Status, null)).StatusCode);
        await using WebApplicationFactory<Program> other = WithPeer(factory, handler, "192.0.2.3");
        using HttpClient network = other.CreateClient();
        network.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", this.access);
        Assert.AreEqual(HttpStatusCode.Forbidden, (await network.GetAsync(Qr)).StatusCode);
        Assert.AreEqual(0, handler.Calls);
    }

    [TestMethod]
    public async Task MinimizeStatusAndOnlyServeActiveQrAsync()
    {
        await using ScaffoldServerFactory factory = new("Production", this.Settings());
        Handler handler = new(this.key);
        await using WebApplicationFactory<Program> host = WithPeer(factory, handler);
        using HttpClient client = host.CreateClient();
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", this.access);
        foreach (string status in new[] { "STOPPED", "STARTING", "WORKING", "FAILED", "SCAN_QR_CODE" })
        {
            handler.Status = status;
            using HttpResponseMessage result = await client.GetAsync(Status);
            Assert.IsTrue(result.Headers.CacheControl!.NoStore);
            Assert.AreEqual("{\"status\":\"" + status + "\"}", await result.Content.ReadAsStringAsync());
            using HttpResponseMessage qr = await client.GetAsync(Qr);
            Assert.IsTrue(qr.Headers.CacheControl!.NoStore);
            if (status == "SCAN_QR_CODE")
            {
                Assert.AreEqual(HttpStatusCode.OK, qr.StatusCode);
                Assert.AreEqual("image/png", qr.Content.Headers.ContentType!.MediaType);
                CollectionAssert.AreEqual(handler.Image, await qr.Content.ReadAsByteArrayAsync());
            }
            else
            {
                Assert.AreEqual(HttpStatusCode.Conflict, qr.StatusCode);
            }
        }
        Assert.AreEqual(1, handler.Images);
    }

    [TestMethod]
    public async Task UnavailableSidecarKeepsHealthAvailableAsync()
    {
        Dictionary<string, string?> settings = this.Settings();
        settings["Intelliman:Role"] = "Edge";
        settings["Intelliman:Watchers:WhatsApp:Enabled"] = "true";
        await using ScaffoldServerFactory factory = new("Production", settings);
        Handler handler = new(this.key);
        await using WebApplicationFactory<Program> host = WithPeer(factory, handler);
        using HttpClient client = host.CreateClient();
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", this.access);
        foreach (string state in new[] { "missing", "timeout", "malformed", "unrecognized", "invalid-image", "wrong-format" })
        {
            handler.Status = state;
            using HttpResponseMessage result = await client.GetAsync("/operator/whatsapp/reader/qr");
            Assert.AreEqual(HttpStatusCode.ServiceUnavailable, result.StatusCode, state);
            Assert.AreEqual(string.Empty, await result.Content.ReadAsStringAsync());
            Assert.IsTrue(result.Headers.CacheControl!.NoStore);
            Assert.AreEqual(HttpStatusCode.OK, (await client.GetAsync("/health")).StatusCode);
        }
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync(Status)).StatusCode);
    }

    private static WebApplicationFactory<Program> WithPeer(ScaffoldServerFactory factory, Handler handler, string ip = "127.0.0.1")
        => factory.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            services.AddSingleton<IStartupFilter>(new PeerAddress(IPAddress.Parse(ip)));
            services.AddKeyedSingleton("poc-waha", (_, _) => new HttpClient(handler));
        }));

    internal sealed class Handler(string key) : HttpMessageHandler
    {
        public int Calls { get; private set; }
        public int Images { get; private set; }
        public string Status { get; set; } = "STARTING";
        public byte[] Image { get; } = Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC");

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            this.Calls++;
            Assert.AreEqual(HttpMethod.Get, request.Method);
            Assert.IsTrue(key == request.Headers.GetValues("X-Api-Key").Single());
            Assert.IsNull(request.Headers.Authorization);
            if (request.RequestUri!.AbsoluteUri == "http://127.0.0.1:3000/api/default/auth/qr")
            {
                this.Images++;
                ByteArrayContent content = new(this.Status == "invalid-image" ? [1, 2] : this.Image);
                content.Headers.ContentType = new MediaTypeHeaderValue(this.Status == "wrong-format" ? "text/html" : "image/png");
                return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK) { Content = content });
            }

            Assert.AreEqual("http://127.0.0.1:3000/api/sessions/default", request.RequestUri.AbsoluteUri);
            string status = this.Status is "invalid-image" or "wrong-format" ? "SCAN_QR_CODE" : this.Status;
            return Task.FromResult(this.Status switch
            {
                "missing" => new HttpResponseMessage(HttpStatusCode.NotFound),
                "timeout" => throw new TaskCanceledException(),
                "malformed" => new HttpResponseMessage(HttpStatusCode.OK) { Content = new StringContent("private") },
                _ => new HttpResponseMessage(HttpStatusCode.OK)
                {
                    Content = JsonContent.Create(new { name = "default", status, me = "private", config = new { enabled = false } })
                }
            });
        }
    }
}