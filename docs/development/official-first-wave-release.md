# Public first-wave adapter release

> **Historical record.** [Update package versions and build profiles](dependency-baseline.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

The owner-authorized [Niobium PR #23](https://github.com/niobium-nz/niobium/pull/23) merged at [989851ed24047cb92d0024eff07394521c26af49](https://github.com/niobium-nz/niobium/commit/989851ed24047cb92d0024eff07394521c26af49). The [normal publication workflow 51705772611](https://github.com/niobium-nz/niobium/actions/runs/51705772611) succeeded: exact detector selected only the four intended projects, 255 shared tests passed, OIDC/publication succeeded, and all four actual pushes were version **5.0.122**. This receipt is not an additional package release or image publication.

All four official NuGet v3 indexes subsequently listed 5.0.122. Independent downloads from the official v3 flat-container endpoints matched the previous independently verified public artifacts. `dotnet nuget verify --all` exit 0 for each; NuGet.org repository certificate SHA256 fingerprint `1F4B311D9ACC115C8DC8018B5A49E00FCE6DA8E2855F9F014CA6F34570BC482D`. Each nuspec ID, version and repository commit was checked against the exact release merge. The hashes below identify the actual signed public artifacts, **not** earlier provisional unsigned .121 or independent successor/AI preview packages.

| Official package | SHA256 |
| --- | --- |
| [Niobium.Messaging.Dapr 5.0.122](https://www.nuget.org/packages/Niobium.Messaging.Dapr/5.0.122) | f8afd3e1d73444d4ca5537345b966dab147221f7d3e44c77f4ba2412ee2ca83f |
| [Niobium.Messaging.ServiceBus 5.0.122](https://www.nuget.org/packages/Niobium.Messaging.ServiceBus/5.0.122) | d005eedc512cb38bc2705d494334d749cc6a842da0061514be9adaf9fc59658c |
| [Niobium.Platform.ServiceBus 5.0.122](https://www.nuget.org/packages/Niobium.Platform.ServiceBus/5.0.122) | 07344be6a947c591b5e39f23af5e5c95e4d8099246c602b8d0c6e1a4a6bdaed2 |
| [Niobium.WhatsApp.Waha 5.0.122](https://www.nuget.org/packages/Niobium.WhatsApp.Waha/5.0.122) | 4c32701e4a1842105bce849b65e93f943ca2011bc38645e26152cb86692ee136 |


See [ordinary public-package consumer integration](official-first-wave-integration.md) for the exact lock, build and test evidence.
