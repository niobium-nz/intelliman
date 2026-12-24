#if !FIXTURE_OFFLINE
using Azure.Data.Tables;
using Azure.Identity;
using Intelliman.Server.Recovery;
using Niobium;
using Niobium.Database.StorageTable;

internal static class RealRun
{
    internal static async Task RunAsync(FixtureManifest manifest,CancellationToken token)
    {
        // No ambient credential chain; only the separately provisioned fixture UAMI is usable.
        var client=new TableServiceClient(new Uri($"https://{manifest.Account}.table.core.windows.net"),new ManagedIdentityCredential(ManagedIdentityId.FromUserAssignedClientId(manifest.Identity.ToString("D"))),new TableClientOptions {Retry={MaxRetries=0,NetworkTimeout=TimeSpan.FromSeconds(15)}});
        var physical=client.GetTableClient(manifest.Table);
        await Program.RunAsync(new TableRecoveryControlStore(new FixtureFactory(client,manifest.Table)),physical,token);
    }
    private sealed class FixtureFactory(TableServiceClient client,string physical):IAzureTableClientFactory
    {
        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,string table,string? partition=null,CancellationToken cancellationToken=default)
        {
            if(table!=TableRecoveryControlStore.Table||partition!=TableRecoveryControlStore.Partition(Program.Scope)||!permissions.Any()||permissions.Any(p=>p is not(DatabasePermissions.Query or DatabasePermissions.Add or DatabasePermissions.Update)))throw new InvalidOperationException("Fixture scope denied");
            return Task.FromResult<TableServiceClient>(new Map(client,physical));
        }
    }
    private sealed class Map(TableServiceClient client,string physical):TableServiceClient
    {
        public override TableClient GetTableClient(string tableName)=>tableName==TableRecoveryControlStore.Table?client.GetTableClient(physical):throw new InvalidOperationException("Fixture table denied");
    }
}
#endif
