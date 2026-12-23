using System.Net;
using System.Security.Cryptography;
using System.Text.Json;
using Intelliman.Server.Onboarding;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class OnboardingConsoleBridgeTests
{
    private const string Base = "/operator/whatsapp/onboarding";
    private const string FrameId = "0123456789abcdef01234567";
    private readonly string key = "Bearer " + Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32));

    [TestMethod]
    [DataRow("TEST", "Dispatcher", "true", null, false, true)]
    [DataRow("PROD", "Dispatcher", "true", null, false, true)]
    [DataRow("PROD", "Dispatcher", "true", "true", false, false)]
    [DataRow("PROD", "Dispatcher", "false", "false", false, false)]
    [DataRow("LOCAL", "Dispatcher", "true", "false", false, false)]
    [DataRow("PROD", "Edge", "true", "false", false, false)]
    [DataRow("TEST", "Dispatcher", null, "false", true, true)]
    [DataRow("PROD", "Dispatcher", null, "false", true, false)]
    public void ConsoleOnlyAcceptsTheSelectedPrivateRole(string environment, string role,
        string? enabled, string? dispatch, bool legacy, bool expected)
    {
        Assert.AreEqual(expected, OnboardingConsoleBridge.ValidProfile(environment, role, enabled, "true",
            dispatch, legacy, key[7..]));
    }

    [TestMethod]
    public async Task PassesOnlyTheOperatorApiAndCorrelatesThePrivateQr()
    {
        byte[] image = [137, 80, 78, 71, 13, 10, 26, 10, 44];
        using Handler handler = new(() =>
        {
            HttpResponseMessage response = new(HttpStatusCode.OK) { Content = new ByteArrayContent(image) };
            response.Content.Headers.ContentType = new("image/png");
            return response;
        });
        using HttpClient client = new(handler) { BaseAddress = new Uri("http://127.0.0.1:8080") };
        OnboardingConsoleBridge bridge = new(client);
        OnboardingConsoleBridge.BridgeResponse qr = await bridge.ForwardAsync(
            Frame("GET", Base + "/api/accounts/private/qr", key), CancellationToken.None);
        Assert.AreEqual(200, qr.Status);
        Assert.AreEqual(FrameId, qr.RequestId);
        Assert.AreEqual("image/png", qr.Type);
        CollectionAssert.AreEqual(image, Convert.FromBase64String(qr.Body));
        Assert.AreEqual(key, handler.Auth);
        Assert.AreEqual("/operator/whatsapp/onboarding/api/accounts/private/qr", handler.Path);

        _ = await bridge.ForwardAsync(Frame("POST", Base + "/api/accounts/private/groups/news/reference", key, "{}"),
            CancellationToken.None);
        Assert.AreEqual("onboarding", handler.Operation);
        Assert.AreEqual("{}", handler.Body);
        _ = await bridge.ForwardAsync(Frame("POST", Base + "/api/accounts/private/groups/export", key,
            """{"aliases":"news"}"""), CancellationToken.None);
        Assert.AreEqual(Base + "/api/accounts/private/groups/export", handler.Path);
    }

    [TestMethod]
    public async Task RejectsOtherPathsAndMalformedRequestsWithoutTouchingAProvider()
    {
        using Handler handler = new(() => new HttpResponseMessage(HttpStatusCode.OK));
        using HttpClient client = new(handler) { BaseAddress = new Uri("http://127.0.0.1:8080") };
        OnboardingConsoleBridge bridge = new(client);
        foreach (string frame in new[]
        {
            Frame("GET", "https://example.invalid/"),
            Frame("GET", Base + "/api/accounts?environment=prod"),
            Frame("GET", Base + "/api/accounts/../sendText"),
            Frame("GET", Base + "/api/accounts/%2e%2e/qr"),
            Frame("POST", "/api/sendImage", key, "{}"),
            Frame("POST", Base + "/api/accounts", key, null),
            Frame("GET", Base, "Bearer bad\r\nheader"),
            Frame("GET", Base, key, "{}"),
            Frame("GET", Base, key, id: "untrusted frame"),
            "not-base-64"
        })
        {
            Assert.AreEqual(400, (await bridge.ForwardAsync(frame, CancellationToken.None)).Status);
        }

        Assert.AreEqual(0, handler.Requests);
    }

    private static string Frame(string method, string path, string? auth = null, string? body = null, string id = FrameId)
        => Convert.ToBase64String(JsonSerializer.SerializeToUtf8Bytes(
            new OnboardingConsoleBridge.BridgeRequest(method, path, auth, body, id), JsonSerializerOptions.Web));

    private sealed class Handler(Func<HttpResponseMessage> respond) : HttpMessageHandler
    {
        public int Requests { get; private set; }
        public string? Auth { get; private set; }
        public string? Operation { get; private set; }
        public string? Path { get; private set; }
        public string? Body { get; private set; }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Requests++;
            Assert.AreEqual("127.0.0.1", request.RequestUri!.Host);
            Auth = request.Headers.Authorization?.ToString();
            Operation = request.Headers.TryGetValues("X-Intelliman-Operation", out var values) ? values.Single() : null;
            Path = request.RequestUri.AbsolutePath;
            Body = request.Content is null ? null : await request.Content.ReadAsStringAsync(cancellationToken);
            return respond();
        }
    }
}
