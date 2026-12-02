/* Fixed December MATIF/CBOT pairs over two calendar years. */
(async function () {
  'use strict';
  const $ = id => document.getElementById(id), root = $('chart-decdec');
  if (!root) return;
  const pair = y => 'Dec ' + y + ' / Dec ' + y;
  const quantile = (a, q) => {
    a = [...a].sort((x,y) => x-y); const i = (a.length-1)*q;
    return a[Math.floor(i)] + (a[Math.ceil(i)]-a[Math.floor(i)])*(i%1);
  };
  try {
    const response = await fetch('wheat/december_spread.json', {cache:'no-store'});
    if (!response.ok) throw Error('December/December spread data unavailable.');
    const data = await response.json();
    if (data.schemaVersion !== 1 || !data.series?.length) throw Error('Unexpected December spread data format.');
    const current = data.currentYear, series = data.series;
    root.replaceChildren();
    const selected = new Set(series.filter(s => s.year >= current-5).map(s => s.year));
    const latestSeries = series.find(s => s.year === current);
    function render() {
      const unit = $('unit').value, label = unit === 'eur' ? 'EUR/t' : 'USD/t';
      const change = $('decdec-mode').value === 'change', daily = $('decdec-frequency').value === 'daily';
      const reference = $('history').value, windowMode = $('decdec-window').value;
      let history = series.filter(s => s.complete);
      if (reference === 'recent10') history = history.slice(-10);
      else if (reference === 'post2010') history = history.filter(s => s.year >= 2010);
      const anchor = s => change ? (daily ? s.points[0] : s.weeks[0])[unit] : 0;
      const byWeek = new Map();
      for (const s of history) for (const p of s.weeks) {
        if (!byWeek.has(p.x)) byWeek.set(p.x, []);
        byWeek.get(p.x).push(p[unit]-anchor(s));
      }
      const band = [...byWeek].sort((a,b) => a[0]-b[0]).filter(([,a]) => a.length >= 3);
      const traces = [];
      if (band.length) for (const [q,name,fill] of [[.25,'',false],[.75,'Historical 25–75%',true],[.5,'Historical median',false]]) {
        traces.push({x:band.map(p=>p[0]), y:band.map(p=>quantile(p[1],q)), type:'scatter', mode:'lines', name,
          showlegend:q!==.25, hoverinfo:'skip', line:{color:'#8fcbd3',width:q===.5?2.5:0,dash:'dot'},
          ...(fill?{fill:'tonexty',fillcolor:'rgba(99,165,183,.13)'}:{})});
      }
      for (const s of series.filter(s => selected.has(s.year))) {
        const points = daily ? s.points : s.weeks, x=[], y=[], dates=[];
        points.forEach((p,i) => {
          if (i && p.x-points[i-1].x>8) {x.push((p.x+points[i-1].x)/2); y.push(null); dates.push('');}
          x.push(p.x); y.push(p[unit]-anchor(s)); dates.push(daily?p.date:p.first+' to '+p.last);
        });
        traces.push({x,y,customdata:dates,type:'scatter',mode:'lines+markers',connectgaps:false,
          name:pair(s.year)+(s.year===current?' · next year':''),
          line:{color:s.year===current?'#ff806b':undefined,width:s.year===current?3:1.4},
          marker:{size:points.length<30?7:daily?2:3},
          hovertemplate:'%{customdata}<br>%{y:.2f} '+label+'<extra>'+pair(s.year)+'</extra>'});
      }
      const xs=traces.flatMap(t=>t.x);
      const range=windowMode==='available'&&xs.length?[Math.max(0,Math.min(...xs)-3),Math.min(731,Math.max(...xs)+3)]:[0,731];
      const ticks=[0,91,182,274,366,457,548,640,701];
      Plotly.react(root,traces,{
        paper_bgcolor:'#141821',plot_bgcolor:'#141821',font:{family:'system-ui',color:'#b7c0cc',size:13},
        margin:{l:66,r:18,t:24,b:90},
        xaxis:{range,tickvals:ticks,ticktext:['Jan Y−1','Apr Y−1','Jul Y−1','Oct Y−1','Jan Y','Apr Y','Jul Y','Oct Y','Dec Y'],
          title:'Y = December delivery year · preceding year then delivery year',gridcolor:'#252c37'},
        yaxis:{title:(change?'Change · ':'')+label,gridcolor:'#252c37',zerolinecolor:'#596372'},
        shapes:[{type:'line',x0:366,x1:366,y0:0,y1:1,yref:'paper',line:{color:'#69788d',width:1,dash:'dash'}}],
        legend:{orientation:'h',y:-.24},uirevision:[unit,change,daily,reference,windowMode,[...selected]].join(':'),
        annotations:xs.length?[]:[{text:'Select a December pair to display',xref:'paper',yref:'paper',x:.5,y:.5,showarrow:false}]
      },{responsive:true,displaylogo:false});
      const latest=latestSeries?.points.at(-1);
      $('decdec-status').textContent=latest?pair(current)+' · '+(latest[unit]>0?'+':'')+latest[unit].toFixed(2)+' '+label:pair(current)+' · no matched data';
      const sample=latest?history.map(s=>s.weeks.find(p=>p.w===Math.floor(latest.x/7))?.[unit]).filter(Number.isFinite):[];
      const pct=sample.length>=3?Math.round(100*(sample.filter(v=>v<latest[unit]).length+.5*sample.filter(v=>v===latest[unit]).length)/sample.length)+'% (n='+sample.length+')':'unavailable';
      $('caption-decdec').textContent=(latest?'December '+current+' vs December '+current+' follows January '+(current-1)+' through expiry in '+current+'. Latest match '+latest.date+'; '+latestSeries.points.length+' matched days since '+latestSeries.points[0].date+'. Same-week level percentile: '+pct+'. ':'')+
        history.length+' completed reference seasons'+(history.length?' ('+history[0].year+'–'+history.at(-1).year+')':'')+'. '+(change?'Changes start at each line’s first available '+(daily?'daily settlement':'weekly mean')+'; partial histories can have different anchors. ':'')+
        'Source dates: MATIF '+data.sources.matifAsOf+', CBOT '+data.sources.cbotAsOf+', FX '+data.sources.fxAsOf+'.';
    }
    for (const s of series) {
      const label=document.createElement('label'), input=document.createElement('input');
      input.type='checkbox'; input.checked=selected.has(s.year); input.dataset.year=s.year;
      input.addEventListener('change',()=>{input.checked?selected.add(s.year):selected.delete(s.year);render();});
      label.append(input,document.createTextNode(' '+pair(s.year)+' ')); $('decdec-years').append(label);
    }
    for (const id of ['unit','history','decdec-mode','decdec-frequency','decdec-window']) $(id).addEventListener('change',render);
    render();
  } catch (error) {
    root.textContent=error.message;
    $('decdec-status').textContent='Data unavailable';
    $('decdec-status').classList.remove('available');
  }
})();
