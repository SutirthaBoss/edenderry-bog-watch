# Edenderry Bog Watch

An independent, open-data monitor of the raised bogs around Edenderry, Co. Offaly. It answers one question: **are the cutaway bogs getting wetter since Bord na Móna stopped milling peat?**

It combines every clear Sentinel-2 satellite pass since 2018 with OpenStreetMap bog outlines, Met Éireann rainfall, live OPW river levels and an NPWS ground survey, and presents them in one interactive dashboard (`dashboard/index.html`).

## Live site

The dashboard is a static site, published free on GitHub Pages from `dashboard/`. The workflow in `.github/workflows/site.yml` runs `scripts/run_all.sh --live` every morning at 06:00 UTC, commits the new data, and republishes the site. Run it by hand from the repository's **Actions** tab (**Refresh data and publish site** → **Run workflow**).

Big raw downloads (`data/raw/`) are not in the repository; the full rebuild fetches them again.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

```bash
scripts/run_all.sh            # full rebuild, ~60-75 min
```

```bash
scripts/run_all.sh --live     # daily refresh: live readings, river forecast, bog wetness nowcast, fire weather, alerts, ~15 s
```

```bash
python3 -m http.server 8765 --directory dashboard   # then open http://localhost:8765 (build.html shows progress)
```

## Pipeline

| Script | What it does | Output |
|---|---|---|
| `01_osm.py` | Bogs, wetlands, peat cutting, canal, rivers, roads, towns from OpenStreetMap (Overpass, with mirror fallback) | `data/raw/osm.json` |
| `02_bogs.py` | Dissolves OSM bog polygons into 39 study areas ≥ 80 ha, names them from OSM or the nearest village | `bogs.geojson` |
| `03_imagery.py` | Clearest summer true-colour view of each year 2018–2026 (gaps at swath edges filled from a second pass) | `img/tc_*.jpg` |
| `04_series.py` | Every pass < 60 % cloud: per-bog NDVI, NDMI and bare-peat share, cloud-masked with the L2A scene classification; yearly summer wetness maps | `series.csv`, `img/wet_*.png` |
| `04c_qa.py` | Quality control: drops impossible values, per-bog outliers (> 4 robust SD) and frost/snow dates | `series_clean.csv`, `series.json`, `qa.json` |
| `04b_summary.py` | May–Sep medians per bog and year | `summer.json` |
| `05_rain.py` | Monthly rainfall, Mullingar and Gurteen (nearest active Met Éireann stations) | `rain.json` |
| `06_validate.py` | Compares satellite wetness with NPWS 2023 ecotope mapping at Cloncrow Bog | `validation.json` |
| `07_live.py` | Live OPW river levels, Met Éireann observations and HARMONIE forecast, Open-Meteo soil moisture | `live.json` |
| `08_prepare.py` | Projects map layers onto the image grid as SVG paths | `mapgeo.json` |
| `09_weather.py` | Open-Meteo reanalysis: daily weather at every bog since 2017, hourly Figile catchment rain since 2012 | `weather_*.json` |
| `10_river.py` | Figile River 6–48 h forecast (gradient boosting, calibrated 80 % range); trained 2012–21, calibrated 2022, tested 2023 onward. `--predict` for live | `river.json`, `data/models/river.pkl` |
| `11_nowcast.py` | Daily wetness per bog between satellite passes, tested leave-one-year-out. `--predict` for the last 30 days and next 7 | `nowcast.json`, `data/models/nowcast.pkl` |
| `12_impact.py` | Carbon (IPCC Tier 1, three scenarios), recovery trends with 95 % CI, Fire Weather Index, alerts | `impact.json` |
| `13_wildlife.py` | GBIF occurrence records and bog specialist species inside each bog | `wildlife.json` |
| `14_export.py` | One row per bog with every headline number | `bog_results.csv` |

### Model test results (on data the models never saw)

- **Bog wetness nowcast** (6,198 readings, each year left out in turn): mean error 0.044 NDMI against 0.059 for "normal for the time of year" and 0.048 for "same as the last reading"; direction right 78 %; 80 % range held 79 %.
- **River forecast** (2023–2026): 24 h error 2.3 cm against 3.8 cm for "no change"; on rising rivers 6 cm against 19 cm. With realistic rain-forecast error the gain falls to 26 % at 24 h and 10 % at 48 h.
- **Fire Weather Index** code reproduces the Van Wagner (1987) reference case exactly.

## Data sources and licences

| Source | Used for | Licence |
|---|---|---|
| Copernicus Sentinel-2 L2A Collection 1, via Element 84 Earth Search (AWS Open Data) | Imagery, wetness, greenness | Copernicus open licence: credit "Contains modified Copernicus Sentinel data" |
| OpenStreetMap | Bog outlines and names, canal, rivers, roads, towns | ODbL: credit "© OpenStreetMap contributors" |
| Met Éireann | Monthly rainfall, hourly observations, HARMONIE forecast | CC BY 4.0 |
| OPW waterlevel.ie | River levels (provisional, 15-minute) | OPW terms: provisional data, credit OPW |
| NPWS Raised Bog Support 2023–25 (data.gov.ie) | Ground-truth ecotope map, Cloncrow Bog | CC BY 4.0 |
| Open-Meteo | Soil moisture, weather history (ERA5 reanalysis) and forecasts for the models | CC BY 4.0 |
| OPW hydro-data | Full Clonbulloge (14004) level record since 1972, for the river model | OPW terms, credit OPW |
| GBIF.org (incl. National Biodiversity Data Centre) | Wildlife records per bog | Mixed CC0 / CC BY / CC BY-NC per dataset; cite GBIF.org |
| IPCC 2013 Wetlands Supplement; EPA National Inventory Document 2026 | Emission factors for the carbon estimate | Published reports, cited |
| TCD Irish Peat Soils Map (data.gov.ie) | Checked peat extent: about 9,800 ha of raised bog within 10 km of Edenderry | CC BY 4.0 |

Checked and **not usable**: the Edenderry and Clonsast Met Éireann stations closed between 1988 and 2021, and CSO EAP08 has only national totals.

## Known limits

- NDMI is a surface-moisture index, not a measurement of the water table.
- Summers differ in rainfall (2018 was a drought), so changes are compared alongside Mullingar summer rainfall.
- OSM outlines include some field and forest edges, and some peat areas are not mapped in OSM at all.
- Validation: at Cloncrow the index clearly separates the wettest, actively growing bog (sub-central) from drier zones, but does not order the drier zones finely.
- The live snapshot is a snapshot. A hosted page cannot call outside APIs, so a scheduled task runs `run_all.sh --live` every morning and republishes the data files.
- The carbon figure is an indicative IPCC Tier 1 estimate with a wide range (including possible net zero benefit on nutrient-rich deep cutaway), not a verified credit. Re-vegetation is used as a proxy for rewetting.
- The river model was tested with the rain that actually fell; real forecasts are less certain, so it is most useful for the next 24 hours. It is not an official OPW warning.
- Wildlife records reflect survey effort as well as presence.
