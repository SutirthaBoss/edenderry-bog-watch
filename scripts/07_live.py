"""Live snapshot from public real-time APIs. Re-run any time to refresh.

- OPW waterlevel.ie: river level at Clonbulloge (Figile River, ~10 km from Edenderry), 15-minute readings, last 30 days
- Met Éireann: latest hourly observations at Mullingar; HARMONIE point forecast for Edenderry (next 48 h)
- Open-Meteo: soil moisture at Edenderry, past 30 days + now
Out: dashboard/data/live.json
"""
import sys, json, csv, io, pathlib, urllib.request, datetime as dt
import xml.etree.ElementTree as ET
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from status import step, log

ROOT = pathlib.Path(__file__).resolve().parent.parent
LAT, LON = 53.345, -7.05
UA = {"User-Agent": "bogwatch-prototype/0.1"}


def get(url, timeout=60):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read().decode("utf-8", "replace")


step("live", "running")
live = {"fetched": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")}

# OPW river levels
try:
    rivers = {}
    for sid, name, river, lon, lat in [("14004", "Clonbulloge", "Figile River", -7.0869, 53.2587),
                                       ("14011", "Rathangan", "Slate River", -6.9927, 53.2206),
                                       ("07007", "Boyne Aqueduct", "River Boyne", -6.9588, 53.4531)]:
        txt = get(f"https://waterlevel.ie/data/month/{sid}_0001.csv")
        pts = []
        for r in csv.reader(io.StringIO(txt)):
            if len(r) >= 2 and r[0][:2] == "20":
                try:
                    pts.append([r[0][:16], round(float(r[1]), 3)])
                except ValueError:
                    pass
        hourly = [p for p in pts if p[0][14:16] == "00"]
        rivers[sid] = {"name": name, "river": river, "lon": lon, "lat": lat, "unit": "m (gauge level)", "latest": pts[-1] if pts else None,
                       "series": hourly[-24 * 30:], "min30": min(p[1] for p in pts), "max30": max(p[1] for p in pts)}
        log(f"OPW {name}: {len(pts)} readings, latest {pts[-1]}")
    live["rivers"] = rivers
except Exception as e:
    log(f"OPW failed: {e}")

# Met Éireann observations (Mullingar, hourly today)
try:
    obs = json.loads(get("https://prodapi.metweb.ie/observations/mullingar/today"))
    live["obs"] = [{k: (o.get(k) or "").strip() for k in ("reportTime", "temperature", "rainfall", "humidity", "windSpeed", "weatherDescription")} for o in obs]
    live["obs_date"] = obs[-1].get("date") if obs else None
    log(f"Met Éireann Mullingar: {len(obs)} observations today")
except Exception as e:
    log(f"Met obs failed: {e}")

# Met Éireann point forecast (HARMONIE)
try:
    root = ET.fromstring(get(f"http://openaccess.pf.api.met.ie/metno-wdb2ts/locationforecast?lat={LAT};long={LON}"))
    fc = {}
    for t in root.iter("time"):
        loc = t.find("location")
        frm, to = t.get("from"), t.get("to")
        if frm == to and loc.find("temperature") is not None:
            fc.setdefault(frm, {})["t"] = float(loc.find("temperature").get("value"))
        elif loc.find("precipitation") is not None and (dt.datetime.fromisoformat(to[:-1]) - dt.datetime.fromisoformat(frm[:-1])).seconds == 3600:
            fc.setdefault(to, {})["p"] = float(loc.find("precipitation").get("value"))
    keys = sorted(fc)[:48]
    live["forecast"] = [[k[:16], fc[k].get("t"), fc[k].get("p", 0)] for k in keys]
    live["forecast_rain_48h"] = round(sum(fc[k].get("p", 0) for k in keys), 1)
    log(f"Met Éireann forecast: {live['forecast_rain_48h']} mm rain in next 48 h at Edenderry")
except Exception as e:
    log(f"Met forecast failed: {e}")

# Open-Meteo soil moisture
try:
    js = json.loads(get(f"https://api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}&past_days=30&forecast_days=1"
                        "&daily=precipitation_sum&hourly=soil_moisture_3_to_9cm&timezone=Europe%2FDublin"))
    h = js["hourly"]
    live["soil"] = [[t, v] for t, v in zip(h["time"], h["soil_moisture_3_to_9cm"]) if t.endswith("12:00") and v is not None]
    live["rain30"] = round(sum(x or 0 for x in js["daily"]["precipitation_sum"][:-1]), 1)
    log(f"Open-Meteo: soil moisture {live['soil'][-1]}, rain last 30 days {live['rain30']} mm")
except Exception as e:
    log(f"Open-Meteo failed: {e}")

json.dump(live, open(ROOT / "dashboard/data/live.json", "w"), separators=(",", ":"))
step("live", "done", "fetched " + live["fetched"])
