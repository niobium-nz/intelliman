using Intelliman.Contracts.Configuration;
using Intelliman.Core.Hosting;
using Intelliman.Server.Direct;
using Intelliman.Server.Onboarding;
using Microsoft.AspNetCore.Builder;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class LegacySenderCatalogScopeTests
{
    private const string Legacy = "Intelliman:WhatsApp:LegacyCatalog:";
    private static readonly string Client = "11111111-1111-1111-1111-111111111111";
    private static string App(string label) => "fixture-" + label.ToLowerInvariant() + "-sender";
    private static string Table(string label) => "https://fixture" + label.ToLowerInvariant() + ".table.core.windows.net/";

    private static Dictionary<string,string?> Settings(string label) => new()
    {
        ["Intelliman:Environment"] = label,
        ["Intelliman:Role"] = "Dispatcher",
        ["Intelliman:Relay:Enabled"]="true",
        ["Intelliman:Dispatch:Enabled"]="false",
        ["Intelliman:WhatsApp:Runtime:Enabled"]="true",
        ["Intelliman:WhatsApp:AccountAlias"]="sender",
        ["Intelliman:WhatsApp:CatalogAccountFingerprint"]=new string('c',64),
        ["Intelliman:Storage:ApplicationState"]=Table(label),
        ["Intelliman:Storage:Media"]="https://fixture"+label.ToLowerInvariant()+".blob.core.windows.net/",
        [Legacy+"Enabled"]="true",
        [Legacy+"Environment"]=label,
        [Legacy+"OwningAppName"]=App(label),
        [Legacy+"TableEndpoint"]=Table(label),
        [Legacy+"ClientId"]=Client,
        ["AZURE_CLIENT_ID"]=Client,
        ["WHATSAPP_SENDER_GUARD_KEY"]=new string('a',64),
        ["WHATSAPP_SENDER_OPERATOR_KEY"]=new string('b',64)
    };

    private static HostProfile Profile(string label,HostRole role=HostRole.Dispatcher) => HostProfile.Create(new IntellimanOptions
    { Environment=Enum.Parse<DeploymentEnvironment>(label,true),Role=role,PipelineMode=PipelineMode.Direct });

    private static WebApplicationBuilder Build(Dictionary<string,string?> values)
    {
        var b=WebApplication.CreateSlimBuilder();
        b.Configuration.Sources.Clear();
        b.Configuration.AddInMemoryCollection(values);
        return b;
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public void SameActualSenderRegistrationQualifiesOnlyConfiguredPrivateLegacyScope(string label)
    {
        var b=Build(Settings(label));
        b.AddSenderRuntime(b.Configuration.GetSection("Intelliman"),Profile(label),()=>App(label));
        var descriptor=b.Services.Single(d=>d.ServiceType==typeof(LegacySenderCatalogScope));
        var scope=(LegacySenderCatalogScope)descriptor.ImplementationInstance!;
        Assert.AreEqual(new Uri(Table(label)),scope.TableEndpoint);
        Assert.AreEqual(Profile(label).Environment.ToString()+"-Sender",scope.Partition);
        Assert.AreEqual(Guid.Parse(Client),scope.ClientId);
        Assert.AreEqual("sender",scope.AccountAlias);
        Assert.AreEqual(new string('c',64),scope.Fingerprint);
        Assert.HasCount(1,b.Services.Where(d=>d.ServiceType==typeof(LegacyGroupManager)));
        Assert.IsFalse(b.Services.Any(d=>d.ServiceType==typeof(DispatchSubscription)));
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public void WrongScopeNativeAccountStorageOrCompetingRoleRefusesBeforeLegacyClientRegistration(string label)
    {
        var other=label=="TEST"?"PROD":"TEST";
        foreach(var (key,value) in new (string,string?)[] {
            (Legacy+"Environment",other),("Intelliman:Environment",other),
            (Legacy+"OwningAppName",App(other)),(Legacy+"OwningAppName",null),
            (Legacy+"ClientId","22222222-2222-2222-2222-222222222222"),("AZURE_CLIENT_ID",null),
            (Legacy+"TableEndpoint",Table(other)),(Legacy+"TableEndpoint",Table(label)+"?bad=true"),
            ("Intelliman:Storage:ApplicationState",null),("Intelliman:WhatsApp:CatalogAccountFingerprint",null),
            ("Intelliman:WhatsApp:AccountAlias","other/account"),("Intelliman:Dispatch:Enabled","true"),
            ("Intelliman:Relay:PublicationRecovery:Enabled","true"),("Intelliman:Relay:RecoveryControl:Enabled","true"),
            ("Intelliman:Relay:DurableDispatch:RepairExecution:Enabled","true"),("Intelliman:WhatsApp:Runtime:Enabled","false"),
            ("Intelliman:Relay:Enabled","false"),
            ("Intelliman:WhatsAppOnboarding:Enabled","true"),("Intelliman:OperatorProbe:Enabled","true"),
            ("Intelliman:DirectProbe:RunId","fixture"),("Intelliman:Invitation:Enabled","true") })
        {
            var input=Settings(label);
            input[key]=value;
            var b=Build(input);
            Assert.ThrowsExactly<InvalidOperationException>(()=>b.AddSenderRuntime(b.Configuration.GetSection("Intelliman"),
                Profile(label),()=>App(label)),key);
            Assert.IsFalse(b.Services.Any(d=>d.ServiceType==typeof(LegacyGroupManager)),key);
        }
        var crossed=Build(Settings(label));
        Assert.ThrowsExactly<InvalidOperationException>(()=>crossed.AddSenderRuntime(crossed.Configuration.GetSection("Intelliman"),
            Profile(label),()=>App(other)));
        var wrongRole=Build(Settings(label));
        Assert.ThrowsExactly<InvalidOperationException>(()=>wrongRole.AddSenderRuntime(wrongRole.Configuration.GetSection("Intelliman"),
            Profile(label,HostRole.Edge),()=>App(label)));

        var disabled=Settings(label);
        disabled[Legacy+"Enabled"]="false"; disabled.Remove(Legacy+"OwningAppName");
        var ordinary=Build(disabled);
        ordinary.AddSenderRuntime(ordinary.Configuration.GetSection("Intelliman"),Profile(label),()=>throw new AssertFailedException("Disabled compatibility read native metadata"));
        Assert.IsFalse(ordinary.Services.Any(d=>d.ServiceType==typeof(LegacyGroupManager)));
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task ActualDirectAndProgramDoNotSilentlyIgnoreExplicitCompatibility(string label)
    {
        var b=Build(Settings(label));
        Assert.IsTrue(b.AddDirect(Profile(label),()=>App(label)));
        Assert.HasCount(1,b.Services.Where(d=>d.ServiceType==typeof(LegacySenderCatalogScope)));

        foreach(string key in new[]{"Intelliman:Relay:Enabled","Intelliman:WhatsApp:Runtime:Enabled",
            "Intelliman:Relay:DurableDispatch:RepairExecution:Enabled"})
        {
            var values=Settings(label); values[key]=key.EndsWith("RepairExecution:Enabled",StringComparison.Ordinal)?"true":"false";
            var invalid=Build(values);
            Assert.ThrowsExactly<InvalidOperationException>(()=>invalid.AddDirect(Profile(label),
                ()=>throw new AssertFailedException("Invalid opt-in read native metadata.")),key);
            Assert.IsFalse(invalid.Services.Any(d=>d.ServiceType==typeof(LegacyGroupManager)));
        }
        var mixed=Settings(label);mixed["Intelliman:WhatsAppOnboarding:Enabled"]="true";
        await using var actual=new ScaffoldServerFactory("Production",mixed);
        Assert.ThrowsExactly<InvalidOperationException>(()=>actual.CreateClient());

        var ordinary=Settings(label);
        ordinary[Legacy+"Enabled"]="false";ordinary["Intelliman:Relay:Enabled"]="false";
        Assert.IsFalse(Build(ordinary).AddDirect(Profile(label),()=>throw new AssertFailedException("Disabled compatibility read native metadata.")));
    }

}
