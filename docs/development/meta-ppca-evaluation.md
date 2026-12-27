# Evaluate Meta Page Public Content Access without delivery

> **Historical record.** [Poll public Facebook Pages through one backend](page-polling.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

This is an evaluation plan, not an installed source or an approved provider. [IM-109](https://github.com/niobium-nz/intelliman/issues/15) chose the ScrapeCreators backend for the existing MVP. [IM-112](https://github.com/niobium-nz/intelliman/issues/18) proves that existing backend's relay, not Meta Graph access. The project evidence does not establish an authorized Meta app, verified owning business, PPCA approval or a successful Graph media read. An Ads connection or a ScrapeCreators key is not Graph authorization.

## What Meta authorizes

[Page Public Content Access](https://developers.facebook.com/documentation/development/features-reference/page-public-content-access) covers reading public data for Pages the app does not manage, for analysis or display of Page posts and engagement. Business verification and App Review are required before live third-party use; Meta may require additional terms. Before review, use a Page whose administrator also has a role on the test app. A successful owned-Page read does not prove third-party access. [Page webhooks](https://developers.facebook.com/docs/graph-api/webhooks/getting-started/webhooks-for-pages/) are a different managed-Page integration and require the Page to install the app.

Describe the real feature in [App Review](https://developers.facebook.com/docs/app-review/): one selected public Page, Page-authored text and supported photos, stored observations/media, and the proposed delivery of original captions and images to a privately selected WhatsApp group. Do not describe only in-app display if forwarding is the intended use. The feature reference does not expressly permit that onward delivery; obtain a clear decision on that use and verify the right to republish the material before enabling a Graph-backed relay. A successful API response does not give those permissions.

## Bounded read-only proof

1. Start with offline fixtures: text-only, one photo, ordered album, video thumbnail, visitor/tagged post, missing author or publication evidence, missing media, and a continuation including a repeated cursor. No Azure, Dapr, WhatsApp or live provider credentials.
2. For a separately authorized managed-Page control, verify the exact Niobium-controlled Meta app and business, Page task and app roles, token audience and relevant feed permissions. Use a published test Page controlled by an app role holder. Grant no publishing or Page-admin operations merely to read a feed. Compare known text and photos without placing a queue command.
3. Once the app is approved for PPCA in Live mode, verify the same app's dedicated system-user token and use one selected public, unrestricted unmanaged Page by numeric ID. [Meta's Page feed documentation](https://developers.facebook.com/docs/graph-api/reference/page/feed/) recommends system-user tokens for PPCA. Start with one small read and no writes:
   ~~~text
   GET /v27.0/{page-id}/feed?limit=5&fields=id,from{id},created_time,message,permalink_url,is_published,attachments{media_type,media,subattachments{media_type,media}}
   ~~~
   The field selection is a candidate until verified with the approved token. Require matching Page authorship and published time/state, and preserve pagination and the original order of actual photo attachments. Feed entries can include visitor/tagged content. Do not treat missing authorship or publication evidence as a match, a permission/throttle error as an empty Page, or a link preview as a photo. [Story attachments](https://developers.facebook.com/docs/graph-api/reference/story-attachment/) and feed photos need their own coverage checks; the documented resized single-image field is not proof of an original photo or complete album.
4. Record only the API version, selected case, result categories and sanitized counts; no token, raw response, private data or signed media/cursor URLs. A separate approved ephemeral image check can verify supported bytes. Never send a Graph bearer to a media host. Treat any continuation as data, not as an arbitrary authenticated URL. Check actual token-dependent [rate-limit headers and throttles](https://developers.facebook.com/docs/graph-api/overview/rate-limiting/) instead of assuming a quota.

Leave Edge routes, queues and all senders untouched throughout this evaluation. Keep the current provider until both the exact public read and the intended use have been verified.
