using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;

namespace Intelliman.Server.Onboarding;

// Only the existing owning role may produce this observation. It does not
// transfer a session or confer current group access to the new operator host.
internal sealed record LegacyLinkObservation(DeploymentEnvironment Environment, HostRole Role,
    string Alias, DateTimeOffset VerifiedAtUtc, IReadOnlyList<string> ConfiguredGroupAliases);

internal sealed record LegacyGroupDraft(string AccountAlias, string GroupAlias);
internal sealed record LegacyLinkView(string Alias, DateTimeOffset LastVerifiedAtUtc,
    IReadOnlyList<LegacyGroupDraft> Drafts)
{
    internal const string Descriptor = "Managed by the existing runtime; linked when last verified.";
}

internal static class LegacyCatalogProjection
{
    internal static IReadOnlyList<LegacyLinkView> Read(DeploymentEnvironment environment, HostRole role,
        IReadOnlyList<LegacyLinkObservation> verified, DateTimeOffset now)
    {
        if (environment is not (DeploymentEnvironment.Test or DeploymentEnvironment.Prod)
            || role is not (HostRole.Edge or HostRole.Dispatcher))
        {
            throw new OnboardingException(OnboardingProblem.Invalid);
        }

        HashSet<string> accounts = new(StringComparer.OrdinalIgnoreCase);
        List<LegacyLinkView> rows = [];
        foreach (LegacyLinkObservation old in verified)
        {
            if (old.Environment != environment || old.Role != role || old.VerifiedAtUtc == default
                || old.VerifiedAtUtc.Offset != TimeSpan.Zero || old.VerifiedAtUtc > now
                || old.ConfiguredGroupAliases.Count > 512 || role == HostRole.Edge && old.ConfiguredGroupAliases.Count > 0)
            {
                throw new OnboardingException(OnboardingProblem.Conflict);
            }

            string alias = Valid(old.Alias);
            if (!accounts.Add(alias))
            {
                throw new OnboardingException(OnboardingProblem.Conflict);
            }

            HashSet<string> groups = new(StringComparer.OrdinalIgnoreCase);
            List<LegacyGroupDraft> drafts = [];
            foreach (string original in old.ConfiguredGroupAliases)
            {
                string group = Valid(original);
                if (!groups.Add(group))
                {
                    throw new OnboardingException(OnboardingProblem.Conflict);
                }

                // Preserve deployed aliases exactly. This is only a draft: the owner's runtime and
                // present group access still have to be independently verified before selection.
                drafts.Add(new LegacyGroupDraft(alias, group));
            }

            rows.Add(new LegacyLinkView(alias, old.VerifiedAtUtc,
                drafts.OrderBy(x => x.GroupAlias, StringComparer.Ordinal).ToArray()));
        }

        return rows.OrderBy(x => x.Alias, StringComparer.Ordinal).ToArray();
    }

    private static string Valid(string? alias)
    {
        try
        {
            return SourceIdentity.RequireAlias(alias ?? "");
        }
        catch (ArgumentException)
        {
            throw new OnboardingException(OnboardingProblem.Invalid);
        }
    }
}
