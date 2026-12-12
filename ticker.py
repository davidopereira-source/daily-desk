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

# (short label shown in the ticker, ESPN path, the site's league id so each page shows only its own games)
LEAGUES = [
    ("NFL", "football/nfl", "m-football.nfl"), ("NBA", "basketball/nba", "m-basketball.nba"),
    ("NHL", "hockey/nhl", "m-hockey.nhl"), ("MLB", "baseball/mlb", "m-baseball.mlb"),
    ("EPL", "soccer/eng.1", "m-soccer.epl"), ("LaLiga", "soccer/esp.1", "m-soccer.laliga"),
    ("Serie A", "soccer/ita.1", "m-soccer.seriea"), ("Bundesliga", "soccer/ger.1", "m-soccer.bundesliga"),
    ("Ligue 1", "soccer/fra.1", "m-soccer.ligue1"), ("Brasileirão", "soccer/bra.1", "m-soccer.brasileirao"),
    ("Copa do Brasil", "soccer/bra.copa_do_brazil", "m-soccer.copadobrasil"),
    ("UCL", "soccer/uefa.champions", "m-soccer.ucl"), ("UEL", "soccer/uefa.europa", "m-soccer.uel"),
    ("UECL", "soccer/uefa.europa.conf", "m-soccer.uel"),
    ("Libertadores", "soccer/conmebol.libertadores", "m-soccer.libertadores"),
    ("Sudamericana", "soccer/conmebol.sudamericana", "m-soccer.libertadores"),
    ("FA Cup", "soccer/eng.fa", "m-soccer.cups"), ("Copa del Rey", "soccer/esp.copa_del_rey", "m-soccer.cups"),
    ("MLS", "soccer/usa.1", "m-soccer.mls"), ("CFB", "football/college-football", "m-football.cfb"),
    ("NCAAM", "basketball/mens-college-basketball", "m-basketball.ncaam"),
    ("NCAA Hockey", "hockey/mens-college-hockey", "m-hockey.college"),
    ("WNBA", "basketball/wnba", "w-basketball.wnba"), ("NCAAW", "basketball/womens-college-basketball", "w-basketball.ncaaw"),
    ("NWSL", "soccer/usa.nwsl", "w-soccer.nwsl"), ("WSL", "soccer/eng.w.1", "w-soccer.wsl"),
    ("Liga F", "soccer/esp.w.1", "w-soccer.ligaf"), ("UWCL", "soccer/uefa.wchampions", "w-soccer.uwcl"),
    ("PWHL", "hockey/pwhl", "w-hockey.pwhl"), ("NCAA Volleyball", "volleyball/womens-college-volleyball", "w-volleyball.ncaa"),
]
PER_LEAGUE = 12
COLLEGE = {"CFB", "NCAAM", "NCAAW", "NCAA Hockey"}  # dozens of games a day: keep ranked teams' games only


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Origin": "https://davidopereira-source.github.io"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read()), r.headers.get("Access-Control-Allow-Origin", "")


def ts_of(s):
    try:
        return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
    except Exception:
        return 0


def games_of(label, data, dd=""):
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
        out.append({"lg": label, "dd": dd, "id": ev.get("id"), "state": st.get("state", "pre"), "ts": ts_of(ev.get("date", "")),
                    "detail": st.get("shortDetail", ""), "teams": teams,
                    "link": link if link.startswith("https://") else ""})
    return out


def build():
    def one(lp):
        label, path, dd = lp
        try:
            data, cors = get(URL % path)
            return label, path, games_of(label, data, dd), cors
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
    return {"games": games, "leagues": [{"lg": l, "path": p} for l, p, _ in LEAGUES], "live_refresh": cors,
            "updated": int(now)}
