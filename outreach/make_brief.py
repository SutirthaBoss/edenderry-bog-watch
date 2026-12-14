"""Fill the brief with your details from contact.json and print it to PDF.
Run: .venv/bin/python outreach/make_brief.py
Out: outreach/Edenderry_Bog_Watch_brief.pdf
"""
import json, pathlib
from playwright.sync_api import sync_playwright

HERE = pathlib.Path(__file__).parent
c = json.load(open(HERE / "contact.json"))
html = (HERE / "brief.html").read_text()
for k, ph in [("name", "[Your name]"), ("phone", "[phone]"), ("email", "[email]"), ("link", "[link to the dashboard]")]:
    html = html.replace(ph, c[k])
tmp = HERE / "_brief_filled.html"
tmp.write_text(html)
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    pg = b.new_page()
    pg.goto(tmp.resolve().as_uri(), wait_until="networkidle")
    pg.wait_for_timeout(800)
    pg.pdf(path=str(HERE / "Edenderry_Bog_Watch_brief.pdf"), format="A4", print_background=True, prefer_css_page_size=True)
    b.close()
tmp.unlink()
print("Edenderry_Bog_Watch_brief.pdf")
