using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Poc;
using Intelliman.Core.Hosting;
using Intelliman.Core.Poc;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium.File;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class FacebookCaptureTests
{
    // Fictitious Page, post, caption and two different 1x1 PNGs. No provider data.
    private const string Page = "100000000000000";
    private const string Red = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC";
    private const string Blue = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNgYPgPAAEDAQAIicLsAAAAAElFTkSuQmCC";
    private static FacebookSample Sample => new(Page, Page, "synthetic:post/1", "F07 caption", 1700000000,
        "https://www.facebook.com/synthetic/posts/1",
        [new("image/png", Convert.FromBase64String(Red)), new("image/png", Convert.FromBase64String(Blue))]);

    private sealed record VerifiedPage(string ConfiguredPageId, FacebookSample Sample);

    [TestMethod]
    public async Task FacebookOnlyEdgePublishesVerifiedReferencesAsync()
    {
        using CancellationTokenSource timeout = new(TimeSpan.FromSeconds(30));
        await using ScaffoldServerFactory factory = new("Production", new Dictionary<string, string?>
        {
            ["Intelliman:Environment"] = "TEST",
            ["Intelliman:Role"] = "Edge",
            ["Intelliman:PipelineMode"] = "Direct",
            ["Intelliman:Watchers:FacebookPage:Enabled"] = "true",
            ["Intelliman:Watchers:WhatsApp:Enabled"] = "false"
        });
        HostProfile profile = factory.Services.GetRequiredService<HostProfile>();
        string? run = Environment.GetEnvironmentVariable("INTELLIMAN_F07_LOCAL_RUN");
        Guid jobId = run is null ? Guid.NewGuid() : Guid.ParseExact(run, "D");
        await using ServiceProvider? lab = run is null ? null : await AzuriteLab.StartAsync(timeout.Token);
        IFileService files = lab?.GetRequiredService<IFileService>() ?? new MemoryFiles();
        VerifiedPage input = new(Page, Sample);
        if (lab is not null && Environment.GetEnvironmentVariable("INTELLIMAN_F07_VERIFIED_PAGE") == "1")
        {
            using FileStream stream = File.OpenRead("/run/verified-page.json");
            input = await JsonSerializer.DeserializeAsync<VerifiedPage>(stream, JsonSerializerOptions.Web, timeout.Token)
                ?? throw new InvalidDataException("Missing Page observation.");
        }

        FacebookSample sample = input.Sample;
        Assert.IsTrue(sample.Photos.Length > 0);
        List<DispatchPostCommand> publications = [];
        DateTimeOffset start = DateTimeOffset.UtcNow;

        await FacebookCaptureProbe.CaptureAsync(profile, input.ConfiguredPageId, sample, jobId, files, async (command, token) =>
        {
            publications.Add(command);
            if (lab is not null)
            {
                HttpClient client = factory.Services.GetRequiredKeyedService<HttpClient>("poc-dapr");
                string queue = nameof(DispatchPostCommand).ToLowerInvariant();
                using HttpResponseMessage response = await client.PostAsJsonAsync(
                    $"http://127.0.0.1:3500/v1.0/publish/intelliman-edge-test-bus/{queue}", command, token);
                Assert.AreEqual(HttpStatusCode.NoContent, response.StatusCode);
            }
        }, timeout.Token);

        DispatchPostCommand sent = publications.Single();
        Assert.AreEqual(jobId, sent.JobId);
        Assert.AreEqual("no-send", sent.Destinations.Single().DestinationId);
        Assert.AreEqual("Facebook", sent.Post.Provider);
        Assert.AreEqual(input.ConfiguredPageId, sent.Post.SourceId);
        Assert.AreEqual(sample.PostId, sent.Post.ProviderPostId);
        Assert.AreEqual(sample.Text, sent.Post.Text);
        Assert.AreEqual(sample.Permalink, sent.Post.Permalink);
        Assert.AreEqual(sample.PublishTime, sent.Post.CreatedAt!.Value.ToUnixTimeSeconds());
        Assert.IsTrue(sent.Post.ObservedAt >= start);
        Assert.IsNotNull(sent.Post.Media);
        Assert.HasCount(sample.Photos.Length, sent.Post.Media);
        for (int index = 0; index < sample.Photos.Length; index++)
        {
            MediaReference item = sent.Post.Media[index];
            Assert.AreEqual("intelliman-media", item.Container);
            Assert.AreEqual($"poc/{jobId:N}/{index}-{item.Sha256}", item.BlobName);
            Assert.AreEqual(sample.Photos[index].ContentType, item.ContentType);
            if (lab is not null)
            {
                byte[] download = await AzuriteLab.ReadAsConsumerAsync(lab, item, timeout.Token);
                CollectionAssert.AreEqual(sample.Photos[index].Bytes, download);
                continue;
            }

            using Stream? actual = await files.GetAsync(item.Container, item.BlobName,
                createIfNotExist: false, cancellationToken: timeout.Token);
            using MemoryStream buffer = new();
            await actual!.CopyToAsync(buffer, timeout.Token);
            CollectionAssert.AreEqual(sample.Photos[index].Bytes, buffer.ToArray());
        }
    }

    [TestMethod]
    public async Task OnlyFacebookTestEdgeWithRunIdMayCaptureAsync()
    {
        MemoryFiles files = new();
        foreach (HostProfile profile in new[] { Profile(DeploymentEnvironment.Prod), Profile(role: HostRole.Dispatcher),
            Profile(facebook: false), Profile(whatsApp: true) })
        {
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => FacebookCaptureProbe.CaptureAsync(
                profile, Page, Sample, Guid.NewGuid(), files, UnexpectedPublication, CancellationToken.None));
        }

        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => FacebookCaptureProbe.CaptureAsync(
            Profile(), Page, Sample, Guid.Empty, files, UnexpectedPublication, CancellationToken.None));
        Assert.AreEqual(0, files.Count);
    }

    [TestMethod]
    public async Task BadMetadataAndUnsupportedOrEmptyPhotosStopBeforeAnyWriteAsync()
    {
        MemoryFiles files = new();
        FacebookSample sample = Sample;
        foreach (FacebookSample invalid in new[]
        {
            sample with { AuthorId = null }, sample with { AuthorId = "7" }, sample with { PageId = "7" },
            sample with { PostId = " " }, sample with { PublishTime = 0 }, sample with { Permalink = "https://example.org/" },
            sample with { Text = "", Photos = [] }, sample with { Photos = [sample.Photos[0], new("image/png", [])] },
            sample with { Photos = [new("video/mp4", [1])] }, sample with { Photos = [new("image/png", new byte[8388609])] },
            sample with { Photos = Enumerable.Repeat(sample.Photos[0], 13).ToArray() }
        })
        {
            await Assert.ThrowsExactlyAsync<ArgumentException>(() => FacebookCaptureProbe.CaptureAsync(
                Profile(), Page, invalid, Guid.NewGuid(), files, UnexpectedPublication, CancellationToken.None));
        }

        foreach (string invalid in new[] { "", "invalid" })
        {
            await Assert.ThrowsExactlyAsync<ArgumentException>(() => FacebookCaptureProbe.CaptureAsync(
                Profile(), invalid, sample with { PageId = invalid, AuthorId = invalid }, Guid.NewGuid(),
                files, UnexpectedPublication, CancellationToken.None));
        }

        Assert.AreEqual(0, files.Count);
    }

    [TestMethod]
    [DataRow("missing")]
    [DataRow("modified")]
    [DataRow("write")]
    public async Task FailureOnSecondPhotoPreventsPublicationAsync(string failure)
    {
        MemoryFiles files = new(failure);
        await Assert.ThrowsExactlyAsync<InvalidDataException>(() => FacebookCaptureProbe.CaptureAsync(
            Profile(), Page, Sample, Guid.NewGuid(), files, UnexpectedPublication, CancellationToken.None));
        Assert.AreEqual(failure == "write" ? 1 : 2, files.Count);
    }

    [TestMethod]
    public async Task TextOnlySamplePublishesWithoutStorageAndPropagatesRejectionAsync()
    {
        MemoryFiles files = new();
        int attempts = 0;
        await Assert.ThrowsExactlyAsync<HttpRequestException>(() => FacebookCaptureProbe.CaptureAsync(
            Profile(), Page, Sample with { Photos = [] }, Guid.NewGuid(), files, (command, _) =>
            {
                Assert.IsEmpty(command.Post.Media!);
                attempts++;
                throw new HttpRequestException();
            }, CancellationToken.None));
        Assert.AreEqual(1, attempts);
        Assert.AreEqual(0, files.Count);
    }

    private static HostProfile Profile(DeploymentEnvironment environment = DeploymentEnvironment.Test,
        HostRole role = HostRole.Edge, bool facebook = true, bool whatsApp = false)
        => HostProfile.Create(new IntellimanOptions
        {
            Role = role, Environment = environment,
            Watchers = new() { FacebookPage = new() { Enabled = facebook }, WhatsApp = new() { Enabled = whatsApp } }
        });

    private static Task UnexpectedPublication(DispatchPostCommand _, CancellationToken token)
        => throw new AssertFailedException("Unexpected publication.");

    private sealed class MemoryFiles(string? failure = null) : IFileService
    {
        private readonly Dictionary<string, byte[]> blobs = [];

        public int Count => this.blobs.Count;

        public async Task PutAsync(string partition, string filename, Stream stream, bool replaceIfExist = false,
            IDictionary<string, string>? tags = null, bool createIfNotExist = true, CancellationToken cancellationToken = default)
        {
            Assert.AreEqual(MediaReference.MediaContainer, partition);
            Assert.IsFalse(createIfNotExist || replaceIfExist);
            if (this.Count == 1 && failure == "write")
            {
                throw new InvalidDataException();
            }

            using MemoryStream buffer = new();
            await stream.CopyToAsync(buffer, cancellationToken);
            this.blobs.Add(filename, buffer.ToArray());
        }

        public Task<Stream?> GetAsync(string partition, string filename, bool createIfNotExist = true,
            CancellationToken cancellationToken = default)
        {
            Assert.AreEqual(MediaReference.MediaContainer, partition);
            Assert.IsFalse(createIfNotExist);
            return Task.FromResult<Stream?>((this.Count == 2 ? failure : null) switch
            {
                "missing" => null,
                "modified" => new MemoryStream([42]),
                _ => new MemoryStream(this.blobs[filename])
            });
        }

        public IAsyncEnumerable<string> GetPartitionsAsync(string? prefix = null, CancellationToken cancellationToken = default)
            => throw new NotSupportedException();
        public IAsyncEnumerable<string> ListAsync(string partition, string? prefix = null, bool createIfNotExist = true,
            CancellationToken cancellationToken = default) => throw new NotSupportedException();
        public Task TagAsync(string partition, string filename, IDictionary<string, string> tags,
            CancellationToken cancellationToken = default) => throw new NotSupportedException();
        public Task DeleteAsync(string partition, IEnumerable<string> filename, bool ignoreIfNotExist = true,
            bool createIfNotExist = true, CancellationToken cancellationToken = default) => throw new NotSupportedException();
    }
}