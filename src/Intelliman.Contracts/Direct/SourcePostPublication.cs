using System.Text.Json;
using System.Text.Json.Serialization;
namespace Intelliman.Contracts.Direct;

public sealed class SourcePostPublication
{
    public const int NeutralVersion = 3;
    public SourcePostPublication(int schemaVersion, string publicationId, RelayPost post)
    {
        ArgumentNullException.ThrowIfNull(post);
        if (schemaVersion != NeutralVersion) throw new ArgumentOutOfRangeException(nameof(schemaVersion));
        if (publicationId != Identity(post)) throw new ArgumentException("Publication identity mismatch.", nameof(publicationId));
        SchemaVersion = schemaVersion;
        PublicationId = publicationId;
        Post = post;
    }
    public int SchemaVersion { get; }
    public string PublicationId { get; }
    public RelayPost Post { get; }
    public static SourcePostPublication Create(RelayPost post) => new(NeutralVersion,Identity(post),post);
    private static string Identity(RelayPost post)
    {
        ArgumentNullException.ThrowIfNull(post);
        return SourceIdentity.Digest($"intelliman/source-publication/v3\n{post.Source.SourceKey}/{post.PostKey}");
    }
}

[JsonConverter(typeof(RelayQueueEnvelopeConverter))]
public sealed class RelayQueueEnvelope
{
    private RelayQueueEnvelope(DispatchPostCommand? legacy, SourcePostPublication? neutral)
    {
        Legacy = legacy;
        Neutral = neutral;
    }
    public DispatchPostCommand? Legacy { get; }
    public SourcePostPublication? Neutral { get; }
    public static RelayQueueEnvelope FromLegacy(DispatchPostCommand value) => new(value ?? throw new ArgumentNullException(nameof(value)),null);
    public static RelayQueueEnvelope FromNeutral(SourcePostPublication value) => new(null,value ?? throw new ArgumentNullException(nameof(value)));
}

public sealed class RelayQueueEnvelopeConverter : JsonConverter<RelayQueueEnvelope>
{
    private static JsonSerializerOptions NeutralOptions(JsonSerializerOptions input) => new(input)
    {
        NumberHandling=JsonNumberHandling.Strict,
        PropertyNamingPolicy=JsonNamingPolicy.CamelCase,
        PropertyNameCaseInsensitive=false,
        UnmappedMemberHandling=JsonUnmappedMemberHandling.Disallow,
        AllowDuplicateProperties=false,
        RespectRequiredConstructorParameters=true,
        RespectNullableAnnotations=true
    };

    public override RelayQueueEnvelope Read(ref Utf8JsonReader reader, Type typeToConvert, JsonSerializerOptions options)
    {
        using JsonDocument document=JsonDocument.ParseValue(ref reader);
        JsonElement root=document.RootElement;
        if (root.ValueKind!=JsonValueKind.Object) throw new JsonException("Invalid queue envelope.");
        // A canonical numeric v3 discriminator selects only the strict new
        // shape. Every other value follows the original legacy DTO and its
        // exact supplied serializer options: do not reclassify old tolerated
        // unknown fields or numeric strings as a new publication.
        bool neutral = root.EnumerateObject().Any(field => field.NameEquals("schemaVersion")
            && field.Value.ValueKind == JsonValueKind.Number && field.Value.GetRawText() == "3");
        if (!neutral)
        {
            return RelayQueueEnvelope.FromLegacy(root.Deserialize<DispatchPostCommand>(options)
                ?? throw new JsonException("Invalid legacy queue envelope."));
        }
        ExactFields(root, ["schemaVersion","publicationId","post"], []);
        JsonElement post=root.GetProperty("post");
        ExactFields(post, ["source","providerPostId","createdAt","observedAt","text","media"], ["permalink"]);
        JsonElement source=post.GetProperty("source");
        ExactFields(source, ["provider","sourceId"], []);
        JsonElement provider=source.GetProperty("provider");
        if (provider.ValueKind!=JsonValueKind.String || provider.GetString() is not ("WhatsApp" or "FacebookPage"))
            throw new JsonException("Invalid neutral source kind.");
        JsonElement media=post.GetProperty("media");
        if (media.ValueKind!=JsonValueKind.Array) throw new JsonException("Invalid neutral media.");
        foreach (JsonElement reference in media.EnumerateArray())
            ExactFields(reference, ["sha256","contentType"], []);
        return RelayQueueEnvelope.FromNeutral(root.Deserialize<SourcePostPublication>(NeutralOptions(options))
            ?? throw new JsonException("Invalid neutral queue envelope."));
    }

    // Constrain only the known neutral message object shapes. JsonIgnore
    // computed fields are not permitted as incoming fields; legacy DTO
    // tolerance remains unchanged.
    private static void ExactFields(JsonElement element,string[] required,string[] optional)
    {
        if (element.ValueKind!=JsonValueKind.Object) throw new JsonException("Invalid neutral object.");
        HashSet<string> fields=new(StringComparer.Ordinal);
        foreach (JsonProperty field in element.EnumerateObject())
            if ((!required.Contains(field.Name,StringComparer.Ordinal) && !optional.Contains(field.Name,StringComparer.Ordinal))
                || !fields.Add(field.Name)) throw new JsonException("Invalid neutral object fields.");
        if (required.Any(name=>!fields.Contains(name))) throw new JsonException("Incomplete neutral object.");
    }

    public override void Write(Utf8JsonWriter writer, RelayQueueEnvelope value, JsonSerializerOptions options)
    {
        if (value.Legacy is { } legacy) JsonSerializer.Serialize(writer,legacy,options);
        else if (value.Neutral is { } neutral) JsonSerializer.Serialize(writer,neutral,NeutralOptions(options));
        else throw new JsonException("Missing queue envelope.");
    }
}
