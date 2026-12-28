using Intelliman.Contracts.Invitations;

namespace Intelliman.Core.Invitations;

public interface IInvitationConsentReader
{
    // Independent, trusted point-read of the verified recipient consent. Never
    // infer consent from a phone number, queue authorization or the command.
    Task<InvitationConsent?> ReadAsync(string environment, string producer,
        string recipientCommitment, string bindingDigest, CancellationToken token);
}

public interface IInvitationPreflight
{
    Task<InvitationRuntimeProof?> ReadAsync(InviteWhatsAppGroupMemberCommand command,
        InvitationAudit audit, CancellationToken token);
}

public enum InvitationExecutionResult { Terminal, RetryBeforeSubmit }

public sealed class InvitationExecution(InvitationAdmission admission, IInvitationAuditStore store,
    IInvitationConsentReader consent, IInvitationPreflight preflight, IPrivateInvitationProvider provider, TimeProvider clock)
{
    public async Task<InvitationExecutionResult> ExecuteAsync(InvitationPolicy policy, string producer,
        InviteWhatsAppGroupMemberCommand command, CancellationToken token)
    {
        var coordinator = new InvitationCoordinator(admission, store);
        var recipient = admission.RecipientCommitment(policy.Environment, command);
        async Task<InvitationConsent?> ReadConsentAsync(InviteBinding? binding)
            => binding == null ? null : await consent.ReadAsync(policy.Environment, producer, recipient, binding.BindingDigest, token);
        // First recover the exact command's existing durable state. A terminal
        // duplicate is not new consent discovery, and an unavailable issuer must
        // not turn a recorded outcome into a queue failure.
        var audit = await coordinator.FindAsync(policy,producer,command,token);
        if(audit == null)
        {
            var candidates = policy.Bindings.Where(b => b.DestinationId == command.DestinationId
                && (command.AccountAlias == null || b.AccountAlias == command.AccountAlias)).ToArray();
            // No consent service/provider access for disabled, expired or unauthorized scope.
            var now = clock.GetUtcNow();
            InvitationConsent? initialConsent = policy.Enabled && now >= command.CreatedAt && now < command.ExpiresAt
                && candidates.Length == 1 && candidates[0].Enabled && candidates[0].Mode == InviteMode.ExistingLink
                && policy.Producers.Contains((producer,candidates[0].AccountAlias,candidates[0].DestinationId))
                ? await ReadConsentAsync(candidates[0]) : null;
            audit = await coordinator.CreateAsync(policy,producer,command,initialConsent,clock.GetUtcNow(),token);
        }
        if(audit.State != InviteState.Ready)
        {
            await coordinator.FinalizeExpiredAsync(policy,producer,command,audit,clock.GetUtcNow(),token);
            return InvitationExecutionResult.Terminal;
        }
        // A current consent reader may no longer serve the frozen binding.
        // Let the normal conditional audit transition record a local refusal.
        Task<InvitationConsent?> RefreshConsentAsync()
            => InvitationAdmission.ScopeRefusal(audit, policy, producer, command, clock.GetUtcNow()) is null
                ? ReadConsentAsync(audit.Binding)
                : Task.FromResult<InvitationConsent?>(null);

        var refreshed = await RefreshConsentAsync();
        var preliminary = admission.Prepare(audit,audit.Version,policy,producer,command,refreshed,null,clock.GetUtcNow());
        InvitationRuntimeProof? proof = null;
        if(preliminary.State is InviteState.Ready or InviteState.Unknown)
        {
            try { proof = await preflight.ReadAsync(command,audit,token); }
            catch(Exception) when(!token.IsCancellationRequested) { /* bounded no-submit deferral */ }
            // Recheck after any preflight attempt. If consent already refused
            // preflight, retain that observation for the conditional audit update.
            refreshed = await RefreshConsentAsync();
        }
        var claim = await coordinator.TryClaimAsync(policy,producer,command,refreshed,proof,clock.GetUtcNow(),token);
        if(claim == null)
        {
            var read=await store.ReadAsync(policy.Environment,command.CommandId,token);
            return read?.State == InviteState.Ready ? InvitationExecutionResult.RetryBeforeSubmit : InvitationExecutionResult.Terminal;
        }
        InvitationProviderResult result;
        try
        {
            InvitationAdmission.RequireSubmission(claim,clock.GetUtcNow());
            using var budget = CancellationTokenSource.CreateLinkedTokenSource(token);
            budget.CancelAfter(claim.SubmitUntil!.Value-clock.GetUtcNow());
            // Once claimed no duplicate is allowed to submit. The provider
            // must recheck exact link/account/contact before its single action.
            result = await provider.SubmitOnceAsync(command,claim,budget.Token);
        }
        catch (Exception) { result = new(InviteProviderDecision.Unknown,null); }
        var completed = InvitationAdmission.Record(claim,claim.Version,result);
        using var recordBudget = new CancellationTokenSource(InvitationAdmission.FinalRecordBudget);
        // Failure preserves durable Submitting, which will never authorize replay.
        _ = await store.TryReplaceAsync(claim,completed,recordBudget.Token);
        return InvitationExecutionResult.Terminal;
    }
}
