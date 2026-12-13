# intelliman diagrams

Version 0.4 | 14 December 2026, New Zealand

These seven Markdown files contain the exact Mermaid diagrams from the canonical design documents. GitHub renders each diagram directly. The source links identify the authoritative section; refresh the extracted block after changing that section.

| Diagram | View | Canonical source |
| --- | --- | --- |
| A | [Independent deployment roles](a_deployment.md) | [01_Architecture.md](../01_Architecture.md#diagram-a-independent-deployment-roles) |
| B | [Recovery after the MVP](b_recovery.md) | [01_Architecture.md](../01_Architecture.md#diagram-b-recovery-after-the-mvp) |
| C | [Source-neutral contract ownership](c_contracts.md) | [02_Implementation_Design.md](../02_Implementation_Design.md#diagram-c-source-neutral-contract-ownership) |
| D | [Direct dispatch without a delivery ledger](d_dispatch.md) | [02_Implementation_Design.md](../02_Implementation_Design.md#diagram-d-direct-dispatch-without-a-delivery-ledger) |
| E | [Session activation is independent of Edge](e_sessions.md) | [02_Implementation_Design.md](../02_Implementation_Design.md#diagram-e-session-activation-is-independent-of-edge) |
| F | [Delivery stages and release dependencies](f_stages.md) | [03_Delivery_Plan.md](../03_Delivery_Plan.md#diagram-f-delivery-stages-and-release-dependencies) |
| G | [Functional MVP deployment](g_mvp.md) | [05_Feature_Development_Plan.md](../05_Feature_Development_Plan.md#diagram-g-functional-mvp-deployment) |

Diagrams A and G show the independent local Edge reader authentication volume and Azure sender storage. The Edge volume stores authentication, not post progress or an offline spool. Graphviz-rendered PDF figures are generated from these exact node/edge labels and preserve the source relationships; their visual layout can differ from GitHub's Mermaid renderer.
