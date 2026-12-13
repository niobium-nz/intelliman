# Diagram G: Functional MVP deployment

Version 0.4 | 14 December 2026, New Zealand

Source: [05_Feature_Development_Plan.md - Diagram G: Functional MVP deployment](../05_Feature_Development_Plan.md#diagram-g-functional-mvp-deployment).

This Mermaid block is an exact copy of the canonical source diagram. Update the source before refreshing this extracted view.

```mermaid
flowchart TD
    FB["Public Pages: Page-authored posts"] --> EDGE
    SOURCE["Watched WhatsApp group"] --> READER
    subgraph LOCAL["On-premises Edge"]
        READER["Optional WAHA: reader account"] --> EDGE["C# Edge and Dapr"]
        LOCALAUTH[("Persistent local reader auth")] --- READER
    end
    EDGE --> Q["dispatchpostcommand queue: Basic"]
    EDGE --> STORE[("Azure Table and Blob")]
    subgraph CLOUD["Azure Dispatcher ACA, min 0"]
        DISPATCH["C# Dispatcher and Dapr"] --> SENDER["WAHA: own sender account"]
        AUTH[("PoC-approved sender auth storage")] --- SENDER
    end
    Q --> DISPATCH
    DISPATCH --> STORE
    SENDER --> TARGET["Configured destination groups"]
```
