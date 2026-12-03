"""Browser/numeric regression for actual levels and selectable seasonal starts."""
from pathlib import Path
import argparse, datetime as dt, json, statistics
from playwright.sync_api import sync_playwright
ap=argparse.ArgumentParser()
ap.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
ap.add_argument('--data',type=Path)
ap.add_argument('--live',action='store_true')
ap.add_argument('--screenshot',type=Path)
a=ap.parse_args()
url='https://sorensenraphael-spec.github.io/dashboards/'
errors=[]
with sync_playwright() as p:
    browser=p.chromium.launch(channel='msedge',headless=True)
    page=browser.new_page(viewport={'width':1550,'height':1100})
    page.on('pageerror',lambda e:errors.append(str(e)))
    if not a.live:
        def serve(route):
            rel=route.request.url.split('/dashboards/',1)[1].split('?')[0]
            path=a.data if rel=='hog_spreads_seasonal.json' and a.data else a.root/rel
            route.fulfill(path=str(path)) if path.is_file() else route.fulfill(status=404,body='')
        page.route('**/dashboards/**',serve)
    page.goto(url+'hog-spreads-seasonal.html?verify=absolute-dates',wait_until='domcontentloaded')
    page.wait_for_function("document.querySelector('#chart-idxexpiry')?.data?.length>3",timeout=60000)
    payload=page.evaluate("async()=>await(await fetch('hog_spreads_seasonal.json')).json()")
    F=payload['forward_paths']
    original=page.locator('#chart-fwd').evaluate('(e)=>JSON.stringify(e.data)')
    def plot(tag):return page.locator('#chart-'+tag).evaluate('(e)=>({data:e.data,layout:e.layout})')
    def selectunit(tag,u):page.locator(f'[data-{tag}-toggle] [data-u="{u}"]').click()
    def current(tag):return next(t for t in plot(tag)['data'] if t.get('name','').endswith('current (observed)'))
    def verify_raw(tag,sources):
        result=plot(tag)
        rows={r['label']:r for src in sources for r in src['history']['years']}
        n=0
        for t in result['data']:
            if t.get('name') not in rows:continue
            row=rows[t['name']]; truth=dict(zip(row['dates'],row['values']))
            for date,value in zip(t['customdata'],t['y']):assert abs(truth[date]-value)<1e-8,(t['name'],date,value,truth[date])
            n+=1
        assert n>0
        assert result['layout']['yaxis']['title']['text']=='Actual price ($/cwt)'
    checks=0
    # All futures/cash selectors in the original path chart.
    keys=page.locator('#sel-fwd option').evaluate_all('(e)=>e.map(o=>o.value)')
    for key in keys:
        page.locator('#sel-fwd').select_option(key)
        selectunit('fwd','absolute')
        verify_raw('fwd',[F[key]])
        assert abs(current('fwd')['y'][-1]-F[key]['anchor_price'])<1e-8
        checks+=1
    # Standalone and combined views, each expiry, raw price comparison.
    selectunit('idxexpiry','absolute')
    options=page.locator('#sel-idxexpiry option').evaluate_all('(e)=>e.map(o=>o.value)')
    for contract in options:
        page.locator('#sel-idxexpiry').select_option(contract)
        fut=next(v for v in F.values() if v.get('contract')==contract)
        for view,sources in [('index',[F['index']]),('cutout',[F['cutout']]),('negotiated',[F['negotiated']]),('futures',[fut]),('both',[F['index'],fut])]:
            page.locator(f'[data-idxexpiry-view] [data-v="{view}"]').click()
            verify_raw('idxexpiry',sources)
            checks+=1
    page.locator('[data-idxexpiry-view] [data-v="negotiated"]').click()
    page.locator('#sel-idxexpiry').select_option(options[0])
    page.locator('#sel-fwd').select_option(keys[0])
    page.locator('#path-jan1').click()
    start=page.locator('#path-start').input_value()
    assert start.endswith('-01-01')
    for tag in ['fwd','idxexpiry']:
        result=plot(tag)
        assert result['layout']['xaxis']['range'][0]==start
        assert len(current(tag)['x'])>50
        assert max(current(tag)['x'])<=page.locator('#path-start').get_attribute('max')
    # Independently verify Jan 1 median against raw historical prices.
    src=F['negotiated']; expected=[]
    startday=dt.date.fromisoformat(start)
    for row in src['history']['years']:
        if row['shift']>10:continue
        anchor=startday.replace(year=startday.year-row['shift'])
        prior=[(dt.date.fromisoformat(d),v) for d,v in zip(row['dates'],row['values']) if dt.date.fromisoformat(d)<=anchor]
        if prior and (anchor-prior[-1][0]).days<=5:expected.append(prior[-1][1])
    med=next(t for t in plot('idxexpiry')['data'] if t['name']=='Negotiated cash 10y median')
    assert abs(med['y'][0]-statistics.median(expected))<1e-8
    # Delta and percentage anchor to the selected date, not the latest price.
    for unit in ['usd','pct','level']:
        selectunit('idxexpiry',unit)
        t=current('idxexpiry')
        cr=src['history']['current']
        base=next(v for d,v in reversed(list(zip(cr['dates'],cr['values']))) if d<=start)
        assert abs(t['y'][0]-(base if unit=='level' else 0))<1e-8
        expected_last=src['anchor_price'] if unit=='level' else (100*(src['anchor_price']/base-1) if unit=='pct' else src['anchor_price']-base)
        assert abs(t['y'][-1]-expected_last)<1e-8
        assert len(t['x'])>50
    page.locator('#path-start').fill(start[:4]+'-06-01')
    page.locator('#path-start').dispatch_event('change')
    assert plot('fwd')['layout']['xaxis']['range'][0]==start[:4]+'-06-01'
    assert plot('idxexpiry')['layout']['xaxis']['range'][0]==start[:4]+'-06-01'
    # Earliest supported date: missing listing history stays absent for change mode.
    earliest=page.locator('#path-start').get_attribute('min')
    page.locator('#path-start').fill(earliest)
    page.locator('#path-start').dispatch_event('change')
    selectunit('fwd','usd')
    assert not any(t.get('name','').endswith('current (observed)') for t in plot('fwd')['data'])
    selectunit('fwd','absolute')
    assert len(current('fwd')['x'])>50
    # Year controls and fullscreen still apply to dated absolute paths.
    page.locator('#path-jan1').click();selectunit('idxexpiry','absolute')
    cb=page.locator('#year-picker input[value="2025"]');cb.check()
    page.wait_for_function("document.querySelector('#chart-idxexpiry').data.find(t=>t.name==='Negotiated cash 2025').visible===true")
    cb.uncheck()
    page.wait_for_function("document.querySelector('#chart-idxexpiry').data.find(t=>t.name==='Negotiated cash 2025').visible===false")
    block=page.locator('[data-section-id="hog-index-by-expiry"]')
    block.locator('.fs-btn').click();assert 'fs-open' in block.get_attribute('class')
    page.keyboard.press('Escape')
    if a.screenshot:
        a.screenshot.parent.mkdir(parents=True,exist_ok=True)
        page.locator('.path-date-controls').scroll_into_view_if_needed()
        page.screenshot(path=str(a.screenshot))
    page.locator('#path-today').click();selectunit('fwd','usd')
    # Year visibility may change above; compare all values and dates instead.
    old=json.loads(original);new=plot('fwd')['data']
    assert [(t.get('x'),t.get('y')) for t in old]==[(t.get('x'),t.get('y')) for t in new]
    assert not errors,errors
    print(json.dumps({'status':'PASS','absolute_selector_cases':checks,'Jan1_median':'source-verified','custom_date':'pass','missing_anchor':'pass','year_controls':'pass','fullscreen':'pass','today_delta_regression':'pass','errors':errors}))
    browser.close()
