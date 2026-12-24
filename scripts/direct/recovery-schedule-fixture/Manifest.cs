using System.Text.RegularExpressions;

internal sealed record FixtureIdentity(Guid ClientId,Guid PrincipalId);
internal sealed record Manifest(Guid SubscriptionId,Guid TenantId,string Nonce,string QueueResourceId,
    string PublicationTable,string Container,DateTimeOffset WindowStartUtc,FixtureIdentity Seed,FixtureIdentity Recovery,
    string DaprBinary,string DaprBinarySha256)
{
    internal const string Namespace="intelliman-sb-test.servicebus.windows.net";
    internal const string DaprDigest="a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35";
    internal string Name=>"im117-"+Nonce;
    internal DateTimeOffset SecondDue=>WindowStartUtc.AddMinutes(16);
    internal static string QueueId(Guid subscription,string nonce)=>
        $"/subscriptions/{subscription:D}/resourceGroups/rg-intelliman-test/providers/Microsoft.ServiceBus/namespaces/intelliman-sb-test/queues/im117-{nonce}";
    internal void Validate()
    {
        if(SubscriptionId==Guid.Empty||TenantId==Guid.Empty||!Regex.IsMatch(Nonce,@"\A[a-f0-9]{16}\z")||
            QueueResourceId!=QueueId(SubscriptionId,Nonce)||PublicationTable!="Im117Pub"+Nonce||Container!=Name||
            WindowStartUtc.Offset!=TimeSpan.Zero||WindowStartUtc.UtcDateTime.Ticks%TimeSpan.TicksPerHour!=0||
            Seed.ClientId==Guid.Empty||Seed.PrincipalId==Guid.Empty||Recovery.ClientId==Guid.Empty||Recovery.PrincipalId==Guid.Empty||
            Seed.ClientId==Recovery.ClientId||Seed.PrincipalId==Recovery.PrincipalId||DaprBinary!="/tmp/im117/bin/daprd"||DaprBinarySha256!=DaprDigest)
            throw new InvalidOperationException("Fixture manifest scope denied.");
    }
    internal void ValidateWindow(bool seed,DateTimeOffset now)
    {
        Validate();
        if(seed ? now>WindowStartUtc.AddMinutes(-3)||now<WindowStartUtc.AddMinutes(-45)
            : now<WindowStartUtc||now>WindowStartUtc.AddMinutes(6))
            throw new InvalidOperationException("Fixture window denied.");
    }
}
