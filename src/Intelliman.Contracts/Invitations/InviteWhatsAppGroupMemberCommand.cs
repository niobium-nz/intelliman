using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
using Intelliman.Contracts.Direct;

namespace Intelliman.Contracts.Invitations;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed class InviteWhatsAppGroupMemberCommand
{
    public const int CurrentVersion = 1;
    public const string Queue = "invitewhatsappgroupmembercommand";
    public InviteWhatsAppGroupMemberCommand(int schemaVersion, Guid commandId, string mobileNumber,
        string destinationId, string? accountAlias, DateTimeOffset createdAt, DateTimeOffset expiresAt)
    {
        if (schemaVersion != CurrentVersion || commandId == Guid.Empty)
            throw new ArgumentException("Invalid invitation command identity.");
        if (mobileNumber == null || !Regex.IsMatch(mobileNumber, @"\A\+[1-9][0-9]{6,14}\z"))
            throw new ArgumentException("Expected an explicit E.164 number.");
        if (createdAt == default || createdAt.Offset != TimeSpan.Zero || expiresAt.Offset != TimeSpan.Zero
            || expiresAt <= createdAt || expiresAt - createdAt > TimeSpan.FromMinutes(15))
            throw new ArgumentException("Expected a bounded UTC invitation validity window.");
        SchemaVersion = schemaVersion;
        CommandId = commandId;
        MobileNumber = mobileNumber;
        DestinationId = SourceIdentity.RequireAlias(destinationId);
        AccountAlias = accountAlias == null ? null : SourceIdentity.RequireAlias(accountAlias);
        CreatedAt = createdAt;
        ExpiresAt = expiresAt;
    }

    public int SchemaVersion { get; }
    public Guid CommandId { get; }
    public string MobileNumber { get; }
    public string DestinationId { get; }
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? AccountAlias { get; }
    public DateTimeOffset CreatedAt { get; }
    public DateTimeOffset ExpiresAt { get; }

    public static InviteWhatsAppGroupMemberCommand Decode(ReadOnlySpan<byte> payload)
    {
        if (payload.Length is < 1 or > 2048)
            throw new InvalidDataException("Invalid invitation payload size.");
        try
        {
            return JsonSerializer.Deserialize<InviteWhatsAppGroupMemberCommand>(payload,
                new JsonSerializerOptions(JsonSerializerOptions.Web) { AllowDuplicateProperties = false })
                ?? throw new InvalidDataException("Invalid invitation command.");
        }
        catch (Exception e) when (e is JsonException or ArgumentException)
        {
            // Never include an invalid phone, free-form body or JSON exception in a log.
            throw new InvalidDataException("Invalid invitation command.");
        }
    }

    public override string ToString() => "InviteWhatsAppGroupMemberCommand";
}
