using Intelliman.Contracts.Configuration;
using Intelliman.Core.Hosting;
using Intelliman.Server.Direct;
#if INTELLIMAN_WAHA_INVITATION
using Azure.Data.Tables;
using Azure.Identity;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Invitations;
using Intelliman.Core.Direct;
using Intelliman.Core.Invitations;
using Niobium.Messaging.Dapr;
using Niobium.WhatsApp.Waha;
#endif

namespace Intelliman.Server.Invitations;
internal static class InvitationWorkerRegistration
{
    internal static bool Register(WebApplicationBuilder builder,HostProfile profile)
    {
        var root=builder.Configuration.GetSection("Intelliman");
        var options=root.GetSection("Invitation");
        if(!options.GetValue<bool>("Enabled"))return false;
        if(profile.Environment!=DeploymentEnvironment.Test||profile.Role!=HostRole.Dispatcher
            ||profile.WhatsAppWatcherConfigured||profile.FacebookPageWatcherConfigured||RelaySettings.Enabled(root)
            ||root.GetValue<bool>("Dispatch:Enabled")||root.GetValue<bool>("WhatsApp:Runtime:Enabled")
            ||root.GetValue<bool>("GroupAdministration:Enabled")||root.GetValue<bool>("WhatsAppOnboarding:Enabled")
            ||root.GetValue<bool>("SenderSignIn:Enabled")||root.GetValue<bool>("Preprocessing:Enabled")
            ||root.GetValue<bool>("DeadLetterOperator:Enabled")||root.GetValue<bool>("OperatorProbe:Enabled")
            ||root.GetValue<bool>("Relay:RecoveryControl:Enabled")
            ||root.GetValue<bool>("Relay:PublicationRecovery:Enabled")||root.GetValue<bool>("Relay:DurableDispatch:Enabled")
            ||root.GetValue<bool>("Relay:HistoryRecovery:TargetEnabled")||root.GetValue<bool>("Relay:HistoryRecovery:WhatsAppEnabled")
            ||root.GetSection("DirectProbe").Exists())
            throw new InvalidOperationException("Invitation requires a separate private TEST worker.");
#if !INTELLIMAN_WAHA_INVITATION
        throw new InvalidOperationException("Invitation requires the reviewed private source build.");
#else
        var services=builder.Services;
        // An explicit custom reader remains supported. No inferred consent,
        // dummy default, competing registration or implicit Table selection.
        string? consentStore=options["ConsentStore"];
        int customReaders=services.Count(d=>d.ServiceType==typeof(IInvitationConsentReader));
        bool azureTable=consentStore=="AzureTable";
        if(options.GetSection("ConsentStore").GetChildren().Any()
            ||(consentStore!=null&&!azureTable)||(azureTable?customReaders!=0:customReaders!=1))
            throw new InvalidOperationException("Choose exactly one independently verified invitation consent reader.");
        var account=SourceIdentity.RequireAlias(root["WhatsApp:AccountAlias"]??"");
        var fingerprint=CatalogAccountProof.RequireFingerprint(root["WhatsApp:CatalogAccountFingerprint"]);
        var key=builder.Configuration["WHATSAPP_SENDER_GUARD_KEY"]??"";
        var keyVersion=SourceIdentity.RequireAlias(options["CommitmentKeyVersion"]??"");
        byte[] commitment;
        try{commitment=Convert.FromBase64String(builder.Configuration["INTELLIMAN_INVITATION_COMMITMENT_KEY"]??"");}
        catch(FormatException){throw new InvalidOperationException("Protected invitation commitment key required.");}
        var admission=new InvitationAdmission(commitment,keyVersion);
        System.Security.Cryptography.CryptographicOperations.ZeroMemory(commitment);

        // One private owner-selected producer binding, no arbitrary queue/topic.
        string producer=SourceIdentity.RequireAlias(options["Producer"]??"");
        string app=SourceIdentity.RequireAlias(options["PublisherApp"]??"");
        string publisher=SourceIdentity.RequireAlias(options["PublisherComponent"]??"");
        string component=SourceIdentity.RequireAlias(options["Component"]??"");
        var groups=root.GetSection("Destinations").GetChildren().ToDictionary(x=>x.Key,x=>x["GroupId"]??"",StringComparer.Ordinal);
        _=new SenderDestinations(account,groups);
        var configured=options.GetSection("Groups").GetChildren().ToArray();
        if(configured.Length==0)throw new InvalidOperationException("Explicit owner-enabled invitation group required.");
        var scoped=new List<InviteBinding>();
        foreach(var group in configured)
        {
            string alias=SourceIdentity.RequireAlias(group.Key);
            if(!group.GetValue<bool>("Enabled")||!groups.TryGetValue(alias,out string? address))
                throw new InvalidOperationException("Invitation groups must belong to the selected account projection.");
            string link=CatalogAccountProof.RequireFingerprint(group["ExistingLinkDigest"]);
            scoped.Add(new(account,alias,CatalogDispatchBindings.BindingDigest(account,alias,address,fingerprint),link,true,InviteMode.ExistingLink));
        }
        int producerLimit=options.GetValue("ProducerHourlyLimit",5),groupLimit=options.GetValue("GroupHourlyLimit",5);
        if(producerLimit is <1 or >20||groupLimit is <1 or >20)
            throw new InvalidOperationException("Invitation quota outside supported bounds.");
        var policy=new InvitationPolicy("TEST",[..scoped],[..scoped.Select(b=>(producer,b.AccountAlias,b.DestinationId))],true,producerLimit,groupLimit);
        if(!Guid.TryParseExact(builder.Configuration["AZURE_CLIENT_ID"],"D",out Guid identity)||identity==Guid.Empty)
            throw new InvalidOperationException("Existing TEST invitation audit access required.");
        if(azureTable)
        {
            // Read-only projection of an independently authorized issuer.
            // Only this explicit invitation role receives the reader; the
            // separate consent table must never have the worker's audit write grant.
            services.AddSingleton<IInvitationConsentReader>(_ =>
            {
                var consentOptions=new TableClientOptions();
                consentOptions.Diagnostics.IsLoggingContentEnabled=false;
                consentOptions.Diagnostics.IsLoggingEnabled=false;
                consentOptions.Diagnostics.IsDistributedTracingEnabled=false;
                consentOptions.Retry.MaxRetries=0;
                var consentClient=new TableClient(new Uri(TableInvitationConsentReader.TestEndpoint),
                    TableInvitationConsentReader.TableName,
                    new ManagedIdentityCredential(ManagedIdentityId.FromUserAssignedClientId(identity.ToString("D"))),consentOptions);
                return new TableInvitationConsentReader(consentClient,"TEST",producer,keyVersion,
                    policy.Bindings.Select(binding=>binding.BindingDigest));
            });
        }
        // The existing scoped audit Table; no account-wide permission assumed.
        services.AddSingleton<IInvitationAuditStore>(_ =>
        {
            var tableOptions=new TableClientOptions();tableOptions.Diagnostics.IsLoggingContentEnabled=false;tableOptions.Retry.MaxRetries=0;
            return new TableInvitationAuditStore(new TableClient(new Uri("https://intellimanstdtest.table.core.windows.net"),
                "InvitationAudits",new ManagedIdentityCredential(ManagedIdentityId.FromUserAssignedClientId(identity.ToString("D"))),tableOptions));
        });
        services.AddSingleton(admission);
        services.AddSingleton(new InvitationWorkerScope(policy,producer));
        services.AddSingleton(new InvitationSubscription(component,app,publisher));
        services.AddSingleton(TimeProvider.System);
        CatalogInvitationClient.Register(services,key,fingerprint);
        services.AddScoped<IExistingLinkWire>(sp=>new ScopedExistingLinkWire(sp.GetRequiredService<IWahaExistingLinkInvitation>(),
            sp.GetRequiredService<InvitationAdmission>(),sp.GetRequiredService<IInvitationAuditStore>(),sp.GetRequiredService<IInvitationConsentReader>(),
            policy,account,fingerprint,groups,sp.GetRequiredService<TimeProvider>()));
        services.AddScoped<ExistingLinkInvitation>();
        services.AddScoped<IInvitationPreflight>(sp=>sp.GetRequiredService<ExistingLinkInvitation>());
        services.AddScoped<IPrivateInvitationProvider>(sp=>sp.GetRequiredService<ExistingLinkInvitation>());
        services.AddScoped<InvitationExecution>();
        services.AddScoped<IDaprQueueHandler<InviteWhatsAppGroupMemberCommand>,InvitationQueueHandler>();
        return true;
#endif
    }

    internal static void Map(WebApplication app)
    {
        app.Services.GetRequiredService<InvitationSubscription>().Map(app);
    }
}
