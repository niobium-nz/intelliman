using System.Text.RegularExpressions;

namespace Intelliman.Server.Onboarding;

// Azure Container Apps Easy Auth strips client-supplied principal headers and
// injects verified claims only on the protected main ingress port. The deployment
// controller must independently confirm the native tenant/audience/principal policy
// BEFORE enabling this option; the application never authorizes an arbitrary proxy.
internal sealed record HostedOperatorAccess(string Host, IReadOnlySet<Guid> OperatorPrincipals)
{
    // The protected native deployment verifier selects exactly one configured
    // HTTPS host (native FQDN or the configured custom domain) and confirms the
    // actual binding and authentication policy. Runtime authorization depends on
    // that injected exact host, not a deployment label or inferred domain name.
    internal static bool IsCanonicalHost(string? host) => host is { Length: >= 3 and <= 253 }
        && Regex.IsMatch(host, @"\A(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?\z",
            RegexOptions.CultureInvariant);

    internal static HostedOperatorAccess? Read(IConfigurationSection settings, bool reader)
    {
        bool enabled = settings.GetValue<bool>("Enabled");
        string? host = settings["Host"];
        string? principals = settings["OperatorPrincipals"];
        if (settings["OperatorPrincipal"] is not null)
            throw new InvalidOperationException("Use the single plural operator identity configuration.");
        if (!enabled)
        {
            if (host is not null || principals is not null)
                throw new InvalidOperationException("Hosted onboarding access is not enabled.");
            return null;
        }
        if (reader || !IsCanonicalHost(host) || string.IsNullOrWhiteSpace(principals))
            throw new InvalidOperationException("Configure the exact protected sender ingress and operator principals.");
        HashSet<Guid> ids = [];
        foreach (string entry in principals.Split(','))
        {
            if (!Guid.TryParseExact(entry, "D", out Guid id) || id == Guid.Empty || !ids.Add(id))
                throw new InvalidOperationException("Configure distinct exact operator identities.");
        }
        return new HostedOperatorAccess(host!, ids);
    }

    internal bool Matches(HttpRequest request)
    {
        if (request.QueryString.HasValue || !request.Host.Host.Equals(Host, StringComparison.OrdinalIgnoreCase)
            || request.Host.Port is not (null or 443)
            || !request.IsHttps && !(request.Headers.TryGetValue("X-Forwarded-Proto", out var forwarded)
                && forwarded.Count == 1 && forwarded[0] == "https")
            || !request.Headers.TryGetValue("X-MS-CLIENT-PRINCIPAL-ID", out var values) || values.Count != 1
            || !Guid.TryParseExact(values[0], "D", out Guid principal) || !OperatorPrincipals.Contains(principal))
            return false;
        return true;
    }

    internal bool AllowsOperation(HttpRequest request)
    {
        if (HttpMethods.IsGet(request.Method)) return true;
        return HttpMethods.IsPost(request.Method)
            && request.Headers.TryGetValue("Origin", out var origin) && origin.Count == 1
            && origin[0] == "https://" + Host
            && (!request.Headers.TryGetValue("Sec-Fetch-Site", out var site) || site.Count == 1 && site[0] == "same-origin");
    }
}
