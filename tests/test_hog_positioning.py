"""Exercise the HE CFTC seasonals in the rendered dashboard, with independent as-of calculations."""
import argparse
import json
from bisect import bisect_right
from datetime import date, timedelta
from pathlib import Path
from statistics import median, quantiles
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright

ap = argparse.ArgumentParser()
ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
ap.add_argument("--assets", type=Path)
ap.add_argument("--screens", type=Path)
ap.add_argument("--live", action="store_true")
args = ap.parse_args()
base = "https://sorensenraphael-spec.github.io/dashboards/"
data = json.loads((args.root/"hog_spreads_seasonal.json").read_text(encoding="utf-8"))["positioning"]
errors = []


def serve(route):
    path = urlparse(route.request.url).path.removeprefix("/dashboards/")
    local = args.root/path
    if not local.is_file() and args.assets:
        local = args.assets/path
    if local.is_file():
        route.fulfill(path=str(local))
    else:
        route.fulfill(status=404, body="")


def chart(tag):
    return page.locator("#chart-mm-"+tag).evaluate("""el => el.data.map(t => ({
        name:t.name, x:t.x, y:t.y, dates:t.customdata, visible:t.visible}))""")


def check(tag, rows, percent):
    series = chart(tag)
    cy = int(rows[-1]["date"][:4])
    dates = [date.fromisoformat(r["date"]) for r in rows]
    def value(r):
        n = r["long"]-r["short"] if tag == "net" else r["spread"]
        return n*100/r["oi"] if percent else n
    seen = 0
    for trace in series[3:]:
        actual = [r for r in rows if r["date"][:4] == trace["name"]]
        assert trace["dates"] == [r["date"] for r in actual]
        assert trace["x"] == ["2000-"+r["date"][5:] for r in actual]
        assert trace["y"] == [value(r) for r in actual]
        seen += len(actual)
    assert seen == len(rows)
    assert series[-1]["visible"] and series[-1]["name"] == str(cy)
    assert len(series[2]["y"]) == 366
    for i in range(366):
        sample = []
        for year in range(cy-1,cy-11,-1):
            day = date(2000,1,1)+timedelta(days=i)
            try:
                target = day.replace(year=year)
            except ValueError:
                target = date(year,2,28)
            idx = bisect_right(dates,target)-1
            sample.append(value(rows[idx]) if idx>=0 and (target-dates[idx]).days <= 7 else None)
        band = quantiles(sample[:5],method="inclusive") if None not in sample[:5] else [None]*3
        expected = [band[0],band[2],median(sample) if None not in sample else None]
        for trace, truth in zip(series, expected):
            got = trace["y"][i]
            assert got == truth or abs(got-truth)<1e-8, (tag,i,got,truth)


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge",headless=True)
    page = browser.new_page(viewport={"width":1440,"height":1040})
    page.on("pageerror",lambda err:errors.append(str(err)))
    page.on("console",lambda m:errors.append(m.text) if "CFTC positioning" in m.text else None)
    if not args.live:
        page.route("**/dashboards/**",serve)
    page.goto(base+"hog-spreads-seasonal.html?check=cot-v1#hog-positioning",wait_until="domcontentloaded")
    page.wait_for_function("document.querySelector('#chart-mm-spread')?.data?.length > 10 || document.getElementById('cot-through').textContent.includes('unavailable') || document.querySelector('#chart-negseason')?.data?.length",timeout=45000)
    assert not errors, errors
    page.wait_for_timeout(650)
    assert page.locator("#cot-report").input_value()=="futures"
    assert page.locator("#cot-count").get_attribute("aria-pressed")=="true"
    assert page.locator("#chart-QV").evaluate("el => el.data.length")>5
    assert page.locator("#chart-negseason").evaluate("el => el.data.length")>5
    section = page.locator("#hog-positioning")
    print(page.locator("#cot-through").inner_text(),flush=True)
    def layout(label):
        page.wait_for_timeout(450)
        pos = section.bounding_box()
        pick = page.locator("#year-picker").bounding_box()
        print(label,"section",pos,"picker",pick, flush=True)
        if args.screens:
            page.screenshot(path=str(args.screens/(label+".png")))
        assert pos["y"]>=pick["height"]-1
        for card in section.locator(".chart-block").all():
            box = card.bounding_box()
            assert box["x"]>=0 and box["x"]+box["width"]<=page.viewport_size["width"]+1
            assert card.evaluate("el => el.scrollWidth <= el.clientWidth+2")
    layout("desktop")
    for report in ("futures","combined"):
        page.locator("#cot-report").select_option(report)
        rows = data[report]["rows"]
        assert rows[-1]["date"] in page.locator("#cot-through").inner_text()
        for pct in (False, True):
            page.locator("#cot-"+("pct" if pct else "count")).click()
            for tag in ("net","spread"):
                check(tag,rows,pct)
    page.locator('#year-picker input[value="2016"]').check()
    page.locator("#cot-report").select_option("futures")
    page.locator("#cot-count").click()
    for tag in ("net","spread"):
        assert next(t for t in chart(tag) if t["name"]=="2016")["visible"]
        card = page.locator('[data-section-id="hog-mm-'+tag+'"]')
        card.locator(".fs-btn").click()
        assert "fs-open" in card.get_attribute("class")
        page.keyboard.press("Escape")
        assert "fs-open" not in card.get_attribute("class")
    page.locator('#year-picker input[value="2016"]').uncheck()
    assert not next(t for t in chart("net") if t["name"]=="2016")["visible"]
    page.set_viewport_size({"width":390,"height":844})
    page.wait_for_timeout(800)
    page.locator("#cot-pct").evaluate("el=>el.click()")
    section.evaluate("el=>el.scrollIntoView()")
    layout("phone")
    assert page.locator("#year-picker").bounding_box()["height"]<=100
    assert not errors, errors
    print("PASS: both reports, both units, all observations and daily benchmarks, year controls, full-screen, Q/V and cash.")
    browser.close()
