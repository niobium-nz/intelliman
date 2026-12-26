using System.Net;
using System.Text;
using System.Text.Json;
using Intelliman.Server.Dashboard;
using Intelliman.Server.Recovery;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class DashboardConsoleBridgeTests
{
    private const string Route = "/operator/dashboard";
    private const string Recovery = "/operator/recovery";
    private const string Id = "0123456789abcdef01234567";
    private static string Bearer => "Bearer " + new string('a', 64);

    private static string Name(string stage, string name) => "fixture-" + stage.ToLowerInvariant() + "-" + name;

    private static Dictionary<string, string?> Profile(string stage) => new()
    {
        ["Intelliman__Environment"] = stage, ["Intelliman__Role"] = "Dispatcher",
        ["Intelliman__Relay__Enabled"] = "true", ["Intelliman__Relay__PublicationRecovery__Enabled"] = "true",
        ["Intelliman__Relay__DurableDispatch__Enabled"] = "true", ["Intelliman__Relay__RecoveryControl__Enabled"] = "true",
        ["Intelliman__Dispatch__Enabled"] = "true", ["Intelliman__WhatsApp__Runtime__Enabled"] = "true",
        ["Intelliman__RoutingRevision"] = "fictional-revision",
        ["Intelliman__Dapr__PubSubName"] = Name(stage,"own-bus"),
        ["Intelliman__Dapr__RecoveryPublisherAppId"] = Name(stage,"dispatcher"),
        ["Intelliman__Dapr__PublisherAppId"] = Name(stage,"edge"),
        ["Intelliman__Dapr__PublisherComponent"] = Name(stage,"ingress"),
        ["CONTAINER_APP_NAME"] = Name(stage,"dispatcher")
    };

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public void OnlyExistingConfiguredHostedRecoveryDispatcherIsEligibleWithoutReadingSecrets(string stage)
    {
        var profile = Profile(stage);
        Assert.IsTrue(DashboardConsoleBridge.ValidProfile(name =>
        {
            Assert.IsTrue(name.StartsWith("Intelliman__", StringComparison.Ordinal) || name == "CONTAINER_APP_NAME");
            Assert.IsFalse(name.Contains("Key", StringComparison.OrdinalIgnoreCase));
            return profile.GetValueOrDefault(name);
        }));
        foreach (var (key, value) in profile.ToArray())
        {
            var missing = Profile(stage);
            missing.Remove(key);
            Assert.IsFalse(DashboardConsoleBridge.ValidProfile(name => missing.GetValueOrDefault(name)), key);
            if (value == "true")
            {
                var disabled = Profile(stage);
                disabled[key] = "false";
                Assert.IsFalse(DashboardConsoleBridge.ValidProfile(name => disabled.GetValueOrDefault(name)), key);
            }
        }
        foreach (var (name, value) in new[] {
            ("Environment", "LOCAL"), ("Role", "Edge"), ("Role", "Preprocessor"),
            ("PipelineMode", "NotDirect"), ("Direct__Enabled", "false"),
            ("WhatsApp__LegacyCatalog__Enabled", "true"), ("WhatsAppOnboarding__Enabled", "true"),
            ("SenderSignIn__Enabled", "true"), ("OperatorProbe__Enabled", "true"),
            ("Dapr__PubSubName", Name(stage,"ingress")), ("Dapr__PublisherComponent", Name(stage,"own-bus")),
            ("Dapr__RecoveryPublisherAppId", Name(stage,"alternate")), ("Dapr__PublisherAppId", Name(stage,"dispatcher")),
            ("Dapr__PublisherAppId", "not/alias"), ("Dapr__PublisherComponent", "not/alias"),
            ("ConfigurationVersion", "different"), ("Relay__PreprocessorDispatch__Enabled", "true")
        })
        {
            var wrong = Profile(stage);
            wrong["Intelliman__" + name] = value;
            Assert.IsFalse(DashboardConsoleBridge.ValidProfile(key => wrong.GetValueOrDefault(key)), name);
        }
        foreach (string name in new[] { "Invitation__Enabled", "GroupAdministration__Enabled",
            "Preprocessing__Enabled", "DeadLetterOperator__Enabled", "Relay__PreprocessSource__Enabled" })
        {
            foreach(string value in new[] { "true", "invalid", "" })
            {
                var competing=Profile(stage);
                competing["Intelliman__"+name]=value;
                Assert.IsFalse(DashboardConsoleBridge.ValidProfile(key=>competing.GetValueOrDefault(key)),name);
            }
            var disabled=Profile(stage);
            disabled["Intelliman__"+name]="false";
            Assert.IsTrue(DashboardConsoleBridge.ValidProfile(key=>disabled.GetValueOrDefault(key)),name);
        }
        foreach (string name in new[] { "StartupProbeRunId", "TransportProbeRunId", "DirectProbe",
            "DirectProbe__RunId", "DirectProbe__Target" })
        foreach (string value in new[] { "fixture", "" })
        {
            var probe=Profile(stage);
            probe["Intelliman__"+name]=value;
            Assert.IsFalse(DashboardConsoleBridge.ValidProfile(key=>probe.GetValueOrDefault(key)),name);
        }
        profile["CONTAINER_APP_NAME"] = Name(stage,"alternate");
        Assert.IsFalse(DashboardConsoleBridge.ValidProfile(name=>profile.GetValueOrDefault(name)));
        profile["CONTAINER_APP_NAME"] = Name(stage,"dispatcher");
        profile.Remove("Intelliman__RoutingRevision");
        profile["Intelliman__ConfigurationVersion"]="fictional-revision";
        Assert.IsTrue(DashboardConsoleBridge.ValidProfile(name=>profile.GetValueOrDefault(name)));
        profile["Intelliman__Relay__PreprocessorDispatch__Enabled"]="true";
        profile["Intelliman__Dapr__PreprocessorPublisherAppId"]=Name(stage,"preprocessor");
        profile["Intelliman__Dapr__PreprocessorPublisherComponent"]=Name(stage,"preprocessor")+"-bus";
        Assert.IsTrue(DashboardConsoleBridge.ValidProfile(name=>profile.GetValueOrDefault(name)));
        profile["Intelliman__Dapr__PreprocessorPublisherComponent"]=Name(stage,"own-bus");
        Assert.IsFalse(DashboardConsoleBridge.ValidProfile(name=>profile.GetValueOrDefault(name)));
    }

    [TestMethod]
    public void CommonConsoleProfileDoesNotChangeHistoricalTestGateBootstrapEligibility()
    {
        var profile = Profile("TEST");
        Assert.IsTrue(DashboardConsoleBridge.ValidProfile(name=>profile.GetValueOrDefault(name)));
        Assert.IsFalse(RecoveryGateBootstrap.ExpectedHistoricalProfile(name=>profile.GetValueOrDefault(name)));
        profile["Intelliman__Dapr__PubSubName"]="intelliman-sender-test-bus";
        profile["Intelliman__Dapr__RecoveryPublisherAppId"]="intelliman-sender-test";
        profile["Intelliman__Dapr__PublisherAppId"]="intelliman-edge-test";
        profile["Intelliman__Dapr__PublisherComponent"]="intelliman-edge-queues";
        profile["CONTAINER_APP_NAME"]="intelliman-sender-test";
        Assert.IsTrue(RecoveryGateBootstrap.ExpectedHistoricalProfile(name=>profile.GetValueOrDefault(name)));
        profile["Intelliman__Environment"]="PROD";
        Assert.IsFalse(RecoveryGateBootstrap.ExpectedHistoricalProfile(name=>profile.GetValueOrDefault(name)));
    }

    [TestMethod]
    [DataRow("GET", Route, null, 0, 15, false)]
    [DataRow("GET", Route + "/app.js", null, 0, 15, false)]
    [DataRow("GET", Route + "/style.css", null, 0, 15, false)]
    [DataRow("GET", Route + "/api/catalog", null, 0, 55, true)]
    [DataRow("GET", Recovery + "/admission", null, 0, 55, true)]
    [DataRow("POST", Route + "/api/status", "dashboard", 4096, 55, true)]
    [DataRow("POST", Recovery + "/admission/pause", "pause", 1024, 55, true)]
    [DataRow("POST", Recovery + "/admission/resume", "resume", 1024, 55, true)]
    [DataRow("POST", Recovery + "/resume-job", "recovery", 4096, 120, true)]
    [DataRow("POST", Recovery + "/replay/preview", "recovery", 4096, 120, true)]
    [DataRow("POST", Recovery + "/replay/admit", "recovery", 4096, 120, true)]
    [DataRow("POST", Recovery + "/replay/status", "recovery", 4096, 120, true)]
    [DataRow("POST", Recovery + "/replay/execute", "recovery", 4096, 120, true)]
    public async Task ExactAllowlistPreservesBrowserBearerAndPurposeWithoutAddingAnotherRequest(string method,
        string path, string? operation, int maximumBody, int seconds, bool bearerRequired)
    {
        Assert.AreEqual(new DashboardConsoleBridge.Target(operation, maximumBody, seconds, bearerRequired),
            DashboardConsoleBridge.Select(method, path));
        using Wire wire = new(() => new(HttpStatusCode.OK) { Content = new StringContent("{}", Encoding.UTF8, "application/json") });
        using HttpClient client = new(wire) { BaseAddress = new Uri("http://127.0.0.1:8080") };
        DashboardConsoleBridge bridge = new(client);
        string? body = method == "POST" ? maximumBody == 1024
            ? "{\"actionId\":\"10000000-0000-4000-8000-000000000001\",\"reason\":\"" + new string('é', 300) + "\"}"
            : """{"fixture":true}""" : null;
        string? authorization = bearerRequired ? Bearer : null;
        var response = await bridge.ForwardAsync(Frame(method, path, operation, authorization, body), default);
        Assert.AreEqual(Id, response.RequestId);
        Assert.AreEqual(200, response.Status);
        Assert.AreEqual("{}", Encoding.UTF8.GetString(Convert.FromBase64String(response.Body)));
        Assert.AreEqual(1, wire.Calls);
        Assert.AreEqual(method, wire.Method);
        Assert.AreEqual(path, wire.Path);
        Assert.AreEqual(operation, wire.Operation);
        Assert.AreEqual(authorization, wire.Authorization);
        Assert.AreEqual(body, wire.Body);
    }

    [TestMethod]
    public async Task WrongMethodsPathsPurposeBearerAndBodyAreRejectedBeforeAnyDownstreamCall()
    {
        using Wire wire = new(() => throw new AssertFailedException("Denied request reached the local dispatcher."));
        using HttpClient client = new(wire) { BaseAddress = new Uri("http://127.0.0.1:8080") };
        DashboardConsoleBridge bridge = new(client);
        string[] refused =
        [
            Frame("GET", "http://127.0.0.1:8080" + Route), Frame("GET", Route + "?environment=PROD"),
            Frame("GET", Route + "/../whatsapp/onboarding"), Frame("GET", Route + "/%61pp.js"),
            Frame("GET", Route + "/"), Frame("GET", Route.ToUpperInvariant()),
            Frame("GET", "/operator/whatsapp/onboarding"), Frame("GET", "/operator/whatsapp/private/qr"),
            Frame("POST", "/operator/dead-letter/execute", "recovery", Bearer, "{}"),
            Frame("POST", "/operator/group-administration", "recovery", Bearer, "{}"),
            Frame("POST", "/dapr/receive", "recovery", Bearer, "{}"),
            Frame("GET", Recovery + "/replay/execute", auth: Bearer),
            Frame("POST", Route + "/api/catalog", "dashboard", Bearer, "{}"),
            Frame("POST", Recovery + "/admission/resume", "pause", Bearer, "{}"),
            Frame("POST", Recovery + "/replay/execute", "dashboard", Bearer, "{}"),
            Frame("POST", Recovery + "/replay/execute", "recovery", null, "{}"),
            Frame("POST", Recovery + "/replay/execute", "recovery", "Bearer invalid", "{}"),
            Frame("POST", Recovery + "/replay/execute", "recovery", "Bearer " + new string('a', 32) + "\r\nX: a", "{}"),
            Frame("GET", Route + "/api/catalog"),
            Frame("GET", Route, "dashboard"), Frame("GET", Route, body:"{}"),
            Frame("POST", Route + "/api/status", "dashboard", Bearer, "🙂" + new string('x',4093)),
            Frame("POST", Recovery + "/admission/pause", "pause", Bearer, new string('é',513)),
            Frame("POST", Recovery + "/replay/execute", "recovery", Bearer, new string('a',4097)),
            Frame("POST", Recovery + "/replay/execute", "recovery", Bearer, null),
            Frame("GET", Route, id:"not-a-correlatable-id"),
            Convert.ToBase64String(Encoding.UTF8.GetBytes("""{"method":"GET","path":"/operator/dashboard","authorization":null,"body":null,"operation":null,"requestId":"0123456789abcdef01234567","method":"POST"}""")),
            Convert.ToBase64String(Encoding.UTF8.GetBytes("""{"method":"GET","path":"/operator/dashboard","authorization":null,"body":null,"operation":null,"requestId":"0123456789abcdef01234567","host":"example.invalid"}""")),
            "not base64",
        ];
        foreach (string frame in refused)
            Assert.AreEqual(400, (await bridge.ForwardAsync(frame, default)).Status);
        Assert.AreEqual(0, wire.Calls);
    }

    [TestMethod]
    public async Task UncertainTransportAndOversizedOrUnexpectedRepliesNeverResendActions()
    {
        foreach (var (response, expected) in new (Func<HttpResponseMessage>, int)[]
        {
            (() => throw new HttpRequestException("synthetic lost reply"), 503),
            (() => throw new OperationCanceledException(), 503),
            (() => new(HttpStatusCode.OK) { Content = new ByteArrayContent(new byte[1048577]) }, 503),
            (() => { var result = new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent([1,2,3]) };
                result.Content.Headers.ContentType = new("image/png"); return result; }, 503),
            (() => new(HttpStatusCode.Conflict) { Content = new StringContent("{}",Encoding.UTF8,"application/json") },409)
        })
        {
            using Wire wire = new(response);
            using HttpClient client = new(wire) { BaseAddress = new Uri("http://127.0.0.1:8080") };
            DashboardConsoleBridge bridge = new(client);
            var result = await bridge.ForwardAsync(Frame("POST", Recovery + "/replay/execute", "recovery", Bearer, "{}"), default);
            Assert.AreEqual(expected, result.Status);
            Assert.AreEqual(Id,result.RequestId);
            Assert.AreEqual(1,wire.Calls);
        }
    }

    private static string Frame(string method, string path, string? operation=null, string? auth=null,
        string? body=null, string id=Id)
        => Convert.ToBase64String(JsonSerializer.SerializeToUtf8Bytes(
            new DashboardConsoleBridge.BridgeRequest(method,path,auth,body,operation,id),JsonSerializerOptions.Web));

    private sealed class Wire(Func<HttpResponseMessage> respond) : HttpMessageHandler
    {
        internal int Calls;
        internal string? Method, Path, Operation, Authorization, Body;
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Calls++;
            Assert.AreEqual("127.0.0.1", request.RequestUri!.Host);
            Assert.AreEqual(8080,request.RequestUri.Port);
            Method = request.Method.Method;
            Path = request.RequestUri.AbsolutePath;
            Operation = request.Headers.TryGetValues("X-Intelliman-Operation",out var values) ? values.Single() : null;
            Authorization = request.Headers.TryGetValues("Authorization",out var auth) ? auth.Single() : null;
            Body = request.Content is null ? null : await request.Content.ReadAsStringAsync(token);
            return respond();
        }
    }
}
