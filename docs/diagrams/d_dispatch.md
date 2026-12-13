# Diagram D: Direct dispatch without a delivery ledger

Version 0.4 | 14 December 2026, New Zealand

Source: [02_Implementation_Design.md - Diagram D: Direct dispatch without a delivery ledger](../02_Implementation_Design.md#diagram-d-direct-dispatch-without-a-delivery-ledger).

This Mermaid block is an exact copy of the canonical source diagram. Update the source before refreshing this extracted view.

```mermaid
flowchart TD
    CMD["Dapr dispatch callback"] --> VALID["Validate configured targets and media references"]
    VALID --> AUTH{"Local sender state"}
    AUTH -->|Owned and working| TARGET["Select next destination or image part"]
    AUTH -->|Starting or normal handoff| WAIT["Await initialization within verified bound"]
    AUTH -->|Auth required or unavailable| FAIL["Report unsuccessful callback"]
    WAIT --> READY{"Owned and working before deadline?"}
    READY -->|Yes| TARGET
    READY -->|No, failed, or cancelled| FAIL
    TARGET --> SEND["Read Blob media and call local WAHA"]
    SEND --> ACCEPT{"Provider accepted the send?"}
    ACCEPT -->|No or uncertain| FAIL
    ACCEPT -->|Yes| MORE{"More destinations or image parts?"}
    MORE -->|Yes| TARGET
    MORE -->|No| OK["Return successful callback"]
```
