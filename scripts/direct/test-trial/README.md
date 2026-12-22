# Exact TEST sender pair: offline preparation

This creates an approved pair of synthetic **v1 Direct** payloads without contacting Azure, WhatsApp or a queue. The text and image caption are both `Intelliman TEST: please ignore`. The PNG is a plain coloured pattern. The program uses the current repository contracts, round-trips both JSON records and refuses to overwrite an earlier command. It uses only a logical destination, not a group address.

```sh
umask 077
lab="$(mktemp -d)"
python3 -I -B scripts/direct/test-trial/dummy_png.py "$lab"
dotnet run --project scripts/direct/test-trial/PrepareExactTestPair.csproj -- "$lab" test-v1 fake-test-destination
```

Use the example only for an offline verification. A real rerun needs the exact TEST config version and single already-verified destination alias in place of the examples. Keep the resulting files private and distinguish the synthetic source IDs from actual Edge capture. The image path in private media storage is derived from the SHA-256 reference in the image command; do not put URLs or group addresses in commands.

## Handoff for the authorized TEST trial

- The [standby](https://github.com/niobium-nz/intelliman/issues/17#issuecomment-7933645648) is installed and was independently verified stopped with both queues empty. The owner approved exactly this text and this one dummy image with the same caption in the already confirmed private TEST group. No new pairing, other recipients, PROD work, or real source watcher activation.
- At preparation time `main` was unprotected. The existing mode workflow needs [protected `main`](../../../.github/workflows/azure-test-services.yml). Do not change repository rules without the owner's instruction.
- Use the current [Direct TEST mode and release procedure](../../../docs/development/direct-worker.md#change-the-installed-test-mode) and the existing scoped TEST Edge storage and Dapr publisher. Keep other publishers paused. The historical single-command F05 workflow contains different content and must not be used for this trial.
- Verify the existing sender and current membership privately. While the legitimate worker is waiting at zero, publish each approved job once, waiting for observed delivery and a genuine scale-to-zero between the two. Preserve receipts; do not replay an uncertain publish. Return to standby and independently confirm zero and empty queues.
- A verified sender trial still does not establish live Edge source capture or the PROD pilot.
