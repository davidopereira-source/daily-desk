"""League standings and rankings from ESPN's public JSON feeds (no key needed).

These feeds are unofficial and undocumented, so every league is fetched on its
own and skipped if it fails. Output per league:
  {"groups": [{"name", "cols": [...], "rows": [{"pos", "name", "vals", "zone"}]}],
   "source": "ESPN"}
"""
import json, urllib.request
from concurrent.futures import ThreadPoolExecutor

UA = "Mozilla/5.0 (compatible; DailyDesk/1.0; +https://github.com/davidopereira-source/daily-desk)"
STANDINGS = "https://site.api.espn.com/apis/v2/sports/%s/standings"
RANKINGS = "https://site.api.espn.com/apis/site/v2/sports/%s/rankings"

# league id on the page -> list of (format, espn path)
SOURCES = {
    "m-soccer.epl": [("soccer", "soccer/eng.1")],
    "m-soccer.laliga": [("soccer", "soccer/esp.1")],
    "m-soccer.seriea": [("soccer", "soccer/ita.1")],
    "m-soccer.bundesliga": [("soccer", "soccer/ger.1")],
    "m-soccer.ligue1": [("soccer", "soccer/fra.1")],
    "m-soccer.brasileirao": [("soccer", "soccer/bra.1")],
    "m-soccer.mls": [("soccer", "soccer/usa.1")],
    "m-soccer.ucl": [("soccer", "soccer/uefa.champions")],
    "m-soccer.uel": [("soccer", "soccer/uefa.europa"), ("soccer", "soccer/uefa.europa.conf")],
    "m-soccer.libertadores": [("soccer", "soccer/conmebol.libertadores"), ("soccer", "soccer/conmebol.sudamericana")],
    "m-football.nfl": [("nfl", "football/nfl")],
    "m-football.cfb": [("poll", "football/college-football")],
    "m-basketball.nba": [("nba", "basketball/nba")],
    "m-basketball.ncaam": [("poll", "basketball/mens-college-basketball")],
    "m-baseball.mlb": [("mlb", "baseball/mlb")],
    "m-hockey.nhl": [("nhl", "hockey/nhl")],
    "m-tennis.atp": [("tennis", "tennis/atp")],
    "m-motorsport.f1": [("racing", "racing/f1")],
    "m-motorsport.nascar": [("racing", "racing/nascar-premier")],
    "m-motorsport.indycar": [("racing", "racing/irl")],
    "w-soccer.nwsl": [("soccer", "soccer/usa.nwsl")],
    "w-soccer.wsl": [("soccer", "soccer/eng.w.1")],
    "w-soccer.ligaf": [("soccer", "soccer/esp.w.1")],
    "w-soccer.uwcl": [("soccer", "soccer/uefa.wchampions")],
    "w-basketball.wnba": [("nba", "basketball/wnba")],
    "w-basketball.ncaaw": [("poll", "basketball/womens-college-basketball")],
    "w-tennis.wta": [("tennis", "tennis/wta")],
    "w-hockey.pwhl": [("nhl", "hockey/pwhl")],
}

TEAM_COLS = {
    "soccer": [("P", "gamesPlayed"), ("W", "wins"), ("D", "ties"), ("L", "losses"), ("GD", "pointDifferential"), ("Pts", "points")],
    "nfl": [("W", "wins"), ("L", "losses"), ("T", "ties"), ("Pct", "winPercent"), ("PF", "pointsFor"), ("PA", "pointsAgainst"), ("Diff", "differential"), ("Strk", "streak")],
    "nba": [("W", "wins"), ("L", "losses"), ("Pct", "winPercent"), ("GB", "gamesBehind"), ("Strk", "streak")],
    "mlb": [("W", "wins"), ("L", "losses"), ("Pct", "winPercent"), ("GB", "gamesBehind"), ("Strk", "streak")],
    "nhl": [("GP", "gamesPlayed"), ("W", "wins"), ("L", "losses"), ("OTL", "otLosses|OTLosses|overtimeLosses"), ("Pts", "points"), ("Diff", "pointDifferential|differential")],
}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read())


def num(v):
    try:
        return float(str(v).replace("+", ""))
    except ValueError:
        return 0.0


def stat_map(entry):
    m = {}
    for s in entry.get("stats", []):
        if s.get("name"):
            m[s["name"]] = s.get("displayValue", s.get("value", ""))
    return m


def pick(m, keys):
    for k in keys.split("|"):
        if k in m and m[k] not in (None, ""):
            return str(m[k])
    return ""


def groups_of(node, out):
    st = node.get("standings") or {}
    if st.get("entries"):
        out.append((node.get("name") or st.get("name") or "Standings", st["entries"]))
    for c in node.get("children", []) or []:
        groups_of(c, out)
    return out


def team_table(data, fmt, label):
    cols = TEAM_COLS[fmt]
    groups = []
    for gname, entries in groups_of(data, []):
        rows = []
        for e in entries:
            m = stat_map(e)
            t = e.get("team") or {}
            note = e.get("note") or {}
            rows.append({
                "name": t.get("displayName") or t.get("name") or "",
                "abbr": t.get("abbreviation", ""),
                "vals": [pick(m, k) for _, k in cols],
                "_m": m,
                "zone": {"color": note.get("color", ""), "desc": note.get("description", "")} if note else None,
            })
        if fmt == "soccer":
            rows.sort(key=lambda r: num(r["_m"].get("rank", 999)) or 999)
        elif fmt == "nhl":
            rows.sort(key=lambda r: (-num(r["_m"].get("points", 0)), -num(r["_m"].get("wins", 0))))
        else:
            rows.sort(key=lambda r: num(r["_m"].get("playoffSeed", 99)) or 99)
        for i, r in enumerate(rows, 1):
            r["pos"] = i
            del r["_m"]
        name = gname if not label else ("%s: %s" % (label, gname) if gname not in label else label)
        groups.append({"name": name, "cols": [c for c, _ in cols], "rows": rows})
    return groups


def racing_table(data):
    groups = []
    for gname, entries in groups_of(data, []):
        rows = []
        for e in entries:
            m = stat_map(e)
            who = (e.get("athlete") or {}).get("displayName") or (e.get("team") or {}).get("displayName") or ""
            rows.append({"pos": int(num(m.get("rank", 0))) or len(rows) + 1, "name": who,
                         "vals": [pick(m, "championshipPts|points")], "zone": None})
        rows.sort(key=lambda r: r["pos"])
        groups.append({"name": gname, "cols": ["Pts"], "rows": rows})
    return groups


def rank_tables(data, fmt):
    groups = []
    for rk in data.get("rankings", []):
        name = rk.get("name", "Rankings")
        if fmt == "ufc-men" and ("Women" in name or "Champions" in name):
            continue
        if fmt == "ufc-women" and ("Women" not in name or "Champions" in name):
            continue
        rows = []
        for r in rk.get("ranks", [])[:(25 if fmt == "poll" else 50)]:
            who = r.get("athlete") or r.get("team") or {}
            nm = who.get("displayName") or " ".join(x for x in (who.get("location"), who.get("name")) if x) or who.get("nickname", "")
            if fmt == "tennis":
                vals = [("%d" % r["points"]) if isinstance(r.get("points"), (int, float)) else str(r.get("points", ""))]
            elif fmt == "poll":
                vals = [r.get("recordSummary", ""), str(r.get("points", "")).replace(".0", "")]
            else:
                vals = [r.get("recordSummary", "")]
            rows.append({"pos": r.get("current", len(rows) + 1), "name": nm, "vals": vals, "zone": None})
        cols = {"tennis": ["Pts"], "poll": ["Record", "Votes"]}.get(fmt, ["Record"])
        groups.append({"name": name, "cols": cols, "rows": rows})
        if fmt == "poll":
            break  # the first poll (AP Top 25) is enough
    return groups


def one(league_id):
    groups = []
    for fmt, path in SOURCES[league_id]:
        try:
            if fmt in TEAM_COLS:
                data = get(STANDINGS % path)
                label = data.get("name", "") if len(SOURCES[league_id]) > 1 else ""
                groups += team_table(data, fmt, label)
            elif fmt == "racing":
                groups += racing_table(get(STANDINGS % path))
            else:
                groups += rank_tables(get(RANKINGS % path), fmt)
        except Exception as e:
            print("  standings failed:", league_id, path, str(e)[:100])
    groups = [g for g in groups if g["rows"]]
    return league_id, ({"groups": groups, "source": "ESPN"} if groups else None)


def build():
    with ThreadPoolExecutor(6) as ex:
        res = dict(ex.map(one, SOURCES))
    return {k: v for k, v in res.items() if v}
