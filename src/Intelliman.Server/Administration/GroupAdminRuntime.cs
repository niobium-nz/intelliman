using System.Collections.Immutable;
using Intelliman.Core.Administration;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Administration;

internal sealed class GroupAdminRuntime(IWahaGroupAdmin provider, IGroupAdminAuditStore store, TimeProvider clock)
{
    // Reads are authenticated by the role-local named catalog supervisor: every
    // successful provider response proves the owning fingerprint/selected slot.
    // The exact sender identity and scope are loaded from private owner projection.
    private async Task<AdminInventory> InventoryAsync(AdminScope scope, CancellationToken token)
    {
        var observed = clock.GetUtcNow();
        await provider.VerifyRuntimeAsync(token);
        if (await provider.GetStatusAsync(token) != WahaSessionState.Working)
            throw new InvalidOperationException("Administration account unavailable.");
        var members = await provider.ReadParticipantsAsync(scope.GroupAddress, token);
        var pending = await provider.ReadJoinRequestsAsync(scope.GroupAddress, token);
        if (await provider.GetStatusAsync(token) != WahaSessionState.Working)
            throw new InvalidOperationException("Administration account unavailable.");
        return new(scope.Environment, scope.AccountAlias, scope.GroupAddress, scope.SenderId, observed, true,
            [.. members.Where(m => m.Role != WahaParticipantRole.Left).Select(m => new AdminMember(m.Id, m.PhoneJid,
                m.Role switch { WahaParticipantRole.Participant => AdminRole.Member, WahaParticipantRole.Admin => AdminRole.Admin,
                    WahaParticipantRole.SuperAdmin => AdminRole.SuperAdmin, _ => throw new InvalidOperationException("Unknown member role.") }))],
            [.. pending.Select(p => p.RequesterId)]);
    }

    private async Task<AdminInventory> MutationInventoryAsync(AdminScope scope, CancellationToken token)
    {
        try { return await InventoryAsync(scope, token); }
        catch(WahaGroupAccessException e) when(e.StatusCode is 401 or 403)
        { return new(scope.Environment,scope.AccountAlias,scope.GroupAddress,scope.SenderId,clock.GetUtcNow(),false,[],[]); }
        catch(InvalidOperationException)
        { return new(scope.Environment,scope.AccountAlias,scope.GroupAddress,scope.SenderId,clock.GetUtcNow(),false,[],[]); }
    }
    internal async Task<(AdminPolicyStatus Policy, AdminInventory Inventory)> QueryAsync(AdminScope scope, AdminActor actor,
        AdminOperation operation, CancellationToken token)
    {
        if (!scope.Operators.Contains(actor) || operation is not (AdminOperation.ReadMembers or AdminOperation.ReadPending))
            throw new InvalidOperationException("Administration access denied.");
        var inventory = await InventoryAsync(scope, token);
        return (GroupAdministration.RequireQuery(scope, actor, operation, inventory, clock.GetUtcNow()), inventory);
    }

    internal async Task<AdminAudit> ExecuteAsync(AdminScope scope, AdminActor actor, AdminCommand command, CancellationToken token)
    {
        if (!scope.Operators.Contains(actor) || actor != command.Actor || scope.Environment != command.Environment
            || scope.AccountAlias != command.AccountAlias || scope.GroupAlias != command.GroupAlias || scope.Revision != command.Revision)
            throw new InvalidOperationException("Administration access denied.");
        var saved = await store.ReadAsync(scope.Environment, command.CommandId, token);
        if (saved != null)
        {
            GroupAdministration.RequireSameCommand(saved, command, actor);
            GroupAdministration.RequireCurrentScope(saved, scope, actor);
            // Never replay a previously claimed or ambiguously recorded operation.
            if (saved.Phase != AdminAuditPhase.Planned)
                return await RecoverExpiredAsync(scope, actor, command, saved, token);
        }
        else
        {
            var inventory = await MutationInventoryAsync(scope, token);
            var planned = GroupAdministration.Plan(scope, actor, command, inventory, clock.GetUtcNow());
            if (!await store.TryCreateAsync(planned, token))
                return await ReadExistingAsync(scope, actor, command, token);
            saved = planned;
        }

        if (saved.Phase != AdminAuditPhase.Planned) return saved;
        var current = await MutationInventoryAsync(scope, token);
        var claimed = GroupAdministration.Reserve(saved, saved.Version, scope, actor, current, clock.GetUtcNow());
        if (!await store.TryReplaceAsync(saved, claimed, token))
            return await ReadExistingAsync(scope, actor, command, token);
        if (claimed.Phase != AdminAuditPhase.Submitting) return claimed;

        AdminAudit recorded;
        try
        {
            var ids = GroupAdministration.SubmissionIds(claimed, clock.GetUtcNow());
            using var budget = CancellationTokenSource.CreateLinkedTokenSource(token);
            budget.CancelAfter(claimed.SubmitUntil!.Value - clock.GetUtcNow());
            var outcomes = command.Operation == AdminOperation.Approve
                ? await provider.ApproveJoinRequestsAsync(scope.GroupAddress, ids, budget.Token)
                : await provider.RemoveParticipantsAsync(scope.GroupAddress, ids, budget.Token);
            recorded = GroupAdministration.Record(claimed, claimed.Version, outcomes.Select(o => new AdminProviderResult(
                o.RequestedId, o.ProviderId, o.Decision switch { WahaParticipantDecision.Accepted => AdminDecision.Accepted,
                    WahaParticipantDecision.Denied => AdminDecision.Denied, _ => AdminDecision.Unknown }, o.StatusCode)).ToArray(), clock.GetUtcNow());
        }
        catch (Exception)
        {
            recorded = GroupAdministration.MarkUnknown(claimed, claimed.Version, clock.GetUtcNow());
        }
        // The durable submitting row remains authoritative if this final update
        // is interrupted or fails; duplicate commands can never send again.
        using var recordBudget = new CancellationTokenSource(GroupAdministration.ResultRecordingBudget);
        if (!await store.TryReplaceAsync(claimed, recorded, recordBudget.Token))
            return await ReadExistingAsync(scope, actor, command, recordBudget.Token);
        return recorded;
    }

    private async Task<AdminAudit> ReadExistingAsync(AdminScope scope, AdminActor actor, AdminCommand command, CancellationToken token)
    {
        var existing = await ReadBoundAsync(scope, actor, command, token);
        return await RecoverExpiredAsync(scope, actor, command, existing, token);
    }

    private async Task<AdminAudit> ReadBoundAsync(AdminScope scope, AdminActor actor, AdminCommand command, CancellationToken token)
    {
        var existing = await store.ReadAsync(scope.Environment, command.CommandId, token)
            ?? throw new InvalidOperationException("Administration custody unavailable.");
        GroupAdministration.RequireSameCommand(existing, command, actor);
        GroupAdministration.RequireCurrentScope(existing, scope, actor);
        return existing;
    }

    private async Task<AdminAudit> RecoverExpiredAsync(AdminScope scope, AdminActor actor, AdminCommand command,
        AdminAudit existing, CancellationToken token)
    {
        var unknown = GroupAdministration.RecoverExpiredClaim(existing, scope, actor, clock.GetUtcNow());
        if (unknown is null) return existing;
        // The original provider attempt may have finished but its response is
        // unknown. One exact conditional transition; never invoke the provider
        // or overwrite a final result recorded by another caller.
        if (await store.TryReplaceAsync(existing, unknown, token)) return unknown;
        return await ReadBoundAsync(scope, actor, command, token);
    }
}
