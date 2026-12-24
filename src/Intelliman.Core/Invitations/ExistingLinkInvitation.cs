using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using Intelliman.Contracts.Invitations;

namespace Intelliman.Core.Invitations;

// Private transport contract deliberately exposes neither group mutations nor
// arbitrary messages. No live implementation or registration is supplied.
// A separately authorized owning-runtime adapter must independently prove all
// observations from the exact pinned account, selected group and contact.
public sealed record ExistingLinkObservation(InvitationRuntimeProof Proof,string? ExistingCode,string? ContactAddress)
{ public override string ToString()=>"ExistingLinkObservation"; }
public interface IExistingLinkWire
{
    Task<ExistingLinkObservation> ObserveAsync(InviteWhatsAppGroupMemberCommand command,InvitationAudit audit,CancellationToken token);
    Task<InvitationProviderResult> SendPrivateInviteOnceAsync(string verifiedContactAddress,string fixedMessage,CancellationToken token);
}
public sealed class ExistingLinkInvitation(IExistingLinkWire wire, TimeProvider clock)
    : IInvitationPreflight,IPrivateInvitationProvider
{
    public async Task<InvitationRuntimeProof?> ReadAsync(InviteWhatsAppGroupMemberCommand command,InvitationAudit audit,CancellationToken token)
    {
        var read=await wire.ObserveAsync(command,audit,token);
        return Validate(read,command,audit) ? read.Proof : read.Proof with {CanInvite=false};
    }
    public async Task<InvitationProviderResult> SubmitOnceAsync(InviteWhatsAppGroupMemberCommand command,InvitationAudit claimed,CancellationToken token)
    {
        InvitationAdmission.RequireSubmission(claimed,clock.GetUtcNow());
        var read=await wire.ObserveAsync(command,claimed,token);
        if(!Validate(read,command,claimed)||read.Proof.Contact!=InviteContactState.VerifiedNonMember)
            return new(InviteProviderDecision.Refused,null);
        InvitationAdmission.RequireSubmission(claimed,clock.GetUtcNow());
        // Fixed copy. Existing link only. A general link may be forwarded,
        // is not single-use and grants no automatic membership.
        return await wire.SendPrivateInviteOnceAsync(read.ContactAddress!,
            "You are invited to join this WhatsApp group if you wish: https://chat.whatsapp.com/"+read.ExistingCode,token);
    }
    private bool Validate(ExistingLinkObservation read,InviteWhatsAppGroupMemberCommand command,InvitationAudit audit)
    {
        if(audit.Binding is not {Enabled:true,Mode:InviteMode.ExistingLink} binding||read.Proof.Environment!=audit.Environment
            ||read.Proof.AccountAlias!=binding.AccountAlias||read.Proof.BindingDigest!=binding.BindingDigest
            ||read.Proof.RecipientCommitment!=audit.RecipientCommitment||read.Proof.ExistingLinkDigest!=binding.ExistingLinkDigest
            ||!read.Proof.OwningSenderVerified||!read.Proof.CanInvite||read.Proof.TemporarilyUnavailable
            ||read.Proof.ObservedAt.Offset!=TimeSpan.Zero||read.Proof.ObservedAt>clock.GetUtcNow()
            ||clock.GetUtcNow()-read.Proof.ObservedAt>=TimeSpan.FromSeconds(30))return false;
        if(read.Proof.Contact is InviteContactState.Invalid or InviteContactState.VerifiedMember)return true;
        if(read.Proof.Contact!=InviteContactState.VerifiedNonMember||read.ExistingCode==null
            ||!Regex.IsMatch(read.ExistingCode,@"\A[A-Za-z0-9_-]{10,64}\z")
            ||read.ContactAddress==null
            // Accept only an independently verified exact phone ID. A LID
            // result remains uncertain until the pinned provider proves mapping.
            ||read.ContactAddress!=command.MobileNumber[1..]+"@c.us")return false;
        var digest=Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes("https://chat.whatsapp.com/"+read.ExistingCode)));
        return digest==binding.ExistingLinkDigest;
    }
}
