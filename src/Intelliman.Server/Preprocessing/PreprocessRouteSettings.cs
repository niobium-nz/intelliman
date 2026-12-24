using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Preprocessing;
using Intelliman.Server.Direct;

namespace Intelliman.Server.Preprocessing;

internal sealed record RuntimeRoutes(EdgeRoutes Edge, PreprocessRoutes Preprocess, IReadOnlyList<DirectRoute> Projection);

internal static class PreprocessRouteSettings
{
    internal static bool HasQueue(IConfiguration route) => route["NextHop:Kind"] == "Queue";
    internal static (DirectRoute Projection, PreprocessRoute? Preprocess) Read(IConfigurationSection route, SourceKind kind,
        bool enabled)
    {
        var rewrite = route.GetSection("Preprocess");
        if (!HasQueue(route))
        {
            if (!string.IsNullOrEmpty(rewrite.Value) || rewrite.GetChildren().Any()) throw new InvalidOperationException("A Destination route must not configure a rewrite profile.");
            return (RelaySettings.ReadRoute(route,kind),null);
        }
        if (!enabled) return (RelaySettings.ReadRoute(route,kind),null); // existing explicit rejection
        var next = route.GetSection("NextHop");
        var legacyTargets=route.GetSection("Destinations");
        // Match ordinary route parsing: a layered host's empty section
        // placeholders do not contend with an actual configured next hop.
        if (!string.IsNullOrEmpty(next.Value) || next["Queue"]!="preprocesspostcommand" ||
            next.GetChildren().Count()!=2 || next.GetChildren().Any(x=>x.GetChildren().Any()) ||
            !string.IsNullOrEmpty(legacyTargets.Value) || legacyTargets.GetChildren().Any() || !string.IsNullOrEmpty(rewrite.Value) ||
            rewrite.GetChildren().Count()!=3 || rewrite.GetSection("ProfileId").GetChildren().Any() ||
            rewrite.GetSection("ProfileVersion").GetChildren().Any())
            throw new InvalidOperationException("Queue routes require an exact Preprocess profile/version and eventual destinations.");
        var profile = SourceIdentity.RequireAlias(rewrite["ProfileId"]??"");
        var version = SourceIdentity.RequireAlias(rewrite["ProfileVersion"]??"");

        // Reuse the normal parser's strict alias array and account ownership
        // validation rather than implement a parallel destination grammar.
        Dictionary<string,string?> projection = new()
        {
            ["route:SourceId"]=route["SourceId"], ["route:NextHop:Kind"]="Destination"
        };
        foreach(var item in rewrite.GetSection("Destinations").AsEnumerable())
        {
            if(item.Value is null) continue;
            string suffix=item.Key[rewrite.GetSection("Destinations").Path.Length..];
            projection["route:NextHop:Destinations"+suffix]=item.Value;
        }
        var projected = new ConfigurationBuilder().AddInMemoryCollection(projection.Select(x=>
            KeyValuePair.Create(route.Key+x.Key["route".Length..],x.Value))).Build().GetSection(route.Key);
        DirectRoute value = RelaySettings.ReadRoute(projected,kind);
        return (value,new PreprocessRoute(value,profile,version));
    }

    internal static RuntimeRoutes Read(IConfiguration root, IEnumerable<SourceKind> kinds, bool enabled, bool requireQueue=false)
    {
        var selection=kinds.SelectMany(kind=>root.GetSection($"Routes:{kind}").GetChildren()
            .Select(route=>Read(route,kind,enabled))).ToArray();
        if(selection.Length==0) throw new InvalidOperationException("No route projection configured.");
        if(requireQueue && selection.All(x=>x.Preprocess is null))
            throw new InvalidOperationException("Enabled preprocessing needs at least one Queue next hop.");
        var projection=selection.Select(x=>x.Projection).ToArray();
        var edge=new EdgeRoutes(RelaySettings.RoutingRevision(root),projection);
        return new(edge,new PreprocessRoutes(edge,selection.Where(x=>x.Preprocess is not null).Select(x=>x.Preprocess!)),projection);
    }
}
