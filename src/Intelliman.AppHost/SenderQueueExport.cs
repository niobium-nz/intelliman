namespace Intelliman.AppHost;

// IM-103 #9. Package the same CommonJS modules used in the offline tests into one
// pinned Node argument per role. Neither process loads source from the session share.
internal static class SenderQueueExport
{
    public static async Task WriteAsync(string directory, string common, string supervisor)
    {
        const string imports = """
            function queueRequire(id) {
                if (id === './sender-destinations.cjs') return senderDestinations;
                if (id === './direct-approval.cjs') return directApproval;
                if (id.startsWith('node:')) return require(id);
                throw Error('Invalid queue module.');
            }

            """;
        string prefix = common + imports + await ModuleAsync("directApproval", "direct-approval.cjs")
            + await ModuleAsync("directConsent", "direct-consent.cjs")
            + await ModuleAsync("createQueueAccess", "sender-queue.cjs");
        const string access = "const queueAccess = createQueueAccess(process.env.INTELLIMAN_QUEUE_RUN, directApproval, directConsent";
        await File.WriteAllTextAsync(Path.Combine(directory, "sender-consent.cjs"), prefix + access + ");\n" + supervisor);
        string consumer = await ModuleAsync("directAttempt", "direct-attempt.cjs")
            + await ModuleAsync("queueConsumer", "queue-consumer.cjs");
        await File.WriteAllTextAsync(Path.Combine(directory, "sender-direct.cjs"),
            prefix + consumer + access + ", queueConsumer(directConsent, directAttempt));\n" + supervisor);
    }

    private static async Task<string> ModuleAsync(string variable, string resource)
        => "const " + variable + " = ((module, require) => {\n" + await SourceAsync(resource)
            + "\nreturn module.exports;\n})({}, queueRequire);\n";

    private static async Task<string> SourceAsync(string resource)
    {
        using StreamReader stream = new(typeof(SenderQueueExport).Assembly.GetManifestResourceStream(resource)!);
        return await stream.ReadToEndAsync();
    }
}