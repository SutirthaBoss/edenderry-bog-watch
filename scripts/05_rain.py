"""Monthly rainfall from Met Éireann's two nearest active stations (Mullingar, Gurteen), CC BY 4.0.

Out: dashboard/data/rain.json  {station: {"YYYY-MM": mm}}, plus 1991-2020 monthly normals.
"""
import sys, json, csv, io, pathlib, urllib.request
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from status import step, log

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATIONS = {"Mullingar": 875, "Gurteen": 1475}
step("rain", "running")
out = {"source": "Met Éireann, CC BY 4.0", "stations": {}, "normal": {}}
for name, sid in STATIONS.items():
    raw = urllib.request.urlopen(f"https://clidata.met.ie/cli/climate_data/webdata/mly{sid}.csv", timeout=90).read().decode("latin-1")
    body = raw[raw.index("year,month"):]
    rows = [r for r in csv.DictReader(io.StringIO(body)) if r.get("rain", "").strip()]
    series = {f"{int(r['year'])}-{int(r['month']):02d}": float(r["rain"]) for r in rows}
    norm = {}
    for m in range(1, 13):
        v = [series[k] for k in series if k.endswith(f"-{m:02d}") and 1991 <= int(k[:4]) <= 2020]
        norm[m] = round(sum(v) / len(v), 1) if v else None
    out["stations"][name] = {k: v for k, v in series.items() if k >= "2017-01"}
    out["normal"][name] = norm
    log(f"{name}: {len(series)} months, latest {max(series)}")
json.dump(out, open(ROOT / "dashboard/data/rain.json", "w"), separators=(",", ":"))
step("rain", "done", "Mullingar and Gurteen monthly rainfall to " + max(out["stations"]["Mullingar"]))
