"""Find a photo for a story from the publisher's own page.

Most outlets publish a preview image (og:image) for link previews. This
reads it from the article page on the publisher's own site; Google News
redirect links are skipped. Results (hits and misses) are cached in
news.json between runs, so each article is looked up only once.
"""
import html, re, urllib.parse, urllib.request

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36 DailyDesk-link-preview")
META = re.compile(r"<meta\b[^>]*>", re.I)
ATTR = re.compile(r'([a-zA-Z:_-]+)\s*=\s*("([^"]*)"|\'([^\']*)\')')
BAD = re.compile(r"logo|placeholder|default[-_.]|blank\.|sprite|favicon|/icons?/|avatar", re.I)
KEYS = ("og:image:secure_url", "og:image", "og:image:url", "twitter:image", "twitter:image:src")


def usable(url, base=""):
    if not (url or "").strip():
        return ""
    url = urllib.parse.urljoin(base, html.unescape((url or "").strip()))
    if url.startswith("http://"):
        url = "https://" + url[7:]
    return url if url.startswith("https://") and not BAD.search(url) else ""


def og_image(page, base):
    found = {}
    for tag in META.findall(page):
        a = {k.lower(): (v1 or v2) for k, _, v1, v2 in ATTR.findall(tag)}
        key = (a.get("property") or a.get("name") or "").lower()
        if key in KEYS and a.get("content"):
            found.setdefault(key, a["content"])
    for key in KEYS:
        url = usable(found.get(key), base)
        if url:
            return url
    return ""


def find_image(link):
    """Preview image of a publisher article, or "" if it has none."""
    if "news.google.com" in link:
        return ""
    req = urllib.request.Request(link, headers={"User-Agent": UA, "Accept": "text/html,*/*;q=0.8"})
    with urllib.request.urlopen(req, timeout=12) as r:
        page = r.read(400_000).decode("utf-8", "replace")
        return og_image(page, r.geturl())


def image_ok(url):
    """True if the photo loads without a referrer (as the page requests it) and is a real image."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "image/avif,image/webp,image/*,*/*;q=0.8",
                                               "Range": "bytes=0-2047"})
    with urllib.request.urlopen(req, timeout=10) as r:
        kind = r.headers.get("Content-Type", "")
        return r.status in (200, 206) and kind.startswith("image/")
