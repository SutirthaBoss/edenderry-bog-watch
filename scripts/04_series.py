"""Per-bog time series from every usable Sentinel-2 pass, 2018-2026, plus yearly summer wetness maps.

For each pass and bog (cloud-masked with the L2A scene classification):
  ndvi  greenness   (B08-B04)/(B08+B04)
  ndmi  wetness     (B08-B11)/(B08+B11)
  water share of clear pixels classed open water
  bare  share of clear pixels classed bare soil (exposed peat)
Out: data/processed/series.csv, dashboard/data/series.json, dashboard/img/wet_YYYY.png, dashboard/img/wet_change.png
"""
import sys, json, csv, pathlib, threading
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import s2common as S
from status import step, log, image
import numpy as np
from PIL import Image
from rasterio.enums import Resampling
from rasterio.features import rasterize
from shapely.geometry import shape
from shapely.ops import transform
from pyproj import Transformer
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = pathlib.Path(__file__).resolve().parent.parent
RES = 40
MIN_VALID = 0.5
step("series", "running", "searching archive")

bogs = json.load(open(ROOT / "data/processed/bogs.geojson"))["features"]
to_utm = Transformer.from_crs(4326, S.CRS, always_xy=True).transform
tr, W, H = S.grid(RES)
labels = rasterize([(transform(to_utm, shape(f["geometry"])), i + 1) for i, f in enumerate(bogs)],
                   out_shape=(H, W), transform=tr, fill=0, dtype="int16")
npx = np.bincount(labels.ravel(), minlength=len(bogs) + 1)
inbog = labels > 0

dates = S.search(cloud=60)
log(f"{len(dates)} pass dates with <60% cloud; reading 4 bands each at {RES} m")

rows, summer = [], {}
lock = threading.Lock()


def one(d, items):
    red = S.reflect(S.mosaic(items, "red", RES)[0])
    nir = S.reflect(S.mosaic(items, "nir", RES)[0])
    sw = S.reflect(S.mosaic(items, "swir16", RES)[0])
    scl = S.mosaic(items, "scl", RES, resampling=Resampling.nearest)[0]
    ok = np.isin(scl, (4, 5, 6)) & np.isfinite(red) & np.isfinite(nir) & np.isfinite(sw)
    with np.errstate(invalid="ignore", divide="ignore"):
        ndvi = (nir - red) / (nir + red)
        ndmi = (nir - sw) / (nir + sw)
    lab = np.where(ok, labels, 0).ravel()
    cnt = np.bincount(lab, minlength=len(bogs) + 1)
    sv = np.bincount(lab, weights=np.nan_to_num(ndvi).ravel(), minlength=len(bogs) + 1)
    sm = np.bincount(lab, weights=np.nan_to_num(ndmi).ravel(), minlength=len(bogs) + 1)
    wt = np.bincount(lab, weights=(scl == 6).ravel(), minlength=len(bogs) + 1)
    br = np.bincount(lab, weights=(scl == 5).ravel(), minlength=len(bogs) + 1)
    out = []
    for i in range(1, len(bogs) + 1):
        if npx[i] and cnt[i] / npx[i] >= MIN_VALID:
            out.append({"date": d, "bog": bogs[i - 1]["properties"]["id"], "ndvi": round(sv[i] / cnt[i], 4),
                        "ndmi": round(sm[i] / cnt[i], 4), "water": round(wt[i] / cnt[i], 4),
                        "bare": round(br[i] / cnt[i], 4), "valid": round(cnt[i] / npx[i], 3)})
    frame = None
    if d[5:7] in ("06", "07", "08") and ok[inbog].mean() > 0.6:
        frame = np.where(ok, ndmi, np.nan).astype("float16")
    return d, out, frame


done = 0
with ThreadPoolExecutor(6) as ex:
    futs = {ex.submit(one, d, it): d for d, it in dates.items()}
    for f in as_completed(futs):
        d = futs[f]
        try:
            d, out, frame = f.result()
            with lock:
                rows += out
                if frame is not None:
                    summer.setdefault(d[:4], []).append(frame)
        except Exception as e:
            log(f"skip {d}: {str(e)[:90]}")
        done += 1
        if done % 10 == 0 or done == len(dates):
            step("series", "running", f"{done} of {len(dates)} passes read, {len(rows):,} bog measurements", pct=100 * done / len(dates))
            log(f"{done}/{len(dates)} passes; latest {d}")

rows.sort(key=lambda r: (r["bog"], r["date"]))
with open(ROOT / "data/processed/series.csv", "w", newline="") as fh:
    wr = csv.DictWriter(fh, fieldnames=list(rows[0]))
    wr.writeheader(); wr.writerows(rows)

# compact JSON for the dashboard: per bog, parallel arrays
per = {}
for r in rows:
    p = per.setdefault(r["bog"], {k: [] for k in ("d", "ndvi", "ndmi", "water", "bare")})
    p["d"].append(r["date"]); p["ndvi"].append(r["ndvi"]); p["ndmi"].append(r["ndmi"])
    p["water"].append(r["water"]); p["bare"].append(r["bare"])
json.dump(per, open(ROOT / "dashboard/data/series.json", "w"), separators=(",", ":"))

# yearly summer wetness maps, shown only on the bogs
STOPS = [(-0.25, (122, 74, 42)), (-0.05, (196, 150, 92)), (0.10, (214, 210, 120)),
         (0.25, (88, 170, 110)), (0.40, (40, 160, 190)), (0.55, (30, 90, 200))]


def colour(a):
    xs = [s[0] for s in STOPS]
    rgb = np.stack([np.interp(a, xs, [s[1][c] for s in STOPS]) for c in range(3)], -1)
    alpha = np.where(np.isfinite(a) & inbog, 235, 0)
    return np.dstack([np.nan_to_num(rgb).astype("uint8"), alpha.astype("uint8")])


med = {}
for y, fr in sorted(summer.items()):
    m = np.nanmedian(np.stack(fr).astype("float32"), 0)
    med[y] = m
    Image.fromarray(colour(m), "RGBA").save(ROOT / f"dashboard/img/wet_{y}.png", optimize=True)
    image(f"img/wet_{y}.png", f"Summer wetness {y} (median of {len(fr)} clear passes)")
    log(f"summer {y}: {len(fr)} clear passes")

base = "2019" if "2019" in med else min(med)
last = max(med)
diff = med[last] - med[base]
cs = [(-0.2, (178, 80, 40)), (-0.05, (230, 190, 150)), (0, (240, 240, 230)), (0.05, (170, 220, 235)), (0.2, (20, 110, 200))]
xs = [c[0] for c in cs]
rgb = np.stack([np.interp(diff, xs, [c[1][k] for c in cs]) for k in range(3)], -1)
alpha = np.where(np.isfinite(diff) & inbog, 240, 0)
Image.fromarray(np.dstack([np.nan_to_num(rgb).astype("uint8"), alpha.astype("uint8")]), "RGBA").save(
    ROOT / "dashboard/img/wet_change.png", optimize=True)
image("img/wet_change.png", f"Wetness change, summer {base} to summer {last} (blue = wetter)")

# per-bog yearly summer summary
yearly = {}
for r in rows:
    if r["date"][5:7] in ("06", "07", "08"):
        yearly.setdefault(r["bog"], {}).setdefault(r["date"][:4], []).append(r)
summ = {}
for b, ys in yearly.items():
    summ[b] = {y: {k: round(float(np.median([x[k] for x in v])), 4) for k in ("ndvi", "ndmi", "water", "bare")} | {"n": len(v)}
               for y, v in sorted(ys.items())}
json.dump({"base": base, "last": last, "years": sorted(med), "bogs": summ}, open(ROOT / "dashboard/data/summer.json", "w"))
step("series", "done", f"{len(dates)} passes, {len(rows):,} bog measurements, summer maps {min(med)}–{last}")
