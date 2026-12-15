using System.Security.Claims;
using Azure.Storage;
using Azure.Storage.Blobs;
using Azure.Storage.Blobs.Models;
using Azure.Storage.Sas;
using Intelliman.Contracts.Poc;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.IdentityModel.JsonWebTokens;
using Niobium;
using Niobium.File.Blob;
using Niobium.Identity;

namespace Intelliman.Server.Tests;

// Local Azurite only. Never bind the host's Azure configuration or use DefaultAzureCredential.
internal sealed class AzuriteLab(string sas) : IAuthenticator
{
    private const string Account = "devstoreaccount1";
    private const string Resource = Account + ".blob.localhost:10443";

    public static async Task<ServiceProvider> StartAsync(CancellationToken token)
    {
        string key = await File.ReadAllTextAsync("/run/azurite-key", token);
        BlobServiceClient client = new(new Uri($"https://{Resource}"),
            new StorageSharedKeyCredential(Account, key), new BlobClientOptions { Retry = { MaxRetries = 0 } });
        BlobContainerClient container = client.GetBlobContainerClient(MediaReference.MediaContainer);
        await container.CreateAsync(PublicAccessType.None, cancellationToken: token);
        DateTimeOffset expiry = DateTimeOffset.UtcNow.AddMinutes(5);
        Uri uri = container.GenerateSasUri(BlobContainerSasPermissions.Read | BlobContainerSasPermissions.Write, expiry);
        Uri reader = container.GenerateSasUri(BlobContainerSasPermissions.Read, expiry);

        ServiceCollection services = new();
        services.AddSingleton<IConfiguration>(new ConfigurationBuilder().Build());
        services.AddSingleton(new Lazy<IAuthenticator>(() => new AzuriteLab(uri.Query.TrimStart('?'))));
        services.AddSingleton(new BlobContainerClient(reader, new BlobClientOptions { Retry = { MaxRetries = 0 } }));
        services.AddFile(options => options.MaxRetries = 0);
        return services.BuildServiceProvider();
    }

    // Independently resolve the logical name using only a read grant and the SDK, outside Niobium's client cache.
    public static async Task<byte[]> ReadAsConsumerAsync(ServiceProvider lab, MediaReference item, CancellationToken token)
    {
        BlobContainerClient reader = lab.GetRequiredService<BlobContainerClient>();
        BlobClient blob = reader.GetBlobClient(item.BlobName);
        BlobDownloadResult result = await blob.DownloadContentAsync(token);
        return result.Content.ToArray();
    }

    public Task<IEnumerable<Claim>?> GetClaimsAsync(CancellationToken cancellationToken = default)
    {
        string type = $"NB-{(int)ResourceType.AzureStorageBlob}://{Resource}/{MediaReference.MediaContainer}";
        return Task.FromResult<IEnumerable<Claim>?>([new Claim(type, "READ,WRITE")]);
    }

    public Task<string> RetrieveResourceTokenAsync(ResourceType type, string resource, string? partition = null,
        string? id = null, CancellationToken cancellationToken = default)
        => type == ResourceType.AzureStorageBlob && resource == Resource && partition == MediaReference.MediaContainer
            ? Task.FromResult(sas) : throw new InvalidOperationException("Unexpected storage target.");

    public JsonWebToken? IDToken => throw new NotSupportedException();
    public JsonWebToken? AccessToken => throw new NotSupportedException();
    public Task<bool> GetAuthenticateStatus(CancellationToken cancellationToken = default) => throw new NotSupportedException();
    public Task<LoginResult> LoginAsync(string scheme, string identity, string? credential, bool remember,
        CancellationToken cancellationToken = default) => throw new NotSupportedException();
    public Task LogoutAsync(CancellationToken cancellationToken = default) => throw new NotSupportedException();
}