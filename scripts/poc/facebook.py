"""IM-103 (#9) read-only CheckpointNZ experiment. No post or media persistence."""

import argparse
import io
import json
import os
import re
import sys
import urllib.parse
import urllib.request

PAGE = "https://www.facebook.com/CheckpointNZ/"
API = "https://api.scrapecreators.com/v1/facebook/profile"
LIMIT = 8 * 1024 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def read(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=15) as response:
        data = response.read(LIMIT + 1)
        if response.status != 200 or len(data) > LIMIT:
            raise ValueError("unexpected response")
        return data, response.headers.get_content_type()


def live():
    # Never put the key on a CDN request or follow a redirect with it.
    key = os.environ["SCRAPECREATORS_API_KEY"]
    if not key or not key.strip():
        raise ValueError("missing key")

    def fetch(path, **params):
        url = API + path + "?" + urllib.parse.urlencode(params)
        return json.loads(read(url, {"x-api-key": key})[0])

    profile = fetch("", url=PAGE)
    page_id = identity(profile)
    first = fetch("/posts", url=PAGE)
    yield profile
    yield first
    yield fetch("/posts", pageId=page_id, cursor=cursor(first))
    yield fetch("/posts", pageId=page_id)


def identity(profile):
    if (profile.get("success") is not True or profile.get("isPrivate")
            or profile.get("isBusinessPageActive") is not True
            or profile["url"].rstrip("/").casefold() != PAGE.rstrip("/").casefold()
            or not re.fullmatch(r"[0-9]+", profile["id"])):
        raise ValueError("unverified Page")
    return profile["id"]


def cursor(page):
    value = page.get("cursor")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("no cursor")
    return value


def authored(page, page_id):
    if page.get("success") is not True or not 1 <= len(page["posts"]) <= 3:
        raise ValueError("unavailable posts")
    return [p for p in page["posts"] if (p.get("author") or {}).get("id") == page_id]


def photos(post):
    # This experiment skips ambiguous mixed media entirely. A real adapter
    # must distinguish original photos in a mixed post from preview images.
    if any((post.get("videoDetails") or {}).values()) or post.get("link_attachment"):
        return []
    images = post.get("images") or []
    if not isinstance(images, list):
        raise ValueError("unexpected attachment shape")
    return list(dict.fromkeys(images or ([post["image"]] if post.get("image") else [])))


def decode_image(url):
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+\.fbcdn\.net/[^\s]+", url):
        raise ValueError("unexpected CDN")
    from PIL import Image

    data, media_type = read(url)
    with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as image:
        if image.width * image.height > 20_000_000 or Image.MIME[image.format] != media_type:
            raise ValueError("unexpected image")
        image.load()
        return {"type": media_type, "bytes": len(data), "size": image.size}, data


def check_image(url):
    return decode_image(url)[0]


def observe(responses, inspect_image=check_image, capture=None):
    profile, first, second, repeat = responses
    page_id = identity(profile)
    if cursor(first) == second.get("cursor"):
        raise ValueError("cursor did not advance")
    a, b, c = [authored(page, page_id) for page in (first, second, repeat)]
    for post in a + b + c:
        if not (isinstance(post.get("id"), str) and post["id"].strip()
                and isinstance(post.get("publishTime"), int) and post["publishTime"] > 0
                and post.get("url", "").startswith("https://www.facebook.com/")):
            raise ValueError("missing identity, publication time or permalink")
    first_ids = {p["id"] for p in a}
    new_ids = {p["id"] for p in b} - first_ids
    repeated_ids = {p["id"] for p in c} & first_ids
    unique = {p["id"]: p for p in a + b}
    text_count = sum(bool((p.get("text") or "").strip()) for p in unique.values())
    images = [url for p in unique.values() for url in photos(p)]
    if not (new_ids and repeated_ids and text_count and 1 <= len(images) <= 12):
        raise ValueError("incomplete paging, repeat, text or photo evidence")
    if capture is None:
        checked = [inspect_image(url) for url in images]
    else:
        for post in unique.values():
            urls = photos(post)
            if urls and isinstance(post.get("text"), str) and post["text"].strip():
                checked = capture(page_id, post, urls)
                break
        else:
            raise ValueError("no captioned photo post")
    return {
        "matched_per_read": [len(a), len(b), len(c)],
        "distinct_posts": len(unique), "new_on_continuation": len(new_ids),
        "repeated_first_page_ids": len(repeated_ids), "with_text": text_count,
        "photos": checked,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true", help="make four provider requests using the service key")
    mode.add_argument("--stdin", action="store_true", help="read a single JSON array of four responses and fetch photos")
    args = parser.parse_args()
    try:
        print(json.dumps(observe(live() if args.live else json.loads(sys.stdin.readline()))))
    except Exception as error:
        # Provider errors and decoding exceptions may contain private request data.
        sys.exit("Incomplete provider observation (" + type(error).__name__ + "). No F07 pass.")
