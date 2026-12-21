using System.Security.Cryptography;

namespace Intelliman.Contracts.Direct;

public sealed class MediaReference
{
    public const int MaximumBytes = 8 * 1024 * 1024;
    public const string Container = "intelliman-media";

    public MediaReference(string sha256, string contentType)
    {
        if (sha256 is not { Length: 64 } || !sha256.All(char.IsAsciiHexDigitLower))
        {
            throw new ArgumentException("Invalid media digest.", nameof(sha256));
        }

        if (contentType is not ("image/jpeg" or "image/png"))
        {
            throw new ArgumentException("Unsupported image type.", nameof(contentType));
        }

        Sha256 = sha256;
        ContentType = contentType;
    }

    public string Sha256 { get; }

    public string ContentType { get; }

    // Content-addressed. Never accept a URL, arbitrary object path or SAS from a queue.
    [System.Text.Json.Serialization.JsonIgnore]
    public string BlobName => $"/direct/v1/{Sha256}";

    public static MediaReference Create(string contentType, ReadOnlySpan<byte> bytes)
    {
        ValidateImage(contentType, bytes);
        return new(Convert.ToHexStringLower(SHA256.HashData(bytes)), contentType);
    }

    public void Verify(ReadOnlySpan<byte> bytes)
    {
        if (Convert.ToHexStringLower(SHA256.HashData(bytes)) != Sha256)
        {
            throw new InvalidDataException("Image content does not match its reference.");
        }

        ValidateImage(ContentType, bytes);
    }

    private static void ValidateImage(string contentType, ReadOnlySpan<byte> bytes)
    {
        bool image = contentType switch
        {
            "image/png" => bytes.Length > 8 && bytes.StartsWith((ReadOnlySpan<byte>)[137, 80, 78, 71, 13, 10, 26, 10]),
            "image/jpeg" => bytes.Length > 3 && bytes.StartsWith((ReadOnlySpan<byte>)[255, 216, 255]),
            _ => false
        };
        if (!image || bytes.Length > MaximumBytes)
        {
            throw new ArgumentException("Expected a PNG or JPEG up to 8 MiB.", nameof(bytes));
        }
    }
}
