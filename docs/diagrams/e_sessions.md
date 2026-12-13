# Diagram E: Session activation is independent of Edge

Version 0.4 | 14 December 2026, New Zealand

Source: [02_Implementation_Design.md - Diagram E: Session activation is independent of Edge](../02_Implementation_Design.md#diagram-e-session-activation-is-independent-of-edge).

This Mermaid block is an exact copy of the canonical source diagram. Update the source before refreshing this extracted view.

```mermaid
flowchart TD
    WAKE["Queue or operator HTTP activation"] --> HOST["C# and WAHA start; HTTP becomes ready"]
    HOST --> OWN{"Local runtime owns this sender session?"}
    OWN -->|No| WAIT["Leave sender stopped; expose status"]
    OWN -->|Yes| RESTORE["Load sender credentials and start session"]
    RESTORE --> STATE{"Authentication result"}
    STATE -->|Working| SEND["Allow configured sends"]
    STATE -->|QR required| QR["Show protected local QR endpoint"]
    QR --> SCAN["Operator scans and credentials persist"]
    SCAN --> STATE
    SEND --> ZERO["Scale down; connection ends, credentials remain"]
    ZERO --> WAKE
```
