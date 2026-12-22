// IM-111 (#17). Invoked only by the standalone TEST storage check.
using Azure.Core;
using Azure.Core.Pipeline;
using Azure.Identity;

namespace Intelliman.EdgeStorageCheck;

internal static partial class Program
{
    private const string Token = "/run/intelliman-identity/token";

    public static async Task<int> Main(string[] args)
    {
        StorageCheck? check = null;
        try
        {
            if (args is ["TEST", "sign-in", "storage" or "publisher"] && Console.IsInputRedirected)
            {
                using CancellationTokenSource signInDeadline = new(TimeSpan.FromSeconds(45));
                using var handler = NoRedirectHandler();
                await EdgeSignIn.CheckAsync(args[2], Console.OpenStandardInput(), handler, signInDeadline.Token);
                Console.WriteLine("TEST " + args[2] + " sign-in verified");
                return 0;
            }

            if (args is ["TEST", "page-preflight"] && Console.IsInputRedirected && OperatingSystem.IsLinux())
            {
                return await PagePreflight.RunAsync(Console.OpenStandardInput());
            }

            bool readReader = args is ["TEST", "reader-readback"] && Console.IsInputRedirected;
            bool readPage = args is ["TEST", "page-readback"] && Console.IsInputRedirected;
            bool piped = args is ["TEST", "mac-storage", "verify" or "inspect", _] && Console.IsInputRedirected;
            if (!OperatingSystem.IsLinux()
                || (!readReader && !readPage && ((!piped && args is not ["TEST", "verify" or "inspect", _])
                    || !ValidProbe(args[^1]))))
            {
                return 2;
            }

            using CancellationTokenSource deadline = new(TimeSpan.FromSeconds(60));
            ReaderTrial? trial = readReader ? await ReaderTrial.ReadAsync(Console.OpenStandardInput(), deadline.Token) : null;
            PageTrial? page = readPage ? await PageTrial.ReadAsync(Console.OpenStandardInput(), deadline.Token) : null;
            using HttpClientTransport transport = CreateTransport();
            TokenCredential credential;
            if (piped)
            {
                using var handler = NoRedirectHandler();
                credential = await EdgeSignIn.StorageAsync(Console.OpenStandardInput(), handler, deadline.Token);
            }
            else
            {
                if (Environment.GetEnvironmentVariable("AZURE_FEDERATED_TOKEN_FILE") != Token
                    || Environment.GetEnvironmentVariable("AZURE_AUTHORITY_HOST") != "https://login.microsoftonline.com/"
                    || !File.Exists(Token))
                {
                    return 2;
                }
                credential = new WorkloadIdentityCredential(new WorkloadIdentityCredentialOptions
                {
                    ClientId = RequiredId("AZURE_CLIENT_ID"),
                    TenantId = RequiredId("AZURE_TENANT_ID"),
                    AuthorityHost = AzureAuthorityHosts.AzurePublicCloud,
                    TokenFilePath = Token,
                    Retry = { MaxRetries = 0 },
                    Transport = transport
                });
            }
            if (trial is not null || page is not null)
            {
                using HttpClientTransport reads = CreateReadOnlyTransport();
                var (tables, media) = CreateClients(credential, reads);
                if (trial is not null)
                {
                    await ReaderReadback.CheckAsync(trial, tables, media, deadline.Token);
                    Console.WriteLine(ReaderReadback.Success);
                }
                else
                {
                    await ReaderReadback.CheckAsync(page!, tables, media, deadline.Token);
                    Console.WriteLine(ReaderReadback.PageSuccess);
                }
                return 0;
            }
            check = CreateCheck(credential, transport, Guid.ParseExact(args[^1], "N"));
            await check.RunAsync(args[^2] == "inspect", Console.Out, deadline.Token);
            return 0;
        }
        catch (Exception)
        {
            // Exceptions may contain resource paths, headers or identity details.
            Console.WriteLine("STOP " + (check?.Stage ?? "setup"));
            return 2;
        }
    }

    private static bool ValidProbe(string value)
        => Guid.TryParseExact(value, "N", out Guid id) && id.Version == 4 && id.Variant is >= 8 and <= 11;

    private static string RequiredId(string name)
        => Guid.TryParseExact(Environment.GetEnvironmentVariable(name), "D", out Guid id) && id != Guid.Empty
            ? id.ToString("D") : throw new InvalidDataException();
}
