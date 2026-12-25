using System.Collections;
using System.Reflection;
using Azure.Storage.Blobs;
using Intelliman.Contracts.Direct;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Options;
using Niobium.File;
using Niobium.File.Blob;
using Niobium.Identity;

namespace Intelliman.Server.Tests;

// Exact signed 5.0.142 SDK adapter fixture: inject one fictional client into
// the new instance-local configured-authority cache. The actual repository,
// create-only writes, and bounded readback still run. Assert the selected client
// is the exact fake *before* any repository call; never invoke real credentials.
internal static class SyntheticBlobFiles
{
    internal static IFileService Create(BlobServiceClient synthetic, string endpoint)
    {
        var settings = new StorageBlobOptions { FullyQualifiedDomainName = endpoint,
            MaxRetries = 0, MaximumDownloadBytes = MediaReference.MaximumBytes };
        var options = Options.Create(settings);
        var assembly = typeof(StorageBlobOptions).Assembly;
        var factoryType = assembly.GetType("Niobium.File.Blob.AzureBlobClientFactory", throwOnError: true)!;
        var cacheType = factoryType.GetNestedType("ConfiguredClients", BindingFlags.NonPublic)!;
        var keyType = cacheType.GetNestedType("ClientKey", BindingFlags.NonPublic)!;
        object cache = Activator.CreateInstance(cacheType, nonPublic: true)!;
        var values = (IDictionary)cacheType.GetField("clients", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(cache)!;
        object key = Activator.CreateInstance(keyType, BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic,
            binder: null, args: [new Uri(endpoint), null, settings.EnableInteractiveIdentity, settings.MaxRetries,
                settings.MaxDelay, settings.ConnectionIdleTimeout], culture: null)!;
        values.Add(key, new Lazy<BlobServiceClient>(() => synthetic));
        var selected = cacheType.GetMethod("Get")!.Invoke(cache, [new Uri(endpoint), null, settings]);
        Assert.AreSame(synthetic, selected, "The actual configured authority must resolve only the fake transport.");
        object factory = Activator.CreateInstance(factoryType, options, new ConfigurationBuilder().Build(),
            new Lazy<IAuthenticator>(() => throw new AssertFailedException("No authentication permitted")), cache)!;
        var repositoryType = assembly.GetType("Niobium.File.Blob.CloudBlobRepository", throwOnError: true)!;
        return (IFileService)Activator.CreateInstance(repositoryType, factory, options)!;
    }
}
