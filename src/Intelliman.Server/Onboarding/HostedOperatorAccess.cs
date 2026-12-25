using System.Text.RegularExpressions;
using Intelliman.Contracts.Configuration;

namespace Intelliman.Server.Onboarding;

// Azure Container Apps Easy Auth strips client-supplied principal headers and
// injects verified claims only on the protected main ingress port. The deployment
// controller must independently confirm the native tenant/audience/principal policy
// BEFORE enabling this option; the application never authorizes an arbitrary proxy.
internal sealed record HostedOperatorAccess(string Host, Guid OperatorPrincipal)
{
    internal static HostedOperatorAccess? Read(IConfigurationSection settings, DeploymentEnvironment environment, bool reader)
    {
        bool enabled = settings.GetValue<bool>("Enabled");
        string? host = settings["Host"];
        string? principal = settings["OperatorPrincipal"];
        if (!enabled)
        {
            if (host is not null || principal is not null)
                throw new InvalidOperationException("Hosted onboarding access is not enabled.");
            return null;
        }
        if (reader || environment is not (DeploymentEnvironment.Test or DeploymentEnvironment.Prod)
            || host is null || !Regex.IsMatch(host, @"\Aintelliman-onboarding-" + environment.ToString().ToLowerInvariant()
                + @"\.[a-z0-9-]+\.westus2\.azurecontainerapps\.io\z", RegexOptions.CultureInvariant)
            || !Guid.TryParseExact(principal, "D", out Guid id) || id == Guid.Empty)
            throw new InvalidOperationException("Configure the exact environment's protected sender ingress and operator principal.");
        return new HostedOperatorAccess(host, id);
    }

    internal bool Matches(HttpRequest request)
    {
        if (request.QueryString.HasValue || !request.Host.Host.Equals(Host, StringComparison.OrdinalIgnoreCase)
            || request.Host.Port is not (null or 443)
            || !request.IsHttps && !(request.Headers.TryGetValue("X-Forwarded-Proto", out var forwarded)
                && forwarded.Count == 1 && forwarded[0] == "https")
            || !request.Headers.TryGetValue("X-MS-CLIENT-PRINCIPAL-ID", out var values) || values.Count != 1
            || !Guid.TryParseExact(values[0], "D", out Guid principal) || principal != OperatorPrincipal)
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
