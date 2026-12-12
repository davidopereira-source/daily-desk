"""Today's games for the live ticker, from ESPN's public scoreboard feeds (no key needed).

Each game: {"lg", "state" (pre/in/post), "ts", "detail", "teams": [{"abbr", "name", "score", "win"}], "link"}.
The page can also refresh these feeds itself while it is open, so live scores move
between the site's 30-minute updates.
"""
import json, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

UA = "Mozilla/5.0 (compatible; DailyDesk/1.0; +https://github.com/davidopereira-source/daily-desk)"
URL = "https://site.api.espn.com/apis/site/v2/sports/%s/scoreboard"

# (short label shown in the ticker, ESPN path)
LEAGUES = [
    ("NFL", "football/nfl"), ("NBA", "basketball/nba"), ("NHL", "hockey/nhl"), ("MLB", "baseball/mlb"),
    ("EPL", "soccer/eng.1"), ("LaLiga", "soccer/esp.1"), ("Serie A", "soccer/ita.1"),
    ("Bundesliga", "soccer/ger.1"), ("Ligue 1", "soccer/fra.1"), ("Brasileirão", "soccer/bra.1"),
    ("UCL", "soccer/uefa.champions"), ("UEL", "soccer/uefa.europa"), ("Libertadores", "soccer/conmebol.libertadores"),
    ("MLS", "soccer/usa.1"), ("CFB", "football/college-football"), ("NCAAM", "basketball/mens-college-basketball"),
    ("WNBA", "basketball/wnba"), ("NCAAW", "basketball/womens-college-basketball"), ("NWSL", "soccer/usa.nwsl"),
    ("WSL", "soccer/eng.w.1"), ("UWCL", "soccer/uefa.wchampions"), ("PWHL", "hockey/pwhl"),
]
PER_LEAGUE = 12
COLLEGE = {"CFB", "NCAAM", "NCAAW"}  # dozens of games a day: keep ranked teams' games only


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Origin": "https://davidopereira-source.github.io"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read()), r.headers.get("Access-Control-Allow-Origin", "")


def ts_of(s):
    try:
        return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
    except Exception:
        return 0


def games_of(label, data):
    out = []
    for ev in data.get("events", []):
        comp = (ev.get("competitions") or [{}])[0]
        st = (ev.get("status") or comp.get("status") or {}).get("type", {})
        teams = []
        ranked = False
        for c in sorted(comp.get("competitors", []), key=lambda c: c.get("homeAway") != "away"):
            t = c.get("team") or {}
            rank = (c.get("curatedRank") or {}).get("current", 99)
            ranked = ranked or (isinstance(rank, int) and rank <= 25)
            teams.append({"abbr": t.get("abbreviation") or t.get("shortDisplayName", ""),
                          "name": t.get("shortDisplayName") or t.get("displayName", ""),
                          "score": c.get("score", "") if st.get("state") != "pre" else "",
                          "win": bool(c.get("winner")),
                          "rank": rank if isinstance(rank, int) and rank <= 25 else None})
        if len(teams) != 2 or (label in COLLEGE and not ranked):
            continue
        link = next((l.get("href") for l in ev.get("links", []) if "summary" in (l.get("rel") or []) or "gamecast" in (l.get("rel") or [])), "")
        link = link or next((l.get("href") for l in ev.get("links", []) if l.get("href", "").startswith("https://")), "")
        out.append({"lg": label, "id": ev.get("id"), "state": st.get("state", "pre"), "ts": ts_of(ev.get("date", "")),
                    "detail": st.get("shortDetail", ""), "teams": teams,
                    "link": link if link.startswith("https://") else ""})
    return out


def build():
    def one(lp):
        label, path = lp
        try:
            data, cors = get(URL % path)
            return label, path, games_of(label, data), cors
        except Exception as e:
            print("  ticker failed:", label, str(e)[:100])
            return label, path, [], ""
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(one, LEAGUES))
    now = time.time()
    games = []
    for label, path, gs, _ in res:
        # Live first, then the next kick-offs, then the latest finals (last 18 hours).
        gs = [g for g in gs if (g["state"] != "post" or now - g["ts"] < 18 * 3600)
              and (g["state"] != "pre" or g["ts"] - now < 36 * 3600)]  # nothing days away
        gs.sort(key=lambda g: ({"in": 0, "pre": 1, "post": 2}.get(g["state"], 3), g["ts"] if g["state"] != "post" else -g["ts"]))
        games += gs[:PER_LEAGUE]
    cors = any(c in ("*", "https://davidopereira-source.github.io") for _, _, _, c in res)
    print("ticker: %d games (%d live), browser refresh %s" % (
        len(games), sum(1 for g in games if g["state"] == "in"), "on" if cors else "off"))
    return {"games": games, "leagues": [{"lg": l, "path": p} for l, p in LEAGUES], "live_refresh": cors,
            "updated": int(now)}
