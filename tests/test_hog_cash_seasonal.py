"""Numeric/browser checks for negotiated cash seasonality against the USDA source cache."""
from pathlib import Path
import argparse,json
import numpy as np
import pandas as pd
from playwright.sync_api import sync_playwright
ap=argparse.ArgumentParser()
ap.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
ap.add_argument('--csv',type=Path,required=True)
ap.add_argument('--live',action='store_true')
ap.add_argument('--screenshot',type=Path)
a=ap.parse_args()
df=pd.read_csv(a.csv,parse_dates=['date']).sort_values('date')
df.loc[df.price.le(0),'price']=np.nan
latest=df.dropna(subset=['price']).iloc[-1]
cy=latest.date.year
errors=[]
with sync_playwright() as p:
    browser=p.chromium.launch(channel='msedge',headless=True)
    page=browser.new_page(viewport={'width':1440,'height':1100})
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.on('console',lambda m:errors.append(m.text) if m.type=='warning' and 'negotiated cash seasonal:' in m.text else None)
    if not a.live:
        def serve(route):
            rel=route.request.url.split('/dashboards/',1)[1].split('?')[0]
            path=a.root/rel
            route.fulfill(path=str(path)) if path.is_file() else route.fulfill(status=404,body='')
        page.route('**/dashboards/**',serve)
    page.goto('https://sorensenraphael-spec.github.io/dashboards/hog-spreads-seasonal.html?verify=negotiated-seasonal',wait_until='domcontentloaded')
    page.wait_for_function("document.querySelector('#chart-negseason')?.data?.length>5",timeout=60000)
    def plot(tag):
        return page.locator('#chart-'+tag).evaluate('(e)=>({data:e.data,layout:e.layout})')
    full=plot('negseason')
    assert page.locator('#negseason-year').input_value()=='2016'
    assert str(latest.date.date()) in page.locator('#negseason-through').inner_text()
    assert ('$'+f'{latest.price:.2f}/cwt') in page.locator('#negseason-summary').inner_text()
    count=0
    for tag in ['negseason','negseason-zoom']:
        for year in [cy,cy-1,2016]:
            tr=next(t for t in plot(tag)['data'] if t.get('name')==str(year))
            truth=df[df.date.dt.year.eq(year)].dropna(subset=['price'])
            truth=truth[truth.date.dt.strftime('%m-%d').ne('02-29')]
            if tag.endswith('zoom'):truth=truth[truth.date.dt.month.ge(11)]
            assert tr['customdata']==truth.date.dt.strftime('%Y-%m-%d').tolist()
            np.testing.assert_allclose(tr['y'],truth.price,atol=1e-8)
            assert tr['x']==['2001-'+d[5:] for d in tr['customdata']]
            count+=len(tr['y'])
    # Independent pandas reference, using the same specification as the shared chart.
    grid=pd.date_range('2001-01-01','2001-12-31')
    refs={}
    for year in range(cy-5,cy):
        g=df[df.date.dt.year.eq(year)].copy()
        g=g[g.date.dt.strftime('%m-%d').ne('02-29')]
        g.index=pd.to_datetime('2001-'+g.date.dt.strftime('%m-%d'))
        s=g.price.reindex(grid)
        age=pd.Series(grid,index=grid).where(s.notna()).ffill()
        refs[year]=s.ffill().where((pd.Series(grid,index=grid)-age).dt.days.le(4))
    ref=pd.DataFrame(refs)
    complete=ref.notna().sum(axis=1).eq(5)
    for trace,expected in [(full['data'][0],ref.min(axis=1)),(full['data'][1],ref.max(axis=1)),(full['data'][2],ref.median(axis=1))]:
        observed=np.array([np.nan if v is None else v for v in trace['y']])
        np.testing.assert_allclose(observed,expected.where(complete),equal_nan=True,atol=1e-8)
    assert plot('negseason-zoom')['layout']['xaxis']['range']==['2001-11-01','2001-12-31']
    page.locator('#negseason-year').select_option('2020')
    assert any(t.get('name')=='2020' for t in plot('negseason')['data'])
    assert all(not d.endswith('02-29') for t in plot('negseason')['data'] for d in t.get('customdata',[]))
    page.locator('#negseason-year').select_option('')
    assert {t['name'] for t in plot('negseason')['data'] if t.get('name','').isdigit()}=={str(cy),str(cy-1)}
    page.locator('#negseason-year').select_option('2016')
    original=plot('negseason')['data']
    check=page.locator(f'#year-picker input[value="{cy-1}"]')
    check.check();check.uncheck()
    assert plot('negseason')['data']==original
    for section in ['hog-negotiated-full-year','hog-negotiated-nov-dec']:
        block=page.locator(f'[data-section-id="{section}"]')
        block.locator('.fs-btn').click()
        assert 'fs-open' in block.get_attribute('class')
        page.keyboard.press('Escape')
        assert 'fs-open' not in block.get_attribute('class')
    if a.screenshot:
        a.screenshot.parent.mkdir(parents=True,exist_ok=True)
        page.add_style_tag(content='#year-picker {position:static !important}')
        page.locator('#negotiated-cash-seasonal').screenshot(path=str(a.screenshot))
    page.set_viewport_size({'width':390,'height':844})
    page.wait_for_function("['chart-negseason','chart-negseason-zoom'].every(id=>{const e=document.getElementById(id); return e.getBoundingClientRect().width<400 && e._fullLayout.width<=e.getBoundingClientRect().width+2})")
    if a.screenshot:
        page.locator('#negotiated-cash-seasonal').screenshot(path=str(a.screenshot.with_name(a.screenshot.stem+'_mobile.png')))
    widths=page.locator('#negotiated-cash-seasonal').evaluate('(e)=>({width:e.getBoundingClientRect().width,scroll:e.scrollWidth})')
    assert widths['scroll']<=widths['width']+2,widths
    assert not errors,errors
    print(json.dumps({'status':'PASS','live':a.live,'source_price_checks':count,'reference_days':365,'reference_years':list(range(cy-5,cy)),'date':str(latest.date.date()),'price':float(latest.price),'year_controls':'pass','fullscreen':'pass','mobile':'pass','errors':errors}))
    browser.close()
