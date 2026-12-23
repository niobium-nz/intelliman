using Azure.Core;
using Azure.Identity;

namespace Intelliman.Server.Direct;

// A one-role workload token exchange in a disposable operator-owned container.
// No provider, queue, app host or credential value is printed.
internal static class EdgeIdentityCommand
{
    private const string Token = "/run/intelliman-identity/token";

    internal static Task<int> ExecuteAsync(string[] args)
    {
        IConfiguration settings = new ConfigurationBuilder().AddEnvironmentVariables().Build();
        return RunAsync(args, settings, Console.Out, (tenant, client) => new WorkloadIdentityCredential(new()
        {
            TenantId = tenant.ToString("D"), ClientId = client.ToString("D"), TokenFilePath = Token,
            AuthorityHost = AzureAuthorityHosts.AzurePublicCloud, DisableInstanceDiscovery = true,
            Retry = { MaxRetries = 0 }
        }));
    }

    internal static async Task<int> RunAsync(string[] args, IConfiguration settings, TextWriter output,
        Func<Guid, Guid, TokenCredential> factory)
    {
        if (args is not ["--edge-identity", "TEST" or "PROD", "storage" or "publisher"]
            || settings["Intelliman:Environment"] != args[1] || settings["Intelliman:Role"] != "Edge"
            || settings["AZURE_AUTHORITY_HOST"] != "https://login.microsoftonline.com/"
            || settings["AZURE_FEDERATED_TOKEN_FILE"] != Token
            || !Guid.TryParseExact(settings["AZURE_TENANT_ID"], "D", out Guid tenant) || tenant == Guid.Empty
            || !Guid.TryParseExact(settings["AZURE_CLIENT_ID"], "D", out Guid client) || client == Guid.Empty || client == tenant)
        {
            output.WriteLine("Edge identity check rejected. No exchange requested.");
            return 2;
        }

        try
        {
            using CancellationTokenSource deadline = new(TimeSpan.FromSeconds(45));
            string scope = args[2] == "storage" ? "https://storage.azure.com/.default" : "https://servicebus.azure.net/.default";
            AccessToken token = await factory(tenant, client).GetTokenAsync(new TokenRequestContext([scope]), deadline.Token);
            if (string.IsNullOrEmpty(token.Token) || token.ExpiresOn <= DateTimeOffset.UtcNow)
            {
                throw new InvalidDataException();
            }
            output.WriteLine($"{args[1]} {args[2]} identity exchange verified. No data operation requested.");
            return 0;
        }
        catch (Exception)
        {
            output.WriteLine("Edge identity exchange unavailable. No data operation requested.");
            return 2;
        }
    }
}
