"""Quality control of the per-bog satellite readings, before any summary or model uses them.

Rules (all written down so a reviewer can repeat them):
1. Physically impossible values: NDMI or NDVI outside -1..1 (happens when a pixel's reflectance is ~0).
2. Outliers: NDMI more than 4 robust standard deviations (1.4826 x MAD) from that bog's own median.
   This catches frost, snow and thin cloud the scene classification missed.
3. Bad scenes: if rule 2 removes 30 % or more of the bogs on a date, the whole date is dropped.
Out: data/processed/series_clean.csv, dashboard/data/series.json (cleaned), dashboard/data/qa.json (what was removed)
"""
import sys, csv, json, pathlib, statistics as st
from collections import defaultdict
sys.path.insert(0, str(pathlib.Path(__file__).parent))

ROOT = pathlib.Path(__file__).resolve().parent.parent
rows = list(csv.DictReader(open(ROOT / "data/processed/series.csv")))
n0 = len(rows)
bad = {"impossible": 0, "outlier": 0, "bad_scene": 0}
keep = []
for r in rows:
    try:
        ok = abs(float(r["ndmi"])) <= 1 and abs(float(r["ndvi"])) <= 1
    except ValueError:
        ok = False
    if ok:
        keep.append(r)
    else:
        bad["impossible"] += 1
by_bog = defaultdict(list)
for r in keep:
    by_bog[r["bog"]].append(float(r["ndmi"]))
stats = {}
for b, v in by_bog.items():
    med = st.median(v)
    mad = st.median(abs(x - med) for x in v) * 1.4826 or 0.01
    stats[b] = (med, mad)
flag = [abs(float(r["ndmi"]) - stats[r["bog"]][0]) / stats[r["bog"]][1] > 4 for r in keep]
per_date, flagged_date = defaultdict(int), defaultdict(int)
for r, f in zip(keep, flag):
    per_date[r["date"]] += 1
    flagged_date[r["date"]] += f
bad_dates = sorted(d for d in per_date if flagged_date[d] / per_date[d] >= 0.3)
clean = []
for r, f in zip(keep, flag):
    if r["date"] in bad_dates:
        bad["bad_scene"] += 1
    elif f:
        bad["outlier"] += 1
    else:
        clean.append(r)
with open(ROOT / "data/processed/series_clean.csv", "w", newline="") as fh:
    wr = csv.DictWriter(fh, fieldnames=list(rows[0]))
    wr.writeheader()
    wr.writerows(clean)
per = {}
for r in clean:
    p = per.setdefault(r["bog"], {k: [] for k in ("d", "ndvi", "ndmi", "water", "bare")})
    p["d"].append(r["date"])
    for k in ("ndvi", "ndmi", "water", "bare"):
        p[k].append(round(float(r[k]), 4))
json.dump(per, open(ROOT / "dashboard/data/series.json", "w"), separators=(",", ":"))
qa = {"readings_in": n0, "readings_kept": len(clean), "removed": bad, "bad_dates": bad_dates,
      "dates_kept": len({r["date"] for r in clean}),
      "rules": ["NDMI or NDVI outside -1..1", "NDMI > 4 robust SD from the bog's own median",
                "whole date dropped when 30 % or more of bogs on it are outliers (frost, snow, haze)"]}
json.dump(qa, open(ROOT / "dashboard/data/qa.json", "w"), indent=1)
print(f"QA: kept {len(clean)} of {n0}; removed {bad}; bad dates {bad_dates}; dates kept {qa['dates_kept']}")
