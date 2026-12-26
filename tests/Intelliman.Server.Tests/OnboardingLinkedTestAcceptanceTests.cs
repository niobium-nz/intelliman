using System.Net;
using System.Text;
using Intelliman.Server.Onboarding;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class OnboardingLinkedTestAcceptanceTests
{
    private const string Api = "/operator/whatsapp/onboarding/api";
    private const string Account = "/accounts/fixture";
    private const string Listed = """
        {"environment":"TEST","role":"Sender","legacyGroupChecks":false,"accounts":[{"alias":"fixture","status":"Linked"}],
         "legacyAccounts":[{"alias":"historical","drafts":[]}]}
        """;
    private const string Saved = """[{"alias":"news","name":"fictional private group","selectable":false}]""";
    private const string Groups = """
        {"saved":[{"alias":"news","name":"fictional private group","selectable":true}],
         "available":[{"choice":"fixture-opaque","name":"fictional private group","memberCount":2}]}
        """;

    [TestMethod]
    public void AcceptanceCommandRequiresExactTestHostedOperatorAndNoOtherRoleOrFeature()
    {
        Dictionary<string, string?> env = new()
        {
            ["Intelliman__Environment"]="TEST", ["Intelliman__Role"]="Dispatcher",
            ["Intelliman__WhatsAppOnboarding__Enabled"]="true",
            ["Intelliman__WhatsAppOnboarding__HostedAccess__Enabled"]="true",
            ["Intelliman__WhatsAppOnboarding__HostedAccess__Host"]="test.intelliman.niobium.co.nz",
            ["Intelliman__WhatsAppOnboarding__OperatorKey"]="fictional-test-operator-only-0123456789"
        };
        Assert.IsTrue(OnboardingLinkedTestAcceptance.ValidProfile(k => env.GetValueOrDefault(k), "test.intelliman.niobium.co.nz"));
        foreach((string name,string value) in new[] {
            ("Intelliman__Environment","PROD"),("Intelliman__Role","Edge"),
            ("Intelliman__Dispatch__Enabled","true"),("Intelliman__Relay__Enabled","true"),
            ("Intelliman__Watchers__WhatsApp__Enabled","true"),
            ("Intelliman__WhatsAppOnboarding__HostedAccess__Host","intelliman.niobium.co.nz"),
            ("Intelliman__WhatsAppOnboarding__OperatorKey","short")
        })
        {
            var altered = new Dictionary<string,string?>(env) { [name]=value };
            Assert.IsFalse(OnboardingLinkedTestAcceptance.ValidProfile(k => altered.GetValueOrDefault(k), "test.intelliman.niobium.co.nz"),name);
        }
    }

    [TestMethod]
    public async Task ActualProtocolUsesOneNamedPauseAndReadsOnlyUntilStoppedAndSameLinkRestored()
    {
        using Fixture handler = new([
            Get("/accounts",Listed), Get(Account+"/groups",Saved),
            new Step("POST",Account+"/groups/check",HttpStatusCode.ServiceUnavailable,"{\"code\":\"groups-loading\"}"),
            Post(Account+"/groups/check",Groups), Status("Linked"),
            new Step("POST",Account+"/pause",HttpStatusCode.ServiceUnavailable,""),
            Status("Pausing"), Status("Pausing"), Status("Stopped"),
            new Step("POST",Account+"/groups/check",HttpStatusCode.ServiceUnavailable,"{\"code\":\"account-starting\"}"),
            Status("Starting"), Status("Linked"), Post(Account+"/groups/check",Groups),Status("Linked"),
            Get(Account+"/groups",Saved)
        ]);
        using HttpClient client = Client(handler);
        var receipt = await OnboardingLinkedTestAcceptance.VerifyAsync(client,(_,_)=>Task.CompletedTask,CancellationToken.None);
        Assert.AreEqual(1,receipt.PauseSubmissions);
        Assert.IsTrue(receipt.ConfirmedIndividualStopped && receipt.SameSavedLinkRestored && receipt.CatalogBindingsUnchanged);
        Assert.IsTrue(receipt.NoSend); Assert.IsFalse(receipt.NewQr);
        Assert.AreEqual(1,receipt.FirstEligibleGroups);Assert.AreEqual(1,receipt.RestoredEligibleGroups);
        Assert.AreEqual(0,handler.Remaining);
        string output=System.Text.Json.JsonSerializer.Serialize(receipt);
        Assert.IsFalse(output.Contains("fixture",StringComparison.Ordinal) || output.Contains("news",StringComparison.Ordinal));
    }

    [TestMethod]
    public async Task AmbiguousSelectionAndUnconfirmedPauseFailWithoutAnotherLifecycleAction()
    {
        using (Fixture handler = new([Get("/accounts",Listed.Replace(
            "{\"alias\":\"fixture\",\"status\":\"Linked\"}",
            "{\"alias\":\"fixture\",\"status\":\"Linked\"},{\"alias\":\"other\",\"status\":\"Linked\"}",
            StringComparison.Ordinal))]))
        using (HttpClient client = Client(handler))
        {
            await MustFail(client);
            Assert.AreEqual(0,handler.Remaining);
        }
        using Fixture unresolved = new([
            Get("/accounts",Listed), Get(Account+"/groups",Saved), Post(Account+"/groups/check",Groups),
            Status("Linked"), Post(Account+"/pause","{\"alias\":\"fixture\",\"status\":\"Pausing\"}"),
            ..Enumerable.Repeat(Status("Pausing"),48)
        ]);
        using HttpClient second = Client(unresolved);
        await MustFail(second);
        Assert.AreEqual(0,unresolved.Remaining);
        using Fixture browserRejected = new([
            Get("/accounts",Listed), Get(Account+"/groups",Saved), Post(Account+"/groups/check",Groups),
            Status("Linked"), Post(Account+"/pause","{\"alias\":\"fixture\",\"status\":\"Pausing\"}"),
            Status("PauseUnconfirmed")
        ]);
        using HttpClient third = Client(browserRejected);
        await MustFail(third);
        Assert.AreEqual(0,browserRejected.Remaining);
    }

    [TestMethod]
    public async Task GroupsOnlyDiagnosisNeverSubmitsPauseAndExportsOnlyFixedAggregate()
    {
        using Fixture handler = new([
            Get("/accounts",Listed), Get(Account+"/groups",Saved),
            new Step("POST",Account+"/groups/check",HttpStatusCode.ServiceUnavailable,"{\"code\":\"groups-loading\"}"),
            Post(Account+"/groups/check",Groups),Status("Linked"),Get(Account+"/groups",Saved)
        ]);
        using HttpClient client=Client(handler);
        var receipt=await OnboardingLinkedTestAcceptance.VerifyAsync(client,(_,_)=>Task.CompletedTask,
            CancellationToken.None,groupsOnly:true);
        Assert.AreEqual("groups-only",receipt.Mode);
        Assert.AreEqual(0,receipt.PauseSubmissions);
        Assert.IsTrue(receipt.SameSavedLinkVerified && receipt.NoSend);
        Assert.IsFalse(receipt.ConfirmedIndividualStopped || receipt.SameSavedLinkRestored || receipt.NewQr);
        Assert.AreEqual(0,handler.Remaining);
    }

    [TestMethod]
    public async Task GroupFailureIdentifiesProviderPhaseAndInitialVersusRestoredWithoutPrivateData()
    {
        using Fixture failed = new([
            Get("/accounts",Listed),Get(Account+"/groups",Saved),
            new Step("POST",Account+"/groups/check",HttpStatusCode.ServiceUnavailable,
                "{\"code\":\"group-provider-count-read\"}")
        ]);
        using HttpClient client=Client(failed);
        var detail=await Assert.ThrowsAsync<OnboardingLinkedTestAcceptance.Unconfirmed>(()=>
            OnboardingLinkedTestAcceptance.VerifyAsync(client,(_,_)=>Task.CompletedTask,CancellationToken.None,groupsOnly:true));
        Assert.AreEqual("initial-group-http",detail.Stage);
        Assert.AreEqual(503,detail.HttpStatus);
        Assert.AreEqual("group-provider-count-read",detail.ProviderCode);
        Assert.AreEqual(0,failed.Remaining);

        using Fixture restored = new([
            Get("/accounts",Listed),Get(Account+"/groups",Saved),Post(Account+"/groups/check",Groups),Status("Linked"),
            Post(Account+"/pause","{\"alias\":\"fixture\",\"status\":\"Pausing\"}"),Status("Stopped"),
            Post(Account+"/groups/check","{\"saved\":[{\"alias\":\"news\",\"selectable\":false}],\"available\":[]}")
        ]);
        using HttpClient second=Client(restored);
        var missing=await Assert.ThrowsAsync<OnboardingLinkedTestAcceptance.Unconfirmed>(()=>
            OnboardingLinkedTestAcceptance.VerifyAsync(second,(_,_)=>Task.CompletedTask,CancellationToken.None));
        Assert.AreEqual("restored-group-empty",missing.Stage);
        Assert.AreEqual(1,missing.SavedAliases);
        Assert.AreEqual(0,missing.EligibleGroups);
        Assert.AreEqual(0,missing.SelectableSavedAliases);
        Assert.AreEqual(1,missing.InitialEligibleGroups);
        Assert.AreEqual(true,missing.ConfirmedIndividualStopped);
        Assert.AreEqual(1,missing.PauseSubmissions);
        Assert.AreEqual(0,restored.Remaining);
    }

    [TestMethod]
    public async Task RestoredResumeFailureReportsExactStageAndVerifiedPartialStopWithoutRetry()
    {
        using Fixture fixture = new([
            Get("/accounts",Listed),Get(Account+"/groups",Saved),Post(Account+"/groups/check",Groups),Status("Linked"),
            Post(Account+"/pause","""{"alias":"fixture","status":"Pausing"}"""),Status("Stopped"),
            new Step("POST",Account+"/groups/check",HttpStatusCode.ServiceUnavailable,
                """{"code":"group-resume-submission"}""")
        ]);
        using HttpClient client=Client(fixture);
        var result=await Assert.ThrowsAsync<OnboardingLinkedTestAcceptance.Unconfirmed>(()=>
            OnboardingLinkedTestAcceptance.VerifyAsync(client,(_,_)=>Task.CompletedTask,CancellationToken.None));
        Assert.AreEqual("restored-group-http",result.Stage);
        Assert.AreEqual("group-resume-submission",result.ProviderCode);
        Assert.AreEqual(true,result.ConfirmedIndividualStopped);
        Assert.AreEqual(1,result.PauseSubmissions);
        Assert.AreEqual(1,result.InitialEligibleGroups);
        Assert.AreEqual(0,fixture.Remaining);
    }

    private static async Task MustFail(HttpClient client)
    {
        try
        {
            _=await OnboardingLinkedTestAcceptance.VerifyAsync(client,(_,_)=>Task.CompletedTask,CancellationToken.None);
            Assert.Fail("Expected fixed scope or stop proof refusal.");
        }
        catch(Exception error) when(error.Message=="Linked TEST acceptance unconfirmed.") { }
    }

    private static HttpClient Client(Fixture handler) => new(handler) { BaseAddress=new Uri("http://127.0.0.1:8080") };
    private static Step Get(string path,string body)=>new("GET",path,HttpStatusCode.OK,body);
    private static Step Post(string path,string body)=>new("POST",path,HttpStatusCode.OK,body);
    private static Step Status(string state)=>Post(Account+"/status","{\"alias\":\"fixture\",\"status\":\""+state+"\"}");
    private sealed record Step(string Method,string Path,HttpStatusCode Status,string Body);
    private sealed class Fixture(IEnumerable<Step> steps):HttpMessageHandler
    {
        private readonly Queue<Step> expected=new(steps);
        internal int Remaining=>expected.Count;
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Assert.IsTrue(expected.TryDequeue(out Step? step),"Unexpected HTTP call");
            Assert.IsNotNull(step);
            Assert.AreEqual("127.0.0.1",request.RequestUri!.Host);
            Assert.AreEqual(Api+step.Path,request.RequestUri.PathAndQuery);
            Assert.AreEqual(step.Method,request.Method.Method);
            if(step.Method=="POST")
            {
                Assert.AreEqual("onboarding",request.Headers.GetValues("X-Intelliman-Operation").Single());
                Assert.AreEqual("{}",await request.Content!.ReadAsStringAsync(token));
            }
            return new HttpResponseMessage(step.Status) { Content=new StringContent(step.Body,
                Encoding.UTF8,"application/json") };
        }
    }
}
