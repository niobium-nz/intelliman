using System.Globalization;
using System.Text;
using System.Text.Json;
using Intelliman.Contracts.Configuration;

namespace Intelliman.Server.Onboarding;

// A migration input assembled by the owner-side deployment tooling from
// verified legacy receipts and its existing logical configuration.
internal static class LegacyOnboardingSettings
{
    internal static IReadOnlyList<LegacyLinkView> Read(IConfiguration target, DeploymentEnvironment environment,
        HostRole role, DateTimeOffset now)
    {
        IConfigurationSection section = target.GetSection("LegacyLinks");
        string? packed = target["LegacyLinksJson"];
        if (!string.IsNullOrEmpty(packed))
        {
            if (section.Exists() || Encoding.UTF8.GetByteCount(packed) > 32768)
            {
                throw new OnboardingException(OnboardingProblem.Invalid);
            }

            try
            {
                using JsonDocument json = JsonDocument.Parse(packed);
                if (json.RootElement.ValueKind != JsonValueKind.Object)
                {
                    throw new OnboardingException(OnboardingProblem.Invalid);
                }

                using MemoryStream source = new(Encoding.UTF8.GetBytes("{\"LegacyLinks\":" + json.RootElement.GetRawText() + "}"));
                section = new ConfigurationBuilder().AddJsonStream(source).Build().GetSection("LegacyLinks");
            }
            catch (Exception error) when (error is JsonException or FormatException)
            {
                throw new OnboardingException(OnboardingProblem.Invalid);
            }
        }

        if (!string.IsNullOrEmpty(section.Value))
        {
            throw new OnboardingException(OnboardingProblem.Invalid);
        }

        List<LegacyLinkObservation> verified = [];
        foreach (IConfigurationSection link in section.GetChildren())
        {
            var parts = link.GetChildren().Select(x => x.Key).ToHashSet(StringComparer.OrdinalIgnoreCase);
            IConfigurationSection observed = link.GetSection("VerifiedAtUtc");
            IConfigurationSection groups = link.GetSection("GroupAliases");
            if (!string.IsNullOrEmpty(link.Value) || parts.Except(["VerifiedAtUtc", "GroupAliases"], StringComparer.OrdinalIgnoreCase).Any()
                || !string.IsNullOrEmpty(groups.Value) || observed.GetChildren().Any()
                || !DateTimeOffset.TryParseExact(observed.Value, "O", CultureInfo.InvariantCulture,
                    DateTimeStyles.None, out DateTimeOffset verifiedAt))
            {
                throw new OnboardingException(OnboardingProblem.Invalid);
            }

            string[] aliases = groups.GetChildren().Select((alias, index) =>
                alias.Key != index.ToString(CultureInfo.InvariantCulture) || alias.GetChildren().Any() || alias.Value is null
                    ? throw new OnboardingException(OnboardingProblem.Invalid) : alias.Value).ToArray();
            verified.Add(new LegacyLinkObservation(environment, role, link.Key, verifiedAt, aliases));
        }

        return LegacyCatalogProjection.Read(environment, role, verified, now);
    }
}
