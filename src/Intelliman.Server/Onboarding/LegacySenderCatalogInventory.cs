using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using Intelliman.Server.Direct;

namespace Intelliman.Server.Onboarding;

// Only the original operator can ask its own already-working supervisor for
// this inventory. It has no QR, start/stop, send or message history method.
internal sealed record LegacyLiveGroupSnapshot(string VerifiedIdentity, IReadOnlyList<RuntimeGroup> ReceivingGroups);

internal sealed class LegacySenderCatalogInventory : IDisposable
{
    private const int Maximum = 4 * 1024 * 1024 + 65536;
    private readonly HttpClient client;
    private readonly string key;
    private readonly byte[] fingerprint;

    internal LegacySenderCatalogInventory(string guardKey, string expectedFingerprint, HttpMessageHandler? fixture = null)
    {
        if (guardKey.Length != 64 || !guardKey.All(char.IsAsciiHexDigitLower))
        {
            throw new OnboardingException(OnboardingProblem.Invalid);
        }

        key = guardKey;
        fingerprint = Convert.FromHexString(CatalogAccountProof.RequireFingerprint(expectedFingerprint));
        GuardProof proof = new()
        {
            InnerHandler = fixture ?? new SocketsHttpHandler
            {
                UseCookies = false, UseProxy = false, AllowAutoRedirect = false,
                ConnectTimeout = TimeSpan.FromSeconds(3)
            }
        };
        client = new HttpClient(proof) { Timeout = TimeSpan.FromSeconds(20), MaxResponseContentBufferSize = Maximum };
    }

    internal async Task<LegacyLiveGroupSnapshot> ReadAsync(CancellationToken token)
    {
        try
        {
            using HttpRequestMessage message = new(HttpMethod.Get, "http://127.0.0.1:3000/api/intelliman/legacy-catalog-inventory");
            message.Headers.Add("X-Api-Key", key);
            message.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
            using HttpResponseMessage response = await client.SendAsync(message, token);
            if (!response.IsSuccessStatusCode || response.Content.Headers.ContentType?.MediaType != "application/json")
            {
                throw new OnboardingException(OnboardingProblem.Unavailable);
            }

            byte[] body = await response.Content.ReadAsByteArrayAsync(token);
            if (body.Length is < 2 or > Maximum)
            {
                throw new OnboardingException(OnboardingProblem.Unavailable);
            }

            LegacyLiveGroupSnapshot snapshot = WahaOnboardingRuntime.ParseOwnedLegacyInventory(body);
            if (!CryptographicOperations.FixedTimeEquals(fingerprint,
                SHA256.HashData(Encoding.UTF8.GetBytes(snapshot.VerifiedIdentity))))
                throw new OnboardingException(OnboardingProblem.Unavailable);
            return snapshot;
        }
        catch (HttpRequestException)
        {
            throw new OnboardingException(OnboardingProblem.Unavailable);
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested)
        {
            throw new OnboardingException(OnboardingProblem.Unavailable);
        }
    }

    public void Dispose() => client.Dispose();
}
