#!/usr/bin/env python3
"""Station readings feed for the tea room's Record button.

Run every hour (GitHub Actions, .github/workflows/wx-feed.yml). For each station in STATIONS it
reads the newest observations from an open source, keeps one reading per hour for the last
15 days, and writes wx/<id>.json in the format the page reads (CFG.WX_URL + id + ".json"):
  {"updated": ISO, "station": id, "name": ..., "source": ..., "readings": [
     {"t","temp","dew","rh","wdir","wdeg","wspd","gust","pres","pr","pr1"} ...]}
temp/dew F, rh %, wspd/gust mph, pres inHg (string, 2 decimals),
pr1 = rain in the hour before (in), pr = rain in the 3 hours before (in), null = not measured.

Sources (no keys, no sign-up):
  cwop: Citizen Weather Observer Program backyard stations, from findU (wx.cgi, last 24 h)
  nws:  official airport stations, from api.weather.gov
  en:   the University of Memphis Earth Sciences station (Earth Networks), from its public
        Online Weather Center page's data address; current reading only, so one per run
Standard library only.
"""
import json, math, os, re, sys, urllib.request
from datetime import datetime, timedelta, timezone

UA = "esci1010-teamroom-feed (github.com/eronraines/esci1010-teamroom)"
KEEP_DAYS = 15
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "wx")

# id = what the page stores as S.station; call = the id at the source
STATIONS = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "wx_stations.json")))

COMP = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
def compass(deg):
    return "" if deg is None else COMP[round((deg % 360) / 45) % 8]

def dewpoint_f(tf, rh):
    if tf is None or not rh: return None
    tc = (tf - 32) / 1.8
    g = math.log(rh / 100.0) + 17.62 * tc / (243.12 + tc)
    return round((243.12 * g / (17.62 - g)) * 1.8 + 32)

def get(url, accept="*/*"):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", "replace")

def num(s):
    s = (s or "").strip()
    try: return float(s)
    except ValueError: return None

# ---------- sources: each returns a list of observations {t(datetime UTC), temp, rh, wdeg, wspd, gust, pmb, r1} ----------
def parse_findu(html):
    out = []
    for row in re.findall(r"<tr>(.*?)</tr>", html, re.S):
        c = [re.sub(r"<[^>]+>", "", x).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(c) < 10 or not re.fullmatch(r"\d{14}", c[0]): continue
        t = datetime.strptime(c[0], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        out.append({"t": t, "temp": num(c[1]), "wdeg": num(c[2]), "wspd": num(c[3]), "gust": num(c[4]),
                    "r1": num(c[5]), "rh": num(c[8]), "pmb": num(c[9])})
    return out

def from_cwop(call):
    return parse_findu(get("http://www.findu.com/cgi-bin/wx.cgi?call=" + call))

def parse_nws(j, gauge=False):
    v = lambda o: None if not o or o.get("value") is None else o["value"]
    out = []
    for f in j.get("features", []):
        p = f["properties"]; tc = v(p.get("temperature"))
        if tc is None: continue
        pa = v(p.get("seaLevelPressure")) or v(p.get("barometricPressure"))
        mm = v(p.get("precipitationLastHour")); ws = v(p.get("windSpeed")); wg = v(p.get("windGust"))
        out.append({"t": datetime.fromisoformat(p["timestamp"]).astimezone(timezone.utc), "temp": tc * 9 / 5 + 32,
                    "rh": v(p.get("relativeHumidity")), "dew": None if v(p.get("dewpoint")) is None else v(p.get("dewpoint")) * 9 / 5 + 32,
                    "wdeg": v(p.get("windDirection")), "wspd": None if ws is None else ws * 0.621371,
                    "gust": None if wg is None else wg * 0.621371, "pmb": None if pa is None else pa / 100.0,
                    # ASOS (gauge=True): the hourly report (:5x) carries the hour's rain, and no rain group means none fell.
                    # AWOS without a rain gauge: rain stays null ("not measured"), never 0.
                    "r1": (mm / 25.4 if mm is not None else (0.0 if gauge and p["timestamp"][14:16] >= "50" else None))})
    return out

def from_en(call):
    u = ("https://owc.enterprise.earthnetworks.com/Data/GetData.ashx?dt=o&pi=3&si=%s&units=english&verbose=false" % call)
    o = json.loads(get(u, "application/json"))["o"]
    t = datetime.strptime(o["otus"], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    return [{"t": t, "temp": o.get("t"), "dew": o.get("dp"), "rh": o.get("h"), "wdeg": o.get("wd"), "wspd": o.get("ws"),
             "gust": o.get("wgh"), "pmb": None if o.get("psl") is None else o["psl"] * 33.86389, "r1": None,
             "rday": o.get("rd"), "local": o.get("otls", "")[:10]}]

def from_nws(call, since, gauge=False):
    u = "https://api.weather.gov/stations/%s/observations?start=%s" % (call, since.strftime("%Y-%m-%dT%H:%M:%SZ"))
    return parse_nws(json.loads(get(u, "application/geo+json")), gauge)

# ---------- one reading per hour ----------
def sane(o):
    if o["temp"] is None or not (-30 <= o["temp"] <= 120): return False
    if o.get("pmb") is not None and not (950 <= o["pmb"] <= 1060): o["pmb"] = None
    if o.get("rh") is not None and not (1 <= o["rh"] <= 100): o["rh"] = None
    return True

def reading(o, at):
    dew = o.get("dew")
    if dew is None: dew = dewpoint_f(o["temp"], o.get("rh"))
    w = o.get("wspd"); calm = w is not None and round(w) == 0
    return {"t": at.strftime("%Y-%m-%dT%H:%M:%SZ"), "temp": round(o["temp"]), "dew": None if dew is None else round(dew),
            "rh": None if o.get("rh") is None else round(o["rh"]),
            "wdir": "Calm" if calm else compass(o.get("wdeg")), "wdeg": None if calm or o.get("wdeg") is None else round(o["wdeg"]),
            "wspd": None if w is None else round(w), "gust": None if o.get("gust") in (None, 0) else round(o["gust"]),
            "pres": None if o.get("pmb") is None else "%.2f" % (o["pmb"] / 33.86389),
            "pr1": None if o.get("r1") is None else round(o["r1"], 2),
            **({"rday": o["rday"], "local": o["local"]} if o.get("rday") is not None else {})}

def hourly(obs, window_min=20):
    """Pick, for each top of the hour, the observation nearest to it within window_min minutes."""
    best = {}
    for o in obs:
        if not sane(o): continue
        h = (o["t"] + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
        d = abs((o["t"] - h).total_seconds())
        if d <= window_min * 60 and (h not in best or d < best[h][0]): best[h] = (d, o)
    # rain for the hour: for an hourly NWS report use that report; for CWOP the 1-hour total nearest the hour
    return {h: reading(o, h) for h, (d, o) in best.items()}

def add_3h_rain(rows):
    by = {r["t"]: r for r in rows}
    for r in rows:
        t = datetime.strptime(r["t"], "%Y-%m-%dT%H:%M:%SZ")
        parts = [by.get((t - timedelta(hours=k)).strftime("%Y-%m-%dT%H:%M:%SZ"), {}).get("pr1") for k in range(3)]
        known = [p for p in parts if p is not None]
        r["pr"] = round(sum(known), 2) if len(known) == 3 else (None if not known else round(sum(known), 2))
    return rows

def update(st, now, fetch):
    path = os.path.join(OUT, st["id"] + ".json")
    old = json.load(open(path)) if os.path.exists(path) else {"readings": []}
    keep = {r["t"]: r for r in old.get("readings", []) if not r.get("latest")}
    since = now - timedelta(hours=30)
    obs = fetch(st, since)
    if not obs: raise RuntimeError("no observations")
    for t, r in hourly(obs, st.get("window", 20)).items():
        if t <= now: keep[r["t"]] = r
    if st["src"] == "en":   # rain in the hour = change in today's total since the previous hour
        prev = None
        for k in sorted(keep):
            r = keep[k]
            if r.get("rday") is not None and r.get("pr1") is None:
                if prev and prev.get("rday") is not None and prev.get("local") == r.get("local") and k[:13] == (datetime.strptime(prev["t"], "%Y-%m-%dT%H:%M:%SZ") + timedelta(hours=1)).strftime("%Y-%m-%dT%H"):
                    r["pr1"] = round(max(0.0, r["rday"] - prev["rday"]), 2)
            prev = r
    cut = (now - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = add_3h_rain(sorted((r for k, r in keep.items() if k >= cut), key=lambda r: r["t"]))
    newest = max((o for o in obs if sane(o)), key=lambda o: o["t"])
    out = {"updated": newest["t"].strftime("%Y-%m-%dT%H:%M:%SZ"), "station": st["id"], "name": st["name"],
           "source": st["src"], "call": st["call"], "readings": rows}
    if rows and newest["t"].strftime("%Y-%m-%dT%H:%M:%SZ") > rows[-1]["t"]:   # the newest report, for "now" on Today
        lr = reading(newest, newest["t"]); lr["latest"] = True; lr["pr"] = None; out["readings"] = rows + [lr]
    os.makedirs(OUT, exist_ok=True)
    tmp = path + ".tmp"; json.dump(out, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, path)
    return len(rows), out["updated"]

def fetch_live(st, since):
    if st["src"] == "en": return from_en(st["call"])
    return from_cwop(st["call"]) if st["src"] == "cwop" else from_nws(st["call"], since, st.get("rain_gauge", False))

def main():
    now = datetime.now(timezone.utc); bad = 0
    for st in STATIONS:
        try:
            n, up = update(st, now, fetch_live); print("%-10s %-11s %4d hourly readings, newest %s" % (st["id"], st["call"], n, up))
        except Exception as e:
            bad += 1; print("%-10s %-11s FAILED: %s" % (st["id"], st["call"], e), file=sys.stderr)
    json.dump({"updated": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "stations": STATIONS}, open(os.path.join(OUT, "stations.json"), "w"), indent=1)
    sys.exit(1 if bad == len(STATIONS) else 0)

if __name__ == "__main__":
    main()
