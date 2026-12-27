# intelliman: bounded public Facebook read

> **Dated evidence.** Use the [current engineering guide](../development/page-polling.md) and [acceptance record](../development/current-engineering-status.md) for subsequent work. Any live action needs its own applicable authority.

Version 0.4 | Observed 14 December 2026, Pacific/Auckland

The [follow-up PoC record](core-poc.md) covers subsequent Page identity, pagination, repeat reads and photo retrieval. This page preserves the initial observation.

## Purpose and status

A single read of the user-supplied public Page demonstrates a candidate provider response. **This is preliminary discovery evidence, not a passed application PoC or a production-readiness result.** The observation supports evaluating one public-data backend for the small MVP without requiring a personal Facebook session in the Edge application.

| Item | Recorded observation |
| --- | --- |
| Requested public Page | <https://www.facebook.com/CheckpointNZ/> |
| Provider | ScrapeCreators, through the connected service |
| Endpoint | `GET /v1/facebook/profile/posts` |
| Requests | One read-only request |
| Result | Successful response containing three posts |
| Provider usage | One request credit charged; no monetary amount or account balance retained |
| Pagination | A continuation cursor and indication of additional results were present |
| Authorship metadata | All three records included the same returned author identifier |
| Request credentials | No Facebook user login or target-Page administrator token was supplied; the connected provider handled its service credentials |

## Relevant content-shape observations

| Response item | Text present | Image reference present | Image-array entries | Video information present |
| --- | --- | --- | --- | --- |
| 1 | Yes | No | 0 | No |
| 2 | Yes | Yes | 1 | Yes |
| 3 | Yes | Yes | 0 | No |

The response can contain an individual image reference, an image collection and video metadata. An image returned with a video must not automatically be treated as an original photo; it may be a preview. The normalizer must preserve supported photo content while excluding video conversion from the MVP. A repeated author identifier is useful evidence for the Page-authored-only filter, but the returned identity was not independently verified as a Meta Graph Page ID.

## What remains unproved

- No continuation page was requested, and repeated polling or a complete history scan was not exercised.
- No returned image bytes were downloaded, validated or stored in Blob.
- No author-matching rule or source normalization implementation was run.
- No Dapr publication, Basic queue activation or WhatsApp dispatch occurred as part of this read.
- No source completeness, future availability, sustained access or provider cost projection was established.
- This read does not establish Meta Graph permissions, PPCA approval or business verification.

The mandatory Facebook PoC still verifies the selected backend's account configuration, source identity, Page-authored scope, supported image access, paging and end-to-end normalization. It must use the intended runtime configuration, including a Facebook-only Edge profile. The MVP need implement only the backend selected by that gate.

## Sanitization and references

This summary retains only technical observations needed for the design. It deliberately omits original post text, individual post identifiers/permalinks, media URLs, author identifiers/names, access tokens, API keys and account balances. The public Page URL is retained because the user supplied it as the intended source example.

- [Provider endpoint documentation](https://docs.scrapecreators.com/v1/facebook/profile/posts/): API-key access to public posts visible without Facebook login, with a small paginated response and per-request credit usage.
- [Meta PPCA reference](https://developers.facebook.com/documentation/development/features-reference/page-public-content-access): the separate official Graph-access route and its review requirements.
- [intelliman decisions and conversation context](../06_Decisions_and_Conversation_Context.md): approved source scope, backend selection and evidence limits.
