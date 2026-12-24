using System.Security.Cryptography;
using System.Text.Json;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Direct;

namespace Intelliman.Core.Recovery;

public static class DeadLetterOwnership
{
    // Same exact ordered point-read digest for admission and execution.
    // It is not an atomic cross-partition snapshot: selected target CAS is
    // the final ownership boundary.
    public static string Compute(DeadLetterScope scope, StoredPublicationIntent publication,
        FrozenDispatchPlan plan, IReadOnlyList<TargetDeliveryState> rows)
    {
        if (rows.Count != plan.Targets.Length) throw new InvalidOperationException("Incomplete ownership evidence.");
        List<object> ownership = [new { scope.Environment,scope.NamespaceAlias,scope.Queue,
            publication.Intent.JobId,publication.ETag,plan.PlanSha256 }];
        for (int i=0;i<rows.Count;i++)
        {
            var row = rows[i];
            TargetDeliveryLedger.ValidateState(row);
            TargetDeliveryLedger.RequireSameSnapshot(row,plan.Targets[i]);
            if (string.IsNullOrWhiteSpace(row.StoreETag) || row.StoreETag == "*")
                throw new InvalidOperationException("Target ownership ETag unavailable.");
            ownership.Add(new { row.Target.TargetKey,row.Version,row.StoreETag });
        }
        return Convert.ToHexStringLower(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(ownership)));
    }
}
