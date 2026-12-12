#!/usr/bin/env python3
"""Fetch free RSS feeds, rank stories, and write site/news.json.

Standard library only. Run:  python3 build.py
Ranking ("most interesting"):
  score = source trust x recency x coverage
  - source trust: 1.0 for major outlets, 0.85 for well-known ones, 0.6 otherwise
  - recency: halves roughly every 12 hours
  - coverage: stories carried by more distinct outlets rank higher
Near-duplicate headlines are merged into one story that lists the other outlets.
"""
import json, math, os, re, shutil, subprocess, sys, time, unicodedata
import html.entities, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "site", "news.json")
UA = "Mozilla/5.0 (compatible; personal-news-reader/1.0)"
MAX_AGE_H = 72
MORE_TOP, MORE_TOPIC, MORE_LEAGUE = 160, 60, 36  # stories kept per section for the extra pages
# Low-value pages (stat sheets, live-score widgets, betting, streaming guides).
JUNK = re.compile(r"stats & head-to-head|head-to-head|live score|how to watch|live stream|watch .* free|"
                  r"lineups \||betting|odds|prediction|palpite|onde assistir|ao vivo|horário e escalações", re.I)
GN = {
    "en": "hl=en-US&gl=US&ceid=US:en",
    "pt": "hl=pt-BR&gl=BR&ceid=BR:pt-419",
}
STOP = set("""the a an and or of to in on for with at by from as is are was were be has have had
it its this that after over into about new says said will can not but how why what who
o a os as de da do das dos e em no na nos nas para por com um uma que se ao aos sobre diz apos
contra mais sera foi sao tem pelo pela""".split())


def gnews_url(q, lang):
    return "https://news.google.com/rss/search?q=%s&%s" % (
        urllib.parse.quote(q + " when:3d"), GN.get(lang, GN["en"]))


def fetch(url):
    fixture = os.environ.get("NEWS_FIXTURE")
    if fixture:
        with open(fixture, "rb") as f:
            return f.read()
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml, */*"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read()
    except Exception:
        # Python from python.org on macOS often lacks SSL certificates; the
        # system curl uses the Mac's own certificate store, so try it instead.
        if not shutil.which("curl"):
            raise
        return subprocess.run(["curl", "-sSfL", "--max-time", "20", "-A", UA, url],
                              check=True, capture_output=True).stdout


def text(el, *names):
    for n in names:
        x = el.find(n)
        if x is not None and (x.text or "").strip():
            return x.text.strip()
    return ""


def parse_date(s):
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except Exception:
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.timestamp()


def clean(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&quot;", '"').replace("&#39;", "'")
    return re.sub(r"\s+", " ", s).strip()


def fix_entities(raw):
    """Some feeds use HTML entities such as &nbsp; that plain XML rejects."""
    keep = {b"amp", b"lt", b"gt", b"quot", b"apos"}
    def rep(m):
        name = m.group(1)
        if name in keep:
            return m.group(0)
        return html.entities.html5.get(name.decode() + ";", "").encode("utf-8")
    return re.sub(rb"&([A-Za-z][A-Za-z0-9]*);", rep, raw)


MRSS = "{http://search.yahoo.com/mrss/}"
IMG_EXT = re.compile(r"\.(jpe?g|png|webp)(\?|$)", re.I)


def item_image(it):
    """Best photo an RSS/Atom item carries: media:content, thumbnail, enclosure, or an <img>."""
    best, best_w = "", -1
    for el in list(it.iter(MRSS + "content")) + list(it.iter(MRSS + "thumbnail")):
        url = el.get("url", "")
        kind = (el.get("medium") or el.get("type") or "").lower()
        if not url or (kind and "image" not in kind) or (not kind and not IMG_EXT.search(url)):
            continue
        try:
            w = int(el.get("width") or 0)
        except ValueError:
            w = 0
        w += 10000 if el.tag == MRSS + "content" else 0
        if w > best_w:
            best, best_w = url, w
    if not best:
        for el in it.iter("enclosure"):
            if "image" in (el.get("type") or "") or IMG_EXT.search(el.get("url", "")):
                best = el.get("url", "")
                break
    if not best:
        for name in ("description", "{http://purl.org/rss/1.0/modules/content/}encoded",
                     "{http://www.w3.org/2005/Atom}content", "{http://www.w3.org/2005/Atom}summary"):
            el = it.find(name)
            m = re.search(r"<img[^>]+src=[\"']([^\"']+)", (el.text or "") if el is not None else "")
            if m:
                best = m.group(1)
                break
    best = best.replace("&amp;", "&").strip()
    # Ask for bigger versions where the outlet's image server allows it (BBC sends 240px thumbnails).
    best = re.sub(r"(ichef\.bbci\.co\.uk/(?:ace/)?(?:standard|news|ws)/)\d+/", r"\g<1>976/", best)
    if best.startswith("//"):
        best = "https:" + best
    if best.startswith("http://"):
        best = "https://" + best[7:]
    if not best.startswith("https://") or re.search(r"logo|placeholder|pixel|1x1|spacer|feedburner|gravatar", best, re.I):
        return ""
    return best


def parse_feed(raw, default_source):
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        root = ET.fromstring(fix_entities(raw))
    atom = "{http://www.w3.org/2005/Atom}"
    items = []
    for it in root.iter("item"):
        src_el = it.find("source")
        source = (src_el.text or "").strip() if src_el is not None and src_el.text else default_source
        title = clean(text(it, "title"))
        if source and title.endswith(" - " + source):
            title = title[: -len(" - " + source)]
        items.append({
            "title": title,
            "link": text(it, "link"),
            "source": source,
            "summary": clean(text(it, "description"))[:280] if default_source != "Google News" else "",
            "ts": parse_date(text(it, "pubDate", "{http://purl.org/dc/elements/1.1/}date")),
            "image": item_image(it),
        })
    for it in root.iter(atom + "entry"):
        link = it.find(atom + "link")
        items.append({
            "title": clean(text(it, atom + "title")),
            "link": link.get("href", "") if link is not None else "",
            "source": default_source,
            "summary": clean(text(it, atom + "summary"))[:280],
            "ts": parse_date(text(it, atom + "published", atom + "updated")),
            "image": item_image(it),
        })
    return [i for i in items if i["title"] and i["link"].startswith("http")]


def tokens(title):
    t = unicodedata.normalize("NFKD", title.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return {w for w in re.findall(r"[a-z0-9]+", t) if len(w) > 2 and w not in STOP}


def trust_of(source, table):
    for weight, names in table.items():
        if source in names:
            return float(weight)
    low = source.lower()
    for weight, names in table.items():
        if any(n.lower() == low or (len(n) > 3 and n.lower() in low) for n in names):
            return float(weight)
    return 0.6


def match_topic(text_, topics):
    low = " " + text_.lower() + " "
    best, hits = None, 0
    for t in topics:
        n = sum(1 for k in t.get("keywords", []) if k in low)
        if n > hits:
            best, hits = t["id"], n
    return best


_PREV = []


def previous_data():
    """The last published news.json (used when a live source fails)."""
    if not _PREV:
        _PREV.append({})
        prev = os.environ.get("PREVIOUS_NEWS_URL")
        if prev:
            try:
                _PREV[0] = json.loads(fetch(prev))
            except Exception:
                pass
    return _PREV[0]


def standings_all():
    """League tables from ESPN; leagues that fail keep their last published table."""
    if os.environ.get("NEWS_FIXTURE"):
        return {}
    try:
        import standings
        res = standings.build()
    except Exception as e:
        print("  standings failed:", str(e)[:150], file=sys.stderr)
        res = {}
    now = int(time.time())
    for v in res.values():
        v["updated"] = now
    for s_ in previous_data().get("sections", []):
        for k, v in (s_.get("standings") or {}).items():
            if k not in res:
                res[k] = dict(v, stale=True)
    return res


def liquipedia_section():
    """Rocket League schedule; on failure reuse the last published copy."""
    if os.environ.get("NEWS_FIXTURE"):
        return {"matches": [], "tournaments": [], "error": "skipped in test"}
    try:
        import rl
        return rl.build()
    except Exception as e:
        print("  liquipedia failed:", str(e)[:150], file=sys.stderr)
        for s_ in previous_data().get("sections", []):
            if s_.get("type") == "liquipedia":
                return dict(s_, stale=True)
        return {"matches": [], "tournaments": [], "error": "Liquipedia could not be reached"}


IMG_BUDGET = 220  # new article pages looked up per run


def add_photos(out, photo_pool=()):
    """Give stories without a feed photo the publisher's preview image (cached across runs)."""
    if os.environ.get("NEWS_FIXTURE"):
        return
    import images
    cache = {}
    prev = os.environ.get("PREVIOUS_NEWS_URL")
    if prev:
        try:
            cache = json.loads(fetch(prev.rsplit("/", 1)[0] + "/photos.json"))
        except Exception:
            pass
    # Most visible stories first: section front, then each sport/topic and league.
    order = []
    for s_ in out["sections"]:
        if s_.get("type") == "liquipedia":
            continue
        sts = s_["stories"]
        order += sts[:8]
        ids = [t["id"] for t in s_["topics"]] + [l["id"] for t in s_["topics"] for l in t.get("leagues", [])]
        for tid in ids:
            order += [st for st in sts if tid in st["topics"]][:5]
        order += sts
    for s_ in out["sections"]:
        order += s_.get("more", [])
    todo, seen = [], set()
    for st in order:
        if st["image"] or id(st) in seen:
            continue
        seen.add(id(st))
        for link in st["_cands"]:
            if link in cache:
                if cache[link]:
                    st["image"] = cache[link]
                    break
            elif link not in todo and len(todo) < IMG_BUDGET:
                todo.append(link)
    def look(link):
        try:
            return link, images.find_image(link)
        except Exception:
            return link, None  # network error or blocked: try again next run
    with ThreadPoolExecutor(10) as ex:
        for link, img in ex.map(look, todo):
            if img is not None:
                cache[link] = img
    for st in order:
        if not st["image"]:
            st["image"] = next((cache[l] for l in st["_cands"] if cache.get(l)), "")
    # Still no photo: borrow one from an outlet's own story about the same event
    # (shares at least three title words, or two plus a strong overlap, within a day).
    borrowed = 0
    for st in order:
        if st["image"]:
            continue
        tok = tokens(st["title"])
        best, best_v = "", 0
        for t2, img, ts in photo_pool:
            shared = len(tok & t2)
            if shared < 2 or abs(ts - st["ts"]) > 30 * 3600:
                continue
            j = shared / len(tok | t2)
            if (shared >= 3 and j >= 0.2) or j >= 0.3:
                if j > best_v:
                    best, best_v = img, j
        if best:
            st["image"] = best
            borrowed += 1
    print("photos borrowed from related outlet stories:", borrowed)
    # Check that the photos people will see actually load; drop the ones that don't.
    visible = []
    for st in order[:2600]:
        if st["image"] and st["image"] not in visible:
            visible.append(st["image"])
    unchecked = [u for u in visible if "ok:" + u not in cache][:400]
    def check(u):
        try:
            return u, images.image_ok(u)
        except Exception:
            return u, False
    with ThreadPoolExecutor(12) as ex:
        for u, good in ex.map(check, unchecked):
            cache["ok:" + u] = good
    dropped = 0
    for st in order:
        if st["image"] and cache.get("ok:" + st["image"]) is False:
            st["image"] = ""
            dropped += 1
    print("photos checked: %d new, %d stories lost a photo that would not load" % (len(unchecked), dropped))
    # Keep the cache from growing forever: only links still on the page, plus new hits.
    live = {l for s_ in out["sections"] for st in s_.get("stories", []) + s_.get("more", []) for l in st.get("_cands", [])}
    live |= {"ok:" + u for u in visible}
    cache = {k: v for k, v in cache.items() if k in live}
    for s_ in out["sections"]:
        for st in s_.get("stories", [])[:2]:
            print("   sample", s_["id"], (st.get("image") or "-")[:120])
    with open(os.path.join(ROOT, "site", "photos.json"), "w", encoding="utf-8") as f:
        json.dump(cache, f, separators=(",", ":"))
    n = sum(1 for s_ in out["sections"] for st in s_.get("stories", []) if st.get("image"))
    t = sum(len(s_.get("stories", [])) for s_ in out["sections"])
    front = [st for s_ in out["sections"] for st in s_.get("stories", [])[:6]]
    print("photos: %d/%d stories (front columns %d/%d), %d new pages checked" % (
        n, t, sum(1 for st in front if st.get("image")), len(front), len(todo)))


def pick_trending(out):
    """Today's most widely covered story with a photo, across the news sections."""
    now = time.time()
    best, best_v = None, -1
    for s_ in out["sections"]:
        for st in s_.get("stories", []):
            if now - st["ts"] > 24 * 3600:
                continue
            v = st["score"] * (1 + 0.6 * math.log(max(1, st["outlets"]))) * (1 if st.get("image") else 0.3)
            if v > best_v:
                best, best_v = {"section": s_["id"], "story": st}, v
    return best


def pick_appealing(out, n=16, per_section=4):
    """The Trending page: a short mix of the most appealing stories from every section.
    Appeal = ranking score x how many outlets carry it, favoring fresh stories with a photo."""
    now, cands = time.time(), []
    hot = (out.get("trending") or {}).get("story") or {}
    for s_ in out["sections"]:
        for st in s_.get("stories", [])[:40]:
            age_h = (now - st["ts"]) / 3600
            if age_h > 36 or st["link"] == hot.get("link"):
                continue
            v = st["score"] * (1 + 0.6 * math.log(max(1, st["outlets"]))) * (1 if st.get("image") else 0.35)
            cands.append((v, s_["id"], st))
    cands.sort(key=lambda c: -c[0])
    picks, count, seen = [], {}, set()
    for v, sid, st in cands:
        key = frozenset(tokens(st["title"]))
        if count.get(sid, 0) >= per_section or st["link"] in seen or any(len(key & k) >= 4 for k in seen if isinstance(k, frozenset)):
            continue
        seen |= {st["link"], key}
        count[sid] = count.get(sid, 0) + 1
        picks.append({"section": sid, "story": st})
        if len(picks) == n:
            break
    return picks


def ticker_data(out):
    """Scores for the scrolling strip, plus the biggest headlines of the last few hours."""
    data = {"games": [], "leagues": [], "live_refresh": False}
    if not os.environ.get("NEWS_FIXTURE"):
        try:
            import ticker
            data = ticker.build()
        except Exception as e:
            print("  ticker failed:", str(e)[:150], file=sys.stderr)
    now, heads = time.time(), []
    for s_ in out["sections"]:
        for st in s_.get("stories", [])[:15]:
            if now - st["ts"] < 6 * 3600 and st["outlets"] >= 3:
                heads.append((st["score"] * (1 + 0.5 * math.log(st["outlets"])), s_["id"], st))
    heads.sort(key=lambda h: -h[0])
    seen, data["headlines"] = set(), []
    for _, sid, st in heads:
        if st["link"] in seen:
            continue
        seen.add(st["link"])
        data["headlines"].append({"title": st["title"], "link": st["link"], "source": st["source"],
                                  "section": sid, "ts": st["ts"]})
        if len(data["headlines"]) == 10:
            break
    return data


def main():
    cfg = json.load(open(os.path.join(ROOT, "feeds.json"), encoding="utf-8"))
    trust = cfg["trusted_sources"]
    jobs = []  # (section_id, topic_id, url, default_source, lang)
    filters = {}  # (section_id, url) -> (only regex, skip regex), e.g. keep men's/women's apart
    for sec in cfg["sections"]:
        for tp in sec.get("topics", []):
            for g in tp.get("gnews", []):
                jobs.append((sec["id"], tp["id"], gnews_url(g["q"], g.get("lang", "en")), "Google News", g.get("lang", "en")))
            for r in tp.get("rss", []):
                jobs.append((sec["id"], tp["id"], r["url"], r["name"], r.get("lang", "")))
                if r.get("only") or r.get("skip"):
                    filters[(sec["id"], r["url"])] = (r.get("only"), r.get("skip"))
            # Same search, limited to the section's big outlets (5 sites per query).
            sites = tp.get("outlets", [])
            for g in tp.get("gnews", [])[:1]:
                for k in range(0, len(sites), 5):
                    q = "(%s) (%s)" % (g["q"], " OR ".join("site:" + x for x in sites[k:k + 5]))
                    jobs.append((sec["id"], tp["id"], gnews_url(q, g.get("lang", "en")), "Google News", g.get("lang", "en")))
            # Leagues inside a sport: topic id "sport.league", counted under the sport too.
            for lg in tp.get("leagues", []):
                lid = tp["id"] + "." + lg["id"]
                for g in lg.get("gnews", []):
                    jobs.append((sec["id"], lid, gnews_url(g["q"], g.get("lang", "en")), "Google News", g.get("lang", "en")))
                for r in lg.get("rss", []):
                    jobs.append((sec["id"], lid, r["url"], r["name"], r.get("lang", "")))
        # Section-wide outlet feeds; topic is picked by keywords (None = "All" only).
        for r in sec.get("rss", []):
            jobs.append((sec["id"], None, r["url"], r["name"], r.get("lang", "")))

    def run(job):
        try:
            return job, parse_feed(fetch(job[2]), job[3]), None
        except Exception as e:  # keep going if one feed is down
            return job, [], str(e)[:120]

    with ThreadPoolExecutor(8) as ex:
        results = list(ex.map(run, jobs))

    for j, items, err in results:
        if "news.google.com" not in j[2] and not err:
            print("  feed %-28s %3d items, %3d with photo" % (j[3][:28], len(items), sum(1 for i in items if i.get("image"))))
    table_data = standings_all()
    now = time.time()
    failed = [{"url": j[2], "error": err} for j, _, err in results if err]
    out = {"generated": int(now), "sections": [], "failed_feeds": len(failed)}
    photo_pool = []  # (title tokens, photo, time) from outlets' own feeds
    for sec in cfg["sections"]:
        if sec.get("type") == "liquipedia":
            out["sections"].append(dict(liquipedia_section(), id=sec["id"], title=sec["title"], type="liquipedia"))
            continue
        pool = []
        for (sid, tid, url, _, lang), items, _ in results:
            if sid != sec["id"]:
                continue
            only, skip = filters.get((sid, url), (None, None))
            for it in items:
                if only and not re.search(only, it["title"] + " " + it["summary"], re.I):
                    continue
                if skip and re.search(skip, it["title"], re.I):
                    continue
                ts = it["ts"] or now - 6 * 3600
                age_h = max(0.0, (now - ts) / 3600)
                if age_h > MAX_AGE_H or JUNK.search(it["title"]):
                    continue
                topic_id = tid or match_topic(it["title"] + " " + it["summary"], sec["topics"])
                it = dict(it, ts=int(ts), topic=topic_id, tok=tokens(it["title"]),
                          w=trust_of(it["source"], trust) * 0.5 ** (age_h / 12))
                pool.append(it)
        pool.sort(key=lambda i: -i["w"])
        direct = [i for i in pool if "news.google.com" not in i["link"]]
        photo_pool.extend((i["tok"], i["image"], i["ts"]) for i in direct if i.get("image"))
        print("  %s: %d items, %d from outlets' own feeds (%d with photo)" % (
            sec["id"], len(pool), len(direct), sum(1 for i in direct if i.get("image"))))

        clusters = []
        for it in pool:
            for c in clusters:
                a, b = it["tok"], c["tok"]
                shared = len(a & b)
                if shared >= 3 and shared / len(a | b) >= 0.35:
                    c["items"].append(it)
                    if it["topic"]:
                        c["topics"].add(it["topic"])
                    break
            else:
                clusters.append({"tok": it["tok"], "items": [it], "topics": {it["topic"]} - {None}})

        stories = []
        for c in clusters:
            lead = c["items"][0]
            outlets = []
            for i in c["items"]:
                if i["source"] not in [o["source"] for o in outlets]:
                    outlets.append({"source": i["source"], "link": i["link"]})
            score = lead["w"] * (1 + 0.4 * math.log(len(outlets)))
            for t_ in list(c["topics"]):
                if "." in t_:
                    c["topics"].add(t_.split(".")[0])
            pic = next((i["image"] for i in c["items"] if i.get("image")), "")
            stories.append({
                "image": pic,
                "_cands": [i["link"] for i in c["items"] if "news.google.com" not in i["link"]][:3],
                "title": lead["title"], "link": lead["link"], "source": lead["source"],
                "summary": lead["summary"], "ts": lead["ts"],
                "topics": sorted(c["topics"]), "outlets": len(outlets),
                "also": outlets[1:5], "score": round(score, 4),
            })
        stories.sort(key=lambda s: -s["score"])

        # Diversity: soften repeats of the same outlet near the top.
        seen, ranked = {}, []
        for s in stories:
            n = seen.get(s["source"], 0)
            ranked.append((s["score"] * 0.85 ** n, s))
            seen[s["source"]] = n + 1
        stories = [s for _, s in sorted(ranked, key=lambda x: -x[0])]

        keep, ids = [], set()
        def add(s):
            if id(s) not in ids:
                ids.add(id(s)); keep.append(s)
        for s in stories[:30]:
            add(s)
        for tp in sec["topics"]:
            for s in [s for s in stories if tp["id"] in s["topics"]][:10]:
                add(s)
            for lg in tp.get("leagues", []):
                lid = tp["id"] + "." + lg["id"]
                for s in [s for s in stories if lid in s["topics"]][:8]:
                    add(s)
        keep.sort(key=lambda s: -s["score"])
        # The full list for the "next page" pages: kept in a separate file so the first load stays small.
        full, fids = list(keep), set(ids)
        def add_full(s):
            if id(s) not in fids:
                fids.add(id(s)); full.append(s)
        for s in stories[:MORE_TOP]:
            add_full(s)
        for tp in sec["topics"]:
            for s in [s for s in stories if tp["id"] in s["topics"]][:MORE_TOPIC]:
                add_full(s)
            for lg in tp.get("leagues", []):
                lid = tp["id"] + "." + lg["id"]
                for s in [s for s in stories if lid in s["topics"]][:MORE_LEAGUE]:
                    add_full(s)
        full.sort(key=lambda s: -s["score"])
        out["sections"].append({
            "id": sec["id"], "title": sec["title"],
            "topics": [dict({"id": t["id"], "title": t["title"]},
                            **({"leagues": [{"id": t["id"] + "." + l["id"], "title": l["title"]} for l in t["leagues"]]} if t.get("leagues") else {}))
                       for t in sec["topics"]],
            "stories": keep,
            "more": full,
        })
        lids = {t["id"] + "." + l["id"] for t in sec["topics"] for l in t.get("leagues", [])}
        tables = {k: v for k, v in table_data.items() if k in lids}
        if tables:
            out["sections"][-1]["standings"] = tables

    add_photos(out, photo_pool)
    out["trending"] = pick_trending(out)
    out["ticker"] = ticker_data(out)
    out["picks"] = pick_appealing(out)
    for s_ in out["sections"]:
        for st in s_.get("stories", []) + s_.get("more", []):
            st.pop("_cands", None)
    more_dir = os.path.join(os.path.dirname(OUT), "more")
    os.makedirs(more_dir, exist_ok=True)
    for s_ in out["sections"]:
        full = s_.pop("more", None)
        if full:
            with open(os.path.join(more_dir, s_["id"] + ".json"), "w", encoding="utf-8") as f:
                json.dump({"generated": out["generated"], "stories": full}, f, ensure_ascii=False, separators=(",", ":"))
            print("  more/%s.json: %d stories" % (s_["id"], len(full)))

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    # news.js lets index.html work when opened straight from disk (file://).
    with open(OUT[:-2], "w", encoding="utf-8") as f:
        f.write("window.NEWS_DATA=" + json.dumps(out, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c") + ";")
    total = sum(len(s.get("stories", [])) for s in out["sections"])
    rl_ = next((s for s in out["sections"] if s.get("type") == "liquipedia"), None)
    if rl_ is not None:
        print("rocket league: %d matches, %d tournaments" % (len(rl_.get("matches", [])), len(rl_.get("tournaments", []))))
    print("standings: %d leagues: %s" % (len(table_data), ", ".join(
        "%s(%s)" % (k, "+".join(str(len(g["rows"])) for g in v["groups"]) + ("*" if v.get("stale") else "")) for k, v in sorted(table_data.items()))))
    print("wrote %d stories, %d/%d feeds failed" % (total, len(failed), len(jobs)))
    for f_ in failed:
        print("  failed:", f_["url"], f_["error"], file=sys.stderr)
    if total == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
