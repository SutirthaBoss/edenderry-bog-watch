"""Daily bog wetness (NDMI) for every bog, including the ~350 days a year the satellite can't see through cloud.

Train:   python scripts/11_nowcast.py            (needs series.csv and weather_bogs.json)
Predict: python scripts/11_nowcast.py --predict  (live: last 30 days and next 7, from the Open-Meteo forecast API)

Method
- Each clear Sentinel-2 reading of a bog (about 6,300 since 2018) is paired with the weather at that bog beforehand:
  rain over 7, 30 and 90 days, evapotranspiration over 30 days, the water balance (rain minus evapotranspiration)
  over 30 and 90 days, mean temperature over 7 days, the season, and the bog's most recent clear reading
  before that day (how far it was above or below normal, how many days ago, and the rain since).
- Each bog's own typical wetness is learnt only from the training years, so a bog is never "told" its answer.
- Model: gradient-boosted trees for the central estimate. The 80 % range comes from the out-of-sample errors in
  the test below (split-conformal style), so it is calibrated rather than assumed.
- Honest test: leave one whole year out at a time (2018 ... 2026), train on the rest, score the left-out year.
  Baselines: (a) the bog's average, (b) the bog's average plus the normal seasonal cycle.
  We report how far off each is, and how often the model gets the direction right
  (wetter or drier than that bog's normal for the time of year).
Out: data/models/nowcast.pkl, dashboard/data/nowcast.json
"""
import sys, json, csv, pathlib, pickle, datetime as dt, urllib.request, time
import numpy as np
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from status import step, log

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODEL = ROOT / "data/models/nowcast.pkl"
OUTJ = ROOT / "dashboard/data/nowcast.json"
Q = [0.1, 0.5, 0.9]
UA = {"User-Agent": "bogwatch-prototype/0.2"}
FEATS = ["bog_mean", "season_sin", "season_cos", "rain7", "rain30", "rain90", "et30", "wb30", "wb90", "temp7",
         "last_reading_anomaly", "days_since_last_reading", "rain_since_last_reading"]


def harm(doy):
    a = 2 * np.pi * np.asarray(doy) / 365.25
    return np.column_stack([np.sin(a), np.cos(a), np.sin(2 * a), np.cos(2 * a)])


def weather_feats(w, k):
    """features from daily arrays w (dict of lists) at index k (the day of the reading)."""
    p = np.nan_to_num(np.array(w["p"][max(0, k - 89):k + 1], float))
    e = np.nan_to_num(np.array(w["et0"][max(0, k - 89):k + 1], float))
    t = np.array([x for x in w["t"][max(0, k - 6):k + 1] if x is not None], float)
    return [p[-7:].sum(), p[-30:].sum(), p.sum(), e[-30:].sum(), p[-30:].sum() - e[-30:].sum(), p.sum() - e.sum(),
            float(t.mean()) if len(t) else 10.0]


def season(date):
    d = date.timetuple().tm_yday
    return [np.sin(2 * np.pi * d / 365.25), np.cos(2 * np.pi * d / 365.25)]


def load():
    W = json.load(open(ROOT / "data/processed/weather_bogs.json"))["bogs"]
    pos = {b: {d: i for i, d in enumerate(w["date"])} for b, w in W.items()}
    rows, prev = [], {}
    src = sorted(csv.DictReader(open(ROOT / "data/processed/series_clean.csv")), key=lambda r: (r["bog"], r["date"]))
    for r in src:
        if not r["ndmi"] or r["bog"] not in W:
            continue
        k = pos[r["bog"]].get(r["date"])
        pv = prev.get(r["bog"])
        prev[r["bog"]] = (r["date"], float(r["ndmi"]), k)
        if k is None or k < 89 or pv is None or pv[2] is None:
            continue
        d = dt.date.fromisoformat(r["date"])
        rain_since = float(np.nansum(np.array(W[r["bog"]]["p"][pv[2] + 1:k + 1], float)))
        rows.append((r["bog"], d, float(r["ndmi"]), weather_feats(W[r["bog"]], k),
                     (dt.date.fromisoformat(pv[0]), pv[1], rain_since)))
    return rows


def seasonal_baseline(bogs, dates, y, train_mask):
    """bog mean + shared seasonal harmonic, fitted on the training rows only."""
    bm = {}
    for b in set(bogs[train_mask]):
        bm[b] = float(np.mean(y[train_mask & (bogs == b)]))
    glob = float(np.mean(y[train_mask]))
    mean = np.array([bm.get(b, glob) for b in bogs])
    doy = np.array([d.timetuple().tm_yday for d in dates])
    Hm = harm(doy)
    coef, *_ = np.linalg.lstsq(np.column_stack([Hm[train_mask], np.ones(train_mask.sum())]),
                               y[train_mask] - mean[train_mask], rcond=None)
    seas = np.column_stack([Hm, np.ones(len(y))]) @ coef
    return mean, mean + seas, bm, coef


def normal_at(mean, coef, dates):
    doy = np.array([d.timetuple().tm_yday for d in dates])
    return mean + np.column_stack([harm(doy), np.ones(len(doy))]) @ np.asarray(coef)


def make_X(mean, coef, dates, wf, pv):
    s = np.array([season(d) for d in dates])
    pdates = [p[0] for p in pv]
    prev_anom = np.array([p[1] for p in pv]) - normal_at(mean, coef, pdates)
    days = np.array([min((d - p[0]).days, 365) for d, p in zip(dates, pv)])
    rain_since = np.array([p[2] for p in pv])
    return np.column_stack([mean, s, np.array(wf), prev_anom, days, rain_since])


def fit(X, y):
    from sklearn.ensemble import HistGradientBoostingRegressor
    return HistGradientBoostingRegressor(loss="absolute_error", max_iter=300, learning_rate=0.05,
                                         max_leaf_nodes=15, min_samples_leaf=30, random_state=0).fit(X, y)


def train():
    step("nowcast", "running", "pairing satellite readings with weather")
    rows = load()
    bogs = np.array([r[0] for r in rows])
    dates = np.array([r[1] for r in rows])
    y = np.array([r[2] for r in rows])
    wf = [r[3] for r in rows]
    pv = [r[4] for r in rows]
    years = np.array([d.year for d in dates])
    log(f"nowcast: {len(rows)} bog readings with weather")
    pred = np.full(len(y), np.nan)
    b_last = pred.copy()
    b_mean, b_seas = pred.copy(), pred.copy()
    per_year = []
    for yr in sorted(set(years)):
        te = years == yr
        trm = ~te
        mean, seas, _, coef = seasonal_baseline(bogs, dates, y, trm)
        X = make_X(mean, coef, dates, wf, pv)
        m = fit(X[trm], y[trm])
        pred[te] = m.predict(X[te])
        b_mean[te], b_seas[te] = mean[te], seas[te]
        b_last[te] = seas[te] + X[te, 10]      # "same anomaly as the last reading" baseline
        mae = float(np.mean(np.abs(pred[te] - y[te])))
        per_year.append({"year": int(yr), "n": int(te.sum()), "mae": round(mae, 4),
                         "mae_bog_avg": round(float(np.mean(np.abs(b_mean[te] - y[te]))), 4),
                         "mae_seasonal": round(float(np.mean(np.abs(b_seas[te] - y[te]))), 4),
                         "mae_last": round(float(np.mean(np.abs(b_last[te] - y[te]))), 4)})
        log(f"nowcast: left out {yr}: MAE {mae:.4f} vs seasonal {per_year[-1]['mae_seasonal']:.4f}")
        step("nowcast", "running", f"skill test, left out {yr}", pct=100 * (yr - 2018) / 9)
    mae = float(np.mean(np.abs(pred - y)))
    mae_m = float(np.mean(np.abs(b_mean - y)))
    mae_s = float(np.mean(np.abs(b_seas - y)))
    anom_true, anom_pred = y - b_seas, pred - b_seas
    big = np.abs(anom_true) > 0.02
    direction = float(np.mean(np.sign(anom_true[big]) == np.sign(anom_pred[big])))
    r2 = 1 - np.sum((y - pred) ** 2) / np.sum((y - y.mean()) ** 2)
    r2_anom = 1 - np.sum((anom_true - anom_pred) ** 2) / np.sum(anom_true ** 2)
    res = y - pred
    r10, r90 = float(np.quantile(res, 0.1)), float(np.quantile(res, 0.9))
    cover = float(np.mean((res >= r10) & (res <= r90)))
    yr_cover = {int(yr): round(float(np.mean((res[years == yr] >= r10) & (res[years == yr] <= r90))), 3) for yr in sorted(set(years))}
    mae_l = float(np.mean(np.abs(b_last - y)))
    skill = {"n": int(len(y)), "mae": round(mae, 4), "mae_bog_avg": round(mae_m, 4), "mae_seasonal": round(mae_s, 4),
             "mae_last": round(mae_l, 4), "improvement_vs_last": round(1 - mae / mae_l, 3),
             "band": [round(r10, 4), round(r90, 4)], "cover80_by_year": yr_cover,
             "improvement_vs_seasonal": round(1 - mae / mae_s, 3), "r2": round(float(r2), 3),
             "r2_anomaly": round(float(r2_anom), 3), "direction_right": round(direction, 3),
             "n_direction": int(big.sum()), "cover80": round(cover, 3), "per_year": per_year,
             "method": "leave-one-year-out cross-validation, 2018-2026"}
    log(f"nowcast skill: MAE {mae:.4f} (bog avg {mae_m:.4f}, seasonal {mae_s:.4f}, last-reading {mae_l:.4f}), "
        f"direction right {direction:.0%}, anomaly R2 {r2_anom:.2f}, band {r10:.3f}..{r90:.3f}, yearly cover {yr_cover}")
    # final model on all years
    allm = np.ones(len(y), bool)
    mean, seas, bm, coef = seasonal_baseline(bogs, dates, y, allm)
    X = make_X(mean, coef, dates, wf, pv)
    m = fit(X, y)
    MODEL.parent.mkdir(exist_ok=True)
    pickle.dump({"model": m, "bog_mean": bm, "seas_coef": coef.tolist(), "band": [r10, r90]}, open(MODEL, "wb"))
    out = json.load(open(OUTJ)) if OUTJ.exists() else {}
    out["skill"] = skill
    # sample of out-of-sample predictions for a scatter plot (every 4th)
    out["check"] = [[round(float(a), 3), round(float(b), 3)] for a, b in zip(y[::4], pred[::4])]
    json.dump(out, open(OUTJ, "w"))
    step("nowcast", "done", f"direction right {direction:.0%} of the time on unseen years")


def predict():
    pk = pickle.load(open(MODEL, "rb"))
    bogs = json.load(open(ROOT / "dashboard/data/bogs.geojson"))["features"]
    pts = [(b["properties"]["id"], b["properties"]["lat"], b["properties"]["lon"]) for b in bogs]
    last = {}
    for r in sorted(csv.DictReader(open(ROOT / "data/processed/series_clean.csv")), key=lambda r: r["date"]):
        if r["ndmi"]:
            last[r["bog"]] = [r["date"], round(float(r["ndmi"]), 3)]
    W = json.load(open(ROOT / "data/processed/weather_bogs.json"))["bogs"]
    r10, r90 = pk["band"]
    today = dt.date.today()
    res = {}
    for i in range(0, len(pts), 13):
        chunk = pts[i:i + 13]
        url = ("https://api.open-meteo.com/v1/forecast?latitude=" + ",".join(f"{p[1]:.4f}" for p in chunk)
               + "&longitude=" + ",".join(f"{p[2]:.4f}" for p in chunk)
               + "&daily=precipitation_sum,et0_fao_evapotranspiration,temperature_2m_mean"
               + "&past_days=92&forecast_days=8&timezone=Europe%2FDublin")
        for a in range(4):
            try:
                js = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90).read())
                break
            except Exception as e:
                if a == 3:
                    raise
                time.sleep(30)
        js = js if isinstance(js, list) else [js]
        for (bid, _, _), r in zip(chunk, js):
            d = r["daily"]
            w = {"p": d["precipitation_sum"], "et0": d["et0_fao_evapotranspiration"], "t": d["temperature_2m_mean"]}
            days = [dt.date.fromisoformat(x) for x in d["time"]]
            k0 = days.index(today)
            ks = list(range(k0 - 30, min(len(days), k0 + 8)))
            mean = pk["bog_mean"].get(bid, float(np.mean(list(pk["bog_mean"].values()))))
            ld, lv = dt.date.fromisoformat(last[bid][0]), last[bid][1]
            # rain since the last reading: archive up to its end, then the forecast API's days
            wa = W[bid]
            arch = {d_: p_ for d_, p_ in zip(wa["date"], wa["p"])}
            fcd = {x.isoformat(): (pp or 0) for x, pp in zip(days, w["p"])}
            rows = []
            for k in ks:
                rs, x = 0.0, ld + dt.timedelta(days=1)
                while x <= days[k]:
                    rs += fcd.get(x.isoformat(), arch.get(x.isoformat()) or 0)
                    x += dt.timedelta(days=1)
                rows.append((days[k], weather_feats(w, k), (ld, lv, rs)))
            dts = [r_[0] for r_ in rows]
            X = make_X(np.full(len(rows), mean), pk["seas_coef"], dts, [r_[1] for r_ in rows], [r_[2] for r_ in rows])
            normal = normal_at(np.full(len(rows), mean), pk["seas_coef"], dts)
            p50 = pk["model"].predict(X)
            res[bid] = {"days": [days[k].isoformat() for k in ks],
                        "p50": [round(float(v), 3) for v in p50],
                        "p10": [round(float(v + r10), 3) for v in p50],
                        "p90": [round(float(v + r90), 3) for v in p50],
                        "normal": [round(float(v), 3) for v in normal],
                        "today_i": ks.index(k0), "last_seen": last.get(bid)}
        time.sleep(2)
    out = json.load(open(OUTJ)) if OUTJ.exists() else {}
    out.update({"issued": today.isoformat(), "bogs": res})
    json.dump(out, open(OUTJ, "w"))
    an = [r["p50"][r["today_i"]] - r["normal"][r["today_i"]] for r in res.values()]
    log(f"nowcast today: {sum(a > 0.01 for a in an)} bogs wetter than normal, {sum(a < -0.01 for a in an)} drier")


if __name__ == "__main__":
    predict() if "--predict" in sys.argv else train()
