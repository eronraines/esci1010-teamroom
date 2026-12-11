#!/usr/bin/env python3
"""MLGW power outages near the students' stations, for the tea room's Record button.

Run every hour after wx_feed.py. Reads the public list of current outages that MLGW's own outage map
loads (https://outagemap.mlgw.org/geojson.php, the map at https://outagemap.mlgw.org/OutageSummary.php):
one point per outage with its start time, customers out, impact and estimated repair time. Writes
wx/outages.json:
  {"updated": ISO, "source": url, "now": [outages in the list at this run],
   "log": [every outage seen in the last 15 days: id, lat, lon, start, first_seen, last_seen, impact, cust_max, est]}
The page compares the outages with the student's station when the station has sent nothing, so the
student is told about a nearby power cut and the record is logged as a station outage.
MLGW serves Memphis and Shelby County; places outside its area (for example Olive Branch, MS) are not in it.
Standard library only.
"""
import json, os, sys, urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

URL = "https://outagemap.mlgw.org/geojson.php"
UA = "esci1010-teamroom-feed (github.com/eronraines/esci1010-teamroom)"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "wx", "outages.json")
KEEP_DAYS = 15
CT = ZoneInfo("America/Chicago")

def when(s):
    """MLGW times are Central, e.g. '12/11/2026 01:51:46 PM'; return ISO UTC or None."""
    s = (s or "").strip()
    if not s: return None
    for f in ("%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %I:%M %p"):
        try: return datetime.strptime(s, f).replace(tzinfo=CT).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError: pass
    return None

def parse(gj):
    out = []
    for f in gj.get("features", []):
        p, g = f.get("properties") or {}, (f.get("geometry") or {}).get("coordinates") or [None, None]
        if p.get("OUTAGE_NO") is None or g[0] is None: continue
        out.append({"id": p["OUTAGE_NO"], "lat": round(float(g[1]), 5), "lon": round(float(g[0]), 5),
                    "start": when(p.get("TIME_STAMP")), "impact": (p.get("IMPACT") or "").strip(),
                    "cust": p.get("CUR_CUST_AFF"), "status": (p.get("STATUS") or "").strip(), "est": when(p.get("EST_REPAIR_TIME"))})
    return out

def main(src=None):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        if src: gj = json.load(open(src))
        else:
            req = urllib.request.Request(URL, headers={"User-Agent": UA, "Accept": "application/json"})
            gj = json.loads(urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace"))
        cur = parse(gj)
    except Exception as e:
        print("MLGW outages not read:", e); return 0
    try: old = json.load(open(OUT))
    except Exception: old = {}
    log = {str(o["id"]): o for o in old.get("log", [])}
    for o in cur:
        k = str(o["id"]); L = log.get(k)
        if L is None: L = log[k] = {"id": o["id"], "lat": o["lat"], "lon": o["lon"], "start": o["start"], "first_seen": now, "cust_max": 0}
        L.update({"last_seen": now, "impact": o["impact"], "est": o["est"]})
        L["cust_max"] = max(L.get("cust_max") or 0, o["cust"] or 0)
    cut = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    keep = sorted((L for L in log.values() if (L.get("last_seen") or "") >= cut), key=lambda L: L.get("start") or L["first_seen"])
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"updated": now, "source": URL, "now": cur, "log": keep}, open(OUT, "w"), separators=(",", ":"))
    print("MLGW outages: %d now, %d in the last %d days" % (len(cur), len(keep), KEEP_DAYS))
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else None))
