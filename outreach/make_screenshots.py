"""Screenshots of the dashboard for emails and applications.
Needs the local server: python3 -m http.server 8765 --directory dashboard
Run: .venv/bin/python outreach/make_screenshots.py
Out: outreach/screenshots/*.jpg
"""
import pathlib
from playwright.sync_api import sync_playwright

OUT = pathlib.Path(__file__).parent / "screenshots"
OUT.mkdir(exist_ok=True)
URL = "http://localhost:8765/index.html"

with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    pg = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1.5, color_scheme="light", reduced_motion="reduce")
    pg.goto(URL, wait_until="networkidle")
    pg.wait_for_timeout(2500)

    def shot(name, selector=None, **kw):
        path = OUT / f"{name}.jpg"
        if selector:
            pg.locator(selector).screenshot(path=path, type="jpeg", quality=86, **kw)
        else:
            pg.screenshot(path=path, type="jpeg", quality=86, **kw)
        print(path.name)

    shot("01_overview")
    pg.click("#l-chg"); pg.wait_for_timeout(1200)
    shot("02_change_since_2019")
    # before/after on the bog with most re-vegetated area (tour step 3), tour card closed
    pg.click("#tourbtn"); pg.wait_for_timeout(600)
    pg.click("#tnext"); pg.wait_for_timeout(400)
    pg.click("#tnext"); pg.wait_for_timeout(1500)
    pg.click("#tclose"); pg.wait_for_timeout(300)
    pg.evaluate("window.scrollTo(0,0)"); pg.wait_for_timeout(500)
    shot("03_before_after_2019_2026", ".mapcard")
    pg.click("#zre"); pg.click("#l-now"); pg.wait_for_timeout(1200)
    shot("04_today_predicted_wetness", ".mapcard")
    pg.click("#l-tc"); pg.wait_for_timeout(500)
    shot("05_live_and_forecasts", "#live")
    shot("06_impact_carbon_trends_wildlife", "#impact")
    shot("07_bog_detail", "#bogs")
    shot("08_reviewers_evidence", "#evidence")
    shot("09_satellite_vs_ground_survey", "#trust")
    b.close()
