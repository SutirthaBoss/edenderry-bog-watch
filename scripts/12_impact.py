"""Impact indicators: carbon, recovery trend, fire weather and change alerts. Every number names its source.

1. Carbon (indicative, IPCC Tier 1). Area of bare peat that re-vegetated on bogs that also got wetter, 2019 to 2026,
   times the difference in emissions between drained and rewetted peat. Three scenarios, because the answer depends on
   facts a satellite cannot see (how nutrient-rich the remaining peat is, and which drained factor applies):
     low     Ireland's drained-extraction factor -> rewetted nutrient-rich (deep cutaway)
     central Ireland's drained-extraction factor -> rewetted nutrient-poor
     high    IPCC default drained-extraction factor -> rewetted nutrient-poor
   Factors: IPCC 2013 Wetlands Supplement Tables 2.1-2.5, 3.1-3.3; Ireland's National Inventory Document 2026 s.6.6.4.2;
   GWP100 from IPCC AR5 (CH4 28, N2O 265), as used by the EPA.
2. Recovery trend per bog: straight-line trend in May-Sep wetness and bare peat across all years with 2+ clear passes,
   with a 95 % confidence interval; a bog is only called "recovering" or "declining" when the interval excludes zero
   and the change is big enough to matter (at least 0.005 NDMI or 0.5 points of bare peat a year).
   Where bare peat is falling significantly, the year it would reach 5 % at the current rate, with a range.
3. Fire weather: the Canadian Forest Fire Weather Index (FWI, Van Wagner 1987), the index EFFIS uses for Europe,
   computed daily at Edenderry from Open-Meteo noon weather; danger classes are the EFFIS ones. Paired with each bog's
   fuel exposure (share of bare peat in the latest summer).
4. Alerts: bare peat up 5+ points on the year before; summer wetness below the bog's own range (mean - 2 SD of
   earlier years); last clear reading drier than the nowcast model's 80 % range for the time of year.
Out: dashboard/data/impact.json
"""
import sys, json, math, pathlib, pickle, time, urllib.request, datetime as dt
import numpy as np
from scipy import stats
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from status import step, log

ROOT = pathlib.Path(__file__).resolve().parent.parent
UA = {"User-Agent": "bogwatch-prototype/0.2"}
LAT, LON = 53.345, -7.05
MIN_WET, MIN_BARE = 0.005, 0.005   # smallest trend worth a label: 0.005 NDMI a year, 0.5 points of bare peat a year
C2CO2, CH4C2CH4, N2ON2N2O = 44 / 12, 16 / 12, 44 / 28
GWP = {"CH4": 28, "N2O": 265}


def ef_drained(co2c):
    """t CO2e/ha/yr for drained extraction peat: on-site CO2 + DOC + CH4 (land + ditches) + N2O."""
    co2 = co2c * C2CO2
    doc = 0.31 * C2CO2                                     # Table 2.2, EF_DOC_DRAINED temperate
    ch4 = (0.95 * 6.1 + 0.05 * 542) / 1000 * GWP["CH4"]   # Tables 2.3, 2.4, Eq. 2.6 (kg CH4)
    n2o = 0.30 * N2ON2N2O / 1000 * GWP["N2O"]              # Table 2.5 (kg N2O-N)
    return {"co2": co2, "doc": doc, "ch4": ch4, "n2o": n2o, "total": co2 + doc + ch4 + n2o}


def ef_rewetted(co2c, ch4c):
    co2 = co2c * C2CO2                                     # Table 3.1
    doc = 0.24 * C2CO2                                     # Table 3.2
    ch4 = ch4c * CH4C2CH4 / 1000 * GWP["CH4"]              # Table 3.3 (kg CH4-C)
    return {"co2": co2, "doc": doc, "ch4": ch4, "n2o": 0.0, "total": co2 + doc + ch4}


EF = {
    "drained_ireland": ef_drained(1.7),     # NID 2026: country-specific 1.7 t CO2-C/ha/yr (Wilson et al. 2015)
    "drained_ipcc": ef_drained(2.8),        # IPCC Table 2.1 peatland managed for extraction
    "rewet_poor": ef_rewetted(-0.23, 92),   # nutrient-poor
    "rewet_rich": ef_rewetted(0.50, 216),   # nutrient-rich (deep cutaway)
}
SCEN = {"low": ("drained_ireland", "rewet_rich"), "central": ("drained_ireland", "rewet_poor"),
        "high": ("drained_ipcc", "rewet_poor")}


# ---------- Canadian FWI (Van Wagner 1987) ----------
LE = [6.5, 7.5, 9.0, 12.8, 13.9, 13.9, 12.4, 10.9, 9.4, 8.0, 7.0, 6.0]
LF = [-1.6, -1.6, -1.6, 0.9, 3.8, 5.8, 6.4, 5.0, 2.4, 0.4, -1.6, -1.6]


def fwi_series(days, T, H, W, R):
    F, P, D = 85.0, 6.0, 15.0
    out = []
    for d, t, h, w, ro in zip(days, T, H, W, R):
        h = min(max(h, 0), 100)
        mo = 147.2 * (101 - F) / (59.5 + F)
        if ro > 0.5:
            rf = ro - 0.5
            mo += 42.5 * rf * math.exp(-100 / (251 - mo)) * (1 - math.exp(-6.93 / rf))
            if mo > 150:
                mo += 0.0015 * (mo - 150) ** 2 * math.sqrt(rf)
            mo = min(mo, 250)
        ed = 0.942 * h ** 0.679 + 11 * math.exp((h - 100) / 10) + 0.18 * (21.1 - t) * (1 - math.exp(-0.115 * h))
        if mo > ed:
            ko = 0.424 * (1 - (h / 100) ** 1.7) + 0.0694 * math.sqrt(w) * (1 - (h / 100) ** 8)
            m = ed + (mo - ed) * 10 ** (-ko * 0.581 * math.exp(0.0365 * t))
        else:
            ew = 0.618 * h ** 0.753 + 10 * math.exp((h - 100) / 10) + 0.18 * (21.1 - t) * (1 - math.exp(-0.115 * h))
            if mo < ew:
                k1 = 0.424 * (1 - ((100 - h) / 100) ** 1.7) + 0.0694 * math.sqrt(w) * (1 - ((100 - h) / 100) ** 8)
                m = ew - (ew - mo) * 10 ** (-k1 * 0.581 * math.exp(0.0365 * t))
            else:
                m = mo
        F = min(max(59.5 * (250 - m) / (147.2 + m), 0), 101)
        mon = d.month - 1
        tt = max(t, -1.1)
        rk = 1.894 * (tt + 1.1) * (100 - h) * LE[mon] * 1e-6
        if ro > 1.5:
            re = 0.92 * ro - 1.27
            mo2 = 20 + math.exp(5.6348 - P / 43.43)
            b = 100 / (0.5 + 0.3 * P) if P <= 33 else (14 - 1.3 * math.log(P) if P <= 65 else 6.2 * math.log(P) - 17.2)
            mr = mo2 + 1000 * re / (48.77 + b * re)
            pr = max(244.72 - 43.43 * math.log(mr - 20), 0)
        else:
            pr = P
        P = max(pr + 100 * rk, 0)
        if ro > 2.8:
            rd = 0.83 * ro - 1.27
            qr = 800 * math.exp(-D / 400) + 3.937 * rd
            dr = max(400 * math.log(800 / qr), 0)
        else:
            dr = D
        v = max(0.36 * (max(t, -2.8) + 2.8) + LF[mon], 0)
        D = dr + 0.5 * v
        mm = 147.2 * (101 - F) / (59.5 + F)
        isi = 0.208 * math.exp(0.05039 * w) * 91.9 * math.exp(-0.1386 * mm) * (1 + mm ** 5.31 / 4.93e7)
        if P == 0 and D == 0:
            u = 0
        elif P <= 0.4 * D:
            u = 0.8 * P * D / (P + 0.4 * D)
        else:
            u = max(P - (1 - 0.8 * D / (P + 0.4 * D)) * (0.92 + (0.0114 * P) ** 1.7), 0)
        fd = 0.626 * u ** 0.809 + 2 if u <= 80 else 1000 / (25 + 108.64 * math.exp(-0.023 * u))
        bb = 0.1 * isi * fd
        fwi = math.exp(2.72 * (0.434 * math.log(bb)) ** 0.647) if bb > 1 else bb
        out.append({"d": d.isoformat(), "fwi": round(fwi, 1), "ffmc": round(F, 1), "dmc": round(P, 1), "dc": round(D, 1)})
    return out


def fwi_class(v):
    for lim, name in [(5.2, "Low"), (11.2, "Moderate"), (21.3, "High"), (38, "Very high"), (50, "Extreme")]:
        if v < lim:
            return name
    return "Very extreme"


def fire_weather():
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}"
           "&hourly=temperature_2m,relative_humidity_2m,wind_speed_10m,precipitation&past_days=92&forecast_days=7"
           "&timezone=Europe%2FDublin&wind_speed_unit=kmh")
    h = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90).read())["hourly"]
    days, T, H, W, R = [], [], [], [], []
    rain24 = 0.0
    for i, ts in enumerate(h["time"]):
        rain24 += h["precipitation"][i] or 0
        if ts.endswith("12:00") and h["temperature_2m"][i] is not None:
            days.append(dt.date.fromisoformat(ts[:10]))
            T.append(h["temperature_2m"][i]); H.append(h["relative_humidity_2m"][i])
            W.append(h["wind_speed_10m"][i]); R.append(rain24)
            rain24 = 0.0
    s = fwi_series(days, T, H, W, R)
    today = dt.date.today().isoformat()
    k = next((i for i, x in enumerate(s) if x["d"] == today), len(s) - 1)
    for x in s:
        x["class"] = fwi_class(x["fwi"])
    return {"series": s[-37:], "today": s[k], "peak7": max(s[k:k + 8], key=lambda x: x["fwi"]),
            "spinup_days": 92, "note": "FWI computed from Open-Meteo noon weather at Edenderry; classes as used by EFFIS."}


def trend(xs, ys):
    if len(xs) < 4:
        return None
    r = stats.linregress(xs, ys)
    tcrit = stats.t.ppf(0.975, len(xs) - 2)
    return {"slope": r.slope, "lo": r.slope - tcrit * r.stderr, "hi": r.slope + tcrit * r.stderr,
            "intercept": r.intercept, "p": r.pvalue, "n_years": len(xs)}


def main():
    step("impact", "running", "carbon, trends, fire weather, alerts")
    summer = json.load(open(ROOT / "dashboard/data/summer.json"))
    bogs = {f["properties"]["id"]: f["properties"] for f in json.load(open(ROOT / "dashboard/data/bogs.geojson"))["features"]}
    base, last = summer["base"], summer["last"]

    # ---- carbon ----
    per_bog, area_counted, area_greened_all, area_barer = {}, 0.0, 0.0, 0.0
    for b, ys in summer["bogs"].items():
        if base not in ys or last not in ys:
            continue
        a = bogs[b]["area_ha"]
        dbare = ys[base]["bare"] - ys[last]["bare"]
        dwet = ys[last]["ndmi"] - ys[base]["ndmi"]
        greened = max(dbare, 0) * a
        area_greened_all += greened
        area_barer += max(-dbare, 0) * a
        counted = greened if dwet > 0.02 else 0.0
        area_counted += counted
        per_bog[b] = {"greened_ha": round(greened, 1), "counted_ha": round(counted, 1)}
    scen = {}
    for k, (dr, rw) in SCEN.items():
        per_ha = EF[dr]["total"] - EF[rw]["total"]
        scen[k] = {"per_ha": round(per_ha, 2), "t_per_year": round(per_ha * area_counted), "from": dr, "to": rw}
    co2_only = {k: round((EF[d]["co2"] + EF[d]["doc"] - EF[r]["co2"] - EF[r]["doc"]) * area_counted)
                for k, (d, r) in SCEN.items()}
    for b in per_bog:
        per_bog[b]["t_central"] = round(per_bog[b]["counted_ha"] * scen["central"]["per_ha"])
    carbon = {"area_counted_ha": round(area_counted), "area_greened_ha": round(area_greened_all),
              "area_barer_ha": round(area_barer), "scenarios": scen, "co2_and_doc_only": co2_only,
              "ef": {k: {kk: round(vv, 2) for kk, vv in v.items()} for k, v in EF.items()},
              "per_bog": per_bog, "years": [base, last], "gwp": GWP}
    log(f"carbon: {area_counted:.0f} ha re-vegetated and wetter; central {scen['central']['t_per_year']:,} t CO2e/yr "
        f"(low {scen['low']['t_per_year']:,}, high {scen['high']['t_per_year']:,})")

    # ---- trends ----
    trends = {}
    for b, ys in summer["bogs"].items():
        yrs = [int(y) for y, v in ys.items() if v["n"] >= 2]
        wet = trend(yrs, [ys[str(y)]["ndmi"] for y in yrs])
        bare = trend(yrs, [ys[str(y)]["bare"] for y in yrs])
        if not wet:
            trends[b] = {"status": "Too few years"}
            continue
        # significant (95 % CI excludes zero) AND big enough to matter on the ground
        sig_w = (wet["lo"] > 0 or wet["hi"] < 0) and abs(wet["slope"]) >= MIN_WET
        sig_b = (bare["lo"] > 0 or bare["hi"] < 0) and abs(bare["slope"]) >= MIN_BARE
        up = (sig_w and wet["slope"] > 0) or (sig_b and bare["slope"] < 0)
        down = (sig_w and wet["slope"] < 0) or (sig_b and bare["slope"] > 0)
        status = "Mixed signals" if up and down else "Recovering" if up else "Declining" if down else "No clear trend"
        t = {"status": status, "years": yrs, "wet_per_yr": round(wet["slope"], 4), "wet_ci": [round(wet["lo"], 4), round(wet["hi"], 4)],
             "bare_per_yr": round(bare["slope"] * 100, 2), "bare_ci": [round(bare["lo"] * 100, 2), round(bare["hi"] * 100, 2)]}
        cur = ys[str(max(yrs))]["bare"]
        if sig_b and bare["slope"] < 0 and cur > 0.05:
            def when(s):
                return max(yrs) + max(1, math.ceil((cur - 0.05) / -s)) if s < 0 else None
            mid, fast, slow = when(bare["slope"]), when(bare["lo"]), when(bare["hi"])
            t["bare5_year"] = mid
            t["bare5_range"] = [fast, slow if slow and slow < 2100 else None]
        elif cur <= 0.05:
            t["bare5_year"] = "reached"
        trends[b] = t
    cnt = {s: sum(1 for t in trends.values() if t["status"] == s) for s in
           ("Recovering", "Declining", "Mixed signals", "No clear trend", "Too few years")}
    log(f"trends: {cnt}")

    # ---- alerts ----
    alerts = []
    for b, ys in summer["bogs"].items():
        yrs = sorted(ys)
        if len(yrs) >= 2:
            y1, y0 = yrs[-1], yrs[-2]
            up = (ys[y1]["bare"] - ys[y0]["bare"]) * 100
            if up >= 5 and ys[y1]["n"] >= 2:
                alerts.append({"bog": b, "kind": "bare", "level": "amber",
                               "text": f"Bare peat up {up:.0f} points in summer {y1} compared with {y0}"})
        prev = [ys[y]["ndmi"] for y in yrs[:-1] if ys[y]["n"] >= 2]
        if len(prev) >= 3 and ys[yrs[-1]]["n"] >= 3:
            m, s = float(np.mean(prev)), float(np.std(prev, ddof=1))
            if ys[yrs[-1]]["ndmi"] < m - 2 * s:
                alerts.append({"bog": b, "kind": "dry_summer", "level": "red",
                               "text": f"Summer {yrs[-1]} drier than any normal year for this bog (below its mean - 2 SD)"})
    nc = ROOT / "dashboard/data/nowcast.json"
    mp = ROOT / "data/models/nowcast.pkl"
    if nc.exists() and mp.exists():
        pk = pickle.load(open(mp, "rb"))
        sys.path.insert(0, str(ROOT / "scripts"))
        from importlib import import_module
        ncm = import_module("11_nowcast")
        for b, r in json.load(open(nc)).get("bogs", {}).items():
            if not r.get("last_seen"):
                continue
            d, v = dt.date.fromisoformat(r["last_seen"][0]), r["last_seen"][1]
            normal = float(ncm.normal_at(np.array([pk["bog_mean"].get(b, 0)]), pk["seas_coef"], [d])[0])
            if (dt.date.today() - d).days <= 45 and v - normal < pk["band"][0]:
                alerts.append({"bog": b, "kind": "last_pass", "level": "amber",
                               "text": f"Last clear pass ({d:%d %b}) was drier than the usual range for the time of year"})
    log(f"alerts: {len(alerts)}")

    # ---- fire ----
    fire = None
    for attempt in range(4):  # Open-Meteo sometimes times out from cloud runners: retry, then keep the last good reading
        try:
            fire = fire_weather()
            log(f"fire weather today: FWI {fire['today']['fwi']} ({fire['today']['class']}), "
                f"7-day peak {fire['peak7']['fwi']} on {fire['peak7']['d']}")
            break
        except Exception as e:
            log(f"fire weather attempt {attempt + 1} failed: {e}")
            time.sleep(10 * (attempt + 1))
    if fire is None:
        try:
            fire = json.load(open(ROOT / "dashboard/data/impact.json")).get("fire")
            if fire:
                fire["stale"] = True
                log("fire weather: kept the previous reading")
        except Exception:
            pass
    fuel = sorted(((b, ys[max(ys)]["bare"]) for b, ys in summer["bogs"].items()), key=lambda x: -x[1])
    out = {"carbon": carbon, "trends": trends, "trend_counts": cnt, "alerts": alerts, "fire": fire,
           "fuel": [{"bog": b, "bare": round(v, 3)} for b, v in fuel], "updated": dt.date.today().isoformat()}
    json.dump(out, open(ROOT / "dashboard/data/impact.json", "w"))
    step("impact", "done", f"central {scen['central']['t_per_year']:,} t CO2e/yr; {cnt['Recovering']} bogs recovering; {len(alerts)} alerts")


if __name__ == "__main__":
    main()
