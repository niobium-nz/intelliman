using System.Text.Json;
using System.Text.Json.Nodes;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class IndependentQueueContractTests
{
    // Characterizes the current documented Dapr Web options on the exact
    // DTOs. The integration tests separately exercise the pinned endpoint.
    private static readonly JsonSerializerOptions Wire = new(JsonSerializerDefaults.Web)
    {
        AllowDuplicateProperties = false,
        PropertyNameCaseInsensitive = false,
        RespectRequiredConstructorParameters = true,
        RespectNullableAnnotations = true
    };

    private static RelayPost Post(string alias = "fixture-source", string id = "fixture/post#1",
        SourceKind provider = SourceKind.FacebookPage)
    {
        var created = new DateTimeOffset(2020, 1, 2, 3, 4, 5, TimeSpan.Zero);
        return new(new SourceIdentity(provider, alias), id, created, created.AddSeconds(1),
            "Invented text", [new(new string('a', 64), "image/png"), new(new string('b', 64), "image/jpeg")]);
    }

    private static bool Refused<T>(string json, out T? result) where T : class
    {
        try
        {
            result = JsonSerializer.Deserialize<T>(json, Wire);
            return result is null;
        }
        catch (Exception error) when (error is JsonException or ArgumentException or InvalidOperationException)
        {
            result = null;
            return true;
        }
    }

    private static string Changed(string json, Action<JsonObject> edit)
    {
        var value = JsonNode.Parse(json)!.AsObject();
        edit(value);
        return value.ToJsonString();
    }

    [TestMethod]
    public void LegacyCarrierPreservesCanonicalBytesAndAcceptedLegacyGrammar()
    {
        var post = Post();
        DispatchPostCommand[] commands =
        [
            DispatchPostCommand.Create("old-route", "old-revision", post, [new("north")]),
            DispatchPostCommand.Create("old-route", "old-revision", post, [new("north", "old-account")])
        ];
        foreach (var legacy in commands)
        {
            string direct = JsonSerializer.Serialize(legacy, Wire);
            Assert.AreEqual(direct, JsonSerializer.Serialize(RelayQueueEnvelope.FromLegacy(legacy), Wire));
            foreach (Action<JsonObject> edit in new Action<JsonObject>[]
            {
                json => json["oldExtension"] = "fictional",
                json => json["publicationId"] = "fictional",
                json => json["SchemaVersion"] = 9,
                json => json["schemaVersion"] = legacy.SchemaVersion.ToString(),
                json => json["schemaVersion"] = "0" + legacy.SchemaVersion,
                json => json["schemaVersion"] = "+" + legacy.SchemaVersion,
                json => json["schemaVersion"] = " " + legacy.SchemaVersion + " ",
                json => json["post"]!.AsObject()["extension"] = "fictional",
                json => json["destinations"]!.AsArray()[0]!.AsObject()["accountAlias"] = null,
                json => json["schemaVersion"] = 8,
                json => json.Remove("schemaVersion")
            })
            {
                string edited = Changed(direct, edit);
                bool oldRefused = Refused<DispatchPostCommand>(edited, out var old);
                bool newRefused = Refused<RelayQueueEnvelope>(edited, out var carried);
                Assert.AreEqual(oldRefused, newRefused);
                if (!oldRefused)
                {
                    Assert.IsNotNull(carried);
                    Assert.IsNull(carried.Neutral);
                    Assert.AreEqual(JsonSerializer.Serialize(old, Wire),
                        JsonSerializer.Serialize(carried.Legacy, Wire));
                }
            }
        }
    }

    [TestMethod]
    public void NeutralPublicationIsStrictSourceOnlyAndPreservesMedia()
    {
        var neutral = SourcePostPublication.Create(Post());
        string json = JsonSerializer.Serialize(RelayQueueEnvelope.FromNeutral(neutral), Wire);
        using (var document = JsonDocument.Parse(json))
        {
            CollectionAssert.AreEquivalent(new[] { "schemaVersion", "publicationId", "post" },
                document.RootElement.EnumerateObject().Select(field => field.Name).ToArray());
        }
        var readback = JsonSerializer.Deserialize<RelayQueueEnvelope>(json, Wire)!;
        Assert.IsNull(readback.Legacy);
        Assert.IsNotNull(readback.Neutral);
        Assert.AreEqual(neutral.PublicationId, readback.Neutral.PublicationId);
        Assert.AreEqual(neutral.Post.Text, readback.Neutral.Post.Text);
        CollectionAssert.AreEqual(neutral.Post.Media.Select(media => media.Sha256).ToArray(),
            readback.Neutral.Post.Media.Select(media => media.Sha256).ToArray());
        Assert.AreEqual(neutral.PublicationId, SourcePostPublication.Create(Post()).PublicationId);
        Assert.AreNotEqual(neutral.PublicationId, SourcePostPublication.Create(Post("other")).PublicationId);
        Assert.AreNotEqual(neutral.PublicationId, SourcePostPublication.Create(Post(id: "different")).PublicationId);
        Assert.AreNotEqual(neutral.PublicationId, SourcePostPublication.Create(Post(provider: SourceKind.WhatsApp)).PublicationId);

        foreach (Action<JsonObject> edit in new Action<JsonObject>[]
        {
            value => value["schemaVersion"] = "3",
            value => value["schemaVersion"] = 4,
            value => value["SchemaVersion"] = 2,
            value => value["configurationVersion"] = "sender",
            value => value["accountAlias"] = "sender",
            value => value["destinations"] = new JsonArray("north"),
            value => value["jobId"] = "old",
            value => value["publicationId"] = new string('b', 64),
            value => value.Remove("publicationId"),
            value => value["post"]!.AsObject()["accountAlias"] = "sender",
            value => value["post"]!.AsObject()["postKey"] = "derived",
            value => value["post"]!.AsObject()["source"]!.AsObject()["provider"] = 2,
            value => value["post"]!.AsObject()["media"]!.AsArray()[0]!.AsObject()["blobName"] = "derived"
        })
            Assert.IsTrue(Refused<RelayQueueEnvelope>(Changed(json, edit), out _));
        Assert.IsTrue(Refused<RelayQueueEnvelope>(json.Insert(1, "\"schemaVersion\":3,"), out _));
    }

    [TestMethod]
    public async Task MonitorCanPublishBeforeAnySenderPolicyAndSenderOwnsSelection()
    {
        RelayPost post = Post();
        List<SourcePostPublication> queued = [];
        var monitor = new MonitorPublication([post.Source], (value, _) =>
        {
            queued.Add(value);
            return Task.CompletedTask;
        });
        await monitor.PublishAsync(monitor.Prepare(post), CancellationToken.None);
        Assert.HasCount(1, queued);
        Assert.Throws<InvalidOperationException>(() => monitor.Prepare(Post("unapproved")));
        await Assert.ThrowsAsync<InvalidOperationException>(() =>
            monitor.PublishAsync(SourcePostPublication.Create(Post("unapproved")), CancellationToken.None));
        Assert.HasCount(1, queued);

        var sender = new SenderDestinations("own-account",
            [KeyValuePair.Create("north", "100@g.us"), KeyValuePair.Create("south", "200@g.us")]);
        var first = new SenderOwnedRouting("own-policy-one", [new(post.Source, ["north"])], sender);
        var second = new SenderOwnedRouting("own-policy-two", [new(post.Source, ["south", "north"])], sender);
        CollectionAssert.AreEqual(new[] { "100@g.us" }, first.Resolve(queued[0]).ToArray());
        CollectionAssert.AreEqual(new[] { "200@g.us", "100@g.us" }, second.Resolve(queued[0]).ToArray());
        Assert.AreEqual(monitor.Prepare(post).PublicationId, queued[0].PublicationId);
        // These are separate pure configuration examples, not a claim that
        // changing real policy while old work is unresolved is permitted.
        Assert.Throws<InvalidOperationException>(() => first.Resolve(SourcePostPublication.Create(Post("unknown"))));
        Assert.Throws<InvalidOperationException>(() => new SenderOwnedRouting("invalid",
            [new(post.Source, ["unbound"])], sender));

        var oldGroups = new SenderDestinations("own-account", [KeyValuePair.Create("north", "300@g.us")]);
        var historical = new LegacyDispatchBinding("old-revision", oldGroups);
        var old = DispatchPostCommand.Create("old-route", "old-revision", post, [new("north", "own-account")]);
        CollectionAssert.AreEqual(new[] { "300@g.us" }, historical.Resolve(old).ToArray());
        Assert.Throws<InvalidOperationException>(() => historical.Resolve(
            DispatchPostCommand.Create("old-route", "wrong-revision", post, [new("north", "own-account")])));
        Assert.Throws<InvalidOperationException>(() => historical.Resolve(
            DispatchPostCommand.Create("old-route", "old-revision", post, [new("north", "other-account")])));
    }
}
