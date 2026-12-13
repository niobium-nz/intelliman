# Diagram F: Delivery stages and release dependencies

Version 0.4 | 14 December 2026, New Zealand

Source: [03_Delivery_Plan.md - Diagram F: Delivery stages and release dependencies](../03_Delivery_Plan.md#diagram-f-delivery-stages-and-release-dependencies).

This Mermaid block is an exact copy of the canonical source diagram. Update the source before refreshing this extracted view.

```mermaid
flowchart TD
    P["M0: Core PoC, 4 items"] --> G{"Feasibility accepted?"}
    G -->|Yes| M["M1: Production MVP, 8 items"]
    G -->|Specific blocker| E["Resolve access or hosting choice"]
    E --> P
    M --> LIVE["Original text and images live in PROD"]
    LIVE --> R["M2: Reliability, 6 items"]
    LIVE --> A["M3: AI, 3 items"]
    LIVE --> D["M4: Administration, 3 items"]
    LIVE --> O["M5: Operations, 2 items"]
    R -.->|Specific durable handoff| A
    R -.->|Relevant operational dependencies| O
```
