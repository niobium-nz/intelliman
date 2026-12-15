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
public sealed class WhatsAppCaptureTests
{
    private const string Group = "10000-20000@g.us";
    private static WhatsAppSample Text => new(Group, "test1", false, "F08 text", 1700000000, null);
    private static WhatsAppSample Photo => new(Group, "test2", false, "F08 caption", 1700000001,
        new("image/png", Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC")));

    private sealed record Pair(string GroupId, WhatsAppSample Text, WhatsAppSample Photo);

    [TestMethod]
    public async Task IncomingGroupPairProducesTwoDirectPostsAsync()
    {
        using CancellationTokenSource timeout = new(TimeSpan.FromSeconds(30));
        await using ScaffoldServerFactory factory = new("Production", new Dictionary<string, string?>
        {
            ["Intelliman:Environment"] = "TEST",
            ["Intelliman:Role"] = "Edge",
            ["Intelliman:PipelineMode"] = "Direct",
            ["Intelliman:Watchers:WhatsApp:Enabled"] = "true",
            ["Intelliman:Watchers:FacebookPage:Enabled"] = "false"
        });
        HostProfile profile = factory.Services.GetRequiredService<HostProfile>();
        string? run = Environment.GetEnvironmentVariable("INTELLIMAN_F08_LOCAL_RUN");
        Guid photoId = run is null ? Guid.NewGuid() : Guid.ParseExact(run, "D");
        await using ServiceProvider? lab = run is null ? null : await AzuriteLab.StartAsync(timeout.Token);
        IFileService files = lab?.GetRequiredService<IFileService>() ?? new MemoryFiles();
        Pair input = new(Group, Text, Photo);
        if (lab is not null && Environment.GetEnvironmentVariable("INTELLIMAN_F08_VERIFIED_PAIR") == "1")
        {
            using FileStream stream = File.OpenRead("/run/verified-pair.json");
            input = await JsonSerializer.DeserializeAsync<Pair>(stream, JsonSerializerOptions.Web, timeout.Token)
                ?? throw new InvalidDataException("Missing input pair.");
        }

        Assert.IsNull(input.Text.Photo);
        Assert.IsNotNull(input.Photo.Photo);
        Assert.AreNotEqual(input.Text.MessageId, input.Photo.MessageId);
        foreach (WhatsAppSample sample in new[] { input.Text, input.Photo })
        {
            Guid job = sample.Photo is null ? Guid.NewGuid() : photoId;
            List<DispatchPostCommand> sent = [];
            await WhatsAppCaptureProbe.CaptureAsync(profile, input.GroupId, sample, job, files, async (command, token) =>
            {
                sent.Add(command);
                if (lab is not null)
                {
                    HttpClient client = factory.Services.GetRequiredKeyedService<HttpClient>("poc-dapr");
                    using HttpResponseMessage response = await client.PostAsJsonAsync(
                        "http://127.0.0.1:3500/v1.0/publish/intelliman-edge-test-bus/dispatchpostcommand", command, token);
                    Assert.AreEqual(HttpStatusCode.NoContent, response.StatusCode);
                }
            }, timeout.Token);
            DispatchPostCommand result = sent.Single();
            Assert.AreEqual(job, result.JobId);
            Assert.AreEqual("no-send", result.Destinations.Single().DestinationId);
            Assert.AreEqual("WhatsApp", result.Post.Provider);
            Assert.AreEqual(sample.GroupId, result.Post.SourceId);
            Assert.AreEqual(sample.MessageId, result.Post.ProviderPostId);
            Assert.AreEqual(sample.Text, result.Post.Text);
            Assert.AreEqual(sample.Timestamp, result.Post.CreatedAt!.Value.ToUnixTimeSeconds());
            Assert.IsNull(result.Post.Permalink);
            Assert.HasCount(sample.Photo is null ? 0 : 1, result.Post.Media!);
            if (sample.Photo is { } photo)
            {
                MediaReference reference = result.Post.Media!.Single();
                Assert.AreEqual(MediaReference.Create(job, 0, photo.ContentType, photo.Bytes), reference);
                if (lab is not null)
                {
                    CollectionAssert.AreEqual(photo.Bytes, await AzuriteLab.ReadAsConsumerAsync(lab, reference, timeout.Token));
                }
            }
        }
    }

    private static HostProfile Profile(DeploymentEnvironment environment = DeploymentEnvironment.Test,
        HostRole role = HostRole.Edge, bool facebook = false, bool whatsApp = true)
        => HostProfile.Create(new IntellimanOptions
        {
            Role = role, Environment = environment,
            Watchers = new() { FacebookPage = new() { Enabled = facebook }, WhatsApp = new() { Enabled = whatsApp } }
        });

    [TestMethod]
    public async Task OtherProfilesAndInvalidMessagesDoNotWriteAsync()
    {
        MemoryFiles files = new();
        Task Run(HostProfile profile, Guid job, WhatsAppSample sample, string group)
            => WhatsAppCaptureProbe.CaptureAsync(profile, group, sample, job, files,
                (_, _) => throw new AssertFailedException("Unexpected publication."), CancellationToken.None);

        Guid job = Guid.NewGuid();
        foreach (HostProfile profile in new[] { Profile(DeploymentEnvironment.Prod), Profile(role: HostRole.Dispatcher),
            Profile(facebook: true), Profile(whatsApp: false) })
        {
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => Run(profile, job, Photo, Group));
        }
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(() => Run(Profile(), Guid.Empty, Photo, Group));
        foreach (string group in new[] { "", "1000@c.us", "not-a-group@g.us", "1-2-3@g.us", "-1@g.us", "@g.us" })
        {
            await Assert.ThrowsExactlyAsync<ArgumentException>(() => Run(Profile(), job, Photo with { GroupId = group }, group));
        }
        foreach (WhatsAppSample invalid in new[]
        {
            Photo with { GroupId = "3000@g.us" }, Photo with { FromMe = true }, Photo with { FromMe = null },
            Photo with { MessageId = "" }, Photo with { Text = " " }, Photo with { Timestamp = 0 },
            Photo with { Photo = new("image/webp", [1]) }, Photo with { Photo = new("image/jpeg", []) },
            Photo with { Photo = new("image/jpeg", new byte[8388609]) }
        })
        {
            await Assert.ThrowsExactlyAsync<ArgumentException>(() => Run(Profile(), job, invalid, Group));
        }
        Assert.AreEqual(0, files.Count);
    }
}