"""Wildlife records inside each bog, from GBIF (which carries the National Biodiversity Data Centre's Irish records).

For every bog outline: number of occurrence records since 2000, number of species, and which bog indicator species
have been recorded (curlew, red grouse, hen harrier, snipe, meadow pipit, skylark, merlin, large heath butterfly,
marsh fritillary, sundews, bog rosemary, cranberry, bog asphodel, white beak-sedge, hare's-tail cottongrass).
Notes: records show where people looked, not only what lives there; sensitive species (e.g. hen harrier) may be
blurred or withheld by the data providers.
Out: dashboard/data/wildlife.json
"""
import sys, json, pathlib, urllib.request, urllib.parse, time, datetime as dt
from shapely.geometry import shape, Polygon, MultiPolygon
from shapely.geometry.polygon import orient
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from status import step, log

ROOT = pathlib.Path(__file__).resolve().parent.parent
UA = {"User-Agent": "bogwatch-prototype/0.2"}
SPECIES = [
    ("Numenius arquata", "Curlew", "bird"), ("Lagopus lagopus", "Red grouse", "bird"),
    ("Circus cyaneus", "Hen harrier", "bird"), ("Gallinago gallinago", "Snipe", "bird"),
    ("Anthus pratensis", "Meadow pipit", "bird"), ("Alauda arvensis", "Skylark", "bird"),
    ("Falco columbarius", "Merlin", "bird"), ("Coenonympha tullia", "Large heath", "butterfly"),
    ("Euphydryas aurinia", "Marsh fritillary", "butterfly"), ("Drosera rotundifolia", "Round-leaved sundew", "plant"),
    ("Drosera anglica", "Great sundew", "plant"), ("Andromeda polifolia", "Bog rosemary", "plant"),
    ("Vaccinium oxycoccos", "Cranberry", "plant"), ("Narthecium ossifragum", "Bog asphodel", "plant"),
    ("Rhynchospora alba", "White beak-sedge", "plant"), ("Eriophorum vaginatum", "Hare's-tail cottongrass", "plant"),
]


def get(url):
    for i in range(4):
        try:
            return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90).read())
        except Exception as e:
            if i == 3:
                raise
            time.sleep(5 * (i + 1))


def wkt(geom):
    g = geom.buffer(0).simplify(0.0008, preserve_topology=True)
    if isinstance(g, MultiPolygon):
        g = max(g.geoms, key=lambda p: p.area) if len(g.geoms) > 8 else g
    polys = [g] if isinstance(g, Polygon) else list(g.geoms)
    polys = [orient(Polygon(p.exterior), sign=1.0) for p in polys]
    out = MultiPolygon(polys) if len(polys) > 1 else polys[0]
    return out.wkt


def main():
    step("wildlife", "running", "GBIF occurrence search")
    keys = {}
    for sci, common, grp in SPECIES:
        m = get("https://api.gbif.org/v1/species/match?name=" + urllib.parse.quote(sci))
        if m.get("usageKey"):
            keys[str(m.get("speciesKey", m["usageKey"]))] = (sci, common, grp)
    bogs = json.load(open(ROOT / "dashboard/data/bogs.geojson"))["features"]
    out = {"source": "GBIF.org occurrence search", "accessed": dt.date.today().isoformat(), "since": 2000, "bogs": {}}
    for n, f in enumerate(bogs):
        bid = f["properties"]["id"]
        q = urllib.parse.urlencode({"geometry": wkt(shape(f["geometry"])), "year": "2000,2026", "limit": 0,
                                    "hasGeospatialIssue": "false", "facet": "speciesKey", "facetLimit": 2000})
        js = get("https://api.gbif.org/v1/occurrence/search?" + q)
        fac = {c["name"]: c["count"] for fs in js.get("facets", []) for c in fs["counts"]}
        notable = [{"sci": keys[k][0], "name": keys[k][1], "group": keys[k][2], "records": fac[k]} for k in keys if k in fac]
        out["bogs"][bid] = {"records": js.get("count", 0), "species": len(fac),
                            "notable": sorted(notable, key=lambda x: -x["records"])}
        log(f"wildlife {bid}: {js.get('count', 0)} records, {len(fac)} species, {len(notable)} bog indicators")
        step("wildlife", "running", f"{n + 1} of {len(bogs)} bogs", pct=100 * (n + 1) / len(bogs))
        time.sleep(0.5)
    json.dump(out, open(ROOT / "dashboard/data/wildlife.json", "w"))
    tot = sum(b["records"] for b in out["bogs"].values())
    step("wildlife", "done", f"{tot:,} records across {len(bogs)} bogs")


if __name__ == "__main__":
    main()
