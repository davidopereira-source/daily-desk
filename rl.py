"""Rocket League esports schedule from Liquipedia (CC BY-SA 3.0).

Liquipedia asks API users to send a descriptive User-Agent, use gzip, and make
at most one parse request every 30 seconds. This module makes three requests
per run, spaced 31 seconds apart.

Keeps matches and tournaments rated C-Tier or higher (tiers 1-4: S, A, B, C).
"""
import gzip, html, json, re, time, urllib.parse, urllib.request

API = "https://liquipedia.net/rocketleague/api.php"
BASE = "https://liquipedia.net"
UA = "DailyDesk/1.0 (https://github.com/davidopereira-source/daily-desk; personal news page)"
TIER_NAME = {1: "S", 2: "A", 3: "B", 4: "C", 5: "D"}
ALL_TIERS_TICKER = ("{{#invoke:Lua|invoke|module=MatchTicker/Custom|fn=mainPage|dev=false|type=upcoming"
                    "|limit=150|variant=carousel|filterGroupPrefix=filterbuttons"
                    "|filterbuttons-liquipediatier=1,2,3,4}}")


def _parse(params):
    data = urllib.parse.urlencode(dict(params, action="parse", format="json", prop="text")).encode()
    req = urllib.request.Request(API, data=data, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
    d = json.loads(raw)
    if "error" in d:
        raise RuntimeError(d["error"].get("info", "Liquipedia error"))
    return d["parse"]["text"]["*"]


def _txt(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def _path(href):
    return urllib.parse.unquote(html.unescape(href).split("#")[0])


def parse_tournaments(main_html):
    """Tournament list items on the main page, with their tier and status."""
    marks = sorted([(m.start(), w.lower()) for w in ("Upcoming", "Ongoing", "Completed")
                    for m in re.finditer(">" + w + "<", main_html)])
    out = []
    for m in re.finditer(r'<div class="tournaments-list-item">', main_html):
        chunk = main_html[m.start(): m.start() + 4000]
        chunk = chunk[: chunk.find('<div class="tournaments-list-item">', 10)] if chunk.find('<div class="tournaments-list-item">', 10) > 0 else chunk
        tier = re.search(r'data-tier="(-?\d+)"', chunk)
        name = re.search(r'tournaments-list-item&#95;&#95;name"><a href="([^"]+)"[^>]*>(.*?)</a>', chunk)
        if not tier or not name:
            continue
        kind = re.search(r'tournament-tier-badge&#95;&#95;text[^"]*">([^<]*)<', chunk)
        prize = re.search(r'tournaments-list-item&#95;&#95;prizepool">([^<]*)<', chunk)
        date = re.search(r'tournaments-list-item&#95;&#95;date">([^<]*)<', chunk)
        status = ""
        for pos, w in marks:
            if pos < m.start():
                status = w
        out.append({
            "name": _txt(name.group(2)), "path": _path(name.group(1)),
            "link": BASE + html.unescape(name.group(1)), "tier": int(tier.group(1)),
            "kind": _txt(kind.group(1)) if kind else "", "prize": _txt(prize.group(1)) if prize else "",
            "dates": _txt(date.group(1)) if date else "", "status": status,
        })
    # The main page lists each tournament once per status block; keep the first.
    seen, uniq = set(), []
    for t in out:
        if t["path"] not in seen:
            seen.add(t["path"]); uniq.append(t)
    return uniq


def parse_matches(ticker_html):
    out = []
    for card in ticker_html.split('<div class="match-ticker-card"')[1:]:
        ts = re.search(r'data-match-timestamp="(\d+)"', card)
        teams = re.findall(r'match-ticker-card&#95;&#95;opponent( winner)?".*?<div class="team-name">(.*?)</div>.*?'
                           r'match-ticker-card&#95;&#95;opponent-score">([^<]*)<', card, re.S)
        tour = re.search(r'match-ticker-card-tournament-name"><a href="([^"]+)"[^>]*>(.*?)</a>', card)
        if not ts or not tour:
            continue
        opp = [{"name": _txt(n) or "TBD", "score": _txt(s), "win": bool(w)} for w, n, s in teams[:2]]
        while len(opp) < 2:
            opp.append({"name": "TBD", "score": "", "win": False})
        out.append({
            "ts": int(ts.group(1)), "finished": 'data-finished="finished"' in card,
            "teams": opp, "tournament": _txt(tour.group(2)),
            "path": _path(tour.group(1)), "link": BASE + html.unescape(tour.group(1)),
        })
    return out


def tier_for(path, tournaments):
    best, blen = None, -1
    for t in tournaments:
        p = t["path"]
        if (path == p or path.startswith(p + "/") or p.startswith(path + "/")) and len(p) > blen:
            best, blen = t["tier"], len(p)
    return best


def build():
    main = _parse({"page": "Main_Page"})
    time.sleep(31)
    default = _parse({"page": "Liquipedia:Matches"})  # Liquipedia's default view: S, A and B tier
    time.sleep(31)
    allt = _parse({"text": ALL_TIERS_TICKER, "contentmodel": "wikitext", "title": "Main_Page"})

    tours = parse_tournaments(main)
    known_b_plus = parse_matches(default)
    extra = parse_matches(allt)

    key = lambda m: (m["ts"], m["teams"][0]["name"], m["teams"][1]["name"], m["tournament"])
    in_default = {key(m) for m in known_b_plus}
    matches = []
    for m, floor in [(x, 3) for x in known_b_plus] + [(x, None) for x in extra if key(x) not in in_default]:
        tier = tier_for(m["path"], tours) or floor
        if tier is None or tier < 1 or tier > 4:
            continue  # unknown, D-tier or misc: leave out
        m["tier"] = TIER_NAME[tier] if tier_for(m["path"], tours) else "B+"
        del m["path"]
        matches.append(m)
    matches.sort(key=lambda m: m["ts"])

    tournaments = [dict((k, v) for k, v in t.items() if k != "path") for t in tours if 1 <= t["tier"] <= 4]
    for t in tournaments:
        t["tier"] = TIER_NAME[t["tier"]]
    return {"matches": matches, "tournaments": tournaments,
            "source": "https://liquipedia.net/rocketleague/Main_Page"}
