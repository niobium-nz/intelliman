# Diagram A: Independent deployment roles

Version 0.4 | 14 December 2026, New Zealand

Source: [01_Architecture.md - Diagram A: Independent deployment roles](../01_Architecture.md#diagram-a-independent-deployment-roles).

This Mermaid block is an exact copy of the canonical source diagram. Update the source before refreshing this extracted view.

```mermaid
flowchart TD
    FB["Facebook Page"] --> EDGE
    WAG["Watched WhatsApp group"] --> EW
    subgraph PODMAN["On-premises Edge"]
        EW["Optional WAHA: reader account"] --> EDGE["C# Edge and Dapr"]
        EAUTH[("Local reader authentication volume")] --- EW
    end
    EDGE -->|Direct| DQ["dispatchpostcommand queue"]
    EDGE -->|Optional preprocessing| PQ["preprocesspostcommand queue"]
    subgraph PREAPP["Separate Preprocessor ACA, min 0"]
        PRE["C# Preprocessor and Dapr"]
    end
    PRE --> AI["OpenAI API"]
    PQ --> PRE
    PRE --> DQ
    subgraph SENDAPP["Separate Dispatcher ACA, min 0"]
        DISP["C# Dispatcher and Dapr"] --> SW["WAHA: sender account"]
        AUTH[("Sender authentication storage")] --- SW
    end
    DQ --> DISP
    SW --> TARGET["Destination WhatsApp groups"]
    EDGE --> DATA[("Azure Table and Blob")]
    PRE --> DATA
    DISP --> DATA
```
