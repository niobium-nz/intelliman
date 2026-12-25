// IM-112 (#18). Read the exact public Page post without loading a broker, Azure credentials or a sender.
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using Intelliman.Contracts.Direct;
using Microsoft.Extensions.DependencyInjection;
using Niobium.SNS.Facebook;
using Niobium.SNS;
using static Intelliman.EdgeStorageCheck.StorageCheck;

namespace Intelliman.EdgeStorageCheck;

internal sealed record PagePreflight(string Address, string PageId, string PostId, DateTimeOffset PublishedUtc)
{
    private static readonly string[] Fields = ["pageUrl", "pageId", "postId", "publishedUtc"];

    internal static async Task<PagePreflight> ReadAsync(Stream stream, CancellationToken token)
    {
        byte[] raw = new byte[ReaderTrial.MaximumRequest + 1];
        int size = await stream.ReadAtLeastAsync(raw, raw.Length, throwOnEndOfStream: false, cancellationToken: token);
        Require(size is > 0 and <= ReaderTrial.MaximumRequest);
        using JsonDocument doc = JsonDocument.Parse(raw.AsMemory(0, size));
        var root = doc.RootElement;
        Require(root.ValueKind == JsonValueKind.Object);
        string[] names = root.EnumerateObject().Select(field => field.Name).ToArray();
        Require(names.Length == Fields.Length && Fields.All(name => names.Count(field => field == name) == 1));
        string String(string key)
        {
            var value = root.GetProperty(key);
            Require(value.ValueKind == JsonValueKind.String);
            return value.GetString()!;
        }

        string url = String("pageUrl");
        string id = String("pageId");
        string post = String("postId");
        var time = root.GetProperty("publishedUtc");
        string date = String("publishedUtc");
        Require(Regex.IsMatch(url, @"\Ahttps://www\.facebook\.com/[a-zA-Z0-9._-]{1,128}/?\z")
            && Regex.IsMatch(id, @"\A[0-9]{1,32}\z")
            && Regex.IsMatch(post, @"\A[A-Za-z0-9_.:-]{1,256}\z")
            && (date.EndsWith('Z') || date.EndsWith("+00:00", StringComparison.Ordinal)));
        Require(time.TryGetDateTimeOffset(out DateTimeOffset published)
            && published > DateTimeOffset.UnixEpoch && published.Offset == TimeSpan.Zero);
        return new(url, id, post, published);
    }

    internal static async Task<int> RunAsync(Stream input)
    {
        using CancellationTokenSource deadline = new(TimeSpan.FromSeconds(90));
        var selection = await ReadAsync(input, deadline.Token);
        (FacebookPageProvider provider, string keyName) = Environment.GetEnvironmentVariable("INTELLIMAN_PAGE_PREFLIGHT_BACKEND") switch
        {
            null or "ScrapeCreatorsPublic" => (FacebookPageProvider.ScrapeCreators, "SCRAPECREATORS_API_KEY"),
            "LurkApiPublic" => (FacebookPageProvider.LurkApi, "LURKAPI_API_KEY"),
            _ => throw new InvalidDataException()
        };
        string key = Environment.GetEnvironmentVariable(keyName) ?? "";
        Require(key.Length is > 0 and <= 512 && !key.Any(char.IsControl));
        ServiceCollection services = new();
        services.AddLogging();
        services.AddFacebookSocialFeed(provider, key);
        await using ServiceProvider host = services.BuildServiceProvider();

        try
        {
            var result = await selection.VerifyAsync(host.GetRequiredService<ISocialFeedReader>(), deadline.Token);
            Console.WriteLine(JsonSerializer.Serialize(new {
                captionSha256 = result.CaptionSha256,
                photoSha256 = result.Image.Sha256,
                contentType = result.Image.ContentType
            }));
            return 0;
        }
        catch (SocialException error)
        {
            // The closed enum is safe. Never print the request, API response, or provider exception.
            Console.WriteLine("STOP TEST Page preflight: provider " + error.Reason + ".");
            return 2;
        }
    }

    internal async Task<(string CaptionSha256, MediaReference Image)> VerifyAsync(ISocialFeedReader reader, CancellationToken token)
    {
        Require(reader.Channel == SocialChannel.Facebook && reader.Features.HasFlag(SocialFeatures.PublicFeed)
            && reader.Features.HasFlag(SocialFeatures.MediaDownload));
        SocialEndpoint source = new(SocialChannel.Facebook, PageId);
        int batchCount = 0;
        // This separately invoked trial preflight deliberately verifies the
        // supplied URL's identity. Ordinary periodic feed uses ReadKnownAsync.
        await foreach (SocialPublicationBatch batch in reader.DiscoverAndReadAsync(Address, token))
        {
            Require(batch.Source == source && batch.Publications.All(post => post.Source == source));
            batchCount++;
            SocialPublication[] matches = batch.Publications.Where(post => post.Id == PostId).Take(2).ToArray();
            if (matches.Length != 0)
            {
                Require(matches.Length == 1);
                var selected = matches[0];
                Require(selected.PublishedAt == PublishedUtc && selected.Media.Count == 1
                    && !selected.UnsupportedMedia && !string.IsNullOrWhiteSpace(selected.Text));
                var photo = await reader.DownloadAsync(selected.Media[0], token);
                Require(photo.Bytes.Length is > 0 and <= 8 * 1024 * 1024);
                return (Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(selected.Text))),
                    MediaReference.Create(photo.ContentType, photo.Bytes.Span));
            }
            if (batchCount == 8 || !batch.HasMore)
            {
                break;
            }
        }
        throw new InvalidDataException();
    }
}
