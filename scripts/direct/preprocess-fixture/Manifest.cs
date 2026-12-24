using System.Text.RegularExpressions;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Preprocessing;

internal sealed record FixtureIdentity(Guid ClientId,Guid PrincipalId);
internal sealed record Manifest(Guid TenantId,Guid SubscriptionId,string Nonce,string NamespaceResourceId,string InputQueueResourceId,string OutputQueueResourceId,string Container,string InputTable,string ResultTable,string DispatchTable,FixtureIdentity Edge,FixtureIdentity Worker,FixtureIdentity Dispatcher,string DaprBinary,string DaprBinarySha256)
{
    internal const string InputQueue="preprocesspostcommand",OutputQueue="dispatchpostcommand",DaprDigest="a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35";
    internal string NamespaceName=>"im126-"+Nonce;
    internal string FullyQualifiedNamespace=>NamespaceName+".servicebus.windows.net";
    internal string EdgeApp=>NamespaceName+"-edge";
    internal string EdgeComponent=>NamespaceName+"-bus";
    internal string[] Tables=>[InputTable,ResultTable,DispatchTable];
    internal string Table(string logical)=>logical switch {PreprocessInputRecord.Table=>InputTable,RewriteResultRecord.Table=>ResultTable,PublicationIntent.Table=>DispatchTable,_=>throw new InvalidOperationException("Fixture logical table denied")};
    internal static string NamespaceId(Guid sub,string nonce)=>$"/subscriptions/{sub:D}/resourceGroups/rg-intelliman-test/providers/Microsoft.ServiceBus/namespaces/im126-{nonce}";
    internal void Validate()
    {
        var identities=new[]{Edge,Worker,Dispatcher};
        if(TenantId==Guid.Empty||SubscriptionId==Guid.Empty||!Regex.IsMatch(Nonce,@"\A[a-f0-9]{16}\z")||NamespaceResourceId!=NamespaceId(SubscriptionId,Nonce)||InputQueueResourceId!=NamespaceResourceId+"/queues/"+InputQueue||OutputQueueResourceId!=NamespaceResourceId+"/queues/"+OutputQueue||Container!=NamespaceName||InputTable!="Im126Input"+Nonce||ResultTable!="Im126Result"+Nonce||DispatchTable!="Im126Dispatch"+Nonce||identities.Any(i=>i.ClientId==Guid.Empty||i.PrincipalId==Guid.Empty)||identities.Select(i=>i.ClientId).Distinct().Count()!=3||identities.Select(i=>i.PrincipalId).Distinct().Count()!=3||DaprBinary!="/tmp/im126/bin/daprd"||DaprBinarySha256!=DaprDigest)throw new InvalidOperationException("Fixture scope denied");
    }
}
