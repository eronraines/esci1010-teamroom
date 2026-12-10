"""Record what each CWOP backyard station says about itself (equipment / software code),
from its latest raw APRS weather packets on findU. Writes wx/meta.json. Used for station error bars."""
import json, re, html, urllib.request
from datetime import datetime, timezone

UA = "esci1010-teamroom wx_meta"
WX = re.compile(r"[_@!=/].*?g(\d{3}|\.\.\.)t(-?\d{2,3}|\.\.\.)(.*)$")

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", "replace")

def tail(pkt):
    # text after the last numeric weather field (r p P h b L l s #) = software/equipment code
    body = pkt.split(":", 1)[1] if ":" in pkt else pkt
    m = re.search(r"((?:[cgtrpPhbLlsS#]-?\d{2,5}|[cgtrpPhbLlsS#]\.{2,5})+)(.*)$", body)
    return (m.group(2) if m else "").strip()

def main():
    st = [s for s in json.load(open("tools/wx_stations.json")) if s.get("src") == "cwop"]
    out = {"made": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "stations": {}}
    for s in st:
        rec = {"name": s.get("name"), "packets": [], "codes": []}
        try:
            page = html.unescape(re.sub(r"<[^>]+>", "\n", get("http://www.findu.com/cgi-bin/rawwx.cgi?call=" + s["call"])))
            pk = [l.strip() for l in page.splitlines() if (s["call"] + ">") in l]
            if not pk: rec["sample"] = re.sub(r"\s+", " ", page)[:400]
            pk = [l[l.index(s["call"] + ">"):] for l in pk]
            rec["packets"] = pk[-3:]
            rec["codes"] = sorted({tail(p) for p in pk if tail(p)})
        except Exception as e:
            rec["error"] = str(e)[:200]
        out["stations"][s["id"]] = rec
    json.dump(out, open("wx/meta.json", "w"), indent=1)

if __name__ == "__main__":
    main()
