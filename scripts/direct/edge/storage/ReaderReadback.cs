// IM-108 (#14). Read only the two TEST observations and one content-addressed image.
using System.Text.Json;
using Azure;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Azure.Storage.Blobs;
using Azure.Storage.Blobs.Models;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Microsoft.Extensions.DependencyInjection;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.Platform;
using static Intelliman.EdgeStorageCheck.StorageCheck;

namespace Intelliman.EdgeStorageCheck;

internal sealed record ReaderTrial(SourceIdentity Source, string TextId, string PhotoId,
    DateTimeOffset From, DateTimeOffset Through, MediaReference Media)
{
    internal const int MaximumRequest = 8192;
    private static readonly string[] Fields =
        ["sourceAlias", "textId", "photoId", "fromUtc", "throughUtc", "mediaSha256", "mediaContentType"];

    internal static async Task<ReaderTrial> ReadAsync(Stream input, CancellationToken token)
    {
        byte[] raw = new byte[MaximumRequest + 1];
        int size = await input.ReadAtLeastAsync(raw, raw.Length, throwOnEndOfStream: false, cancellationToken: token);
        Require(size is > 0 and <= MaximumRequest);
        using JsonDocument document = JsonDocument.Parse(raw.AsMemory(0, size));
        var root = document.RootElement;
        string[] actual = root.EnumerateObject().Select(p => p.Name).ToArray();
        Require(actual.Length == Fields.Length && Fields.All(f => actual.Count(a => a == f) == 1));
        string Value(string field) => root.GetProperty(field).GetString() ?? throw new InvalidDataException();

        DateTimeOffset Time(string field)
        {
            string text = Value(field);
            Require(text.EndsWith('Z') || text.EndsWith("+00:00", StringComparison.Ordinal));
            DateTimeOffset utc = root.GetProperty(field).GetDateTimeOffset();
            Require(utc != default && utc.Offset == TimeSpan.Zero);
            return utc;
        }

        string first = Value("textId"), second = Value("photoId");
        Require(!string.IsNullOrWhiteSpace(first) && !string.IsNullOrWhiteSpace(second)
            && first.Length <= 512 && second.Length <= 512 && first != second);
        var from = Time("fromUtc");
        var through = Time("throughUtc");
        Require(through > from && through - from <= TimeSpan.FromMinutes(15));
        return new(new(SourceKind.WhatsApp, Value("sourceAlias")), first, second, from, through,
            new(Value("mediaSha256"), Value("mediaContentType")));
    }
}

internal static class ReaderReadback
{
    internal const string Success = "Reader readback verified: two TEST observations and one exact image.";

    internal static async Task CheckAsync(ReaderTrial trial, TableServiceClient tables, BlobContainerClient media,
        CancellationToken token)
    {
        ServiceCollection services = new();
        services.AddLogging();
        services.AddTransient(typeof(Lazy<>), typeof(LazyWrapper<>));
        services.AddDatabase();
        services.AddSingleton<IAzureTableClientFactory>(new ObservationTable(tables));
        services.AddRepository<SourceObservation>(SourceObservation.Table);
        services.AddDomain<ObservationDomain, SourceObservation>();
        await using var host = services.BuildServiceProvider();
        var observations = host.GetRequiredService<IDomainRepository<ObservationDomain, SourceObservation>>();
        await VerifyAsync(trial, async (source, post, ct) =>
        {
            var domain = await observations.GetAsync(source, post, cancellationToken: ct);
            return await domain.TryGetEntityAsync(ct);
        }, (reference, ct) => ReadImageAsync(media.GetBlobClient(reference.BlobName), ct), token);
    }

    internal static async Task VerifyAsync(ReaderTrial trial,
        Func<string, string, CancellationToken, Task<SourceObservation?>> readObservation,
        Func<MediaReference, CancellationToken, Task<byte[]>> readImage, CancellationToken token)
    {
        foreach (string id in new[] { trial.TextId, trial.PhotoId })
        {
            var (source, post) = SourceObservation.Identity(trial.Source, id);
            var observed = await readObservation(source, post, token);
            Require(observed is not null && observed.Source == source && observed.Post == post
                && !observed.SkippedUnsupported && observed.ObservedAt >= trial.From && observed.ObservedAt <= trial.Through);
        }
        trial.Media.Verify(await readImage(trial.Media, token));
    }

    private static async Task<byte[]> ReadImageAsync(BlobClient blob, CancellationToken token)
    {
        BlobProperties metadata = (await blob.GetPropertiesAsync(cancellationToken: token)).Value;
        Require(metadata.ContentLength is > 0 and <= MediaReference.MaximumBytes);
        ETag version = Exact(metadata.ETag);
        var download = (await blob.DownloadStreamingAsync(new BlobDownloadOptions
        {
            Conditions = new BlobRequestConditions { IfMatch = version }
        }, token)).Value;
        await using Stream stream = download.Content;
        byte[] result = new byte[(int)metadata.ContentLength];
        Require(download.Details.ETag == version);
        await stream.ReadExactlyAsync(result, token);
        Require(await stream.ReadAsync(new byte[1], token) == 0);
        return result;
    }

    private sealed class ObservationTable(TableServiceClient client) : IAzureTableClientFactory
    {
        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,
            string table, string? partition = null, CancellationToken cancellationToken = default)
            => table == SourceObservation.Table ? Task.FromResult(client) : throw new InvalidDataException();
    }
}

// This transport is exclusive to the standalone Edge verifier, not the hosted write probe.
internal static partial class Program
{
    internal static HttpClientTransport CreateReadOnlyTransport(HttpMessageHandler? inner = null)
        => new(new ReadOnlyHandler(inner ?? NoRedirectHandler()));

    internal sealed class ReadOnlyHandler(HttpMessageHandler inner) : DelegatingHandler(inner)
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
            => request.Method == HttpMethod.Get || request.Method == HttpMethod.Head
                ? base.SendAsync(request, token) : throw new InvalidDataException();
    }
}
