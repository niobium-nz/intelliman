# Isolated transport for the approved TEST samples

This helper does not configure a queue, create storage, choose an actual group, authenticate a WhatsApp session or start the Dispatcher. Keep it out of service images. Its offline mode validates the two v1 fixtures, dummy PNG, one logical destination, exact wording and configuration version without network.

Put a live invocation inside one verified, non-root, read-only Linux guest of the pinned Server runtime. Mount the approved local fixtures, release-pinned Dapr binary and unchanged TEST publisher component read-only beneath `/pilot`. Expose no ports or host sockets. The approved host supplies TEST workload IDs, expiry and one validated assertion over private standard input to a guest with memory-backed temporary storage. Do not expose the assertion in files on the host, arguments, environment or logs. Verify roles, issuer, image, destination and installed mode before starting; this helper cannot establish those boundaries by itself.

The scoped storage identity does a create-only write for one synthetic image and verifies an ETag-matched readback. The separate scoped publisher starts the real Dapr sidecar and submits one approved command per invocation. Log intent before execution. Never replay an uncertain request.

Check the sender result and empty queues separately, require a distinct cold replica between posts, and return TEST to standby afterward. Azure acceptance and the sender response are not proof of a recipient read receipt.
