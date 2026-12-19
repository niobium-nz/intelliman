// IM-111 (#17). Invoked only by the standalone TEST storage check.
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Azure.Identity;
using Azure.Storage.Blobs;
using Intelliman.Contracts.Direct;

namespace Intelliman.EdgeStorageCheck;

internal static class Program
{
    private const string Account = "intellimanstdtest";
    private const string Token = "/run/intelliman-identity/token";

    public static async Task<int> Main(string[] args)
    {
        StorageCheck? check = null;
        try
        {
            if (args is ["TEST", "sign-in", "storage" or "publisher"] && Console.IsInputRedirected)
            {
                using CancellationTokenSource signInDeadline = new(TimeSpan.FromSeconds(45));
                using var handler = new HttpClientHandler
                {
                    UseProxy = false, UseCookies = false, AllowAutoRedirect = false,
                };
                await EdgeSignIn.CheckAsync(args[2], Console.OpenStandardInput(), handler, signInDeadline.Token);
                Console.WriteLine("TEST " + args[2] + " sign-in verified");
                return 0;
            }

            if (args is not ["TEST", "verify" or "inspect", string run]
                || !Guid.TryParseExact(run, "N", out Guid id) || id.Version != 4 || id.Variant is < 8 or > 11
                || !OperatingSystem.IsLinux() || Environment.GetEnvironmentVariable("AZURE_FEDERATED_TOKEN_FILE") != Token
                || Environment.GetEnvironmentVariable("AZURE_AUTHORITY_HOST") != "https://login.microsoftonline.com/"
                || !File.Exists(Token))
            {
                return 2;
            }

            using CancellationTokenSource deadline = new(TimeSpan.FromSeconds(60));
            using HttpClientTransport transport = CreateTransport();
            WorkloadIdentityCredential credential = new(new WorkloadIdentityCredentialOptions
            {
                ClientId = RequiredId("AZURE_CLIENT_ID"),
                TenantId = RequiredId("AZURE_TENANT_ID"),
                AuthorityHost = AzureAuthorityHosts.AzurePublicCloud,
                TokenFilePath = Token,
                Retry = { MaxRetries = 0 },
                Transport = transport
            });
            TableServiceClient tables = new(new Uri($"https://{Account}.table.core.windows.net"), credential,
                new TableClientOptions { Retry = { MaxRetries = 0 }, Transport = transport });
            BlobServiceClient blobs = new(new Uri($"https://{Account}.blob.core.windows.net"), credential,
                new BlobClientOptions { Retry = { MaxRetries = 0 }, Transport = transport });
            check = new StorageCheck(tables, blobs.GetBlobContainerClient(MediaReference.Container), id);
            await check.RunAsync(args[1] == "inspect", Console.Out, deadline.Token);
            return 0;
        }
        catch (Exception)
        {
            // Exceptions may contain resource paths, headers or identity details.
            Console.WriteLine("STOP " + (check?.Stage ?? "setup"));
            return 2;
        }
    }

    internal static HttpClientTransport CreateTransport() => new(new SingleAttemptHandler());

    // A zero Azure retry budget alone does not stop SocketsHttpHandler from replaying
    // a bodyless DELETE on EOF. Use an explicit empty body and no 100-continue handshake.
    private sealed class SingleAttemptHandler() : DelegatingHandler(new HttpClientHandler
    {
        UseProxy = false, UseCookies = false, AllowAutoRedirect = false
    })
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            if (request.Method != HttpMethod.Get && request.Method != HttpMethod.Head)
            {
                request.Version = System.Net.HttpVersion.Version11;
                request.VersionPolicy = HttpVersionPolicy.RequestVersionExact;
                request.Headers.ExpectContinue = false;
                request.Content ??= new ByteArrayContent([]);
            }
            return base.SendAsync(request, token);
        }
    }

    private static string RequiredId(string name)
        => Guid.TryParseExact(Environment.GetEnvironmentVariable(name), "D", out Guid id) && id != Guid.Empty
            ? id.ToString("D") : throw new InvalidDataException();
}
