# Diagram C: Source-neutral contract ownership

Version 0.4 | 14 December 2026, New Zealand

Source: [02_Implementation_Design.md - Diagram C: Source-neutral contract ownership](../02_Implementation_Design.md#diagram-c-source-neutral-contract-ownership).

This Mermaid block is an exact copy of the canonical source diagram. Update the source before refreshing this extracted view.

```mermaid
classDiagram
    class RelayPost {
        SourceKind provider
        string sourceId
        string providerPostId
        DateTimeOffset createdAt
        DateTimeOffset observedAt
        string text
        string permalink
    }
    class MediaReference {
        string objectId
        string contentType
        string blobReference
        string originalName
    }
    class DispatchPostCommand {
        int schemaVersion
        string jobId
        string routeId
        string configurationVersion
    }
    class DestinationReference {
        string destinationId
    }
    RelayPost "1" *-- "0..*" MediaReference
    DispatchPostCommand "1" --> "1" RelayPost
    DispatchPostCommand "1" *-- "1..*" DestinationReference
```
