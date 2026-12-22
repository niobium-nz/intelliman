// IM-112 (#18). A bounded read-only receipt for one TEST Facebook Page publication.
using System.Text.Json;
using Intelliman.Contracts.Direct;
using static Intelliman.EdgeStorageCheck.StorageCheck;

namespace Intelliman.EdgeStorageCheck;

internal sealed record PageTrial(SourceIdentity Source, string PostId,
    DateTimeOffset From, DateTimeOffset Through, IReadOnlyList<MediaReference> Media)
{
    internal const int MaximumImages = 8;
    private static readonly string[] Fields = ["sourceAlias", "postId", "fromUtc", "throughUtc", "media"];
    private static readonly string[] ImageFields = ["sha256", "contentType"];

    internal static async Task<PageTrial> ReadAsync(Stream input, CancellationToken token)
    {
        byte[] raw = new byte[ReaderTrial.MaximumRequest + 1];
        int size = await input.ReadAtLeastAsync(raw, raw.Length, throwOnEndOfStream: false, cancellationToken: token);
        Require(size is > 0 and <= ReaderTrial.MaximumRequest);
        using JsonDocument document = JsonDocument.Parse(raw.AsMemory(0, size));
        var root = document.RootElement;
        CheckFields(root, Fields);

        static string Value(JsonElement element, string name)
            => element.GetProperty(name).ValueKind == JsonValueKind.String
                ? element.GetProperty(name).GetString() ?? throw new InvalidDataException()
                : throw new InvalidDataException();

        DateTimeOffset Time(string field)
        {
            string text = Value(root, field);
            Require(text.EndsWith('Z') || text.EndsWith("+00:00", StringComparison.Ordinal));
            Require(root.GetProperty(field).TryGetDateTimeOffset(out DateTimeOffset utc)
                && utc != default && utc.Offset == TimeSpan.Zero);
            return utc;
        }

        string post = Value(root, "postId");
        Require(!string.IsNullOrWhiteSpace(post) && post.Length <= 512);
        var from = Time("fromUtc");
        var through = Time("throughUtc");
        Require(through > from && through - from <= TimeSpan.FromMinutes(15));
        var photos = root.GetProperty("media");
        Require(photos.ValueKind == JsonValueKind.Array && photos.GetArrayLength() is > 0 and <= MaximumImages);
        List<MediaReference> media = [];
        foreach (var photo in photos.EnumerateArray())
        {
            CheckFields(photo, ImageFields);
            media.Add(new(Value(photo, "sha256"), Value(photo, "contentType")));
        }
        return new(new(SourceKind.FacebookPage, Value(root, "sourceAlias")), post, from, through, media.AsReadOnly());
    }

    private static void CheckFields(JsonElement element, string[] fields)
    {
        Require(element.ValueKind == JsonValueKind.Object);
        string[] actual = element.EnumerateObject().Select(p => p.Name).ToArray();
        Require(actual.Length == fields.Length && fields.All(f => actual.Count(a => a == f) == 1));
    }
}
