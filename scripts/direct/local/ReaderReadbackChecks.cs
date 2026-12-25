// IM-108 (#14). No network, broker, credentials, browser, or live account.
using System.Net;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using Azure.Core;
using Intelliman.Contracts.Direct;
using Intelliman.EdgeStorageCheck;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium.SNS.Facebook;
using Niobium.SNS;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class ReaderReadbackChecks
{
    private static readonly byte[] Photo = [255, 216, 255, 7];
    private static readonly DateTimeOffset From = new(2026, 12, 22, 3, 0, 0, TimeSpan.Zero);
    private static readonly DateTimeOffset Through = From.AddMinutes(5);
    private static readonly MediaReference Media = MediaReference.Create("image/jpeg", Photo);
    private static readonly ReaderTrial Trial = new(new(SourceKind.WhatsApp, "trial"),
        "opaque/text", "opaque/photo", From, Through, Media);
    private static readonly byte[] Png = [137, 80, 78, 71, 13, 10, 26, 10, 1];
    private static readonly MediaReference PngMedia = MediaReference.Create("image/png", Png);
    private static readonly PageTrial Page = new(new(SourceKind.FacebookPage, "page-test"),
        "public/album#fixture", From, Through, [Media, PngMedia]);

    [TestMethod]
    public async Task PublicPagePreflightUsesThePinnedReaderAndOnlyTheExactOriginalPhoto()
    {
        const string url = "https://www.facebook.com/Example/";
        const string timestamp = "2025-02-11T09:10:11Z";
        using var input = new MemoryStream(Encoding.UTF8.GetBytes(JsonSerializer.Serialize(new
        {
            pageUrl = url, pageId = "125", postId = "target", publishedUtc = timestamp
        })));
        var selection = await PagePreflight.ReadAsync(input, default);
        var transport = new PublicPageFixture(url, timestamp);
        ServiceCollection services = new();
        services.AddFacebookSocialFeed(FacebookPageProvider.ScrapeCreators, "synthetic");
        services.AddHttpClient(typeof(IFacebookPageReader).FullName!)
            .AddHttpMessageHandler(() => transport);
        await using var host = services.BuildServiceProvider();
        var receipt = await selection.VerifyAsync(host.GetRequiredService<ISocialFeedReader>(), default);
        Assert.AreEqual(Media.Sha256, receipt.Image.Sha256);
        Assert.AreEqual(Media.ContentType, receipt.Image.ContentType);
        Assert.AreEqual(Media.BlobName, receipt.Image.BlobName);
        Assert.AreEqual(Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData("Original caption"u8)),
            receipt.CaptionSha256);
        Assert.AreEqual(3, transport.Calls);
    }

    [TestMethod]
    public async Task PublicPagePreflightRefusesWrongIdentityOrTimeBeforeFetchingMedia()
    {
        const string url = "https://www.facebook.com/Example/";
        const string timestamp = "2025-02-11T09:10:11Z";
        foreach (var selection in new[] { new PagePreflight(url, "126", "target", DateTimeOffset.Parse(timestamp)),
            new PagePreflight(url, "125", "target", DateTimeOffset.Parse(timestamp).AddSeconds(1)) })
        {
            var transport = new PublicPageFixture(url, timestamp);
            ServiceCollection services = new();
            services.AddFacebookSocialFeed(FacebookPageProvider.ScrapeCreators, "synthetic");
            services.AddHttpClient(typeof(IFacebookPageReader).FullName!)
                .AddHttpMessageHandler(() => transport);
            await using var host = services.BuildServiceProvider();
            await Assert.ThrowsExactlyAsync<InvalidDataException>(() =>
                selection.VerifyAsync(host.GetRequiredService<ISocialFeedReader>(), default));
            Assert.IsLessThanOrEqualTo(2, transport.Calls);
        }
    }

    private sealed class PublicPageFixture(string url, string timestamp) : DelegatingHandler
    {
        public int Calls { get; private set; }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage req, CancellationToken token)
        {
            token.ThrowIfCancellationRequested();
            Calls++;
            Assert.AreEqual(HttpMethod.Get, req.Method);
            const string image = "https://public.fbcdn.net/fixture.jpg";
            if (req.RequestUri?.AbsoluteUri == image)
            {
                Assert.IsFalse(req.Headers.Contains("x-api-key"));
                var photo = new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent(Photo) };
                photo.Content.Headers.ContentType = new MediaTypeHeaderValue("image/jpeg");
                return Task.FromResult(photo);
            }
            Assert.AreEqual("api.scrapecreators.com", req.RequestUri?.Host);
            Assert.AreEqual("synthetic", req.Headers.GetValues("x-api-key").Single());
            object payload = req.RequestUri?.AbsolutePath switch
            {
                "/v1/facebook/profile" => new { success = true, id = "125", url, isBusinessPageActive = true },
                "/v1/facebook/profile/posts" => new { success = true, posts = new[] {
                    new { id = "other", parent_publication_time = timestamp, text = "Not requested", url = url + "posts/56",
                        author = new { id = "125" }, image = "https://public.fbcdn.net/undesired.jpg" },
                    new { id = "target", parent_publication_time = timestamp, text = "Original caption", url = url + "posts/57",
                        author = new { id = "125" }, image } } },
                _ => throw new InvalidOperationException()
            };
            var response = new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(JsonSerializer.Serialize(payload), Encoding.UTF8, "application/json")
            };
            return Task.FromResult(response);
        }
    }

    private static string PageCriteria() => JsonSerializer.Serialize(new
    {
        sourceAlias = Page.Source.SourceId,
        postId = Page.PostId,
        fromUtc = From,
        throughUtc = Through,
        media = Page.Media.Select(photo => new { sha256 = photo.Sha256, contentType = photo.ContentType })
    });

    private static string Criteria() => JsonSerializer.Serialize(new
    {
        sourceAlias = Trial.Source.SourceId,
        textId = Trial.TextId,
        photoId = Trial.PhotoId,
        fromUtc = From,
        throughUtc = Through,
        mediaSha256 = Media.Sha256,
        mediaContentType = Media.ContentType
    });

    [TestMethod]
    public async Task CheckUsesTwoPointKeysAndTheExpectedContentReference()
    {
        using var input = new MemoryStream(Encoding.UTF8.GetBytes(Criteria()));
        ReaderTrial requested = await ReaderTrial.ReadAsync(input, default);
        var lookedUp = new List<(string Source, string Post)>();
        int images = 0;
        await ReaderReadback.VerifyAsync(requested, (source, post, _) =>
        {
            lookedUp.Add((source, post));
            return Task.FromResult<SourceObservation?>(Observation(source, post));
        }, (reference, _) =>
        {
            images++;
            Assert.AreEqual(Media.BlobName, reference.BlobName);
            return Task.FromResult(Photo);
        }, default);

        CollectionAssert.AreEqual(new[] { SourceObservation.Identity(Trial.Source, Trial.TextId),
            SourceObservation.Identity(Trial.Source, Trial.PhotoId) }, lookedUp);
        Assert.AreEqual("1-trial", lookedUp[0].Source);
        Assert.AreEqual(1, images);
    }

    [TestMethod]
    public async Task ReadbackAllowsTheFullPostingWindowAndAnInFlightObservation()
    {
        string criteria = Criteria().Replace("03:05:00", "03:31:00", StringComparison.Ordinal);
        using var input = new MemoryStream(Encoding.UTF8.GetBytes(criteria));
        ReaderTrial requested = await ReaderTrial.ReadAsync(input, default);
        Assert.AreEqual(From.AddMinutes(31), requested.Through);
    }

    [TestMethod]
    public async Task CheckRejectsBadCriteriaBeforeAnyRead()
    {
        string valid = Criteria();
        foreach (string bad in new[]
        {
            valid.Replace("opaque/photo", "opaque/text", StringComparison.Ordinal),
            valid.Replace("\"trial\"", "\"elsewhere/role\"", StringComparison.Ordinal),
            valid.Replace("03:05:00", "03:31:01", StringComparison.Ordinal),
            valid.Replace("+00:00", "", StringComparison.Ordinal),
            valid.Replace("image/jpeg", "image/gif", StringComparison.Ordinal),
            "{\"textId\":\"duplicate\"," + valid[1..],
            valid + new string(' ', ReaderTrial.MaximumRequest),
        })
        {
            Assert.AreNotEqual(valid, bad);
            using var input = new MemoryStream(Encoding.UTF8.GetBytes(bad));
            bool rejected = false;
            try { await ReaderTrial.ReadAsync(input, default); }
            catch (Exception ex) when (ex is InvalidDataException or ArgumentException) { rejected = true; }
            Assert.IsTrue(rejected, "Invalid example was accepted.");
        }
    }

    [TestMethod]
    public async Task CheckRejectsMissingSkippedStaleAndMismatchedObservations()
    {
        var (source, key) = SourceObservation.Identity(Trial.Source, Trial.TextId);
        SourceObservation?[] invalid = [null, Observation(source, key, skipped: true),
            Observation(source, key, From.AddTicks(-1)), Observation(source, key, Through.AddTicks(1)),
            Observation("1-other", key), Observation(source, "wrong")];
        foreach (var bad in invalid)
        {
            int reads = 0;
            await Assert.ThrowsExactlyAsync<InvalidDataException>(() => ReaderReadback.VerifyAsync(Trial,
                (_, _, _) => { reads++; return Task.FromResult(bad); },
                (_, _) => throw new AssertFailedException("Read the Blob without verifying both observations."),
                default));
            Assert.AreEqual(1, reads);
        }
    }

    [TestMethod]
    public async Task CheckRejectsDifferentImageBytes()
        => await Assert.ThrowsExactlyAsync<InvalidDataException>(() => ReaderReadback.VerifyAsync(Trial,
            (source, post, _) => Task.FromResult<SourceObservation?>(Observation(source, post)),
            (_, _) => Task.FromResult<byte[]>([255, 216, 255, 8]), default));

    [TestMethod]
    public async Task TransportWillNotForwardAnyDataWrite()
    {
        using var fake = new RecordingTransport();
        using var client = new HttpMessageInvoker(new Intelliman.EdgeStorageCheck.Program.ReadOnlyHandler(fake));
        foreach (HttpMethod method in new[] { HttpMethod.Post, HttpMethod.Put, HttpMethod.Patch, HttpMethod.Delete })
        {
            using var request = new HttpRequestMessage(method, "https://example.invalid/");
            await Assert.ThrowsExactlyAsync<InvalidDataException>(async () => await client.SendAsync(request, default));
        }
        foreach (HttpMethod method in new[] { HttpMethod.Get, HttpMethod.Head })
        {
            using var request = new HttpRequestMessage(method, "https://example.invalid/");
            using var response = await client.SendAsync(request, default);
            Assert.AreEqual(HttpStatusCode.OK, response.StatusCode);
        }
        CollectionAssert.AreEqual(new[] { HttpMethod.Get, HttpMethod.Head }, fake.Requests);
    }

    [TestMethod]
    public async Task CheckReadsTheRealSdkPointKeysAndPinnedBlobWithoutNetwork()
    {
        using var fake = new StorageTransport();
        using var transport = Intelliman.EdgeStorageCheck.Program.CreateReadOnlyTransport(fake);
        var (tables, blobs) = Intelliman.EdgeStorageCheck.Program.CreateClients(new FixtureCredential(), transport);
        await ReaderReadback.CheckAsync(Trial, tables, blobs, default);
        CollectionAssert.AreEqual(new[] { "text row", "photo row", "blob properties", "blob bytes" }, fake.Reads);
    }

    [TestMethod]
    public async Task PageUsesOnePageObservationAndVersionPinnedBlobReadsInTheRealSdk()
    {
        using var input = new MemoryStream(Encoding.UTF8.GetBytes(PageCriteria()));
        var requested = await PageTrial.ReadAsync(input, default);
        using var fake = new StorageTransport(page: true);
        using var transport = Intelliman.EdgeStorageCheck.Program.CreateReadOnlyTransport(fake);
        var (tables, blobs) = Intelliman.EdgeStorageCheck.Program.CreateClients(new FixtureCredential(), transport);
        await ReaderReadback.CheckAsync(requested, tables, blobs, default);
        CollectionAssert.AreEqual(new[] { "page row", "blob properties", "blob bytes", "blob properties", "blob bytes" },
            fake.Reads);
    }

    [TestMethod]
    public async Task PageRejectsInvalidScopeAndExtraOrDuplicateFields()
    {
        string valid = PageCriteria();
        string image = JsonSerializer.Serialize(new { sha256 = Media.Sha256, contentType = Media.ContentType });
        foreach (string bad in new[]
        {
            valid.Replace("page-test", "elsewhere/role", StringComparison.Ordinal),
            valid.Replace(Page.PostId, " ", StringComparison.Ordinal),
            valid.Replace("03:05:00", "03:25:00", StringComparison.Ordinal),
            valid.Replace("image/png", "image/gif", StringComparison.Ordinal),
            "{\"sourceAlias\":\"duplicate\"," + valid[1..],
            valid.Replace("{\"sha256\":", "{\"contentType\":\"image/jpeg\",\"sha256\":", StringComparison.Ordinal),
            valid[..(valid.IndexOf("\"media\":", StringComparison.Ordinal) + 8)] + "[]}",
            valid[..(valid.IndexOf("\"media\":", StringComparison.Ordinal) + 8)] + "[" +
                string.Join(",", Enumerable.Repeat(image, PageTrial.MaximumImages + 1)) + "]}",
            valid + new string(' ', ReaderTrial.MaximumRequest),
        })
        {
            Assert.AreNotEqual(valid, bad);
            using var input = new MemoryStream(Encoding.UTF8.GetBytes(bad));
            bool rejected = false;
            try { await PageTrial.ReadAsync(input, default); }
            catch (Exception ex) when (ex is InvalidDataException or ArgumentException) { rejected = true; }
            Assert.IsTrue(rejected, "Invalid Page example was accepted.");
        }
    }

    [TestMethod]
    public async Task PageWillNotReadPhotosWithoutTheExactFreshPageObservation()
    {
        var (source, post) = SourceObservation.Identity(Page.Source, Page.PostId);
        SourceObservation?[] invalid = [null, Observation(source, post, skipped: true),
            Observation(source, post, From.AddTicks(-1)), Observation("1-page-test", post)];
        foreach (var row in invalid)
        {
            await Assert.ThrowsExactlyAsync<InvalidDataException>(() => ReaderReadback.VerifyAsync(Page,
                (actualSource, actualPost, _) =>
                {
                    Assert.AreEqual("2-page-test", actualSource);
                    Assert.AreEqual(post, actualPost);
                    return Task.FromResult(row);
                }, (_, _) => throw new AssertFailedException("Read media without the exact Page observation."), default));
        }
    }

    [TestMethod]
    public async Task PageRejectsMismatchedBytesOnTheSecondImage()
    {
        int images = 0;
        await Assert.ThrowsExactlyAsync<InvalidDataException>(() => ReaderReadback.VerifyAsync(Page,
            (source, post, _) => Task.FromResult<SourceObservation?>(Observation(source, post)),
            (_, _) => { images++; return Task.FromResult(Photo); }, default));
        Assert.AreEqual(2, images);
    }

    private sealed class FixtureCredential : TokenCredential
    {
        public override AccessToken GetToken(TokenRequestContext context, CancellationToken token)
            => new("synthetic-test-token", DateTimeOffset.UtcNow.AddMinutes(5));

        public override ValueTask<AccessToken> GetTokenAsync(TokenRequestContext context, CancellationToken token)
            => ValueTask.FromResult(GetToken(context, token));
    }

    private sealed class StorageTransport(bool page = false) : HttpMessageHandler
    {
        internal List<string> Reads { get; } = [];

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            var uri = request.RequestUri!;
            Assert.AreEqual("https", uri.Scheme);
            if (uri.Host == "intellimanstdtest.table.core.windows.net")
            {
                Assert.AreEqual(HttpMethod.Get, request.Method);
                var (source, post) = page ? SourceObservation.Identity(Page.Source, Page.PostId)
                    : SourceObservation.Identity(Trial.Source, Reads.Count == 0 ? Trial.TextId : Trial.PhotoId);
                var path = Uri.UnescapeDataString(uri.AbsolutePath);
                StringAssert.StartsWith(path, "/SourceObservations(");
                StringAssert.Contains(path, source);
                StringAssert.Contains(path, post);
                Reads.Add(page ? "page row" : Reads.Count == 0 ? "text row" : "photo row");
                var body = JsonSerializer.Serialize(new Dictionary<string, object>
                {
                    ["PartitionKey"] = source, ["RowKey"] = post,
                    ["ObservedAt@odata.type"] = "Edm.DateTime", ["ObservedAt"] = From.AddMinutes(1),
                    ["SkippedUnsupported"] = false
                });
                return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK)
                {
                    Content = new StringContent(body, Encoding.UTF8, "application/json")
                });
            }

            Assert.AreEqual("intellimanstdtest.blob.core.windows.net", uri.Host);
            StringAssert.StartsWith(uri.AbsolutePath, "/intelliman-media/");
            bool second = page && Reads.Count >= 3;
            StringAssert.EndsWith(uri.AbsolutePath, second ? PngMedia.BlobName : Media.BlobName);
            byte[] bytes = second ? Png : Photo;
            bool head = request.Method == HttpMethod.Head;
            if (!head)
            {
                Assert.AreEqual(HttpMethod.Get, request.Method);
                Assert.AreEqual("\"test-etag\"", request.Headers.IfMatch.Single().Tag);
            }

            Reads.Add(head ? "blob properties" : "blob bytes");
            var response = new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new ByteArrayContent(head ? [] : bytes)
            };
            response.Headers.ETag = new EntityTagHeaderValue("\"test-etag\"");
            response.Content.Headers.ContentLength = bytes.Length;
            response.Content.Headers.LastModified = From;
            response.Content.Headers.ContentType = new MediaTypeHeaderValue("application/octet-stream");
            response.Headers.Add("x-ms-blob-type", "BlockBlob");
            return Task.FromResult(response);
        }
    }

    private static SourceObservation Observation(string source, string post, DateTimeOffset? at = null, bool skipped = false)
        => new() { Source = source, Post = post, ObservedAt = at ?? From.AddMinutes(1), SkippedUnsupported = skipped };

    private sealed class RecordingTransport : HttpMessageHandler
    {
        internal List<HttpMethod> Requests { get; } = [];

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Requests.Add(request.Method);
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK));
        }
    }
}
