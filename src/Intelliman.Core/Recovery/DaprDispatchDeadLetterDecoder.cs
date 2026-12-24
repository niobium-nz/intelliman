using System.Net.Http.Headers;
using System.Text.Json;
using System.Text.Json.Serialization;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;

namespace Intelliman.Core.Recovery;

// Read-only identification, not producer authentication. A native message body may differ from
// a callback envelope; such a body remains unidentified until the actual Basic transport is proven.
// The current Niobium.Messaging.Dapr 5.0.96 decoder is internal to its HTTP endpoint.
public sealed class DaprDispatchDeadLetterDecoder(string publisherAppId, string publisherComponent, string? recoveryPublisherAppId = null, string? recoveryPublisherComponent = null, string? preprocessPublisherAppId = null,
    string? preprocessPublisherComponent = null) : IDeadLetterJobDecoder
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    {
        AllowDuplicateProperties = false,
        PropertyNameCaseInsensitive = false,
        RespectNullableAnnotations = true,
        RespectRequiredConstructorParameters = true
    };

    public string? DecodeJobId(DeadLetterScope scope, ReadOnlyMemory<byte> body) => DecodeCommand(scope, body)?.JobId;

    public DispatchPostCommand? DecodeCommand(DeadLetterScope scope, ReadOnlyMemory<byte> body)
    {
        if (scope.Queue != RelayQueue.Dispatch || body.Length > DeadLetterInspection.MaximumBody)
            return null;
        try
        {
            Envelope? envelope = JsonSerializer.Deserialize<Envelope>(body.Span, Json);
            if (envelope is not { SpecVersion: "1.0", Type: "com.dapr.event.sent", Data.ValueKind: JsonValueKind.Object } ||
                string.IsNullOrWhiteSpace(envelope.Id) || envelope.Id.Length > 128 || !Matches(envelope.Source,envelope.PubsubName) ||
                envelope.Topic != scope.QueueName ||
                envelope.DataBase64.ValueKind != JsonValueKind.Undefined ||
                (envelope.DataContentType is not null &&
                (!MediaTypeHeaderValue.TryParse(envelope.DataContentType, out var media) ||
                !string.Equals(media.MediaType, "application/json", StringComparison.OrdinalIgnoreCase))))
                return null;
            return envelope.Data.Deserialize<DispatchPostCommand>(new JsonSerializerOptions(Json) { UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow });
        }
        catch (JsonException) { return null; }
        catch (ArgumentException) { return null; }
    }

    private bool Matches(string source,string component)
        => source == publisherAppId && component == publisherComponent
            || recoveryPublisherAppId != null && recoveryPublisherComponent != null
                && source == recoveryPublisherAppId && component == recoveryPublisherComponent
            || preprocessPublisherAppId != null && preprocessPublisherComponent != null
                && source == preprocessPublisherAppId && component == preprocessPublisherComponent;

    private sealed record Envelope(
        [property: JsonPropertyName("specversion")] string SpecVersion, string Id, string Source, string Type,
        [property: JsonPropertyName("pubsubname")] string PubsubName, string Topic, JsonElement Data)
    {
        [JsonPropertyName("datacontenttype")]
        public string? DataContentType { get; init; }
        [JsonPropertyName("data_base64")]
        public JsonElement DataBase64 { get; init; }
    }
}
