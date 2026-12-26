using System.Net;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text;
using Intelliman.Server.Onboarding;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class LegacySenderCatalogInventoryTests
{
    [TestMethod]
    public async Task ReadsOnlyTheLocalOwnedExistingOperatorGroupMetadata()
    {
        using Fixture fixture = new();
        using LegacySenderCatalogInventory runtime = new(Fixture.Key, Fixture.Fingerprint, fixture);
        LegacyLiveGroupSnapshot found = await runtime.ReadAsync(CancellationToken.None);
        Assert.AreEqual("44@c.us", found.VerifiedIdentity);
        Assert.AreEqual(new RuntimeGroup("111@g.us", "Ordinary group", 2, null), found.ReceivingGroups.Single());
        Assert.AreEqual(1, fixture.Calls);
    }

    [TestMethod]
    [DataRow("ownership")]
    [DataRow("inactive")]
    [DataRow("malformed")]
    [DataRow("count")]
    [DataRow("different-account")]
    public async Task RefusesAnInactiveUnownedOrInconsistentExistingLink(string mode)
    {
        using Fixture fixture = new() { Mode = mode };
        using LegacySenderCatalogInventory runtime = new(Fixture.Key, Fixture.Fingerprint, fixture);
        OnboardingException ex = await Assert.ThrowsExactlyAsync<OnboardingException>(
            () => runtime.ReadAsync(CancellationToken.None));
        Assert.AreEqual(OnboardingProblem.Unavailable, ex.Problem);
    }

    private sealed class Fixture : HttpMessageHandler
    {
        internal static readonly string Key = new('a', 64);
        internal static readonly string Fingerprint = Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes("44@c.us")));
        internal string? Mode { get; init; }
        internal int Calls { get; private set; }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Calls++;
            Assert.AreEqual(HttpMethod.Get, request.Method);
            Assert.AreEqual("http://127.0.0.1:3000/api/intelliman/legacy-catalog-inventory", request.RequestUri!.AbsoluteUri);
            Assert.AreEqual(Key, request.Headers.GetValues("X-Api-Key").Single());
            HttpResponseMessage result = new(Mode == "inactive" ? HttpStatusCode.ServiceUnavailable : HttpStatusCode.OK);
            if (Mode != "ownership")
            {
                result.Headers.Add("X-Intelliman-Guard", "owned-v1");
            }

            result.Content = Mode == "malformed" ? JsonContent.Create(new { invalid = true })
                : JsonContent.Create(new
                {
                    account = new { id = Mode == "different-account" ? "45@s.whatsapp.net" : "44@s.whatsapp.net" },
                    count = new { count = Mode == "count" ? 2 : 1 },
                    groups = new Dictionary<string, object>
                    {
                        ["111@g.us"] = new { id = "111@g.us", subject = "Ordinary group", announce = false,
                            participants = new[] { new { id = "44@c.us" }, new { id = "77@c.us" } } }
                    }
                });
            return Task.FromResult(result);
        }
    }
}
