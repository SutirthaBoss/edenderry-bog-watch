"""Build bog study areas + map context layers from OpenStreetMap.

Out: data/processed/bogs.geojson, dashboard/data/bogs.geojson (simplified), dashboard/data/context.geojson
"""
import json, math, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from osm_geom import element_geom
from status import step, log
from shapely.geometry import mapping, Point, shape
from shapely.ops import unary_union, transform
from pyproj import Transformer

ROOT = pathlib.Path(__file__).resolve().parent.parent
(ROOT / "data/processed").mkdir(parents=True, exist_ok=True)
(ROOT / "dashboard/data").mkdir(parents=True, exist_ok=True)
TOWN = (-7.05, 53.345)  # Edenderry
MIN_HA = 80
to_itm = Transformer.from_crs(4326, 2157, always_xy=True).transform

step("osm", "done", "1,604 features from OpenStreetMap (© OSM contributors, ODbL)")
step("bogs", "running")
els = json.load(open(ROOT / "data/raw/osm.json"))["elements"]

def km(lon, lat):
    return math.hypot((lat - TOWN[1]) * 111.2, (lon - TOWN[0]) * 111.2 * math.cos(math.radians(53.3)))

places, bogpolys, named, ctx = [], [], [], []
for e in els:
    t = e.get("tags", {})
    if e["type"] == "node" and t.get("place") in ("town", "village") and t.get("name"):
        places.append((t["name"], e["lon"], e["lat"], t["place"]))
        ctx.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [e["lon"], e["lat"]]},
                    "properties": {"k": "place", "name": t["name"], "rank": t["place"]}})
        continue
    g = element_geom(e)
    if g is None:
        continue
    is_bog = t.get("natural") == "wetland" and t.get("wetland") in ("bog", "raised_bog", "fen", None) or t.get("landuse") == "peat_cutting"
    if g.geom_type in ("Polygon", "MultiPolygon"):
        if is_bog:
            bogpolys.append((g, t))
        elif "bog" in t.get("name", "").lower():
            named.append((g, t["name"]))
        if t.get("power") == "plant":
            c = g.centroid
            ctx.append({"type": "Feature", "geometry": mapping(c), "properties": {"k": "plant", "name": t.get("name", "Power plant")}})
    elif g.geom_type == "LineString":
        k = "canal" if t.get("waterway") == "canal" else "river" if t.get("waterway") == "river" else ("road" if t.get("highway") else None)
        if k:
            gs = g.simplify(0.0004)
            ctx.append({"type": "Feature", "geometry": mapping(gs),
                        "properties": {"k": k, "name": t.get("name", ""), "rank": t.get("highway", "")}})

# dissolve touching/overlapping bog polygons into study areas
merged = unary_union([g.buffer(0) for g, _ in bogpolys])
parts = list(getattr(merged, "geoms", [merged]))
log(f"{len(bogpolys)} OSM bog polygons dissolved into {len(parts)} areas")

feats = []
for p in parts:
    ha = transform(to_itm, p).area / 1e4
    if ha < MIN_HA:
        continue
    # name: OSM bog names that overlap this area, biggest overlap first
    hits = []
    for g, t in bogpolys:
        if t.get("name") and g.intersects(p):
            hits.append((g.intersection(p).area, t["name"]))
    for g, n in named:
        if g.intersects(p):
            hits.append((g.intersection(p).area, n))
    hits.sort(reverse=True)
    names = []
    for _, n in hits:
        n = n.replace(" Special Area of Conservation", "").replace(" Nature Reserve (North)", "").replace(" Nature Reserve (South)", "")
        if n not in names:
            names.append(n)
    c = p.representative_point()
    near = min(places, key=lambda pl: (pl[1] - c.x) ** 2 + (pl[2] - c.y) ** 2)
    label = names[0] if names else f"Bog near {near[0]}"
    feats.append({"type": "Feature", "geometry": mapping(p), "properties": {
        "name": label, "osm_named": bool(names), "also": names[1:3], "near": near[0],
        "area_ha": round(ha), "km": round(km(c.x, c.y), 1), "lon": round(c.x, 4), "lat": round(c.y, 4)}})

feats.sort(key=lambda f: f["properties"]["km"])
seen = {}
for i, f in enumerate(feats):
    pr = f["properties"]
    pr["id"] = f"b{i+1:02d}"
    n = pr["name"]
    seen[n] = seen.get(n, 0) + 1
    if seen[n] > 1:
        pr["name"] = f"{n} ({seen[n]})"

json.dump({"type": "FeatureCollection", "features": feats}, open(ROOT / "data/processed/bogs.geojson", "w"))
simp = [{**f, "geometry": mapping(shape(f["geometry"]).simplify(0.00025, preserve_topology=True))} for f in feats]
json.dump({"type": "FeatureCollection", "features": simp}, open(ROOT / "dashboard/data/bogs.geojson", "w"), separators=(",", ":"))
json.dump({"type": "FeatureCollection", "features": ctx}, open(ROOT / "dashboard/data/context.geojson", "w"), separators=(",", ":"))

tot = sum(f["properties"]["area_ha"] for f in feats)
log(f"{len(feats)} bog study areas ≥{MIN_HA} ha, {tot:,} ha in total")
for f in feats[:12]:
    p = f["properties"]
    log(f"  {p['id']} {p['name']}: {p['area_ha']} ha, {p['km']} km from Edenderry")
step("bogs", "done", f"{len(feats)} bogs, {tot:,} ha")
