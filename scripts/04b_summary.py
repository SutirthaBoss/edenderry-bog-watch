"""Yearly growing-season (May-Sep) medians per bog from series.csv, no new downloads.

A wider window than Jun-Aug gives the 2019 baseline more clear passes per bog.
Out: dashboard/data/summer.json (years, base, last, per-bog yearly medians + pass counts)
"""
import csv, json, pathlib, statistics as st

ROOT = pathlib.Path(__file__).resolve().parent.parent
MONTHS = {"05", "06", "07", "08", "09"}
rows = list(csv.DictReader(open(ROOT / "data/processed/series_clean.csv")))
yearly = {}
for r in rows:
    if r["date"][5:7] in MONTHS:
        yearly.setdefault(r["bog"], {}).setdefault(r["date"][:4], []).append(r)
bogs = {}
for b, ys in yearly.items():
    bogs[b] = {y: {k: round(st.median(float(x[k]) for x in v), 4) for k in ("ndvi", "ndmi", "bare")} | {"n": len(v)}
               for y, v in sorted(ys.items())}
old = json.load(open(ROOT / "dashboard/data/summer.json"))
out = {"base": "2019", "last": "2026", "window": "May to September", "years": old["years"], "bogs": bogs}
json.dump(out, open(ROOT / "dashboard/data/summer.json", "w"))
n19 = [v["2019"]["n"] for v in bogs.values() if "2019" in v]
n26 = [v["2026"]["n"] for v in bogs.values() if "2026" in v]
print(f"2019 passes per bog: median {st.median(n19)}, min {min(n19)}; 2026: median {st.median(n26)}")
d = [(v["2026"]["ndmi"] - v["2019"]["ndmi"], v["2026"]["bare"] - v["2019"]["bare"]) for v in bogs.values() if "2019" in v and "2026" in v]
print(f"{len(d)} bogs compared: wetter {sum(x > .02 for x, _ in d)}, drier {sum(x < -.02 for x, _ in d)}, steady {sum(abs(x) <= .02 for x, _ in d)}; "
      f"bare peat down in {sum(b < -.02 for _, b in d)}, up in {sum(b > .02 for _, b in d)}")
