// IM-111 (#17). One TEST credential exchange. No resource client or token output.
using System.Globalization;
using System.Text;
using Azure.Core;
using Azure.Core.Pipeline;
using Azure.Identity;

namespace Intelliman.EdgeStorageCheck;

internal static class EdgeSignIn
{
    private const string StorageScope = "https://storage.azure.com/.default";

    internal static async Task CheckAsync(string role, Stream input, HttpMessageHandler handler, CancellationToken cancellation)
        => _ = await ExchangeAsync(role, input, handler, cancellation);

    internal static async Task<TokenCredential> StorageAsync(
        Stream input, HttpMessageHandler handler, CancellationToken cancellation)
    {
        var result = await ExchangeAsync("storage", input, handler, cancellation);
        // Leave enough lifetime for the entire guest deadline before starting
        // a probe, including its conditional cleanup.
        DateTimeOffset until = DateTimeOffset.UtcNow.AddSeconds(60);
        if (result.End <= until.ToUnixTimeSeconds() || result.Token.ExpiresOn <= until)
        {
            throw new InvalidDataException();
        }
        return new StorageOnly(result.Token, result.Start, result.End);
    }

    // Both storage clients share the one exchanged token. They cannot request a
    // different resource or trigger another exchange after an uncertain write.
    private sealed class StorageOnly(AccessToken token, long start, long end) : TokenCredential
    {
        public override AccessToken GetToken(TokenRequestContext context, CancellationToken cancellation)
        {
            cancellation.ThrowIfCancellationRequested();
            if (context.Scopes is not [StorageScope] || context.Claims is not null
                || !Current(start, end) || token.ExpiresOn <= DateTimeOffset.UtcNow)
            {
                throw new InvalidDataException();
            }
            return token;
        }

        public override ValueTask<AccessToken> GetTokenAsync(TokenRequestContext context, CancellationToken cancellation)
            => ValueTask.FromResult(GetToken(context, cancellation));
    }

    private static async Task<(AccessToken Token, long Start, long End)> ExchangeAsync(
        string role, Stream input, HttpMessageHandler handler, CancellationToken cancellation)
    {
        if (!OperatingSystem.IsLinux())
        {
            throw new PlatformNotSupportedException();
        }
        string scope = role switch
        {
            "storage" => StorageScope,
            "publisher" => "https://servicebus.azure.net/.default",
            _ => throw new InvalidDataException(),
        };

        byte[] buffer = new byte[34 * 1024];
        int count = await input.ReadAtLeastAsync(buffer, buffer.Length, false, cancellation);
        if (count == buffer.Length || Encoding.ASCII.GetString(buffer, 0, count).Split('\n')
                is not [string tenantText, string clientText, string lower, string upper, string assertion]
            || !Guid.TryParseExact(tenantText, "D", out Guid tenant) || tenant == Guid.Empty
            || !Guid.TryParseExact(clientText, "D", out Guid client) || client == Guid.Empty || client == tenant
            || !long.TryParse(lower, NumberStyles.None, CultureInfo.InvariantCulture, out long start)
            || !long.TryParse(upper, NumberStyles.None, CultureInfo.InvariantCulture, out long end)
            || start <= 0 || !Current(start, end) || assertion.Length > 32768
            || assertion.Split('.') is not [string header, string payload, string signature]
            || header.Length == 0 || payload.Length == 0 || signature.Length == 0
            || assertion.Any(c => !char.IsAsciiLetterOrDigit(c) && c is not ('.' or '-' or '_')))
        {
            throw new InvalidDataException();
        }

        // The Mac launches a read-only guest with /tmp backed by memory. The SDK
        // reads only this role's assertion from the private guest directory.
        DirectoryInfo work = Directory.CreateTempSubdirectory("edge-signin-");
        try
        {
            string path = Path.Combine(work.FullName, "token");
            await File.WriteAllTextAsync(path, assertion, cancellation);
            File.SetUnixFileMode(path, UnixFileMode.UserRead);
            using var guard = new ExchangeGuard(handler, tenant, start, end);
            using var transport = new HttpClientTransport(guard);
            WorkloadIdentityCredential credential = new(new WorkloadIdentityCredentialOptions
            {
                TenantId = tenant.ToString("D"),
                ClientId = client.ToString("D"),
                TokenFilePath = path,
                AuthorityHost = AzureAuthorityHosts.AzurePublicCloud,
                DisableInstanceDiscovery = true,
                Retry = { MaxRetries = 0 },
                Transport = transport,
            });
            AccessToken access = await credential.GetTokenAsync(new TokenRequestContext([scope]), cancellation);
            if (!guard.Confirmed || !Current(start, end) || string.IsNullOrWhiteSpace(access.Token)
                || access.ExpiresOn <= DateTimeOffset.UtcNow)
            {
                throw new InvalidDataException();
            }
            return (access, start, end);
        }
        finally
        {
            work.Delete(recursive: true);
        }
    }

    private static bool Current(long start, long end)
    {
        long now = DateTimeOffset.UtcNow.ToUnixTimeSeconds();
        return start <= now && now < end;
    }

    private sealed class ExchangeGuard(HttpMessageHandler inner, Guid tenant, long start, long end)
        : DelegatingHandler(inner)
    {
        private int attempts;
        internal bool Confirmed { get; private set; }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            if (Interlocked.Increment(ref attempts) != 1 || request.Method != HttpMethod.Post
                || request.RequestUri?.GetLeftPart(UriPartial.Path) != $"https://login.microsoftonline.com/{tenant:D}/oauth2/v2.0/token"
                || !Current(start, end))
            {
                throw new InvalidDataException();
            }

            request.Version = System.Net.HttpVersion.Version11;
            request.VersionPolicy = HttpVersionPolicy.RequestVersionExact;
            request.Headers.ExpectContinue = false;
            HttpResponseMessage response = await base.SendAsync(request, token);
            Confirmed = response.StatusCode == System.Net.HttpStatusCode.OK;
            return response;
        }
    }
}
