# Diagram B: Recovery after the MVP

Version 0.4 | 14 December 2026, New Zealand

Source: [01_Architecture.md - Diagram B: Recovery after the MVP](../01_Architecture.md#diagram-b-recovery-after-the-mvp).

This Mermaid block is an exact copy of the canonical source diagram. Update the source before refreshing this extracted view.

```mermaid
flowchart TD
    QUEUE["Queue activity"] --> APP["Cloud role is running"]
    CRON["KEDA cron active window"] --> APP
    APP --> TIMER["Startup check and periodic scan"]
    TIMER --> STATE[("Role-owned Table records")]
    STATE --> DUE{"Due unfinished work?"}
    DUE -->|Yes| FLOW["Resume flow or republish command"]
    DUE -->|No| IDLE["Wait; may scale to zero"]
    FLOW --> STATE
```
