using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using Intelliman.Server.Direct;
using Intelliman.Server.Onboarding;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;
using Niobium.WhatsApp.Waha;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Store = Intelliman.Server.Tests.WhatsAppOnboardingTests.Store;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class LegacyGroupManagerTests
{
    private static readonly CancellationToken Token = CancellationToken.None;

    [TestMethod]
    public async Task SavesANewAliasWithoutRenamingOrOverwritingLegacySettings()
    {
        Store store = new();
        LegacyLiveGroupSnapshot seen = new("fixture-account",
            [new("100@g.us", "Existing", 8, null), new("200@g.us", "Another", 3, null)]);
        LegacyGroupManager groups = new(store, _ => Task.FromResult(seen), "sender",
            [new("Original-News", "100@g.us")]);
        GroupInventory first = await groups.InventoryAsync(Token);
        Assert.AreEqual("Original-News", first.Saved.Single().Alias);
        string second = first.Available.Single(x => x.Name == "Another").Choice;
        GroupView added = await groups.AddAsync("new-alias", second, Token);
        Assert.IsTrue(added.Selectable);
        CollectionAssert.AreEquivalent(new[] { "Original-News", "new-alias" },
            (await groups.InventoryAsync(Token)).Saved.Select(x => x.Alias).ToArray());
        await ConflictAsync(() => groups.AddAsync("original-news", second, Token));
        await ConflictAsync(() => groups.AddAsync("NEW-ALIAS", second, Token));
        Assert.AreEqual("200@g.us", (await store.GroupsAsync("sender", Token)).Single().Address);
    }

    [TestMethod]
    public async Task SelectionIsBoundToTheCurrentlyVerifiedExistingAccountAndGroupAccess()
    {
        Store store = new();
        LegacyLiveGroupSnapshot seen = new("fixture-account", [new("100@g.us", "Existing", 8, null)]);
        LegacyGroupManager groups = new(store, _ => Task.FromResult(seen), "sender", []);
        string choice = (await groups.InventoryAsync(Token)).Available.Single().Choice;
        seen = seen with { VerifiedIdentity = "different-account" };
        await ConflictAsync(() => groups.AddAsync("news", choice, Token));
        seen = seen with { VerifiedIdentity = "fixture-account", ReceivingGroups = [] };
        await ConflictAsync(() => groups.AddAsync("news", choice, Token));
        Assert.AreEqual(0, (await store.GroupsAsync("sender", Token)).Count);
    }

    [TestMethod]
    public async Task UnverifiedOriginalRuntimeNeverReadsCatalogOrReportsAnAliasCollision()
    {
        TrackingStore store = new();
        store.Bindings["sender"] = new("sender","ordinary-slot",LinkState.Linked,"fictional-owner");
        LegacyGroupManager groups = new(store, _ => throw new OnboardingException(OnboardingProblem.Unavailable),
            "sender",[new("installed","100@g.us")]);
        foreach (Func<Task> action in new Func<Task>[] {()=>groups.InventoryAsync(Token),()=>groups.AddAsync("installed","ignored",Token)})
        {
            var error=await Assert.ThrowsExactlyAsync<OnboardingException>(action);
            Assert.AreEqual(OnboardingProblem.Unavailable,error.Problem);
        }
        Assert.AreEqual(0,store.Reads+store.Writes);
    }

    [TestMethod]
    [DataRow("Pending",null)]
    [DataRow("Cancelled",null)]
    [DataRow("Linked","different-owner")]
    [DataRow("Linked","fictional-owner")]
    public async Task OrdinaryBindingAtCanonicalAliasNeverSharesHistoricalCatalog(string state,string? identity)
    {
        TrackingStore store = new();
        store.Bindings["sender"]=new("sender","ordinary-slot",Enum.Parse<LinkState>(state),identity);
        LegacyGroupManager groups = new(store,_=>Task.FromResult(Owned()),"Sender",[]);
        await ConflictAsync(()=>groups.InventoryAsync(Token));
        await ConflictAsync(()=>groups.AddAsync("news","ignored",Token));
        Assert.AreEqual(4,store.AccountReads);
        Assert.AreEqual(0,store.GroupReads+store.Writes);
    }

    [TestMethod]
    public async Task LegacyAbsenceRecheckedBeforeConditionalAliasInsert()
    {
        TrackingStore store = new();
        LegacyGroupManager groups=new(store,_=>Task.FromResult(Owned()),"sender",[]);
        var choice=(await groups.InventoryAsync(Token)).Available.Single().Choice;
        Assert.AreEqual(0,store.Writes);
        int initial=store.AccountReads;
        store.Lookup=(_,read)=>read>=initial+2?new("sender","new-owner-slot",LinkState.Pending,null):null;
        await ConflictAsync(()=>groups.AddAsync("news",choice,Token));
        Assert.AreEqual(0,store.Writes);
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task MappedLegacyGroupGuardRefusesForeignAuthorityBeforeCatalogOrInventory(string stage)
    {
        TrackingStore store=new(); int inspections=0;
        string alias="fixture-"+stage.ToLowerInvariant();
        var manager=new LegacyGroupManager(store,_=>{inspections++;return Task.FromResult(Owned());},alias,[]);
        var b=WebApplication.CreateSlimBuilder();
        b.WebHost.UseTestServer();
        // Only this isolated TestServer fixture admits the fictional outer Host
        // to the actual mapped legacy group guard.
        b.Configuration["AllowedHosts"]="localhost;fictional-external.invalid";
        b.Services.AddSingleton(manager);
        b.Services.AddSingleton<IWahaSession>(new UncalledSession());
        await using var app=b.Build();
        app.Use((http,next)=>{http.Connection.RemoteIpAddress=IPAddress.Loopback;return next(http);});
        new SessionOperator(alias,new string('a',64)).Map(app);
        await app.StartAsync();
        using var client=app.GetTestClient();
        client.BaseAddress=new Uri("http://localhost");
        string path="/operator/whatsapp/"+alias+"/legacy-catalog/groups";
        Assert.AreEqual(HttpStatusCode.NotFound,(await client.GetAsync(path)).StatusCode);
        client.DefaultRequestHeaders.Authorization=new AuthenticationHeaderValue("Bearer",new string('a',64));
        foreach(var (host,header) in new (string,string?)[] {("fictional-external.invalid",null),("localhost","X-Forwarded-Host"),
            ("localhost","Forwarded"),("localhost","X-Forwarded-For")})
        foreach(string method in new[]{"GET","POST"})
        {
            using var req=new HttpRequestMessage(new HttpMethod(method),new Uri("http://"+host+path));
            req.Headers.Host=host;
            if(header is not null)req.Headers.TryAddWithoutValidation(header,"localhost");
            if(method=="POST")
            {
                req.Headers.Add("X-Intelliman-Operation","onboarding");
                req.Content=new StringContent(JsonSerializer.Serialize(new {alias="new",choice="fictional"}),Encoding.UTF8,"application/json");
            }
            using var denied=await client.SendAsync(req);
            Assert.AreEqual(HttpStatusCode.NotFound,denied.StatusCode,host+"/"+header+"/"+method);
        }
        Assert.AreEqual(0,inspections+store.Reads+store.Writes);
        using var read=await client.GetAsync(path);
        Assert.AreEqual(HttpStatusCode.OK,read.StatusCode);
        var inventory=await read.Content.ReadFromJsonAsync<GroupInventory>();
        Assert.IsNotNull(inventory);
        using var submit=new HttpRequestMessage(HttpMethod.Post,path)
        {Content=new StringContent(JsonSerializer.Serialize(new {alias="new",choice=inventory.Available.Single().Choice}),Encoding.UTF8,"application/json")};
        submit.Headers.Add("X-Intelliman-Operation","onboarding");
        using var created=await client.SendAsync(submit);
        Assert.AreEqual(HttpStatusCode.OK,created.StatusCode);
        Assert.AreEqual(2,inspections);
        Assert.AreEqual(1,store.Writes);
    }

    private static LegacyLiveGroupSnapshot Owned()=>new("fictional-owner",[new("100@g.us","Existing",8,null)]);
    private sealed class TrackingStore:IOnboardingStore
    {
        internal int AccountReads,GroupReads,Writes;
        internal int Reads=>AccountReads+GroupReads;
        internal readonly Dictionary<string,AccountBinding> Bindings=new(StringComparer.Ordinal);
        private readonly Dictionary<(string,string),GroupBinding> groups=new();
        internal Func<string,int,AccountBinding?>? Lookup;
        public Task<AccountBinding?> AccountAsync(string alias,CancellationToken token)
        {
            AccountReads++;
            return Task.FromResult(Lookup is null?Bindings.GetValueOrDefault(alias):Lookup(alias,AccountReads));
        }
        public Task<IReadOnlyList<AccountBinding>> AccountsAsync(CancellationToken token)=>throw new AssertFailedException("No account enumeration.");
        public Task InsertAccountAsync(AccountBinding account,CancellationToken token)=>throw new AssertFailedException("No account creation.");
        public Task UpdateAccountAsync(AccountBinding current,AccountBinding next,CancellationToken token)=>throw new AssertFailedException("No account mutation.");
        public Task<IReadOnlyList<GroupBinding>> GroupsAsync(string accountAlias,CancellationToken token)
        { GroupReads++;return Task.FromResult<IReadOnlyList<GroupBinding>>(groups.Values.Where(g=>g.AccountAlias==accountAlias).ToArray());}
        public Task InsertGroupAsync(GroupBinding group,CancellationToken token)
        { Writes++;Assert.IsTrue(groups.TryAdd((group.AccountAlias,group.Alias),group));return Task.CompletedTask;}
    }
    private sealed class UncalledSession:IWahaSession
    {
        public Task VerifyRuntimeAsync(CancellationToken token=default)=>throw new AssertFailedException("No normal session operation.");
        public Task<WahaSessionState> GetStatusAsync(CancellationToken token=default)=>throw new AssertFailedException("No status.");
        public Task<byte[]> GetQrPngAsync(CancellationToken token=default)=>throw new AssertFailedException("No QR.");
        public Task CreateStoppedAsync(CancellationToken token=default)=>throw new AssertFailedException("No new session.");
        public Task StartAsync(CancellationToken token=default)=>throw new AssertFailedException("No start.");
        public Task StopAsync(CancellationToken token=default)=>throw new AssertFailedException("No stop.");
    }

    private static async Task ConflictAsync(Func<Task> action)
    {
        OnboardingException caught = await Assert.ThrowsExactlyAsync<OnboardingException>(action);
        Assert.AreEqual(OnboardingProblem.Conflict, caught.Problem);
    }
}
