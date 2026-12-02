from pathlib import Path
import argparse, json, datetime
from playwright.sync_api import sync_playwright
ap=argparse.ArgumentParser()
ap.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1])
ap.add_argument("--live",action="store_true")
ap.add_argument("--screenshot",type=Path)
ap.add_argument("--cash-view",choices=["negotiated","cutout"],default="negotiated")
args=ap.parse_args()
root=args.root
key=args.cash_view
label="Negotiated cash" if key=="negotiated" else "Cutout"
url="https://sorensenraphael-spec.github.io/dashboards/"
errors=[]
with sync_playwright() as p:
    browser=p.chromium.launch(channel="msedge",headless=True)
    page=browser.new_page(viewport={"width":1550,"height":1000})
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.on("console",lambda m:errors.append(m.text) if m.type=="warning" and m.text.startswith("index by expiry:") else None)
    if not args.live:
        def serve(route):
            rel=route.request.url.split("/dashboards/",1)[1].split("?",1)[0]
            path=root/rel
            if path.is_file():route.fulfill(path=str(path))
            else:route.fulfill(status=404,body="")
        page.route("**/dashboards/**",serve)
    page.goto(url+"hog-spreads-seasonal.html?check=negotiated-cash",wait_until="domcontentloaded")
    page.wait_for_function("document.querySelector('#chart-idxexpiry')?.data?.length > 3",timeout=60000)
    assert page.locator("[data-idxexpiry-view] .on").get_attribute("data-v")=="negotiated"
    page.locator(f'[data-idxexpiry-view] [data-v="{key}"]').click()
    original=page.locator("#chart-fwd").evaluate("(e)=>JSON.stringify(e.data)")
    payload=page.evaluate("async () => (await (await fetch('hog_spreads_seasonal.json')).json())")
    source=payload["forward_paths"][key]
    options=page.locator("#sel-idxexpiry option").evaluate_all("(els)=>els.map(e=>e.value)")
    assert len(options)==8,options
    checks=0
    for contract in options:
        page.locator("#sel-idxexpiry").select_option(contract)
        marker=next(m for m in source["markers"] if m["contract"]==contract)
        for unit in ["usd","pct","level"]:
            page.locator(f'[data-idxexpiry-toggle] [data-u="{unit}"]').click()
            result=page.locator("#chart-idxexpiry").evaluate("(e)=>({traces:e.data,range:e.layout.xaxis.range})")
            assert result["range"]==[source["anchor_date"],marker["last_trading_day"]]
            assert all(t["name"].startswith(label+" ") for t in result["traces"]),"Unexpected series in standalone view"
            for t in result["traces"]:
                assert len(t["x"])==len(t["y"])
                assert all(source["anchor_date"]<=d<=marker["last_trading_day"] for d in t["x"])
            median=next(t for t in result["traces"] if t["name"]==label+" 10y median")
            ix=(datetime.date.fromisoformat(median["x"][-1])-datetime.date.fromisoformat(source["anchor_date"])).days
            expected=source["pct" if unit=="pct" else "usd"]["median10"][ix]+(source["anchor_price"] if unit=="level" else 0)
            assert abs(median["y"][-1]-expected)<1e-8
            assert abs(median["y"][0]-(source["anchor_price"] if unit=="level" else 0))<1e-8
            summary=page.locator("#idxexpiry-sum").inner_text()
            assert "Cash index" not in summary and "futures" not in summary
            if key=="negotiated":
                assert format(source["anchor_price"],".2f") in summary
                assert format(source["head_count"],",") in summary
            checks+=1
    assert page.locator("#chart-fwd").evaluate("(e)=>JSON.stringify(e.data)")==original
    page.locator("#sel-idxexpiry").select_option(options[0])
    for view in ["index","both","futures","cutout","negotiated"]:
        page.locator(f'[data-idxexpiry-view] [data-v="{view}"]').click()
        names=page.locator("#chart-idxexpiry").evaluate("(e)=>e.data.map(t=>t.name)")
        assert ("Index 10y median" in names)==(view in ["index","both"])
        assert ("Cutout 10y median" in names)==(view=="cutout")
        assert ("Negotiated cash 10y median" in names)==(view=="negotiated")
        assert any(n.startswith("Futures ") and n.endswith("10y median") for n in names)==(view in ["both","futures"])
    page.locator(f'[data-idxexpiry-view] [data-v="{key}"]').click()
    cb=page.locator('#year-picker input[value="2025"]')
    cb.check()
    page.wait_for_function("(label)=>document.querySelector('#chart-idxexpiry').data.find(t=>t.name===label+' 2025').visible===true",arg=label)
    cb.uncheck()
    page.wait_for_function("(label)=>document.querySelector('#chart-idxexpiry').data.find(t=>t.name===label+' 2025').visible===false",arg=label)
    page.locator('[data-idxexpiry-toggle] [data-u="usd"]').click()
    block=page.locator('[data-section-id="hog-index-by-expiry"]')
    block.locator(".fs-btn").click()
    assert "fs-open" in block.get_attribute("class")
    page.keyboard.press("Escape")
    assert "fs-open" not in block.get_attribute("class")
    if args.screenshot:
        args.screenshot.parent.mkdir(parents=True,exist_ok=True)
        block.screenshot(path=str(args.screenshot))
    only_source={**payload,"forward_paths":{k:v for k,v in payload["forward_paths"].items() if k not in ["index","cutout","negotiated"] or k==key}}
    page.route("**/hog_spreads_seasonal.json*",lambda route:route.fulfill(json=only_source))
    page.reload(wait_until="domcontentloaded")
    page.wait_for_function("document.querySelector('#sel-idxexpiry')?.options.length===8")
    page.locator(f'[data-idxexpiry-view] [data-v="{key}"]').click()
    page.wait_for_function("(label)=>document.querySelector('#chart-idxexpiry')?.data?.some(t=>t.name===label+' 10y median')",arg=label)
    no_source={**payload,"forward_paths":{k:v for k,v in payload["forward_paths"].items() if k!=key}}
    page.unroute("**/hog_spreads_seasonal.json*")
    page.route("**/hog_spreads_seasonal.json*",lambda route:route.fulfill(json=no_source))
    page.reload(wait_until="domcontentloaded")
    page.wait_for_function("document.querySelector('#sel-idxexpiry')?.options.length===8")
    page.locator(f'[data-idxexpiry-view] [data-v="{key}"]').click()
    page.wait_for_function("document.querySelector('#stamp-idxexpiry')?.textContent.includes('history unavailable')")
    assert page.locator("#chart-idxexpiry").evaluate("(e)=>!e.data")
    page.locator('[data-idxexpiry-view] [data-v="index"]').click()
    assert page.locator("#chart-idxexpiry").evaluate("(e)=>e.data.some(t=>t.name==='Index 10y median')")
    assert not errors,errors
    print(json.dumps({"status":"PASS","live":args.live,"series":key,"expiry_unit_cases":checks,"views":5,"standalone":True,"missing_data":"pass","year_toggles":"pass","fullscreen":"pass","original_futures_preserved":True,"page_errors":errors}))
    browser.close()
