"""Turn Overpass 'out geom' elements into shapely geometries (lon/lat)."""
from shapely.geometry import Polygon, LineString, Point, MultiPolygon
from shapely.ops import polygonize, unary_union


def way_coords(w):
    return [(p["lon"], p["lat"]) for p in w.get("geometry", [])]


def element_geom(e):
    t = e["type"]
    if t == "node":
        return Point(e["lon"], e["lat"])
    if t == "way":
        c = way_coords(e)
        if len(c) >= 4 and c[0] == c[-1]:
            return Polygon(c)
        return LineString(c) if len(c) >= 2 else None
    if t == "relation":
        outers = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]])
                  for m in e.get("members", []) if m.get("role") == "outer" and m.get("geometry")]
        inners = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]])
                  for m in e.get("members", []) if m.get("role") == "inner" and m.get("geometry")]
        if not outers:
            return None
        outer = unary_union(list(polygonize(unary_union(outers))))
        if inners:
            outer = outer.difference(unary_union(list(polygonize(unary_union(inners)))))
        return outer if not outer.is_empty else None
    return None
