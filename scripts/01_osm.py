"""Fetch OpenStreetMap features around Edenderry (bogs, water, roads, towns).

Data © OpenStreetMap contributors, ODbL. Tries several Overpass mirrors with backoff.
"""
import json, time, urllib.request, urllib.parse, pathlib

BBOX = (53.18, -7.33, 53.51, -6.77)  # south, west, north, east (~36 x 37 km around Edenderry)
OUT = pathlib.Path(__file__).resolve().parent.parent / "data/raw/osm.json"
MIRRORS = [
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
b = ",".join(map(str, BBOX))
QUERY = f"""[out:json][timeout:180];
(
  nwr["natural"="wetland"]({b});
  nwr["landuse"="peat_cutting"]({b});
  nwr["name"~"bog",i]["place"!~"."]["highway"!~"."]({b});
  way["waterway"~"^(river|canal)$"]({b});
  way["highway"~"^(motorway|trunk|primary|secondary)$"]({b});
  node["place"~"^(town|village)$"]({b});
  nwr["power"="plant"]({b});
);
out geom tags;"""

def fetch():
    data = urllib.parse.urlencode({"data": QUERY}).encode()
    wait = 5
    for attempt in range(8):
        url = MIRRORS[attempt % len(MIRRORS)]
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": "bogwatch-prototype/0.1"})
            raw = urllib.request.urlopen(req, timeout=200).read()
            js = json.loads(raw)
            print(f"ok from {url}: {len(js['elements'])} elements")
            return js
        except Exception as e:
            print(f"{url} failed ({str(e)[:80]}); retry in {wait}s")
            time.sleep(wait); wait = min(wait * 2, 60)
    raise SystemExit("all Overpass mirrors failed")

if __name__ == "__main__":
    js = fetch()
    OUT.write_text(json.dumps(js))
    from collections import Counter
    c = Counter()
    for e in js["elements"]:
        t = e.get("tags", {})
        k = t.get("wetland") or t.get("landuse") or t.get("waterway") or t.get("highway") or t.get("place") or t.get("power") or t.get("natural")
        c[k] += 1
    print(dict(c))
    names = sorted({e["tags"]["name"] for e in js["elements"] if "bog" in e.get("tags", {}).get("name", "").lower()})
    print("named bogs:", names)
