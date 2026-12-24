using Intelliman.Contracts.Invitations;

namespace Intelliman.Core.Invitations;

// Private typed contract deliberately exposes neither arbitrary messages nor
// raw link/contact data. The owning adapter independently resolves current
// configured binding, consent, provider identity and durable claim.
public sealed record ExistingLinkObservation(InvitationRuntimeProof Proof)
{ public override string ToString()=>"ExistingLinkObservation"; }
public interface IExistingLinkWire
{
    Task<ExistingLinkObservation> ObserveAsync(InviteWhatsAppGroupMemberCommand command,InvitationAudit audit,CancellationToken token);
    Task<InvitationProviderResult> SendPrivateInviteOnceAsync(InviteWhatsAppGroupMemberCommand command,InvitationAudit claimed,CancellationToken token);
}
public sealed class ExistingLinkInvitation(IExistingLinkWire wire, TimeProvider clock)
    : IInvitationPreflight,IPrivateInvitationProvider
{
    public async Task<InvitationRuntimeProof?> ReadAsync(InviteWhatsAppGroupMemberCommand command,InvitationAudit audit,CancellationToken token)
    {
        var read=await wire.ObserveAsync(command,audit,token);
        return Validate(read,audit) ? read.Proof : read.Proof with {CanInvite=false};
    }
    public async Task<InvitationProviderResult> SubmitOnceAsync(InviteWhatsAppGroupMemberCommand command,InvitationAudit claimed,CancellationToken token)
    {
        InvitationAdmission.RequireSubmission(claimed,clock.GetUtcNow());
        // The typed owning wire reconstructs the fixed copy internally only
        // after rechecking claim, consent and current provider state. No
        // caller-controlled contact address, link or free-form message.
        return await wire.SendPrivateInviteOnceAsync(command,claimed,token);
    }
    private bool Validate(ExistingLinkObservation read,InvitationAudit audit)
    {
        if(audit.Binding is not {Enabled:true,Mode:InviteMode.ExistingLink} binding||read.Proof.Environment!=audit.Environment
            ||read.Proof.AccountAlias!=binding.AccountAlias||read.Proof.BindingDigest!=binding.BindingDigest
            ||read.Proof.RecipientCommitment!=audit.RecipientCommitment||read.Proof.ExistingLinkDigest!=binding.ExistingLinkDigest
            ||!read.Proof.OwningSenderVerified||!read.Proof.CanInvite||read.Proof.TemporarilyUnavailable
            ||read.Proof.ObservedAt.Offset!=TimeSpan.Zero||read.Proof.ObservedAt>clock.GetUtcNow()
            ||clock.GetUtcNow()-read.Proof.ObservedAt>=TimeSpan.FromSeconds(30))return false;
        return read.Proof.Contact is InviteContactState.Invalid or InviteContactState.VerifiedMember or InviteContactState.VerifiedNonMember;
    }
}
