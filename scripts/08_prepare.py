"""Project map layers onto the satellite image grid (20 m pixels) as SVG paths for the dashboard.

Out: dashboard/data/mapgeo.json
"""
import sys, json, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import s2common as S
from shapely.geometry import shape
from pyproj import Transformer

ROOT = pathlib.Path(__file__).resolve().parent.parent
RES = 20
tr, W, H = S.grid(RES)
to_utm = Transformer.from_crs(4326, S.CRS, always_xy=True).transform


def px(lon, lat):
    x, y = to_utm(lon, lat)
    return round((x - S.X0) / RES, 1), round((S.Y1 - y) / RES, 1)


def ring(coords):
    pts = [px(*c[:2]) for c in coords]
    return "M" + "L".join(f"{x},{y}" for x, y in pts)


def path(g):
    t = g.geom_type
    if t == "Polygon":
        return "".join(ring(r.coords) + "Z" for r in [g.exterior, *g.interiors])
    if t == "MultiPolygon":
        return "".join(path(p) for p in g.geoms)
    if t == "LineString":
        return ring(g.coords)
    if t == "MultiLineString":
        return "".join(ring(l.coords) for l in g.geoms)
    return ""


bogs = json.load(open(ROOT / "dashboard/data/bogs.geojson"))["features"]
ctx = json.load(open(ROOT / "dashboard/data/context.geojson"))["features"]
out = {"w": W, "h": H, "res": RES, "bogs": [], "canal": [], "rivers": [], "roads": [], "places": [], "plants": []}
for f in bogs:
    p = dict(f["properties"]); g = shape(f["geometry"])
    p["d"] = path(g)
    p["cx"], p["cy"] = px(p["lon"], p["lat"])
    out["bogs"].append(p)
for f in ctx:
    k, pr, g = f["properties"]["k"], f["properties"], shape(f["geometry"])
    if k == "canal":
        out["canal"].append(path(g))
    elif k == "river":
        out["rivers"].append(path(g))
    elif k == "road":
        out["roads"].append({"d": path(g), "r": pr.get("rank")})
    elif k == "place":
        x, y = px(*f["geometry"]["coordinates"])
        if 0 <= x <= W and 0 <= y <= H:
            out["places"].append({"name": pr["name"], "x": x, "y": y, "town": pr.get("rank") == "town"})
    elif k == "plant":
        x, y = px(*f["geometry"]["coordinates"])
        out["plants"].append({"name": pr["name"], "x": x, "y": y})
live = json.load(open(ROOT / "dashboard/data/live.json"))
out["gauges"] = []
for sid, r in live.get("rivers", {}).items():
    x, y = px(r["lon"], r["lat"])
    out["gauges"].append({"id": sid, "name": r["name"], "x": x, "y": y})
out["edenderry"] = px(-7.05, 53.345)
json.dump(out, open(ROOT / "dashboard/data/mapgeo.json", "w"), separators=(",", ":"))
print(f"mapgeo: {len(out['bogs'])} bogs, {len(out['canal'])} canal, {len(out['rivers'])} river, {len(out['roads'])} road segments, "
      f"{len(out['places'])} places, {W}x{H}px, {(ROOT / 'dashboard/data/mapgeo.json').stat().st_size // 1024} KB")
