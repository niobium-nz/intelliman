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
            if (args is not ["TEST", "verify" or "inspect", string run]
                || !Guid.TryParseExact(run, "N", out Guid id) || id.Version != 4 || id.Variant is < 8 or > 11
                || !OperatingSystem.IsLinux() || Environment.GetEnvironmentVariable("AZURE_FEDERATED_TOKEN_FILE") != Token
                || Environment.GetEnvironmentVariable("AZURE_AUTHORITY_HOST") != "https://login.microsoftonline.com/"
                || !File.Exists(Token))
            {
                return 2;
            }

            using CancellationTokenSource deadline = new(TimeSpan.FromSeconds(60));
            using HttpClientTransport transport = new(new HttpClientHandler
            {
                UseProxy = false, UseCookies = false, AllowAutoRedirect = false
            });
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

    private static string RequiredId(string name)
        => Guid.TryParseExact(Environment.GetEnvironmentVariable(name), "D", out Guid id) && id != Guid.Empty
            ? id.ToString("D") : throw new InvalidDataException();
}
