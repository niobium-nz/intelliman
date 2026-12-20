// IM-111 (#17). Separate entry point for the disposable Azure TEST job only.
using Azure.Identity;

namespace Intelliman.EdgeStorageCheck;

internal static class HostedStorage
{
    public static async Task<int> Main(string[] args)
    {
        StorageCheck? check = null;
        HostedPage? page = null;
        try
        {
            if (!OperatingSystem.IsLinux() || args is not ["TEST", "verify" or "inspect" or "page" or "inspect-page", _, _]
                || !Guid.TryParseExact(args[2], "N", out var run)
                || args[2] != run.ToString("N") || run.Version != 4 || run.Variant is < 8 or > 11
                || !Guid.TryParseExact(args[3], "D", out var client) || client == Guid.Empty
                || Environment.GetEnvironmentVariable("CONTAINER_APP_JOB_NAME") != "intelliman-storage-test"
                || string.IsNullOrEmpty(Environment.GetEnvironmentVariable("IDENTITY_HEADER"))
                || string.IsNullOrEmpty(Environment.GetEnvironmentVariable("IDENTITY_ENDPOINT")))
            {
                return 2;
            }

            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(60));
            using var transport = Program.CreateTransport();
            var identity = ManagedIdentityId.FromUserAssignedClientId(client.ToString("D"));
            var credential = new ManagedIdentityCredential(identity);
            if (args[1] is "page" or "inspect-page")
            {
                var (tables, media) = Program.CreateClients(credential, transport);
                page = new HostedPage(tables, media, run);
                if (!await page.RunAsync(args[1] == "inspect-page", deadline.Token))
                {
                    Console.WriteLine("STOP TEST page reconciliation required");
                    return 3;
                }
                Console.WriteLine("PASS TEST storage " + args[1]);
                return 0;
            }
            check = Program.CreateCheck(credential, transport, run);
            using var report = new StringWriter();
            bool inspect = args[1] == "inspect";
            await check.RunAsync(inspect, report, deadline.Token);
            // An inspection is successful only if every synthetic object is absent.
            string expected = inspect
                ? "SourceObservations absent\nFacebookPollProgress absent\nmedia absent\n"
                : "SourceObservations verified\nFacebookPollProgress verified\nmedia verified\n";
            if (report.ToString() != expected)
            {
                Console.WriteLine("STOP TEST storage reconciliation required");
                return 3;
            }
            Console.WriteLine("PASS TEST storage " + args[1]);
            return 0;
        }
        catch (Exception)
        {
            Console.WriteLine("STOP TEST storage " + (check?.Stage ?? page?.Stage ?? "setup"));
            return 2;
        }
    }
}
