"""One row per bog with every headline number, for reviewers to check or reuse.
Out: dashboard/data/bog_results.csv
"""
import csv, json, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
D = ROOT / "dashboard/data"
bogs = [f["properties"] for f in json.load(open(D / "bogs.geojson"))["features"]]
summer = json.load(open(D / "summer.json"))
imp = json.load(open(D / "impact.json"))
wild = json.load(open(D / "wildlife.json"))["bogs"] if (D / "wildlife.json").exists() else {}
nc = json.load(open(D / "nowcast.json")).get("bogs", {}) if (D / "nowcast.json").exists() else {}
base, last = summer["base"], summer["last"]
cols = ["id", "name", "area_ha", "km_from_edenderry", "lon", "lat", f"wetness_{base}", f"wetness_{last}", "wetness_change",
        f"bare_pct_{base}", f"bare_pct_{last}", f"passes_{base}", f"passes_{last}", "trend", "wetness_trend_per_yr",
        "wetness_trend_95ci", "bare_trend_pts_per_yr", "bare_trend_95ci", "bare_under_5pct_by", "carbon_counted_ha",
        "carbon_central_t_co2e_yr", "wildlife_records", "wildlife_species", "bog_indicator_species",
        "last_clear_pass", "today_predicted_wetness", "today_normal_wetness"]
with open(D / "bog_results.csv", "w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(cols)
    for b in bogs:
        s = summer["bogs"].get(b["id"], {})
        a, z = s.get(base, {}), s.get(last, {})
        t = imp["trends"].get(b["id"], {})
        c = imp["carbon"]["per_bog"].get(b["id"], {})
        wl = wild.get(b["id"], {})
        n = nc.get(b["id"], {})
        ti = n.get("today_i")
        w.writerow([b["id"], b["name"], b["area_ha"], b["km"], b["lon"], b["lat"], a.get("ndmi"), z.get("ndmi"),
                    round(z["ndmi"] - a["ndmi"], 4) if a and z else "", round(a["bare"] * 100, 1) if a else "",
                    round(z["bare"] * 100, 1) if z else "", a.get("n"), z.get("n"), t.get("status"), t.get("wet_per_yr"),
                    " to ".join(map(str, t.get("wet_ci", []))), t.get("bare_per_yr"), " to ".join(map(str, t.get("bare_ci", []))),
                    t.get("bare5_year", ""), c.get("counted_ha", ""), c.get("t_central", ""), wl.get("records", ""),
                    wl.get("species", ""), "; ".join(x["name"] for x in wl.get("notable", [])),
                    (n.get("last_seen") or [""])[0], n["p50"][ti] if ti is not None else "", n["normal"][ti] if ti is not None else ""])
print(f"bog_results.csv: {len(bogs)} bogs, {len(cols)} columns")
