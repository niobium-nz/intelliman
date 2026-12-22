// IM-108 (#14). Read only the two TEST observations and one content-addressed image.
using System.Text.Json;
using Azure;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Azure.Storage.Blobs;
using Azure.Storage.Blobs.Models;
using Intelliman.Contracts.Direct;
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
        // The posting gate remains at 30 minutes. An already accepted request can finish its observation write.
        Require(through > from && through - from <= TimeSpan.FromMinutes(31));
        return new(new(SourceKind.WhatsApp, Value("sourceAlias")), first, second, from, through,
            new(Value("mediaSha256"), Value("mediaContentType")));
    }
}

internal static class ReaderReadback
{
    internal const string Success = "Reader readback verified: two TEST observations and one exact image.";

    internal const string PageSuccess = "Page readback verified: one TEST observation and the expected images.";

    internal static Task CheckAsync(ReaderTrial trial, TableServiceClient tables, BlobContainerClient media,
        CancellationToken token) => CheckAsync(trial.Source, [trial.TextId, trial.PhotoId], trial.From, trial.Through,
            [trial.Media], tables, media, token);

    internal static Task CheckAsync(PageTrial trial, TableServiceClient tables, BlobContainerClient media,
        CancellationToken token) => CheckAsync(trial.Source, [trial.PostId], trial.From, trial.Through,
            trial.Media, tables, media, token);

    private static async Task CheckAsync(SourceIdentity identity, string[] ids, DateTimeOffset from, DateTimeOffset through,
        IReadOnlyList<MediaReference> expectedMedia, TableServiceClient tables, BlobContainerClient media, CancellationToken token)
    {
        TableClient observations = tables.GetTableClient(SourceObservation.Table);
        await VerifyAsync(identity, ids, from, through, expectedMedia, async (source, post, ct) =>
        {
            var result = await observations.GetEntityIfExistsAsync<TableEntity>(source, post, cancellationToken: ct);
            if (!result.HasValue)
            {
                return null;
            }
            TableEntity row = result.Value!;
            return new SourceObservation
            {
                Source = row.PartitionKey,
                Post = row.RowKey,
                ObservedAt = row.GetDateTimeOffset(nameof(SourceObservation.ObservedAt)) ?? throw new InvalidDataException(),
                SkippedUnsupported = row.GetBoolean(nameof(SourceObservation.SkippedUnsupported)) ?? throw new InvalidDataException()
            };
        }, (reference, ct) => ReadImageAsync(media.GetBlobClient(reference.BlobName), ct), token);
    }

    internal static Task VerifyAsync(ReaderTrial trial,
        Func<string, string, CancellationToken, Task<SourceObservation?>> readObservation,
        Func<MediaReference, CancellationToken, Task<byte[]>> readImage, CancellationToken token)
        => VerifyAsync(trial.Source, [trial.TextId, trial.PhotoId], trial.From, trial.Through, [trial.Media],
            readObservation, readImage, token);

    internal static Task VerifyAsync(PageTrial trial,
        Func<string, string, CancellationToken, Task<SourceObservation?>> readObservation,
        Func<MediaReference, CancellationToken, Task<byte[]>> readImage, CancellationToken token)
        => VerifyAsync(trial.Source, [trial.PostId], trial.From, trial.Through, trial.Media, readObservation, readImage, token);

    private static async Task VerifyAsync(SourceIdentity identity, string[] ids, DateTimeOffset from, DateTimeOffset through,
        IReadOnlyList<MediaReference> media, Func<string, string, CancellationToken, Task<SourceObservation?>> readObservation,
        Func<MediaReference, CancellationToken, Task<byte[]>> readImage, CancellationToken token)
    {
        foreach (string id in ids)
        {
            var (source, post) = SourceObservation.Identity(identity, id);
            var observed = await readObservation(source, post, token);
            Require(observed is not null && observed.Source == source && observed.Post == post
                && !observed.SkippedUnsupported && observed.ObservedAt >= from && observed.ObservedAt <= through);
        }
        foreach (MediaReference reference in media.Distinct())
        {
            reference.Verify(await readImage(reference, token));
        }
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
