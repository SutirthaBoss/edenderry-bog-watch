"""Figile River 48-hour level forecast at Clonbulloge (OPW station 14004).

Train:   python scripts/10_river.py            (needs data/raw/opw/x/tsvalues.csv and data/processed/weather_figile.json)
Predict: python scripts/10_river.py --predict  (live: last 30 days from OPW + Open-Meteo rain, past and forecast)

Method
- Target: change in hourly-mean gauge level h hours ahead, for h = 6..48. One gradient-boosted model per horizon and per
  quantile (10 %, 50 %, 90 %), so every forecast has an 80 % range.
- Inputs: level now and its recent change; catchment rain over the past 6 h to 30 days; evapotranspiration; rain expected
  between now and the target hour; season.
- Honest test: trained on 2012-2021, the 80 % range widened on 2022 so it covers 80 % there (calibration year),
  then everything scored on 2023 to now, which neither step saw. The live forecast uses exactly this tested model. Compared with "persistence"
  (assume the level stays where it is), the standard baseline in hydrology.
- Caveat: in the test the "expected rain" is the rain that actually fell (a perfect forecast). A second test adds
  realistic forecast error (rain scaled by a random factor, log-sd 0.6) to show how much skill is lost.
Out: data/models/river.pkl, dashboard/data/river.json (skill), and with --predict the forecast in river.json
"""
import sys, json, pathlib, pickle, datetime as dt, urllib.request
import numpy as np
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from status import step, log

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATUM = 63.933            # OPW gauge datum (m OD Malin Head) for 14004; staff level = value - datum
H = [6, 12, 18, 24, 30, 36, 42, 48]
Q = [0.1, 0.5, 0.9]
MODEL = ROOT / "data/models/river.pkl"
OUTJ = ROOT / "dashboard/data/river.json"
FIGILE = [(53.33, -7.13), (53.30, -7.05), (53.27, -7.10)]
UA = {"User-Agent": "bogwatch-prototype/0.2"}


def csum(a):
    c = np.concatenate([[0.0], np.cumsum(np.nan_to_num(a))])
    return c


def window(c, i, back):   # sum of a[i-back+1 .. i]
    return c[i + 1] - c[np.maximum(i + 1 - back, 0)]


def ahead(c, i, h):       # sum of a[i+1 .. i+h]
    n = len(c) - 1
    return c[np.minimum(i + 1 + h, n)] - c[np.minimum(i + 1, n)]


def features(L, P, E, hours, idx, h, rain_scale=None):
    cp, ce = csum(P), csum(E)
    doy = np.array([hours[i].timetuple().tm_yday for i in idx])
    fut = ahead(cp, idx, h)
    fut12 = ahead(cp, idx, min(h, 12))
    if rain_scale is not None:
        fut, fut12 = fut * rain_scale, fut12 * rain_scale
    X = np.column_stack([
        L[idx], L[idx] - L[idx - 6], L[idx] - L[idx - 24], L[idx] - L[idx - 72],
        window(cp, idx, 6), window(cp, idx, 24), window(cp, idx, 72), window(cp, idx, 168), window(cp, idx, 720),
        window(ce, idx, 168), window(ce, idx, 720),
        fut, fut12, np.sin(2 * np.pi * doy / 365.25), np.cos(2 * np.pi * doy / 365.25)])
    return X


def load_history():
    w = json.load(open(ROOT / "data/processed/weather_figile.json"))
    t0 = dt.datetime.fromisoformat(w["time"][0])
    n = len(w["time"])
    hours = [t0 + dt.timedelta(hours=k) for k in range(n)]
    P, E = np.array(w["p"], float), np.array(w["et0"], float)
    L = np.full(n, np.nan)
    acc = {}
    with open(ROOT / "data/raw/opw/x/tsvalues.csv") as f:
        for line in f:
            if line[:2] not in ("20",) or line[:4] < "2011":
                continue
            ts, v, *_ = line.strip().split(";")
            if not v:
                continue
            k = int((dt.datetime.fromisoformat(ts[:13]) - t0).total_seconds() // 3600)
            if 0 <= k < n:
                a = acc.setdefault(k, [0.0, 0])
                a[0] += float(v) - DATUM
                a[1] += 1
    for k, (s, c) in acc.items():
        L[k] = s / c
    return hours, L, P, E


def valid_idx(L, hours, h, lo, hi):
    n = len(L)
    idx = np.arange(720, n - h)
    ok = ~np.isnan(L[idx]) & ~np.isnan(L[idx - 6]) & ~np.isnan(L[idx - 24]) & ~np.isnan(L[idx - 72]) & ~np.isnan(L[idx + h])
    yrs = np.array([hours[i].year for i in idx])
    return idx[ok & (yrs >= lo) & (yrs <= hi)]


def train():
    from sklearn.ensemble import HistGradientBoostingRegressor
    step("river", "running", "loading 15-minute record since 1972")
    hours, L, P, E = load_history()
    log(f"river: {np.isfinite(L).sum()} hourly levels {hours[0]:%Y}-{hours[-1]:%Y}")
    rng = np.random.default_rng(1)
    models, skill = {}, []
    for h in H:
        tr = valid_idx(L, hours, h, 2012, 2021)[::3]
        ca = valid_idx(L, hours, h, 2022, 2022)
        te = valid_idx(L, hours, h, 2023, 2100)
        Xtr, ytr = features(L, P, E, hours, tr, h), L[tr + h] - L[tr]
        Xte, yte = features(L, P, E, hours, te, h), L[te + h] - L[te]
        noise = np.exp(rng.normal(0, 0.6, len(te)))
        Xno = features(L, P, E, hours, te, h, rain_scale=noise)
        ms = {}
        for q in Q:
            m = HistGradientBoostingRegressor(loss="quantile", quantile=q, max_iter=300, learning_rate=0.06,
                                              max_leaf_nodes=31, min_samples_leaf=40, random_state=0)
            m.fit(Xtr, ytr)
            ms[q] = m
        Xca, yca = features(L, P, E, hours, ca, h), L[ca + h] - L[ca]
        c50, c10, c90 = ms[0.5].predict(Xca), ms[0.1].predict(Xca), ms[0.9].predict(Xca)
        scale = 1.0
        for sc in np.arange(1.0, 6.01, 0.05):
            if np.mean((yca >= c50 - sc * np.maximum(c50 - c10, 1e-4)) & (yca <= c50 + sc * np.maximum(c90 - c50, 1e-4))) >= 0.8:
                scale = float(sc)
                break
        ms["scale"] = scale
        models[h] = ms
        p50 = ms[0.5].predict(Xte)
        p10 = p50 - scale * np.maximum(p50 - ms[0.1].predict(Xte), 1e-4)
        p90 = p50 + scale * np.maximum(ms[0.9].predict(Xte) - p50, 1e-4)
        mae = float(np.mean(np.abs(p50 - yte)))
        mae_p = float(np.mean(np.abs(yte)))
        mae_n = float(np.mean(np.abs(ms[0.5].predict(Xno) - yte)))
        rise = yte > 0.10
        cover = float(np.mean((yte >= p10) & (yte <= p90)))
        row = {"h": h, "n_test": int(len(te)), "mae_cm": round(mae * 100, 2), "mae_persist_cm": round(mae_p * 100, 2),
               "skill": round(1 - mae / mae_p, 3), "mae_noisy_rain_cm": round(mae_n * 100, 2),
               "skill_noisy_rain": round(1 - mae_n / mae_p, 3), "cover80": round(cover, 3),
               "n_rises": int(rise.sum()),
               "mae_rises_cm": round(float(np.mean(np.abs(p50[rise] - yte[rise]))) * 100, 1) if rise.any() else None,
               "mae_rises_persist_cm": round(float(np.mean(np.abs(yte[rise]))) * 100, 1) if rise.any() else None}
        skill.append(row)
        log(f"river h={h}: MAE {row['mae_cm']} cm vs persistence {row['mae_persist_cm']} cm (skill {row['skill']}), "
            f"rises {row['mae_rises_cm']} vs {row['mae_rises_persist_cm']} cm, 80% cover {row['cover80']} (x{scale:.2f}), "
            f"with forecast-like rain error skill {row['skill_noisy_rain']}")
        step("river", "running", f"trained {h} h ahead", pct=100 * H.index(h) / len(H))
    lv = L[np.isfinite(L)]
    yrs = np.array([hours[i].year for i in range(len(L))])
    since = L[np.isfinite(L) & (yrs >= 2012)]
    thr = {"p50": round(float(np.percentile(since, 50)), 3), "p95": round(float(np.percentile(since, 95)), 3),
           "p99": round(float(np.percentile(since, 99)), 3), "max_since_2012": round(float(since.max()), 3),
           "record_note": "Highest recorded: 2.06 m on 19 Nov 1965 (OPW station notes)"}
    MODEL.parent.mkdir(exist_ok=True)
    pickle.dump({"models": models, "H": H, "Q": Q, "thr": thr}, open(MODEL, "wb"))
    out = {"skill": skill, "thresholds": thr, "train": "2012-2021", "calibrate": "2022", "test": f"2023-{hours[-1]:%Y}",
           "n_levels": int(len(lv)), "record_start": "1972"}
    if OUTJ.exists():
        old = json.load(open(OUTJ))
        out.update({k: old[k] for k in ("forecast", "recent", "issued") if k in old})
    json.dump(out, open(OUTJ, "w"), indent=0)
    step("river", "done", f"48 h skill {skill[-1]['skill']:.2f} vs persistence on unseen 2023-{hours[-1]:%Y}")


def get(url):
    return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90).read())


def predict():
    import csv, io
    pk = pickle.load(open(MODEL, "rb"))
    txt = urllib.request.urlopen(urllib.request.Request("https://waterlevel.ie/data/month/14004_0001.csv", headers=UA),
                                 timeout=90).read().decode()
    lv = {}
    for r in csv.reader(io.StringIO(txt)):
        if len(r) >= 2 and r[0][:2] == "20":
            try:
                k = dt.datetime.fromisoformat(r[0][:13] + ":00")
                lv.setdefault(k, []).append(float(r[1]))
            except ValueError:
                pass
    js = get("https://api.open-meteo.com/v1/forecast?latitude=" + ",".join(str(p[0]) for p in FIGILE)
             + "&longitude=" + ",".join(str(p[1]) for p in FIGILE)
             + "&hourly=precipitation,et0_fao_evapotranspiration&past_days=31&forecast_days=3&timezone=UTC")
    t = [dt.datetime.fromisoformat(x) for x in js[0]["hourly"]["time"]]
    P = np.array([np.mean([r["hourly"]["precipitation"][k] or 0 for r in js]) for k in range(len(t))])
    E = np.array([np.mean([r["hourly"]["et0_fao_evapotranspiration"][k] or 0 for r in js]) for k in range(len(t))])
    L = np.array([np.mean(lv[x]) if x in lv else np.nan for x in t])
    # carry the last reading forward over small gaps
    last = np.where(np.isfinite(L))[0]
    i = int(last[-1])
    for k in range(1, i + 1):
        if np.isnan(L[k]) and np.isfinite(L[k - 1]):
            L[k] = L[k - 1]
    now = t[i]
    fc = []
    for h in pk["H"]:
        X = features(L, P, E, t, np.array([i]), h)
        ms = pk["models"][h]
        d50, d10, d90 = (float(ms[qq].predict(X)[0]) for qq in (0.5, 0.1, 0.9))
        sc = ms.get("scale", 1.0)
        md = round(float(L[i]) + d50, 3)
        lo = round(float(L[i]) + d50 - sc * max(d50 - d10, 1e-4), 3)
        hi = round(float(L[i]) + d50 + sc * max(d90 - d50, 1e-4), 3)
        fc.append({"t": (now + dt.timedelta(hours=h)).strftime("%Y-%m-%dT%H:00Z"), "h": h, "p10": lo, "p50": md, "p90": hi,
                   "rain_mm": round(float(ahead(csum(P), np.array([i]), h)[0]), 1)})
    recent = [[t[k].strftime("%Y-%m-%dT%H:00Z"), round(float(L[k]), 3), round(float(P[k]), 2)]
              for k in range(max(0, i - 24 * 7), i + 1) if np.isfinite(L[k])]
    fut_rain = [[t[k].strftime("%Y-%m-%dT%H:00Z"), round(float(P[k]), 2)] for k in range(i + 1, min(len(t), i + 49))]
    out = json.load(open(OUTJ)) if OUTJ.exists() else {}
    thr = pk["thr"]
    peak = max(f["p90"] for f in fc)
    status = "high" if peak >= thr["p99"] else "watch" if peak >= thr["p95"] else "normal"
    out.update({"issued": now.strftime("%Y-%m-%dT%H:00Z"), "now": round(float(L[i]), 3), "forecast": fc, "recent": recent,
                "rain_ahead": fut_rain, "status": status, "thresholds": thr})
    json.dump(out, open(OUTJ, "w"), indent=0)
    log(f"river forecast: now {L[i]:.3f} m, 48 h median {fc[-1]['p50']} m (80% {fc[-1]['p10']}-{fc[-1]['p90']}), status {status}")


if __name__ == "__main__":
    predict() if "--predict" in sys.argv else train()
