using System.Collections.Immutable;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Dashboard;
using Intelliman.Core.Direct;
using Intelliman.Core.Hosting;
using Intelliman.Core.Recovery;
using Intelliman.Server.Direct;
using Intelliman.Server.Preprocessing;
using Intelliman.Server.Recovery;
using Niobium.Database.StorageTable;

namespace Intelliman.Server.Dashboard;

internal sealed class DashboardEndpoint(string key,RecoveryActor actor,ImmutableArray<DashboardGrant> grants)
{
    internal const string Path = "/operator/dashboard";
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    { AllowDuplicateProperties=false,UnmappedMemberHandling=JsonUnmappedMemberHandling.Disallow,
        RespectNullableAnnotations=true,RespectRequiredConstructorParameters=true,PropertyNameCaseInsensitive=false };
    private readonly byte[] authorization=Encoding.ASCII.GetBytes("Bearer "+key);

    internal static bool Register(WebApplicationBuilder builder,HostProfile profile,bool direct)
    {
        var root=builder.Configuration.GetSection("Intelliman");
        if (!root.GetValue<bool>("Relay:RecoveryControl:Enabled")) return false;
        string key=builder.Configuration["WHATSAPP_SENDER_OPERATOR_KEY"]??"";
        if (!direct || profile.Environment==DeploymentEnvironment.Local || profile.Role!=HostRole.Dispatcher
            || !root.GetValue<bool>("Relay:DurableDispatch:Enabled") || !SessionOperator.IsSecret(key)
            || builder.Services.Count(s=>s.ServiceType==typeof(RecoveryScope))!=1)
            throw new InvalidOperationException("Dashboard requires one mapped private hosted recovery operator.");
        bool preprocessing=root.GetValue<bool>("Relay:PreprocessorDispatch:Enabled");
        var routes=Enum.GetValues<SourceKind>().SelectMany(kind=>root.GetSection($"Routes:{kind}").GetChildren()
            .Select(route=>PreprocessRouteSettings.Read(route,kind,preprocessing).Projection)).ToImmutableArray();
        if (routes.IsDefaultOrEmpty) throw new InvalidOperationException("Dashboard routes unavailable.");
        var services=builder.Services;
        var watcher=root.GetSection("Watchers:WhatsApp");
        var readers=ImmutableDictionary.CreateBuilder<SourceIdentity,string>();
        foreach (var source in routes.Select(r=>r.Source).Where(s=>s.Provider==SourceKind.WhatsApp).Distinct())
        {
            // Only a configured owning source may contribute a reader alias.
            var sourceConfig=watcher.GetSection($"Sources:{source.SourceId}");
            string? alias=sourceConfig.Exists() ? sourceConfig["AccountAlias"]??watcher["AccountAlias"] : null;
            if (!string.IsNullOrWhiteSpace(alias)) readers.Add(source,SourceIdentity.RequireAlias(alias));
        }
        var readerAliases=readers.ToImmutable();
        services.AddSingleton(sp=>new DashboardRouteCatalog(routes,sp.GetRequiredService<SenderDestinations>(),readerAliases));
        services.AddRepository<FacebookPollProgress>(FacebookPollProgress.Table);
        // Parent-owned authoritative monitor adapter. This registers only reads;
        // no monitor timers, provider calls, notice delivery or writes here.
        services.AddTransient<TableSessionNoticeStore>();
        services.AddTransient<IDashboardObservedStatusReader>(sp=>new StoredDashboardStatusReader(sp.GetRequiredService<TableSessionNoticeStore>()));
        services.AddScoped<IDashboardEvidenceReader,TableDashboardEvidenceReader>();
        services.AddScoped<OperatorDashboard>();
        services.AddSingleton(sp=>
        {
            var sender=sp.GetRequiredService<RecoveryScope>();
            var actor=sender.Operators.Single();
            OperatorRecovery.Authorize(sender,actor);
            if (sender.Environment!=profile.Environment.ToString().ToUpperInvariant() || sender.Role!=RecoveryRole.Sender)
                throw new InvalidOperationException("Dashboard sender scope denied.");
            var grants=routes.Where(route=>sender.SourceKeys.Contains(Key(route.Source),StringComparer.Ordinal)).Select(route=>
            {
                // Missing configured reader metadata means unavailable, not the sender account.
                RecoveryScope? reader=readerAliases.TryGetValue(route.Source,out var alias)
                    ? new(sender.Environment,RecoveryRole.Reader,alias,[actor],[Key(route.Source)]) : null;
                return new DashboardGrant(sender,reader,route.Source,route.RouteId);
            }).ToImmutableArray();
            var catalog=sp.GetRequiredService<DashboardRouteCatalog>();
            if (grants.IsDefaultOrEmpty || grants.Any(grant=>!catalog.Owns(grant)))
                throw new InvalidOperationException("Dashboard routes do not match the configured owning sender.");
            return new DashboardEndpoint(key,actor,grants);
        });
        return true;
    }

    internal void Map(WebApplication app)
    {
        // Shell/assets contain no private data. Only private loopback may load
        // them; all actual catalog/status reads require the existing bearer.
        app.MapGet(Path,(HttpContext context)=>Asset(context,DashboardAssets.Html,"text/html; charset=utf-8"));
        app.MapGet(Path+"/app.js",(HttpContext context)=>Asset(context,DashboardAssets.Js,"text/javascript; charset=utf-8"));
        app.MapGet(Path+"/style.css",(HttpContext context)=>Asset(context,DashboardAssets.Css,"text/css; charset=utf-8"));
        app.MapGet(Path+"/api/catalog",(HttpContext context)=>Authorized(context)
            ? Results.Json(grants.Select(g=>new { environment=g.Sender.Environment,sourceKey=Key(g.Source),sourceKind=g.Source.Provider.ToString(),routeId=g.RouteId }))
            : Results.NotFound());
        app.MapPost(Path+"/api/status",(HttpContext context,CancellationToken token)=>StatusAsync(context,token));
    }

    private async Task<IResult> StatusAsync(HttpContext context,CancellationToken token)
    {
        if (!Authorized(context)) return Results.NotFound();
        if (context.Request.Headers["X-Intelliman-Operation"].ToString()!="dashboard" || !context.Request.HasJsonContentType()
            || context.Request.ContentLength is >4096) return Results.BadRequest();
        using var budget=CancellationTokenSource.CreateLinkedTokenSource(token);
        budget.CancelAfter(TimeSpan.FromSeconds(45));
        try
        {
            byte[] bytes=new byte[4097];int count=0,read;
            while(count<bytes.Length&&(read=await context.Request.Body.ReadAsync(bytes.AsMemory(count),budget.Token))>0) count+=read;
            if(count>4096) return Results.BadRequest();
            var query=JsonSerializer.Deserialize<DashboardQuery>(bytes.AsSpan(0,count),Json);
            if(query==null) return Results.BadRequest();
            var result=await context.RequestServices.GetRequiredService<OperatorDashboard>().ReadAsync(actor,grants,query,
                context.RequestServices.GetRequiredService<TimeProvider>().GetUtcNow(),budget.Token);
            return Results.Json(result,new JsonSerializerOptions(JsonSerializerDefaults.Web)
            { Converters={new JsonStringEnumConverter()} });
        }
        catch(JsonException) { return Results.BadRequest(); }
        catch(ArgumentException) { return Results.BadRequest(); }
        catch(InvalidOperationException) { return Results.NotFound(); }
        catch(Exception) when(!token.IsCancellationRequested) { return Results.StatusCode(503); }
    }

    private bool Authorized(HttpContext context)=>Private(context)&&CryptographicOperations.FixedTimeEquals(authorization,
        Encoding.UTF8.GetBytes(context.Request.Headers.Authorization.ToString()));

    private static bool Private(HttpContext context)=>SessionOperator.PrivatePeer(context)
        && !context.Request.Headers.ContainsKey("X-Forwarded-Host")
        && (context.Request.Host.Host is "localhost" or "127.0.0.1" or "[::1]");
    private static IResult Asset(HttpContext context,string content,string contentType)
    {
        if(!Private(context)) return Results.NotFound();
        context.Response.Headers.ContentSecurityPolicy="default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'";
        return Results.Text(content,contentType);
    }
    private static string Key(SourceIdentity source)=>$"{(int)source.Provider}-{source.SourceId}";
}
