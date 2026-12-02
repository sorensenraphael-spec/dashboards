from pathlib import Path
import argparse, json, datetime, re
from playwright.sync_api import sync_playwright
ap=argparse.ArgumentParser()
ap.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1])
ap.add_argument("--live",action="store_true")
ap.add_argument("--screenshot",type=Path)
args=ap.parse_args()
root=args.root
url="https://sorensenraphael-spec.github.io/dashboards/"
errors=[]
with sync_playwright() as p:
    browser=p.chromium.launch(channel="msedge",headless=True)
    page=browser.new_page(viewport={"width":1500,"height":1000})
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.on("console",lambda m:errors.append(m.text) if m.type=="warning" and m.text.startswith("index by expiry:") else None)
    if not args.live:
        def serve(route):
            rel=route.request.url.split("/dashboards/",1)[1].split("?",1)[0]
            path=root/rel
            if path.is_file():route.fulfill(path=str(path))
            else:route.fulfill(status=404,body="")
        page.route("**/dashboards/**",serve)
    page.goto(url+"hog-spreads-seasonal.html?check=index-expiry-20261202",wait_until="domcontentloaded")
    page.wait_for_function("document.querySelector('#chart-idxexpiry')?.data?.length > 3",timeout=60000)
    assert page.locator("[data-idxexpiry-view] .on").get_attribute("data-v")=="index"
    assert page.locator("[data-idxexpiry-toggle] .on").get_attribute("data-u")=="usd"
    original=page.locator("#chart-fwd").evaluate("(e)=>JSON.stringify(e.data)")
    payload=page.evaluate("async () => (await (await fetch('hog_spreads_seasonal.json')).json())")
    cash=payload["forward_paths"]["index"]
    cutout=payload["forward_paths"]["cutout"]
    assert page.locator("[data-idxexpiry-cutout] button").get_attribute("aria-pressed")=="true"
    options=page.locator("#sel-idxexpiry option").evaluate_all("(els)=>els.map(e=>e.value)")
    assert len(options)==8,options
    checks=0
    for contract in options:
        page.locator("#sel-idxexpiry").select_option(contract)
        marker=next(m for m in cash["markers"] if m["contract"]==contract)
        for unit in ["usd","pct","level"]:
            page.locator(f'[data-idxexpiry-toggle] [data-u="{unit}"]').click()
            result=page.locator("#chart-idxexpiry").evaluate("(e)=>({traces:e.data,range:e.layout.xaxis.range,title:e.layout.yaxis.title.text})")
            assert result["range"]==[min(cash["anchor_date"],cutout["anchor_date"]),marker["last_trading_day"]]
            for t in result["traces"]:
                assert len(t["x"])==len(t["y"])
                assert all(result["range"][0]<=d<=marker["last_trading_day"] for d in t["x"])
            median=next(t for t in result["traces"] if t["name"]=="Index 10y median")
            ix=(datetime.date.fromisoformat(median["x"][-1])-datetime.date.fromisoformat(cash["anchor_date"])).days
            expected=cash["pct" if unit=="pct" else "usd"]["median10"][ix]+(cash["anchor_price"] if unit=="level" else 0)
            assert abs(median["y"][-1]-expected)<1e-8
            assert abs(median["y"][0]-(cash["anchor_price"] if unit=="level" else 0))<1e-8
            cutout_median=next(t for t in result["traces"] if t["name"]=="Cutout 10y median")
            assert cutout_median["x"][0]==cutout["anchor_date"]
            ci=(datetime.date.fromisoformat(cutout_median["x"][-1])-datetime.date.fromisoformat(cutout["anchor_date"])).days
            cutout_expected=cutout["pct" if unit=="pct" else "usd"]["median10"][ci]+(cutout["anchor_price"] if unit=="level" else 0)
            assert abs(cutout_median["y"][-1]-cutout_expected)<1e-8
            assert abs(cutout_median["y"][0]-(cutout["anchor_price"] if unit=="level" else 0))<1e-8
            assert "Pork cutout" in page.locator("#idxexpiry-sum").inner_text()
            checks+=1
    assert page.locator("#chart-fwd").evaluate("(e)=>JSON.stringify(e.data)")==original,"Original futures chart changed"
    page.locator("[data-idxexpiry-cutout] button").click()
    assert page.locator("[data-idxexpiry-cutout] button").get_attribute("aria-pressed")=="false"
    assert not page.locator("#chart-idxexpiry").evaluate("(e)=>e.data.some(t=>t.name==='Cutout 10y median')")
    page.locator("[data-idxexpiry-cutout] button").click()
    assert page.locator("#chart-idxexpiry").evaluate("(e)=>e.data.some(t=>t.name==='Cutout 10y median')")
    page.locator("#sel-idxexpiry").select_option(options[0])
    for view in ["both","futures","index"]:
        page.locator(f'[data-idxexpiry-view] [data-v="{view}"]').click()
        names=page.locator("#chart-idxexpiry").evaluate("(e)=>e.data.map(t=>t.name)")
        assert ("Index 10y median" in names)==(view!="futures")
        assert any(n.startswith("Futures ") and n.endswith("10y median") for n in names)==(view!="index")
    page.locator('[data-idxexpiry-view] [data-v="both"]').click()
    cb=page.locator('#year-picker input[value="2025"]')
    cb.check()
    page.wait_for_function("document.querySelector('#chart-idxexpiry').data.filter(t=>t.name==='Index 2025' || t.name==='Futures HEZ2025').every(t=>t.visible===true)")
    matching=page.locator("#chart-idxexpiry").evaluate("(e)=>e.data.filter(t=>t.name==='Index 2025' || t.name==='Futures HEZ2025')")
    assert len(matching)==2
    assert page.locator("#chart-idxexpiry").evaluate("(e)=>e.data.find(t=>t.name==='Cutout 2025').visible") is True
    cb.uncheck()
    page.wait_for_function("document.querySelector('#chart-idxexpiry').data.filter(t=>t.name==='Index 2025' || t.name==='Futures HEZ2025').every(t=>t.visible===false)")
    page.locator('[data-idxexpiry-view] [data-v="index"]').click()
    page.locator('[data-idxexpiry-toggle] [data-u="usd"]').click()
    block=page.locator('[data-section-id="hog-index-by-expiry"]')
    block.locator(".fs-btn").click()
    assert "fs-open" in block.get_attribute("class")
    page.keyboard.press("Escape")
    assert "fs-open" not in block.get_attribute("class")
    if args.screenshot:
        args.screenshot.parent.mkdir(parents=True,exist_ok=True)
        block.screenshot(path=str(args.screenshot))
    assert page.locator("#chart-idxexpiry").evaluate("(e)=>e.data.find(t=>t.name==='Cutout 2025').visible") is False
    no_cutout={**payload,"forward_paths":{k:v for k,v in payload["forward_paths"].items() if k!="cutout"}}
    page.evaluate("(d)=>window.__MD_HOG_ON_READY__(d)",no_cutout)
    assert page.locator("[data-idxexpiry-cutout] button").is_disabled()
    assert "Cutout history unavailable" in page.locator("#stamp-idxexpiry").inner_text()
    assert page.locator("#chart-idxexpiry").evaluate("(e)=>e.data.some(t=>t.name==='Index 10y median')")
    assert not errors,errors
    print(json.dumps({"status":"PASS","live":args.live,"expiry_unit_combinations":checks,"expiries":options,"views":3,"cutout_modes":checks,"cutout_toggle":"pass","missing_cutout":"pass","year_toggles":"pass","fullscreen":"pass","original_futures_preserved":True,"page_errors":errors}))
    browser.close()
