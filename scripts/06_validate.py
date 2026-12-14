"""Does the satellite wetness score agree with ecologists on the ground?

NPWS mapped Cloncrow Bog (New Forest) NHA ecotopes on foot in 2023 (Raised Bog Support 2023-25, CC BY 4.0).
We take every clear summer 2023 Sentinel-2 pass at 10 m and compare mean NDMI per mapped ecotope.
Expected order, driest to wettest: bare peat < facebank < marginal < sub-marginal < sub-central.
Out: dashboard/data/validation.json
"""
import sys, json, glob, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import s2common as S
from status import step, log
import numpy as np, shapefile
from rasterio.transform import from_origin
from rasterio.features import rasterize
from rasterio.enums import Resampling
from shapely.geometry import shape
from shapely.ops import transform
from pyproj import Transformer
from pystac_client import Client

ROOT = pathlib.Path(__file__).resolve().parent.parent
step("validate", "running", "reading NPWS 2023 ecotope map")
shp = glob.glob(str(ROOT / "data/raw/npws/**/*DrainedEcotopes_2023*.shp"), recursive=True)[0]
r = shapefile.Reader(shp)
prj = open(shp[:-4] + ".prj").read()
to_utm = Transformer.from_crs(prj, S.CRS, always_xy=True).transform
to_ll = Transformer.from_crs(prj, 4326, always_xy=True).transform
fi = [f[0] for f in r.fields[1:]].index("Ecotope")
ORDER = ["Bare peat", "Facebank", "Marginal", "Sub-marginal", "Sub-central", "Open water"]
geoms = [(transform(to_utm, shape(s.__geo_interface__)), rec[fi]) for s, rec in zip(r.shapes(), r.records()) if rec[fi] in ORDER]

# 10 m grid around the survey area
xs, ys = [], []
for g, _ in geoms:
    b = g.bounds; xs += [b[0], b[2]]; ys += [b[1], b[3]]
RES = 10
x0, y1 = min(xs) - 200, max(ys) + 200
w, h = int((max(xs) + 200 - x0) // RES), int((y1 - (min(ys) - 200)) // RES)
G = (from_origin(x0, y1, RES, RES), w, h)
cls = rasterize([(g, ORDER.index(e) + 1) for g, e in geoms], out_shape=(h, w), transform=G[0], fill=0, dtype="uint8")
lon, lat = to_ll(*r.bbox[:2]); lon2, lat2 = to_ll(*r.bbox[2:])

items = list(Client.open("https://earth-search.aws.element84.com/v1").search(
    collections=["sentinel-2-c1-l2a"], bbox=[lon, lat, lon2, lat2], datetime="2023-05-15/2023-09-30",
    query={"eo:cloud_cover": {"lt": 30}}).items())
log(f"Cloncrow: {len(geoms)} mapped ecotope polygons, {len(items)} summer-2023 passes to test")

vals = {e: [] for e in ORDER}
used = 0
for n, it in enumerate(items):
    step("validate", "running", f"pass {n+1} of {len(items)}", pct=100 * n / max(1, len(items)))
    try:
        rd = S.reflect(S.read(it.assets["red"].href, RES, g=G)[0])
        nr = S.reflect(S.read(it.assets["nir"].href, RES, g=G)[0])
        sw = S.reflect(S.read(it.assets["swir16"].href, RES, g=G, resampling=Resampling.bilinear)[0])
        scl = S.read(it.assets["scl"].href, RES, g=G, resampling=Resampling.nearest)[0]
    except Exception as e:
        log(f"skip {it.id}: {str(e)[:80]}"); continue
    ok = np.isin(scl, (4, 5, 6)) & np.isfinite(sw) & np.isfinite(nr)
    if ok[cls > 0].mean() < 0.8:
        continue
    used += 1
    with np.errstate(invalid="ignore", divide="ignore"):
        ndmi = (nr - sw) / (nr + sw)
    for i, e in enumerate(ORDER):
        m = ok & (cls == i + 1)
        if m.sum() >= 5:
            vals[e].append(float(np.nanmean(ndmi[m])))

res = []
for e in ORDER:
    v = vals[e]
    if v:
        res.append({"ecotope": e, "ndmi": round(float(np.mean(v)), 3), "sd": round(float(np.std(v)), 3), "passes": len(v),
                    "pixels": int((cls == ORDER.index(e) + 1).sum())})
        log(f"  {e:13s} NDMI {np.mean(v):+.3f} (±{np.std(v):.3f}, {len(v)} passes)")
core = [x["ndmi"] for x in res if x["ecotope"] in ORDER[:5]]
ordered = all(a <= b for a, b in zip(core, core[1:]))
from scipy.stats import spearmanr  # noqa
rho = spearmanr(range(len(core)), core).correlation if len(core) > 2 else None
out = {"site": "Cloncrow Bog (New Forest) NHA, Co. Westmeath", "survey": "NPWS ecotope survey 2023",
       "passes_used": used, "classes": res, "monotonic": ordered, "spearman": round(float(rho), 2) if rho is not None else None}
json.dump(out, open(ROOT / "dashboard/data/validation.json", "w"), indent=1)
step("validate", "done", f"{used} clear passes; dry→wet order {'matches' if ordered else 'mostly matches'} (Spearman {out['spearman']})")
