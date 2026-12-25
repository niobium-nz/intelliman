using System.Net;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using Intelliman.Server.Onboarding;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class WahaOnboardingRuntimeTests
{
    private const string Slot = "im-0123456789abcdef0123456789abcdef";
    private const string Key = "fixture-onboarding-private-key-0123456789";
    private static readonly CancellationToken Token = CancellationToken.None;

    [TestMethod]
    public void CannotConfigureLegacyEndpointsOrAnArbitraryPort()
    {
        foreach (int port in new[] { 0, 3000, 3001, 3109 })
        {
            Assert.Throws<OnboardingException>(() => new WahaOnboardingRuntime(Key, port));
        }

        Assert.Throws<OnboardingException>(() => new WahaOnboardingRuntime("short", WahaOnboardingRuntime.DedicatedPort));
    }

    [TestMethod]
    [DataRow("default")]
    [DataRow("im-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")]
    [DataRow("../default")]
    [DataRow("im-0123456789abcdef0123456789abcdeF")]
    public async Task EveryOperationRefusesUnmanagedSlotsBeforeAnyRequest(string name)
    {
        using var handler = new Fixture([]);
        using var runtime = Runtime(handler);
        Func<Task>[] operations =
        [
            () => runtime.ReadAsync(name, Token), () => runtime.ReadPauseStatusAsync(name, Token),
            () => runtime.ReadGroupStatusAsync(name, Token), () => runtime.StartExistingForGroupsAsync(name, Token),
            () => runtime.StartNewAsync(name, Token),
            () => runtime.StartExistingAsync(name, Token), () => runtime.StopAsync(name, Token),
            () => runtime.QrAsync(name, Token), () => runtime.EligibleGroupsAsync(name, Token)
        ];
        foreach (Func<Task> operation in operations)
        {
            Assert.AreEqual(OnboardingProblem.Invalid,
                (await Assert.ThrowsAsync<OnboardingException>(operation)).Problem);
        }

        handler.Complete();
    }

    [TestMethod]
    public async Task CreatesOnlyAMissingManagedSlotWithStoreAndHooksDisabledThenStarts()
    {
        using var handler = new Fixture([
            Version(), new("GET", $"api/sessions/{Slot}", HttpStatusCode.NotFound),
            new("POST", "api/sessions", HttpStatusCode.Created, State("STOPPED"), Collect: content =>
            {
                using var data = JsonDocument.Parse(content);
                JsonElement root = data.RootElement;
                Assert.AreEqual(Slot, root.GetProperty("name").GetString());
                Assert.IsFalse(root.GetProperty("start").GetBoolean());
                JsonElement settings = root.GetProperty("config");
                Assert.IsFalse(settings.GetProperty("noweb").GetProperty("store").GetProperty("enabled").GetBoolean());
                Assert.AreEqual(0, settings.GetProperty("webhooks").GetArrayLength());
            }),
            Session("STOPPED"), Lifecycle("start")
        ]);
        using var runtime = Runtime(handler);
        await runtime.StartNewAsync(Slot, Token);
        handler.Complete();
    }

    [TestMethod]
    public async Task APreviouslyWorkingAndAStoppedSessionAreNotReplaced()
    {
        using var handler = new Fixture([
            Version(), Session("WORKING"),
            Version(), Session("STOPPED"), Lifecycle("start"),
            Version(), Session("WORKING"), Me("123@s.whatsapp.net", "432@lid")
        ]);
        using var runtime = Runtime(handler);
        Assert.AreEqual(OnboardingProblem.Conflict,
            (await Assert.ThrowsAsync<OnboardingException>(() => runtime.StartNewAsync(Slot, Token))).Problem);
        await runtime.StartExistingAsync(Slot, Token);
        Assert.AreEqual(new RuntimeAccount(RuntimeState.Working, "123@c.us"), await runtime.ReadAsync(Slot, Token));
        handler.Complete();
    }

    [TestMethod]
    public async Task PendingCancellationStopsOnlyItsSlotAndNeverStopsWorkingOrStoppedSessions()
    {
        using var handler = new Fixture([
            Version(), Session("SCAN_QR_CODE"), Lifecycle("stop"),
            Version(), Session("STOPPED"),
            Version(), Session("WORKING")
        ]);
        using var runtime = Runtime(handler);
        await runtime.StopAsync(Slot, Token);
        await runtime.StopAsync(Slot, Token);
        Assert.AreEqual(OnboardingProblem.Conflict,
            (await Assert.ThrowsAsync<OnboardingException>(() => runtime.StopAsync(Slot, Token))).Problem);
        handler.Complete();
    }

    [TestMethod]
    public async Task PauseReadbackOnlyChecksPinnedProviderAndExactNamedSlot()
    {
        using var handler = new Fixture([
            Version(), Session("STOPPED"),
            Version(), Session("WORKING"), Me("123@s.whatsapp.net", "432@lid"),
            Version(), new("GET", $"api/sessions/{Slot}", HttpStatusCode.ServiceUnavailable)
        ]);
        using var runtime = Runtime(handler);
        Assert.AreEqual(new RuntimeAccount(RuntimeState.Stopped, null), await runtime.ReadPauseStatusAsync(Slot, Token));
        Assert.AreEqual(new RuntimeAccount(RuntimeState.Working, "123@c.us"), await runtime.ReadPauseStatusAsync(Slot, Token));
        Assert.AreEqual(OnboardingProblem.Unavailable,
            (await Assert.ThrowsAsync<OnboardingException>(() => runtime.ReadPauseStatusAsync(Slot, Token))).Problem);
        handler.Complete();
    }

    [TestMethod]
    public async Task LostGroupResumeReplyUsesOneNamedStartAndIndependentReadback()
    {
        using var handler = new Fixture([
            Version(), Session("STOPPED"), new("POST", $"api/sessions/{Slot}/start", HttpStatusCode.ServiceUnavailable),
            Version(), Session("STARTING"),
            Version(), Session("WORKING"), Me("123@s.whatsapp.net", "432@lid")
        ]);
        using var runtime = Runtime(handler);
        Assert.AreEqual(GroupResumeResult.Unconfirmed, await runtime.StartExistingForGroupsAsync(Slot,Token));
        Assert.AreEqual(RuntimeState.Starting,(await runtime.ReadGroupStatusAsync(Slot,Token)).State);
        Assert.AreEqual(new RuntimeAccount(RuntimeState.Working,"123@c.us"),await runtime.ReadGroupStatusAsync(Slot,Token));
        handler.Complete();
    }

    [TestMethod]
    public async Task GroupResumeNeverPostsWhenPreflightFailsOrAlreadyConnecting()
    {
        using var handler = new Fixture([
            Version(), new("GET",$"api/sessions/{Slot}",HttpStatusCode.ServiceUnavailable),
            Version(), Session("STARTING"),
            Version(), Session("SCAN_QR_CODE")
        ]);
        using var runtime = Runtime(handler);
        Assert.AreEqual(OnboardingProblem.GroupResumePreflight,(await Assert.ThrowsAsync<OnboardingException>(
            ()=>runtime.StartExistingForGroupsAsync(Slot,Token))).Problem);
        Assert.AreEqual(GroupResumeResult.AlreadyConnecting,await runtime.StartExistingForGroupsAsync(Slot,Token));
        Assert.AreEqual(OnboardingProblem.GroupResumeIdentity,(await Assert.ThrowsAsync<OnboardingException>(
            ()=>runtime.StartExistingForGroupsAsync(Slot,Token))).Problem);
        handler.Complete();
    }

    [TestMethod]
    public async Task NamedPauseProviderTimeoutOrConflictUsesOneStopAndIndependentReadback()
    {
        foreach (HttpStatusCode error in new[] { HttpStatusCode.InternalServerError, HttpStatusCode.Conflict })
        {
            using var handler = new Fixture([
                Version(), Session("WORKING"), Me("123@s.whatsapp.net", "432@lid"),
                new("POST", $"api/sessions/{Slot}/stop", error),
                Version(), Session("STOPPED")
            ]);
            using var runtime = Runtime(handler);
            var refused = await Assert.ThrowsAsync<OnboardingException>(() => runtime.PauseLinkedAsync(Slot, "123@c.us", Token));
            Assert.AreEqual(error == HttpStatusCode.Conflict ? OnboardingProblem.Conflict : OnboardingProblem.Unavailable, refused.Problem);
            Assert.AreEqual(RuntimeState.Stopped, (await runtime.ReadPauseStatusAsync(Slot, Token)).State);
            handler.Complete();
        }
    }

    [TestMethod]
    public async Task QrOnlyReadsTheSelectedPendingSlotAndValidatesPng()
    {
        byte[] png = [137, 80, 78, 71, 13, 10, 26, 10, 0, 1];
        using var handler = new Fixture([
            Version(), Session("SCAN_QR_CODE"),
            new("GET", $"api/{Slot}/auth/qr", HttpStatusCode.OK, Type: "image/png", Bytes: png),
            Version(), Session("WORKING"),
            Version(), Session("SCAN_QR_CODE"),
            new("GET", $"api/{Slot}/auth/qr", HttpStatusCode.OK, Type: "image/png", Bytes: [1, 2, 3])
        ]);
        using var runtime = Runtime(handler);
        CollectionAssert.AreEqual(png, await runtime.QrAsync(Slot, Token));
        Assert.AreEqual(OnboardingProblem.Conflict,
            (await Assert.ThrowsAsync<OnboardingException>(() => runtime.QrAsync(Slot, Token))).Problem);
        Assert.AreEqual(OnboardingProblem.Unavailable,
            (await Assert.ThrowsAsync<OnboardingException>(() => runtime.QrAsync(Slot, Token))).Problem);
        handler.Complete();
    }

    [TestMethod]
    public async Task ExactInventoryAcceptsOnlyUnambiguousGroupsThisAccountCanPostTo()
    {
        var open = new { id = "432@lid", admin = (string?)null };
        var admin = new { id = "123@s.whatsapp.net", admin = "admin" };
        string data = JsonSerializer.Serialize(new Dictionary<string, object>
        {
            ["11@g.us"] = Group("11@g.us", "Open", false, open),
            ["22@g.us"] = Group("22@g.us", "Restricted", true, open),
            ["33@g.us"] = Group("33@g.us", "Admin", true, admin),
            ["44@g.us"] = Group("44@g.us", "Community", false, open, true),
            ["55@g.us"] = Group("55@g.us", "Other account", false, new { id = "222@c.us" }),
            ["66@g.us"] = Group("66@g.us", "Twin", false, open),
            ["77@g.us"] = Group("77@g.us", "Twin", true, open),
            ["88@g.us"] = Group("88@g.us", "Unknown permission", null, open),
            ["99@g.us"] = Group("99@g.us", "Duplicate self", false, new[] { open, open })
        });
        using var handler = new Fixture(Inventory(data, 9));
        using var runtime = Runtime(handler);
        IReadOnlyList<RuntimeGroup> groups = await runtime.EligibleGroupsAsync(Slot, Token);
        CollectionAssert.AreEqual(new[] { "33@g.us", "11@g.us" }, groups.Select(x => x.Address).ToArray());
        CollectionAssert.AreEqual(new[] { "Admin", "Open" }, groups.Select(x => x.Label).ToArray());
        Assert.IsTrue(groups.All(x => x.MemberCount == 1));
        handler.Complete();
    }

    [TestMethod]
    public async Task CountOrAccountChangeDoesNotReturnAnyPartialInventory()
    {
        using var handler = new Fixture([
            ..Inventory("{}", 1),
            ..Inventory("{}", 0, "222@c.us")
        ]);
        using var runtime = Runtime(handler);
        Assert.AreEqual(OnboardingProblem.Unavailable,
            (await Assert.ThrowsAsync<OnboardingException>(() => runtime.EligibleGroupsAsync(Slot, Token))).Problem);
        Assert.AreEqual(OnboardingProblem.Conflict,
            (await Assert.ThrowsAsync<OnboardingException>(() => runtime.EligibleGroupsAsync(Slot, Token))).Problem);
        handler.Complete();
    }

    [TestMethod]
    public async Task BackgroundInventoryFailureReportsOnlyCoarseProviderPhase()
    {
        using var handler=new Fixture([
            new("GET","api/version",HttpStatusCode.ServiceUnavailable),
            Version(),Session("WORKING"),Me("123@s.whatsapp.net","432@lid"),
            new("GET",$"api/{Slot}/groups",HttpStatusCode.ServiceUnavailable),
            Version(),Session("WORKING"),Me("123@s.whatsapp.net","432@lid"),
            new("GET",$"api/{Slot}/groups",HttpStatusCode.OK,"{}"),
            new("GET",$"api/{Slot}/groups/count",HttpStatusCode.ServiceUnavailable),
            ..Inventory("{}",1),
            ..Inventory("{}",0,"222@c.us")
        ]);
        using var runtime=Runtime(handler);
        foreach(var problem in new[]{OnboardingProblem.GroupIdentityUnavailable,OnboardingProblem.GroupInventoryRead,
            OnboardingProblem.GroupCountRead,OnboardingProblem.GroupInventoryContract,OnboardingProblem.Conflict})
            Assert.AreEqual(problem,(await Assert.ThrowsAsync<OnboardingException>(()=>runtime.ReadSlowGroupsAsync(Slot,Token))).Problem);
        handler.Complete();
    }

    [TestMethod]
    public async Task TransportFailuresRedirectsAndUnexpectedConfigsFailWithoutFurtherCalls()
    {
        using var handler = new Fixture([
            new("GET", "api/version", HttpStatusCode.Found),
            new("GET", "api/version", HttpStatusCode.OK, "{\"version\":\"2026.11.1\",\"engine\":\"WEBJS\"}"),
            Version(), new("GET", $"api/sessions/{Slot}", HttpStatusCode.OK, State("STOPPED", "true")),
            Version(), new("GET", $"api/sessions/{Slot}", HttpStatusCode.OK, State("STOPPED", hooks: "[{}]")),
            Version(), new("GET", $"api/sessions/{Slot}", HttpStatusCode.Forbidden, "private response"),
            Version(), new("GET", $"api/sessions/{Slot}", HttpStatusCode.OK,
                State("STOPPED").Replace(Slot, "default", StringComparison.Ordinal)),
            Version(), new("GET", $"api/sessions/{Slot}", HttpStatusCode.OK, Bytes: new byte[4 * 1024 * 1024 + 1])
        ]);
        using var runtime = Runtime(handler);
        for (int i = 0; i < 7; ++i)
        {
            var error = await Assert.ThrowsAsync<OnboardingException>(() => runtime.StartExistingAsync(Slot, Token));
            Assert.AreEqual(OnboardingProblem.Unavailable, error.Problem);
            Assert.IsFalse(error.Message.Contains("private response", StringComparison.Ordinal));
        }

        handler.Complete();
    }

    private static WahaOnboardingRuntime Runtime(Fixture fixture)
        => new(Key, WahaOnboardingRuntime.DedicatedPort, fixture);

    private static Step Version() => new("GET", "api/version", HttpStatusCode.OK,
        "{\"version\":\"2026.11.1\",\"engine\":\"NOWEB\"}");

    private static Step Session(string state) => new("GET", $"api/sessions/{Slot}", HttpStatusCode.OK, State(state));

    private static Step Lifecycle(string action) => new("POST", $"api/sessions/{Slot}/{action}", HttpStatusCode.Created);

    private static Step Me(string id, string lid) => new("GET", $"api/sessions/{Slot}/me", HttpStatusCode.OK,
        JsonSerializer.Serialize(new { id, lid }));

    private static string State(string state, string store = "false", string hooks = "[]") =>
        "{\"name\":\"" + Slot + "\",\"status\":\"" + state
        + "\",\"config\":{\"noweb\":{\"store\":{\"enabled\":" + store + "}},\"webhooks\":" + hooks + "}}";

    private static object Group(string id, string label, bool? announce, object member, bool isCommunity = false) =>
        new { id, subject = label, announce, isCommunity, participants = member is Array ? member : new[] { member } };

    private static Step[] Inventory(string data, int count, string after = "123@c.us") =>
    [
        Version(), Session("WORKING"), Me("123@s.whatsapp.net", "432@lid"),
        new("GET", $"api/{Slot}/groups", HttpStatusCode.OK, data),
        new("GET", $"api/{Slot}/groups/count", HttpStatusCode.OK, JsonSerializer.Serialize(new { count })),
        Session("WORKING"), Me(after, "432@lid")
    ];

    private sealed record Step(string Method, string Path, HttpStatusCode Status, string Body = "",
        string Type = "application/json", byte[]? Bytes = null, Action<string>? Collect = null);

    private sealed class Fixture(IEnumerable<Step> steps) : HttpMessageHandler
    {
        private readonly Queue<Step> remaining = new(steps);

        public void Complete() => Assert.HasCount(0, remaining);

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Assert.IsTrue(remaining.TryDequeue(out Step? next), "Unexpected request");
            Assert.IsNotNull(next);
            Assert.AreEqual($"http://127.0.0.1:{WahaOnboardingRuntime.DedicatedPort}/{next.Path}",
                request.RequestUri?.AbsoluteUri);
            Assert.AreEqual(next.Method, request.Method.Method);
            Assert.AreEqual(Key, request.Headers.GetValues("X-Api-Key").Single());
            if (next.Collect is not null)
            {
                Assert.IsNotNull(request.Content);
                next.Collect(await request.Content.ReadAsStringAsync(token));
            }

            var response = new HttpResponseMessage(next.Status)
            {
                Content = new ByteArrayContent(next.Bytes ?? Encoding.UTF8.GetBytes(next.Body))
            };
            response.Content.Headers.ContentType = MediaTypeHeaderValue.Parse(next.Type);
            if (next.Status == HttpStatusCode.Found)
            {
                response.Headers.Location = new Uri("http://127.0.0.1:3000/api/sessions/default");
            }

            return response;
        }
    }
}
