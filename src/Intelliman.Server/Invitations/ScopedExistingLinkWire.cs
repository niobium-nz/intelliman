#if INTELLIMAN_WAHA_INVITATION
using Intelliman.Contracts.Invitations;
using Intelliman.Core.Invitations;
using Intelliman.Core.Direct;
using Intelliman.Server.Direct;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Invitations;

// Source-only candidate. Do not register until a dedicated same-app owning
// invitation runtime and independent live consent reader are approved/proven.
// No ordinary Dispatcher guard or provider session/key is repurposed here.
internal sealed class ScopedExistingLinkWire(IWahaExistingLinkInvitation provider,InvitationAdmission admission,
    IInvitationAuditStore store,IInvitationConsentReader consent,InvitationPolicy policy,string account,
    string fingerprint,IReadOnlyDictionary<string,string> configuredGroups,TimeProvider clock):IExistingLinkWire
{
    private readonly HashSet<Guid> submitted=[];

    private WahaExistingLinkRequest Resolve(InviteWhatsAppGroupMemberCommand command,InvitationAudit audit)
    {
        admission.RequireSameCommand(audit,policy.Environment,audit.Producer,command);
        if(!policy.Enabled||policy.Environment is not ("TEST" or "PROD")||audit.Binding is not {Enabled:true,Mode:InviteMode.ExistingLink} binding
            ||audit.ConsentReference is not {Length:64} reference||!reference.All(char.IsAsciiHexDigitLower)
            ||audit.ExpiresAt<=clock.GetUtcNow()||binding.AccountAlias!=account||command.AccountAlias!=null&&command.AccountAlias!=account
            ||command.DestinationId!=binding.DestinationId||policy.Bindings.Count(b=>b==binding)!=1
            ||!policy.Producers.Contains((audit.Producer,binding.AccountAlias,binding.DestinationId))
            ||!configuredGroups.TryGetValue(binding.DestinationId,out string? address)
            ||binding.BindingDigest!=CatalogDispatchBindings.BindingDigest(account,binding.DestinationId,address,CatalogAccountProof.RequireFingerprint(fingerprint))
            ||binding.ExistingLinkDigest is not {Length:64} digest||!digest.All(char.IsAsciiHexDigitLower))
            throw new InvalidOperationException("Invitation policy, consent or selected group binding differs.");
        return new(address,fingerprint,digest,command.MobileNumber);
    }

    private async Task<bool> CurrentAsync(InviteWhatsAppGroupMemberCommand command,InvitationAudit expected,bool claimed,CancellationToken token)
    {
        _=Resolve(command,expected);
        if(string.IsNullOrWhiteSpace(expected.StoreETag)||expected.StoreETag=="*"
            ||expected.State!=(claimed?InviteState.Submitting:InviteState.Ready))
            return false;
        if(claimed)InvitationAdmission.RequireSubmission(expected,clock.GetUtcNow());
        var actual=await store.ReadAsync(expected.Environment,expected.CommandId,token);
        if(actual!=expected)return false; // Exact persisted record and returned provider ETag.
        var binding=expected.Binding!;
        var verified=await consent.ReadAsync(expected.Environment,expected.Producer,expected.RecipientCommitment,binding.BindingDigest,token);
        var now=clock.GetUtcNow();
        if(verified==null||verified.Environment!=expected.Environment||verified.Producer!=expected.Producer
            ||verified.RecipientCommitment!=expected.RecipientCommitment||verified.BindingDigest!=binding.BindingDigest
            ||verified.ConsentReference!=expected.ConsentReference||!verified.AuthorizedToInvite||!verified.ExplicitConsent||verified.OptedOut
            ||verified.VerifiedAt==default||verified.VerifiedAt.Offset!=TimeSpan.Zero||verified.ExpiresAt.Offset!=TimeSpan.Zero
            ||verified.VerifiedAt>now||verified.ExpiresAt<=now)return false;
        return await store.ReadAsync(expected.Environment,expected.CommandId,token)==expected;
    }

    public async Task<ExistingLinkObservation> ObserveAsync(InviteWhatsAppGroupMemberCommand command,InvitationAudit audit,CancellationToken token)
    {
        var request=Resolve(command,audit);
        // CaptureAsync returns the create-only initial model without a store
        // ETag; obtain the exact point-read before any provider preflight.
        if(audit.State==InviteState.Ready&&audit.StoreETag==null)
        {
            var actual=await store.ReadAsync(audit.Environment,audit.CommandId,token);
            if(actual!=null&&actual with {StoreETag=null}==audit)audit=actual;
        }
        bool claimed=audit.State==InviteState.Submitting;
        var start=clock.GetUtcNow();
        ExistingLinkObservation Result(bool owned,bool canInvite,string? digest,InviteContactState state,bool unavailable=false)
            =>new(new(audit.Environment,account,audit.Binding!.BindingDigest,digest,audit.RecipientCommitment,start,owned,canInvite,state,unavailable));
        if(!await CurrentAsync(command,audit,claimed,token))
            return Result(false,false,null,InviteContactState.Uncertain);
        var evidence=await provider.ObserveAsync(request,token);
        if(!await CurrentAsync(command,audit,claimed,token))
            return Result(false,false,null,InviteContactState.Uncertain);
        return evidence.Eligibility switch
        {
            WahaInvitationEligibility.Eligible when evidence.OwningIdentityVerified&&evidence.LinkVerified
                =>Result(true,true,request.ExistingLinkDigest,InviteContactState.VerifiedNonMember),
            WahaInvitationEligibility.AlreadyMember when evidence.OwningIdentityVerified&&evidence.LinkVerified
                =>Result(true,true,request.ExistingLinkDigest,InviteContactState.VerifiedMember),
            WahaInvitationEligibility.InvalidContact when evidence.OwningIdentityVerified&&evidence.LinkVerified
                =>Result(true,true,request.ExistingLinkDigest,InviteContactState.Invalid),
            WahaInvitationEligibility.Unavailable or WahaInvitationEligibility.UncertainContact
                =>Result(evidence.OwningIdentityVerified,false,null,InviteContactState.Uncertain,true),
            _=>Result(evidence.OwningIdentityVerified,false,null,InviteContactState.Uncertain)
        };
    }

    public async Task<InvitationProviderResult> SendPrivateInviteOnceAsync(InviteWhatsAppGroupMemberCommand command,
        InvitationAudit claimed,CancellationToken token)
    {
        var request=Resolve(command,claimed);
        if(!await CurrentAsync(command,claimed,true,token))return new(InviteProviderDecision.Refused,null);
        lock(submitted)if(!submitted.Add(claimed.CommandId))return new(InviteProviderDecision.Unknown,null);
        // InvitationCoordinator grants only the winning conditional claim;
        // reloaded Submitting rows never create new authority. The provider
        // callback rechecks the same claim and current independent consent
        // after its fresh provider preflight and just before one action.
        var result=await provider.SubmitOnceAsync(request,
            cancellation=>CurrentAsync(command,claimed,true,cancellation),token);
        return result.Outcome switch
        {
            WahaInvitationOutcome.Accepted when result.ReceiptDigest is {Length:64} receipt&&receipt.All(char.IsAsciiHexDigitLower)
                =>new(InviteProviderDecision.Accepted,receipt),
            WahaInvitationOutcome.RefusedBeforeSubmit=>new(InviteProviderDecision.Refused,null),
            _=>new(InviteProviderDecision.Unknown,null)
        };
    }
}
#endif
