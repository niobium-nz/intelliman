using System.Collections.Immutable;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using Azure.Data.Tables;
using Azure.Identity;
using Intelliman.Contracts.Configuration;
using Intelliman.Core.Administration;
using Intelliman.Core.Direct;
using Intelliman.Core.Hosting;
using Intelliman.Server.Direct;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Administration;

internal sealed class GroupAdminEndpoint(string key, AdminActor actor, IReadOnlyDictionary<string,AdminScope> scopes)
{
    private const string Path = "/operator/group-administration";
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    { UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow, AllowDuplicateProperties = false,
        RespectRequiredConstructorParameters = true, RespectNullableAnnotations = true };
    private readonly byte[] authorization = Encoding.ASCII.GetBytes("Bearer " + key);
    // Keep scope private even in a default build.
    internal bool IsConfigured => scopes.Count != 0 && actor.SubjectId != Guid.Empty && authorization.Length > 7;

    // Existing owner-only private operator key is bound to one configured actor.
    // No actor, group address, sender identity or revision is trusted from the request.
    internal static bool Register(WebApplicationBuilder builder, HostProfile profile, Func<string?>? nativeAppName = null,
        Func<Uri,string,Guid,TableClientOptions,TableClient>? createAuditClient = null)
    {
        var root = builder.Configuration.GetSection("Intelliman");
        var config = root.GetSection("GroupAdministration");
        if (!config.GetValue<bool>("Enabled")) return false;
        string[] competingFeatures = [
            "Dispatch:Enabled", "WhatsApp:Runtime:Enabled", "WhatsAppOnboarding:Enabled", "SenderSignIn:Enabled",
            "OperatorProbe:Enabled", "Preprocessing:Enabled", "DeadLetterOperator:Enabled", "Invitation:Enabled",
            "Watchers:WhatsApp:Enabled", "Watchers:FacebookPage:Enabled", "WhatsApp:LegacyCatalog:Enabled",
            "Relay:RecoveryControl:Enabled", "Relay:PublicationRecovery:Enabled", "Relay:DurableDispatch:Enabled",
            "Relay:DurableDispatch:RepairExecution:Enabled", "Relay:HistoryRecovery:Enabled",
            "Relay:HistoryRecovery:TargetEnabled", "Relay:HistoryRecovery:WhatsAppEnabled",
            "Relay:SessionNotices:Enabled", "Relay:PublicationOutbox:Enabled", "Relay:PreprocessSource:Enabled",
            "Relay:PreprocessorDispatch:Enabled"
        ];
        if (profile.Role != HostRole.Dispatcher || profile.Environment == DeploymentEnvironment.Local
            || profile.WhatsAppWatcherConfigured || profile.FacebookPageWatcherConfigured || RelaySettings.Enabled(root)
            || root.GetSection("DirectProbe").Exists() || root["StartupProbeRunId"] is not null
            || root["TransportProbeRunId"] is not null || competingFeatures.Any(flag=>root.GetValue<bool>(flag)))
            throw new InvalidOperationException("Use the independent private hosted group administration role.");
#if !INTELLIMAN_WAHA_ADMIN
        throw new InvalidOperationException("Group administration requires the independently verified WAHA adapter build.");
#else
        // The deployment scope is a durable audit namespace, never a feature
        // switch. Match the real ACA host before registering network clients.
        string scopeName = profile.Environment.ToString().ToUpperInvariant();
        string? expectedApp = config["OwningAppName"];
        string? actualApp = nativeAppName is null ? Environment.GetEnvironmentVariable("CONTAINER_APP_NAME") : nativeAppName();
        // Expected app name is emitted by the protected environment model,
        // never derived from the durability scope. A merged config imitation
        // of the native runtime identity cannot satisfy the process read.
        if (expectedApp is null || !System.Text.RegularExpressions.Regex.IsMatch(expectedApp, @"^[a-z][a-z0-9-]{0,30}[a-z0-9]$")
            || expectedApp.Contains("--",StringComparison.Ordinal) || actualApp != expectedApp)
            throw new InvalidOperationException("Group administration requires the owning hosted app.");
        string guard = builder.Configuration["WHATSAPP_SENDER_GUARD_KEY"] ?? "";
        string key = builder.Configuration["WHATSAPP_SENDER_OPERATOR_KEY"] ?? "";
        if (!SenderRuntime.ValidCredentials(guard,key)
            || !Guid.TryParse(config["Operator:TenantId"],out var tenant) || tenant == Guid.Empty
            || !Guid.TryParse(config["Operator:SubjectId"],out var subject) || subject == Guid.Empty
            || !Guid.TryParse(builder.Configuration["AZURE_CLIENT_ID"],out var identity) || identity == Guid.Empty)
            throw new InvalidOperationException("Private administration operator configuration invalid.");
        string account = root["WhatsApp:AccountAlias"] ?? "";
        string sender = config["SenderId"] ?? "";
        string normalized = sender.Replace("@s.whatsapp.net","@c.us",StringComparison.Ordinal);
        string fingerprint = root["WhatsApp:CatalogAccountFingerprint"] ?? "";
        if (fingerprint != Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(normalized))))
            throw new InvalidOperationException("Sender identity does not match the selected catalog account.");
        var authenticated = new AdminActor(tenant,subject);
        string revision = RelaySettings.RoutingRevision(root);
        var destinations = root.GetSection("Destinations").GetChildren().ToDictionary(d=>d.Key,d=>d["GroupId"]??"",StringComparer.Ordinal);
        var selected = config.GetSection("Groups").GetChildren().ToDictionary(g=>g.Key,g=>
        {
            if(!destinations.TryGetValue(g.Key,out var address)) throw new InvalidOperationException("Unknown destination alias.");
            return new AdminScope(scopeName,revision,account,g.Key,address,sender,[authenticated],
                [.. g.GetSection("OwnerAdminIds").GetChildren().Select(o=>o.Value??"")]);
        },StringComparer.Ordinal);
        if (selected.Count == 0) throw new InvalidOperationException("Select an administration group.");
        foreach(var scope in selected.Values) GroupAdministration.ValidateConfiguredScope(scope);
        // The canonical application-state setting is injected by the deployed
        // environment. Existing checked legacy installations use the old
        // role-specific alias; migrate from either schema without hiding a
        // conflict. The exact role identity and table-scoped grant remain
        // deployment authority, not inferred from a mutable account label.
        string? canonicalEndpoint = root["Storage:ApplicationState"];
        string? legacyEndpoint = config["TableEndpoint"];
        var uri = TableEndpoint(canonicalEndpoint ?? legacyEndpoint);
        if (canonicalEndpoint is not null && legacyEndpoint is not null && uri != TableEndpoint(legacyEndpoint))
            throw new InvalidOperationException("Conflicting application-state Table configuration.");
        builder.Services.AddSingleton(new GroupAdminEndpoint(key,authenticated,selected));
        builder.Services.AddSingleton(TimeProvider.System);
        builder.Services.AddWahaGroupAdmin(guard);
        builder.Services.AddHttpClient(typeof(IWahaGroupAdmin).FullName!)
            .AddHttpMessageHandler(()=>new AdminCatalogProof(fingerprint));
        builder.Services.AddSingleton<IGroupAdminAuditStore>(_ =>
        {
            var opts = new TableClientOptions(); opts.Diagnostics.IsLoggingContentEnabled=false;
            opts.Retry.MaxRetries=0;
            // Only a deliberately supplied internal fixture factory substitutes
            // the terminal SDK client; keep actual registration, URI, identity,
            // table and owning-scope selection on the ordinary code path.
            const string tableName = "GroupAdminAudits";
            var client = createAuditClient is null
                ? new TableClient(uri,tableName,new ManagedIdentityCredential(ManagedIdentityId.FromUserAssignedClientId(identity.ToString("D"))),opts)
                : createAuditClient(uri,tableName,identity,opts);
            return new TableGroupAdminAuditStore(client,scopeName);
        });
        builder.Services.AddScoped<GroupAdminRuntime>();
        return true;
#endif
    }

#if INTELLIMAN_WAHA_ADMIN
    private static Uri TableEndpoint(string? endpoint)
    {
        if (!Uri.TryCreate(endpoint,UriKind.Absolute,out var uri) || uri.Scheme!="https"
            || !System.Text.RegularExpressions.Regex.IsMatch(uri.IdnHost, @"^[a-z0-9]{3,24}\.table\.core\.windows\.net$", System.Text.RegularExpressions.RegexOptions.CultureInvariant)
            || !uri.IsDefaultPort || uri.AbsolutePath!="/" || uri.Query!="" || uri.UserInfo!="" || uri.Fragment!="")
            throw new InvalidOperationException("Configure the environment-owned application-state Table endpoint.");
        return uri;
    }

    internal void Map(WebApplication app)
    {
        app.MapGet(Path+"/groups",(HttpContext http)=>Authorized(http)
            ? Results.Json(scopes.Values.Select(s=>new {s.Environment,s.Revision,s.AccountAlias,s.GroupAlias,MinimumOwnerAdmins=GroupAdministration.MinimumOwnerAdmins}))
            : Results.NotFound());
        app.MapGet(Path+"/{group}/members",(HttpContext http,string group,CancellationToken token)=>QueryAsync(http,group,AdminOperation.ReadMembers,token));
        app.MapGet(Path+"/{group}/pending",(HttpContext http,string group,CancellationToken token)=>QueryAsync(http,group,AdminOperation.ReadPending,token));
        app.MapPost(Path+"/{group}/commands",(HttpContext http,string group,CancellationToken token)=>ExecuteAsync(http,group,token));
    }
    private bool Authorized(HttpContext http) => SessionOperator.PrivatePeer(http)
        && !http.Request.Headers.ContainsKey("X-Forwarded-Host")
        && http.Request.Host.Host is "localhost" or "127.0.0.1" or "[::1]"
        && CryptographicOperations.FixedTimeEquals(authorization,Encoding.UTF8.GetBytes(http.Request.Headers.Authorization.ToString()));
    private async Task<IResult> QueryAsync(HttpContext http,string group,AdminOperation operation,CancellationToken token)
    {
        if(!Authorized(http)||!scopes.TryGetValue(group,out var scope)) return Results.NotFound();
        using var budget=CancellationTokenSource.CreateLinkedTokenSource(token); budget.CancelAfter(TimeSpan.FromSeconds(45));
        try
        {
            var result=await http.RequestServices.GetRequiredService<GroupAdminRuntime>().QueryAsync(scope,actor,operation,budget.Token);
            return operation==AdminOperation.ReadMembers
                ? Results.Json(new {result.Policy,result.Inventory.Members})
                : Results.Json(new {result.Policy,result.Inventory.Pending});
        }
        catch(InvalidOperationException) { return Results.StatusCode(403); }
        catch(WahaGroupAccessException e) when(e.StatusCode is 401 or 403) { return Results.StatusCode(403); }
        catch(Exception) when(!token.IsCancellationRequested) { return Results.StatusCode(503); }
    }
    internal sealed record CommandBody(Guid CommandId, string Operation, string Reason, ImmutableArray<string> ParticipantIds);
    private async Task<IResult> ExecuteAsync(HttpContext http,string group,CancellationToken token)
    {
        if(!Authorized(http)||!scopes.TryGetValue(group,out var scope)) return Results.NotFound();
        if(!http.Request.HasJsonContentType() || http.Request.ContentLength is >8192
            || http.Request.Headers["X-Intelliman-Operation"]!="group-administration") return Results.BadRequest();
        using var budget=CancellationTokenSource.CreateLinkedTokenSource(token); budget.CancelAfter(TimeSpan.FromSeconds(90));
        try
        {
            byte[] bytes=new byte[8193];int count=0,read;
            while(count<bytes.Length && (read=await http.Request.Body.ReadAsync(bytes.AsMemory(count),budget.Token))>0) count+=read;
            if(count>8192) return Results.BadRequest();
            var body=JsonSerializer.Deserialize<CommandBody>(bytes.AsSpan(0,count),Json);
            if(body==null || body.Operation is not ("approve" or "remove")) return Results.BadRequest();
            var command=new AdminCommand(body.CommandId,scope.Environment,scope.Revision,scope.AccountAlias,scope.GroupAlias,actor,
                body.Operation=="approve"?AdminOperation.Approve:AdminOperation.Remove,body.Reason,body.ParticipantIds);
            var result=await http.RequestServices.GetRequiredService<GroupAdminRuntime>().ExecuteAsync(scope,actor,command,budget.Token);
            return Results.Json(new {result.Command.CommandId,result.Phase,result.Targets,result.CompletedAt},new JsonSerializerOptions(JsonSerializerDefaults.Web)
            {Converters={new JsonStringEnumConverter()}});
        }
        catch(JsonException) {return Results.BadRequest();}
        catch(ArgumentException) {return Results.BadRequest();}
        catch(InvalidOperationException) {return Results.StatusCode(409);}
        catch(Exception) when(!token.IsCancellationRequested) {return Results.StatusCode(503);}
    }
#else
    internal void Map(WebApplication app) => throw new InvalidOperationException("Group administration disabled.");
#endif
}
internal sealed class AdminCatalogProof(string fingerprint) : DelegatingHandler
{
    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
    {
        var response=await base.SendAsync(request,token);
        if(response.IsSuccessStatusCode && (!response.Headers.TryGetValues("X-Intelliman-Catalog-Account",out var proof)
            || !proof.SequenceEqual([fingerprint]) || !response.Headers.TryGetValues("X-Intelliman-Guard",out var owner)
            || !owner.SequenceEqual(["group-admin-v1"])))
        { response.Dispose(); throw new HttpRequestException("Administration ownership unavailable."); }
        return response;
    }
}
