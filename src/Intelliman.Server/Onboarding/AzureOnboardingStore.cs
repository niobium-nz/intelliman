using Azure;
using Azure.Data.Tables;

namespace Intelliman.Server.Onboarding;

// An existing Table in the selected environment. This store neither creates a table
// nor reads a credential, and never uses account/group addresses as keys.
internal sealed class AzureOnboardingStore(TableClient table, string scope) : IOnboardingStore
{
    private const int MaximumRows = 512;
    private string Accounts => scope + "-accounts";
    private string GroupPartition(string alias) => scope + "-groups-" + alias;

    public async Task<IReadOnlyList<AccountBinding>> AccountsAsync(CancellationToken token)
        => (await PartitionAsync(Accounts, token)).Select(ReadAccount).ToArray();

    public async Task<AccountBinding?> AccountAsync(string alias, CancellationToken token)
    {
        TableEntity? entity = await ReadAsync(Accounts, alias, token);
        return entity is null ? null : ReadAccount(entity);
    }

    public Task InsertAccountAsync(AccountBinding account, CancellationToken token)
        => WriteAsync(() => table.AddEntityAsync(ToAccount(account), token));

    public async Task UpdateAccountAsync(AccountBinding current, AccountBinding next, CancellationToken token)
    {
        TableEntity? existing = await ReadAsync(Accounts, current.Alias, token);
        if (current.Alias != next.Alias || existing is null || ReadAccount(existing) != current || existing.ETag == default)
        {
            throw new OnboardingException(OnboardingProblem.Conflict);
        }

        await WriteAsync(() => table.UpdateEntityAsync(ToAccount(next), existing.ETag, TableUpdateMode.Replace, token));
    }

    public async Task<IReadOnlyList<GroupBinding>> GroupsAsync(string accountAlias, CancellationToken token)
        => (await PartitionAsync(GroupPartition(accountAlias), token)).Select(row =>
            new GroupBinding(accountAlias, row.RowKey, RequireColumn(row, "GroupAddress"), RequireColumn(row, "GroupLabel"))).ToArray();

    public Task InsertGroupAsync(GroupBinding group, CancellationToken token)
        => WriteAsync(() => table.AddEntityAsync(new TableEntity(GroupPartition(group.AccountAlias), group.Alias)
        {
            ["GroupAddress"] = group.Address,
            ["GroupLabel"] = group.Label
        }, token));

    private async Task<TableEntity?> ReadAsync(string partition, string row, CancellationToken token)
    {
        try
        {
            NullableResponse<TableEntity> result = await table.GetEntityIfExistsAsync<TableEntity>(partition, row,
                cancellationToken: token);
            return result.HasValue ? result.Value : null;
        }
        catch (RequestFailedException)
        {
            throw new OnboardingException(OnboardingProblem.Unavailable);
        }
    }

    private async Task<List<TableEntity>> PartitionAsync(string partition, CancellationToken token)
    {
        try
        {
            string filter = TableClient.CreateQueryFilter($"PartitionKey eq {partition}");
            List<TableEntity> rows = [];
            await foreach (TableEntity row in table.QueryAsync<TableEntity>(filter, maxPerPage: 64, cancellationToken: token))
            {
                if (rows.Count >= MaximumRows || row.PartitionKey != partition)
                {
                    throw new OnboardingException(OnboardingProblem.Unavailable);
                }

                rows.Add(row);
            }

            return rows;
        }
        catch (RequestFailedException)
        {
            throw new OnboardingException(OnboardingProblem.Unavailable);
        }
    }

    private static async Task WriteAsync(Func<Task<Response>> action)
    {
        try
        {
            _ = await action();
        }
        catch (RequestFailedException error) when (error.Status is 409 or 412)
        {
            throw new OnboardingException(OnboardingProblem.Conflict);
        }
        catch (RequestFailedException)
        {
            throw new OnboardingException(OnboardingProblem.Unavailable);
        }
    }

    private TableEntity ToAccount(AccountBinding value)
    {
        TableEntity row = new(Accounts, value.Alias)
        {
            ["RuntimeSlot"] = value.Slot,
            ["LinkState"] = value.State.ToString()
        };
        if (value.Identity is not null)
        {
            row["AccountFingerprint"] = value.Identity;
        }

        return row;
    }

    private static AccountBinding ReadAccount(TableEntity row)
    {
        if (!Enum.TryParse(RequireColumn(row, "LinkState"), out LinkState state) || !Enum.IsDefined(state))
        {
            throw new OnboardingException(OnboardingProblem.Unavailable);
        }

        string? fingerprint = row.GetString("AccountFingerprint");
        if ((state == LinkState.Linked) != (fingerprint is { Length: > 0 }))
        {
            throw new OnboardingException(OnboardingProblem.Unavailable);
        }

        return new AccountBinding(row.RowKey, RequireColumn(row, "RuntimeSlot"), state, fingerprint);
    }

    private static string RequireColumn(TableEntity row, string key)
        => row.GetString(key) is { Length: > 0 } value ? value : throw new OnboardingException(OnboardingProblem.Unavailable);
}
