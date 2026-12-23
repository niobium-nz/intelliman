using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class DirectTests
{
    private static readonly DateTimeOffset Now = DateTimeOffset.Parse("2026-12-18T09:15:11+13:00");
    private static readonly SourceIdentity Page = new(SourceKind.FacebookPage, "source");
    private static readonly SourceIdentity Group = new(SourceKind.WhatsApp, "source");

    private static RelayPost Post(SourceIdentity source, string id = "post/#?\\ 🌿")
        => new(source, id, Now.AddMinutes(-4), Now, "  Kia ora 🌿\nCaption.  ", []);

    [TestMethod]
    public void WireRoundTripPreservesContentAndRejectsMisattribution()
    {
        MediaReference[] images = [MediaReference.Create("image/jpeg", [255, 216, 255, 1]), MediaReference.Create("image/png", [137, 80, 78, 71, 13, 10, 26, 10, 2])];
        RelayPost original = new(Page, "opaque/#", Now, Now, "  caption 🌿\n", images, "https://www.facebook.com/page/posts/1");
        DestinationReference[] ids = [new("north"), new("south")];
        DispatchPostCommand command = DispatchPostCommand.Create("route", "v2", original, ids);
        images[0] = images[1];
        ids[0] = ids[1];
        string json = JsonSerializer.Serialize(command, JsonSerializerOptions.Web);
        DispatchPostCommand copy = JsonSerializer.Deserialize<DispatchPostCommand>(json, JsonSerializerOptions.Web)!;
        Assert.AreEqual(command.JobId, copy.JobId);
        Assert.AreEqual(Page, copy.Post.Source);
        Assert.AreEqual(original.ProviderPostId, copy.Post.ProviderPostId);
        Assert.AreEqual(original.Text, copy.Post.Text);
        Assert.AreEqual(original.ObservedAt, copy.Post.ObservedAt);
        Assert.AreEqual(original.CreatedAt, copy.Post.CreatedAt);
        Assert.AreEqual(original.Permalink, copy.Post.Permalink);
        Assert.AreEqual("image/jpeg", copy.Post.Media[0].ContentType);
        Assert.AreEqual(images[1].BlobName, copy.Post.Media[1].BlobName);
        Assert.AreEqual("north", copy.Destinations[0].DestinationId);
        Assert.AreEqual("v2", copy.ConfigurationVersion);
        Assert.AreEqual("route", copy.RouteId);
        Assert.DoesNotContain("blobName", json);
        Assert.DoesNotContain("postKey", json);
        Assert.Throws<ArgumentException>(() => JsonSerializer.Deserialize<DispatchPostCommand>(
            json.Replace("opaque", "incorrect"), JsonSerializerOptions.Web));
        Assert.Throws<ArgumentOutOfRangeException>(() => new DispatchPostCommand(2, command.JobId, "r", "v", original, ids));
        Assert.Throws<ArgumentException>(() => DispatchPostCommand.Create("r", "v", original, ids));
        Assert.Throws<ArgumentException>(() => DispatchPostCommand.Create("r", "v", original, []));
    }

    [TestMethod]
    public void OpaqueIdentitiesAreStableAndTableSafe()
    {
        RelayPost a = Post(Page);
        RelayPost b = Post(Group);
        SourceObservation observation = SourceObservation.For(a);
        Assert.AreEqual(observation.Source, EntityMappingHelper.GetField<string>(observation, EntityKeyKind.PartitionKey));
        Assert.AreEqual(observation.Post, EntityMappingHelper.GetField<string>(observation, EntityKeyKind.RowKey));
        Assert.AreEqual(TimeSpan.Zero, observation.ObservedAt.Offset);
        Assert.AreEqual(64, observation.Post.Length);
        Assert.IsTrue(observation.Post.All(char.IsAsciiHexDigitLower));
        Assert.AreNotEqual(observation.Source, SourceObservation.For(b).Source);
        Assert.AreNotEqual(observation.Post, SourceObservation.For(Post(Page, "different")).Post);
        string Job(RelayPost post, string route) => DispatchPostCommand.Create(route, "v1", post, [new("id")]).JobId;
        Assert.AreEqual(Job(a, "r"), Job(Post(Page), "r"));
        Assert.AreNotEqual(Job(a, "r"), Job(b, "r"));
        Assert.AreNotEqual(Job(a, "r"), Job(a, "r2"));
        Assert.Throws<ArgumentException>(() => FacebookPollProgress.For(Group));
    }

    [TestMethod]
    public void OnlyConfiguredSourcesAndFullyAllowedFanoutResolve()
    {
        DirectRoute page = new(Page, "pages", ["one", "two"]);
        DirectRoute group = new(Group, "groups", ["two"]);
        EdgeRoutes routes = new("v3", [page, group]);
        SenderDestinations sender = new("sender", new Dictionary<string, string> { ["one"] = "100@g.us", ["two"] = "200-20@g.us" });
        DispatchPostCommand dispatch = routes.Route(Post(Page));
        Assert.AreEqual("sender", sender.AccountAlias);
        Assert.AreEqual("v3", dispatch.ConfigurationVersion);
        CollectionAssert.AreEqual(new[] { "100@g.us", "200-20@g.us" }, sender.Resolve(dispatch).ToArray());
        Assert.AreEqual("200-20@g.us", sender.Resolve(routes.Route(Post(Group))).Single());
        Assert.DoesNotContain("@g.us", JsonSerializer.Serialize(dispatch));
        Assert.DoesNotContain("sender", JsonSerializer.Serialize(dispatch));
        SenderDestinations partial = new("sender", new Dictionary<string, string> { ["one"] = "100@g.us" });
        Assert.Throws<InvalidOperationException>(() => partial.Resolve(dispatch));
        Assert.Throws<InvalidOperationException>(() => routes.Route(Post(new(SourceKind.FacebookPage, "other"))));
        Assert.Throws<ArgumentException>(() => new EdgeRoutes("v", [page, page]));
        Assert.Throws<ArgumentException>(() => new EdgeRoutes("v", [page, new(Page, "other", ["x"])]));
        Assert.Throws<ArgumentException>(() => new DirectRoute(Page, "r", ["x", "x"]));
        Assert.Throws<ArgumentException>(() => new SenderDestinations("sender", []));
        Assert.Throws<ArgumentException>(() => new SenderDestinations("sender", [new("id", "person@c.us")]));
        Assert.Throws<ArgumentException>(() => new SenderDestinations("sender", [new("id", "100@g.us"), new("other", "100@g.us")]));
    }

    [TestMethod]
    public void ScopedDestinationCannotSilentlyUseTheSameAliasOnAnotherSender()
    {
        SenderDestinations first = new("first", [new("news", "100@g.us")]);
        SenderDestinations second = new("second", [new("news", "200@g.us")]);
        RelayPost post = Post(Page);
        DispatchPostCommand legacy = DispatchPostCommand.Create("pages", "rev", post, [new("news")]);
        DispatchPostCommand scoped = DispatchPostCommand.Create("pages", "rev", post, [new("news", "second")]);
        Assert.AreEqual(1, legacy.SchemaVersion);
        Assert.AreEqual("""{"destinationId":"news"}""", JsonSerializer.Serialize(legacy.Destinations[0], JsonSerializerOptions.Web));
        Assert.AreEqual(2, scoped.SchemaVersion);
        Assert.AreEqual(legacy.JobId, scoped.JobId);
        string json = JsonSerializer.Serialize(scoped, JsonSerializerOptions.Web);
        Assert.DoesNotContain("accountAlias", JsonSerializer.Serialize(legacy, JsonSerializerOptions.Web));
        Assert.IsFalse(json.Contains("@g.us", StringComparison.Ordinal));
        DispatchPostCommand copy = JsonSerializer.Deserialize<DispatchPostCommand>(json, JsonSerializerOptions.Web)!;
        Assert.AreEqual("second", copy.Destinations.Single().AccountAlias);
        Assert.AreEqual("200@g.us", second.Resolve(copy).Single());
        Assert.ThrowsExactly<InvalidOperationException>(() => first.Resolve(copy));
        Assert.ThrowsExactly<ArgumentOutOfRangeException>(() =>
            JsonSerializer.Deserialize<DispatchPostCommand>(json.Replace("\"schemaVersion\":2", "\"schemaVersion\":1"), JsonSerializerOptions.Web));
        Assert.ThrowsExactly<ArgumentException>(() =>
            DispatchPostCommand.Create("pages", "rev", post, [new("news"), new("news", "second")]));
        Assert.ThrowsExactly<ArgumentException>(() =>
            DirectRoute.ForReferences(Page, "pages", [new("news"), new("news", "first")]));
        DirectRoute both = DirectRoute.ForReferences(Page, "pages", [new("news", "first"), new("news", "second")]);
        Assert.AreEqual(2, both.Destinations.Count);
        EdgeRoutes routes = new("rev", [both]);
        Assert.ThrowsExactly<InvalidOperationException>(() => first.Resolve(routes.Route(post)));
        Assert.ThrowsExactly<InvalidOperationException>(() => second.Resolve(routes.Route(post)));
    }

    [TestMethod]
    public void InvalidPostsAndPointersCannotEnterThePipeline()
    {
        Assert.Throws<ArgumentOutOfRangeException>(() => new SourceIdentity(0, "s"));
        Assert.Throws<ArgumentException>(() => new DestinationReference("100@g.us"));
        Assert.Throws<ArgumentException>(() => new SourceIdentity(SourceKind.WhatsApp, new string('a', 129)));
        Assert.Throws<ArgumentException>(() => new RelayPost(Page, "x", Now, Now, "", []));
        Assert.Throws<ArgumentException>(() => new RelayPost(Page, "x", Now, Now, "text", [null!]));
        Assert.Throws<ArgumentException>(() => new RelayPost(Page, "x", Now, Now, "text", [], "https://facebook.com.invalid/"));
        Assert.Throws<ArgumentException>(() => new RelayPost(Page, "x", Now, Now, "text", [], "https://facebook.com/?token=sensitive"));
        const string publicLink = "https://www.facebook.com/permalink.php?story_fbid=123&id=125";
        Assert.AreEqual(publicLink, new RelayPost(Page, "x", Now, Now, "text", [], publicLink).Permalink);
        Assert.Throws<ArgumentException>(() => new RelayPost(Page, "x", Now, Now, "text", [], publicLink + "&token=secret"));
        Assert.Throws<ArgumentException>(() => new MediaReference("../file", "image/png"));
        Assert.Throws<ArgumentException>(() => MediaReference.Create("video/mp4", [1]));
        Assert.Throws<ArgumentException>(() => MediaReference.Create("image/png", []));
        Assert.Throws<ArgumentException>(() => new MediaReference(new string('a', 64), "image/webp"));
        Assert.Throws<ArgumentException>(() => MediaReference.Create("image/jpeg", [1, 2, 3, 4]));
        RelayPost imageOnly = new(Page, "x", Now, Now, "", [MediaReference.Create("image/jpeg", [255, 216, 255, 1])]);
        Assert.AreEqual("", imageOnly.Text);
    }
}
