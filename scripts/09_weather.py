"""Weather history for the prediction models (Open-Meteo, ERA5-based reanalysis, CC BY 4.0).

- Daily rain, reference evapotranspiration (ET0), temperature and deep soil moisture at every bog centre, 2017 onward
- Hourly rain and ET0 averaged over three points in the Figile catchment above Clonbulloge, 2012 onward
Out: data/processed/weather_bogs.json, data/processed/weather_figile.json
"""
import sys, json, pathlib, urllib.request, datetime as dt, time
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from status import step, log

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data/processed"
UA = {"User-Agent": "bogwatch-prototype/0.2"}
END = (dt.date.today() - dt.timedelta(days=6)).isoformat()   # archive lags ~5 days
FIGILE = [(53.33, -7.13), (53.30, -7.05), (53.27, -7.10)]


def get(url, tries=4):
    for i in range(tries):
        try:
            return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180).read())
        except Exception as e:
            if i == tries - 1:
                raise
            log(f"Open-Meteo retry {i + 1}: {e}")
            time.sleep(20 * (i + 1))


def main():
    step("weather", "running", "Open-Meteo archive")
    bogs = json.load(open(ROOT / "dashboard/data/bogs.geojson"))["features"]
    pts = [(b["properties"]["id"], b["properties"]["lat"], b["properties"]["lon"]) for b in bogs]
    out = {"source": "Open-Meteo historical weather API (ERA5 / ERA5-Land reanalysis), CC BY 4.0", "end": END, "bogs": {}}
    for i in range(0, len(pts), 10):
        chunk = pts[i:i + 10]
        url = ("https://archive-api.open-meteo.com/v1/archive?latitude=" + ",".join(f"{p[1]:.4f}" for p in chunk)
               + "&longitude=" + ",".join(f"{p[2]:.4f}" for p in chunk)
               + f"&start_date=2017-01-01&end_date={END}"
               + "&daily=precipitation_sum,et0_fao_evapotranspiration,temperature_2m_mean"
               + "&hourly=soil_moisture_28_to_100cm&timezone=Europe%2FDublin")
        js = get(url)
        js = js if isinstance(js, list) else [js]
        for (bid, _, _), r in zip(chunk, js):
            d, h = r["daily"], r["hourly"]
            sm = {}
            for t, v in zip(h["time"], h["soil_moisture_28_to_100cm"]):
                if t.endswith("12:00") and v is not None:
                    sm[t[:10]] = v
            out["bogs"][bid] = {"date": d["time"], "p": d["precipitation_sum"], "et0": d["et0_fao_evapotranspiration"],
                                "t": d["temperature_2m_mean"], "sm": [sm.get(t) for t in d["time"]]}
        log(f"weather: bogs {i + 1}-{i + len(chunk)} to {END}")
        time.sleep(3)
    json.dump(out, open(OUT / "weather_bogs.json", "w"))

    url = ("https://archive-api.open-meteo.com/v1/archive?latitude=" + ",".join(str(p[0]) for p in FIGILE)
           + "&longitude=" + ",".join(str(p[1]) for p in FIGILE)
           + f"&start_date=2012-01-01&end_date={END}&hourly=precipitation,et0_fao_evapotranspiration&timezone=UTC")
    js = get(url)
    t = js[0]["hourly"]["time"]
    p = [sum((r["hourly"]["precipitation"][k] or 0) for r in js) / len(js) for k in range(len(t))]
    e = [sum((r["hourly"]["et0_fao_evapotranspiration"][k] or 0) for r in js) / len(js) for k in range(len(t))]
    json.dump({"source": out["source"], "points": FIGILE, "time": t, "p": p, "et0": e}, open(OUT / "weather_figile.json", "w"))
    log(f"weather: Figile catchment hourly, {len(t)} hours")
    step("weather", "done", f"39 bogs daily, Figile hourly to {END}")


if __name__ == "__main__":
    main()
