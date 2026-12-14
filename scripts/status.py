"""Tiny progress reporter: writes dashboard/status.json, which dashboard/build.html polls."""
import json, time, pathlib, threading

ROOT = pathlib.Path(__file__).resolve().parent.parent
FILE = ROOT / "dashboard/status.json"
_lock = threading.Lock()

STEPS = [
    ("osm", "Bog names and outlines from OpenStreetMap"),
    ("bogs", "Bog study areas around Edenderry"),
    ("imagery", "Sentinel-2 true colour and wetness maps"),
    ("series", "Monthly greenness and wetness per bog, 2018–2026"),
    ("rain", "Met Éireann rainfall history"),
    ("validate", "Check against NPWS ground surveys"),
    ("live", "Live river, weather and soil snapshot"),
    ("weather", "Weather history for the prediction models"),
    ("nowcast", "Daily bog wetness prediction (with skill test)"),
    ("river", "Figile River 48-hour forecast (with skill test)"),
    ("impact", "Carbon, recovery trends, fire exposure and alerts"),
    ("wildlife", "Wildlife records per bog (GBIF)"),
    ("dashboard", "Dashboard"),
]


def _load():
    try:
        return json.loads(FILE.read_text())
    except Exception:
        return {"steps": {k: {"label": l, "state": "todo"} for k, l in STEPS},
                "order": [k for k, _ in STEPS], "log": [], "images": []}


def _save(s):
    s["updated"] = time.strftime("%H:%M:%S")
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(s))
    tmp.replace(FILE)


def step(key, state, detail=None, pct=None):
    with _lock:
        s = _load()
        label = dict(STEPS).get(key, key)
        st = s["steps"].setdefault(key, {"label": label})
        if key not in s["order"]:
            s["order"].insert(max(0, len(s["order"]) - 1), key)
        st["state"] = state
        if detail is not None:
            st["detail"] = detail
        if pct is not None:
            st["pct"] = round(pct, 1)
        _save(s)


def log(msg):
    print(msg, flush=True)
    with _lock:
        s = _load()
        s["log"] = (s["log"] + [time.strftime("%H:%M:%S ") + msg])[-60:]
        _save(s)


def image(path, caption):
    with _lock:
        s = _load()
        s["images"] = [i for i in s["images"] if i["src"] != path] + [{"src": path, "caption": caption}]
        _save(s)


def reset():
    with _lock:
        s = _load()
        _save(s)
