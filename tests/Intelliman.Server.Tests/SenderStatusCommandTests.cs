using System.Net;
using System.Text;
using Intelliman.Server.Direct;
using Microsoft.Extensions.Configuration;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

public sealed partial class DirectDispatchTests
{
    private static Dictionary<string, string?> OperatorProfile(string stage = "TEST")
    {
        var settings = Settings(false);
        settings["Intelliman:Environment"] = stage;
        // DirectWorker.bicep uses ARM string(bool) for these two environment values.
        settings["Intelliman:WhatsApp:Runtime:Enabled"] = bool.TrueString;
        settings["Intelliman:Dispatch:Enabled"] = bool.FalseString;
        settings["Intelliman:Dapr:PubSubName"] = $"intelliman-sender-{stage.ToLowerInvariant()}-bus";
        return settings;
    }

    private static async Task<(int, string)> StatusAsync(HttpClient local, Dictionary<string, string?> settings,
        params string[] args)
    {
        using StringWriter output = new();
        int result = await SenderStatusCommand.RunAsync(args,
            new ConfigurationBuilder().AddInMemoryCollection(settings).Build(), local, output);
        return (result, output.ToString().TrimEnd());
    }

    [TestMethod]
    [DataRow("WORKING", 0, "Working")]
    [DataRow("SCAN_QR_CODE", 3, "ScanQrCode")]
    [DataRow("STOPPED", 3, "Stopped")]
    public async Task SenderStatusUsesExistingOperatorWithoutQrOrSubmission(string state, int exit, string expected)
    {
        using Supervisor guard = new();
        guard.States.Enqueue(state);
        var settings = OperatorProfile();
        await using ScaffoldServerFactory factory = new("Staging", settings);
        await using var app = Start(factory, guard);
        using HttpClient client = app.CreateClient();
        Assert.AreEqual((exit, $"Sender status {expected}."),
            await StatusAsync(client, settings, "--sender-session", "TEST", "status"));
        Assert.AreEqual(2, guard.Requests);
        Assert.AreEqual(1, guard.Reads);
        Assert.HasCount(0, guard.Sends);
    }

    [TestMethod]
    public async Task CatalogStatusUsesOnlyTheSelectedNamedOperator()
    {
        using Supervisor guard = new();
        var settings = OperatorProfile("PROD");
        settings["Intelliman:WhatsApp:Catalog:Enabled"] = "true";
        settings["Intelliman:WhatsApp:AccountAlias"] = "sender-a";
        await using ScaffoldServerFactory factory = new("Staging", settings);
        await using var app = Start(factory, guard);
        using HttpClient client = app.CreateClient();
        Assert.AreEqual((0, "Sender status Working."), await StatusAsync(client, settings, "--sender-session", "PROD", "status"));
        Assert.AreEqual(2, guard.Requests);
        Assert.HasCount(0, guard.Sends);
        settings["Intelliman:WhatsApp:AccountAlias"] = "../other";
        Assert.AreEqual(2, (await StatusAsync(client, settings, "--sender-session", "PROD", "status")).Item1);
        Assert.AreEqual(2, guard.Requests);
    }

    [TestMethod]
    [DataRow(null, "true", 0, 1)]
    [DataRow("true", "true", 0, 1)]
    [DataRow("true", "false", 2, 0)]
    [DataRow(null, "broken", 2, 0)]
    public async Task RenamedRelaySwitchKeepsThePrivateSenderStatusContract(
        string? previous, string current, int exit, int calls)
    {
        using LocalStatus handler = new("{\"status\":\"Working\"}");
        using HttpClient client = new(handler);
        var settings = OperatorProfile();
        settings["Intelliman:Direct:Enabled"] = previous;
        settings["Intelliman:Relay:Enabled"] = current;
        Assert.AreEqual(exit, (await StatusAsync(client, settings, "--sender-session", "TEST", "status")).Item1);
        Assert.AreEqual(calls, handler.Calls);
    }

    [TestMethod]
    public async Task SenderStatusRequiresAnOwnershipWitness()
    {
        using Supervisor guard = new() { Owned = false };
        var settings = OperatorProfile();
        await using ScaffoldServerFactory factory = new("Staging", settings);
        await using var app = Start(factory, guard);
        using HttpClient client = app.CreateClient();
        var (exit, message) = await StatusAsync(client, settings, "--sender-session", "TEST", "status");
        Assert.AreEqual(2, exit);
        Assert.AreEqual("Sender status unavailable. Check the private operator replica.", message);
        Assert.AreEqual(0, guard.Reads);
        Assert.HasCount(0, guard.Sends);
    }

    private sealed class LocalStatus(string body) : HttpMessageHandler
    {
        public int Calls { get; private set; }
        public bool NoStore { get; init; } = true;
        public HttpStatusCode Code { get; init; } = HttpStatusCode.OK;
        public string MediaType { get; init; } = "application/json";
        public Exception? Error { get; init; }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Calls++;
            Assert.AreEqual(HttpMethod.Get, request.Method);
            Assert.AreEqual("http://127.0.0.1:8080/operator/whatsapp/sender/status", request.RequestUri!.AbsoluteUri);
            Assert.AreEqual("Bearer " + Operator, request.Headers.Authorization!.ToString());
            Assert.IsFalse(request.Headers.Contains("X-Api-Key"));
            Assert.IsNull(request.Content);
            if (Error is not null)
            {
                throw Error;
            }

            HttpResponseMessage response = new(Code) { Content = new StringContent(body, Encoding.UTF8, MediaType) };
            response.Headers.CacheControl = new() { NoStore = NoStore };
            return Task.FromResult(response);
        }
    }

    [TestMethod]
    public async Task SenderStatusRejectsInvalidCommandsAndProfilesBeforeAnyRequest()
    {
        using LocalStatus handler = new("{}");
        using HttpClient client = new(handler);
        foreach (string[] args in new string[][] {
            [], ["--sender-session"], ["--sender-session", "TEST", "qr"],
            ["--sender-session", "TEST", "resume"], ["--sender-session", "PROD", "status"],
            ["--sender-session", "TEST", "status", "--reader-session"], ["--sender-session=TEST", "status"] })
        {
            Assert.AreEqual(2, (await StatusAsync(client, OperatorProfile(), args)).Item1);
        }

        foreach (var (name, value) in new Dictionary<string, string?>
        {
            ["Intelliman:Role"] = "Edge", ["Intelliman:PipelineMode"] = "Preprocess",
            ["Intelliman:Direct:Enabled"] = "false", ["Intelliman:WhatsApp:Runtime:Enabled"] = "false",
            ["Intelliman:WhatsApp:AccountAlias"] = "reader", ["Intelliman:Dispatch:Enabled"] = "true",
            ["Intelliman:Dapr:PubSubName"] = "intelliman-sender-prod-bus",
            ["WHATSAPP_SENDER_GUARD_KEY"] = null, ["WHATSAPP_SENDER_OPERATOR_KEY"] = Key
        })
        {
            var settings = OperatorProfile();
            settings[name] = value;
            var (exit, message) = await StatusAsync(client, settings, "--sender-session", "TEST", "status");
            Assert.AreEqual(2, exit);
            Assert.AreEqual("Sender command rejected. Check the operator profile and environment.", message);
        }
        Assert.AreEqual(0, handler.Calls);
    }

    [TestMethod]
    [DataRow(null, "False")]
    [DataRow("True", null)]
    [DataRow("True", " FALSE ")]
    [DataRow("False", "False")]
    [DataRow("True", "True")]
    public async Task SenderStatusRequiresExplicitOperatorFlags(string? runtime, string? dispatch)
    {
        using LocalStatus handler = new("{}");
        using HttpClient client = new(handler);
        var settings = OperatorProfile();
        settings["Intelliman:WhatsApp:Runtime:Enabled"] = runtime;
        settings["Intelliman:Dispatch:Enabled"] = dispatch;
        Assert.AreEqual(2, (await StatusAsync(client, settings, "--sender-session", "TEST", "status")).Item1);
        Assert.AreEqual(0, handler.Calls);
    }

    [TestMethod]
    public async Task SenderStatusNeverPrintsRawResponsesOrErrors()
    {
        const string working = """{"status":"Working"}""";
        foreach (LocalStatus handler in new LocalStatus[]
        {
            new("private"), new("{}"), new("[]"), new("""{"status":1}"""), new("""{"status":"1"}"""),
            new("""{"other":"Working"}"""), new("""{"status":"Working","status":"Working"}"""),
            new("""{"status":"Working","account":"private"}"""), new("""{"status":"private"}"""),
            new(working) { Code = HttpStatusCode.TemporaryRedirect }, new(working) { NoStore = false },
            new(working) { MediaType = "text/plain" }, new(working) { Error = new HttpRequestException("private") },
            new(working) { Error = new TaskCanceledException("private") }, new(working + new string(' ', 4096))
        })
        {
            using HttpClient client = new(handler) { MaxResponseContentBufferSize = 4096 };
            Assert.AreEqual((2, "Sender status unavailable. Check the private operator replica."),
                await StatusAsync(client, OperatorProfile(), "--sender-session", "TEST", "status"));
            Assert.AreEqual(1, handler.Calls);
        }
    }

    [TestMethod]
    [DataRow("true", "false")]
    [DataRow("True", "False")]
    public async Task SenderStatusAcceptsOnlyTheMatchingEnvironment(string runtime, string dispatch)
    {
        using LocalStatus handler = new("""{"status":"Working"}""");
        using HttpClient client = new(handler);
        var settings = OperatorProfile("PROD");
        settings["Intelliman:PipelineMode"] = "Direct";
        settings["Intelliman:WhatsApp:Runtime:Enabled"] = runtime;
        settings["Intelliman:Dispatch:Enabled"] = dispatch;
        Assert.AreEqual((0, "Sender status Working."),
            await StatusAsync(client, settings, "--sender-session", "PROD", "status"));
        Assert.AreEqual(1, handler.Calls);
    }
}
