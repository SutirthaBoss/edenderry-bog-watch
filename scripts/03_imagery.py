"""True-colour timelapse: the clearest summer Sentinel-2 view of each year, 2018-2026, plus the latest clear view.

Out: dashboard/img/tc_YYYY.jpg, dashboard/img/tc_latest.jpg, dashboard/data/frames.json
"""
import sys, json, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import s2common as S
from status import step, log, image
import numpy as np
from PIL import Image
from rasterio.enums import Resampling

ROOT = pathlib.Path(__file__).resolve().parent.parent
IMG = ROOT / "dashboard/img"; IMG.mkdir(parents=True, exist_ok=True)
RES = 20

step("imagery", "running", "searching the Sentinel-2 archive")
dates = S.search(cloud=30)
log(f"{len(dates)} dates with <30% cloud over the area, 2018-2026")


def cloud(items):
    return max(i.properties["eo:cloud_cover"] for i in items)


cands = {}
for d, items in dates.items():
    y, m = int(d[:4]), int(d[5:7])
    if 5 <= m <= 9 and len(items) >= 2:  # both tiles, growing season
        cands.setdefault(y, []).append((cloud(items), d, items))
picks = {y: sorted(c)[:4] for y, c in cands.items()}
recent = sorted(((d, it) for d, it in dates.items() if len(it) >= 2 and cloud(it) < 5), reverse=True)[:4]
picks["latest"] = [(cloud(it), d, it) for d, it in recent]

frames = []
for n, (k, cl) in enumerate(sorted(picks.items(), key=lambda kv: str(kv[0]))):
    rgb, used = None, []
    for c, d, items in cl:  # clearest pass first; later passes only fill gaps (swath edges)
        step("imagery", "running", f"true colour {k}: {d}", pct=100 * n / len(picks))
        a = np.moveaxis(S.mosaic(items, "visual", RES, bands=[1, 2, 3], resampling=Resampling.average), 0, -1)
        if rgb is None:
            rgb = a
        else:
            gap = rgb.sum(-1) == 0
            rgb[gap] = a[gap]
        used.append(d)
        if (rgb.sum(-1) > 0).mean() > 0.995:
            break
    d = used[0]
    rgb = rgb.astype("float32")
    valid = rgb.sum(-1) > 0
    # gentle contrast stretch + warmth so bog browns and pasture greens read well
    lo, hi = np.percentile(rgb[valid], [1, 99.5])
    out = np.clip((rgb - lo) / (hi - lo), 0, 1) ** 0.85
    out = (out * 255).astype("uint8")
    out[~valid] = (14, 26, 20)
    name = f"tc_{k}.jpg"
    Image.fromarray(out).save(IMG / name, quality=86, optimize=True, progressive=True)
    frames.append({"key": str(k), "date": d, "fill": used[1:], "cloud": round(cl[0][0], 1), "src": f"img/{name}"})
    image(f"img/{name}", f"True colour {d} ({'latest clear view' if k == 'latest' else 'summer ' + str(k)})")
    log(f"saved {name} ({' + '.join(used)}, coverage {(valid.mean()*100):.1f}%)")

tr, w, h = S.grid(RES)
meta = {"frames": frames, "crs": S.CRS, "bounds_utm": [S.X0, S.Y1 - h * RES, S.X0 + w * RES, S.Y1],
        "bbox": S.BBOX, "size": [w, h], "res": RES}
json.dump(meta, open(ROOT / "dashboard/data/frames.json", "w"))
step("imagery", "done", f"{len(frames)} true-colour views, {w}×{h} px at {RES} m")
