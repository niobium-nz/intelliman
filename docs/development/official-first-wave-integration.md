# Ordinary first-wave public-package Intelliman integration

> **Historical record.** [Update package versions and build profiles](dependency-baseline.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

See [verified public adapter release](official-first-wave-release.md) for package provenance and exact signed SHA256.

## Normal dependency graph

Source baseline [4e3c2bfbcadb908e34efcc1aa56a1bd02a1819f5](https://github.com/niobium-nz/intelliman/commit/4e3c2bfbcadb908e34efcc1aa56a1bd02a1819f5), tree `f59d972c7da0e3ec64059ff3a4cb79a63b8b78e4`, was checked against main `d63bc91d7be40004d9172a1435fd2f5ddf8965c3`: ahead 62, behind zero, common base exactly main. The earlier [combined provisional gate](combined-retry-package-gate-903af6.md) is source-candidate evidence only, not evidence of the public package contents.

Pin the three actual consuming packages (Dapr and direct ServiceBus in Server, the shared ordinary Waha admin/receipt version in Directory.Build.props). Regenerate and commit the five actual normal lock files for solution and standalone Edge readback. Fresh official-only `NuGet.Config`/cache restore, followed by explicit locked-mode restore, no alternative source, no source/reference override, no pre-release package. Cached raw Dapr, ServiceBus and Waha bytes and origin exactly matched the above official downloads. All seven solution assets graphs plus standalone EdgeStorageCheck checked: only internal Intelliman project references, these shared assemblies are package type .122. Reverse Platform.ServiceBus was published as authorized but is **not** an Intelliman consumer dependency. The default compiled WAHA_ADMIN capability supports ordinary receipt/admin code; no optional history/invitation/AI compile flag, no AI/package/source root and no new runtime mode enabled.

## Authored verification, signed package-only ordinary mode

SDK 10.0.405; Coverlet 10.1.1 (assembly 10.1.1.1+a84a5a9ab1). Normal default project configuration, no local-only pins or command-line dependency override. Fresh public-only restore, solution and standalone probe locked restores passed. Seven solution Release builds succeeded, zero warnings and errors. Reopened current assets graph and compared the official cached package bytes against independently downloaded signed artifacts. The changed lock entries also include previously authored Azure Messaging ServiceBus and Resend SDK references and their transitives; no unrelated existing resolved package version changed.

| Suite | Passed |
| --- | ---: |
| Core | 158/158 |
| Server | 532/532 |
| AppHost | 56/56 |
| Total | 746/746 |

No skips or failures. Authored merged coverage report and original `coverage_gate.py`:

| Module | Covered lines | Coverage | Required |
| --- | ---: | ---: | ---: |
| AppHost | 472/476 | 99.16% | 80% |
| Contracts | 355/362 | 98.07% | 80% |
| Core | 3067/3354 | 91.44% | 80% |
| Server | 5048/5680 | 88.87% | 80% |
| Combined | 8942/9872 | 90.58% | 90% |

Standalone authored ReaderReadbackChecks rebuilt under the same official normal locks: 13/13, zero warnings/errors for both probe and test build. Offline Python CI 738/738, private proxy 6/6; Node authored fictional suites 116/116, official-binary role-specific loopback telemetry 2/2, legacy guard 12/12. All AppHost, scripts/ci and .github workflow source are byte-identical to the prior exact 402faab run's seven pinned Bicep proofs (see [combined gate](combined-retry-package-gate-903af6.md)); no duplicate native/real trial needed. Browser-only onboarding fixture not rerun in this cloud because ChromeDriver and usable Chromium are absent; prior exact source unchanged. Neither hosted CI for this exact new draft nor a fresh image build/publication is claimed by these local receipts.

Before creating the scoped draft, independent GitHub ref readback confirmed main still `d63bc91d7be40004d9172a1435fd2f5ddf8965c3`, existing combined draft still `4e3c2bfbcadb908e34efcc1aa56a1bd02a1819f5`. This change includes only two dependency pin files, five regenerated official locks and two evidence documents. No main push, new public image, deployment, worker start, production account/route or messages, real provider traffic, or new public package was performed by the consumer integration.
