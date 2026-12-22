using System.Text.Json;
using Intelliman.Contracts.Direct;

const string approved = "Intelliman TEST: please ignore";
if (args.Length != 3 || !Path.IsPathFullyQualified(args[0]))
    throw new InvalidOperationException("Expected a private local directory, a TEST version and one logical destination.");
string version = SourceIdentity.RequireAlias(args[1]);
string destination = SourceIdentity.RequireAlias(args[2]);
byte[] png = File.ReadAllBytes(Path.Combine(args[0], "dummy-test-image.png"));
var media = MediaReference.Create("image/png", png);
media.Verify(png);
var source = new SourceIdentity(SourceKind.WhatsApp, "synthetic-test");
string run = Guid.NewGuid().ToString("N");
DateTimeOffset at = DateTimeOffset.UtcNow;
DispatchPostCommand Build(string name, IReadOnlyList<MediaReference> media)
    => DispatchPostCommand.Create("direct-test", version, new RelayPost(source, $"synthetic-test-{run}-{name}", at, at, approved, media),
        [new DestinationReference(destination)]);
var text = Build("text", []);
var image = Build("image", [media]);
var json = new JsonSerializerOptions(JsonSerializerDefaults.Web);
foreach (var item in new[] { text, image })
{
    byte[] bytes = JsonSerializer.SerializeToUtf8Bytes(item, json);
    var decoded = JsonSerializer.Deserialize<DispatchPostCommand>(bytes, json) ?? throw new JsonException();
    if (decoded.JobId != item.JobId || decoded.Post.Text != approved || decoded.Destinations.Count != 1
        || decoded.Post.Media.Count != item.Post.Media.Count)
        throw new InvalidDataException("Payload did not round-trip through the current contract.");
    using var file = new FileStream(Path.Combine(args[0], item.Post.Media.Count == 0 ? "text.json" : "image.json"), FileMode.CreateNew);
    file.Write(bytes);
}
if (text.JobId == image.JobId) throw new InvalidDataException("Expected distinct job IDs.");
Console.WriteLine("PASS: the current v1 contract round-tripped one exact text and one exact captioned dummy PNG to one logical destination. No service contacted.");
