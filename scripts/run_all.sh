#!/usr/bin/env bash
# Rebuild everything. Full run takes ~45-60 min (mostly satellite reads). Use --live for a 10-second live-data refresh only.
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PY:-.venv/bin/python}"
if [[ "${1:-}" == "--live" ]]; then
  # daily refresh (~30 s): live readings, river forecast, bog wetness nowcast, fire weather and alerts
  $PY scripts/07_live.py
  $PY scripts/08_prepare.py
  $PY scripts/10_river.py --predict
  $PY scripts/11_nowcast.py --predict
  $PY scripts/12_impact.py
  $PY scripts/14_export.py
  exit 0
fi
rm -f dashboard/status.json
$PY scripts/01_osm.py
$PY scripts/02_bogs.py
$PY scripts/03_imagery.py
$PY scripts/04_series.py
$PY scripts/04c_qa.py
$PY scripts/04b_summary.py
$PY scripts/05_rain.py
$PY scripts/06_validate.py
$PY scripts/07_live.py
$PY scripts/08_prepare.py
$PY scripts/09_weather.py
mkdir -p data/raw/opw/x
curl -sL -o data/raw/opw/14004_S.zip https://waterlevel.ie/hydro-data/data/internet/stations/0/14004/S/Waterlevel_complete.zip
unzip -o -q data/raw/opw/14004_S.zip -d data/raw/opw/x
$PY scripts/10_river.py
$PY scripts/10_river.py --predict
$PY scripts/11_nowcast.py
$PY scripts/11_nowcast.py --predict
$PY scripts/13_wildlife.py
$PY scripts/12_impact.py
$PY scripts/14_export.py
$PY -c "import sys; sys.path.insert(0,'scripts'); from status import step; step('dashboard','done','open index.html')"
echo "Done. Serve with: python3 -m http.server 8765 --directory dashboard"
