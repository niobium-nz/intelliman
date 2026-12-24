using System.Text.RegularExpressions;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;

internal sealed record FixtureIdentity(Guid ClientId,Guid PrincipalId);
internal sealed record Manifest(Guid TenantId,Guid SubscriptionId,string Nonce,string NamespaceResourceId,string QueueResourceId,
    string Container,string PublicationTable,string TargetTable,string RepairTable,FixtureIdentity Publisher,FixtureIdentity Worker,
    string DaprBinary,string DaprBinarySha256)
{
    internal const string Queue="dispatchpostcommand";
    internal const string DaprDigest="a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35";
    internal string NamespaceName=>"im116b-"+Nonce;
    internal string FullyQualifiedNamespace=>NamespaceName+".servicebus.windows.net";
    internal string AppId=>NamespaceName;
    internal string[] Tables=>[PublicationTable,TargetTable,RepairTable];
    internal string Table(string logical)=>logical switch
    {
        PublicationIntent.Table=>PublicationTable,
        TargetDeliveryRecord.Table=>TargetTable,
        DeadLetterRepairIntent.Table=>RepairTable,
        _=>throw new InvalidOperationException("Fixture table scope denied.")
    };
    internal static string NamespaceId(Guid sub,string nonce)=>
        $"/subscriptions/{sub:D}/resourceGroups/rg-intelliman-test/providers/Microsoft.ServiceBus/namespaces/im116b-{nonce}";
    internal void Validate()
    {
        if(TenantId==Guid.Empty||SubscriptionId==Guid.Empty||!Regex.IsMatch(Nonce,@"\A[a-f0-9]{16}\z")||
            NamespaceResourceId!=NamespaceId(SubscriptionId,Nonce)||QueueResourceId!=NamespaceResourceId+"/queues/"+Queue||
            Container!=NamespaceName||PublicationTable!="Im116bPub"+Nonce||TargetTable!="Im116bTarget"+Nonce||RepairTable!="Im116bRepair"+Nonce||
            Publisher.ClientId==Guid.Empty||Publisher.PrincipalId==Guid.Empty||Worker.ClientId==Guid.Empty||Worker.PrincipalId==Guid.Empty||
            Publisher.ClientId==Worker.ClientId||Publisher.PrincipalId==Worker.PrincipalId||
            DaprBinary!="/tmp/im116b/bin/daprd"||DaprBinarySha256!=DaprDigest)
            throw new InvalidOperationException("Fixture manifest scope denied.");
    }
}
