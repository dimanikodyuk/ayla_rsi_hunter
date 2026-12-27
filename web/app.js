"use strict";
const $=id=>document.getElementById(id);
const NAMES={rsi_short:"RSI Short",trend_short:"RSI Trend Short",adaptive:"RSI Adaptive"};
const COLORS={rsi_short:"#b8f27f",trend_short:"#7cb7ee",adaptive:"#f0bd69"};
const STATUS={starting:"Запуск",waiting:"Очікування",warming:"Підготовка RSI/EMA",syncing:"Синхронізація",scanning:"Сканування активне",ready:"Оновлено",paused:"Пауза",catchup:"Відновлення історії",degraded:"Частково доступно",error:"Помилка даних",offline:"Офлайн",demo_running:"Демо: відтворення",demo_done:"Демо завершено",stopped:"Зупинено"};
const SOURCE={live:"Поточна свічка",catchup:"Відтворення",demo:"Демо",backtest:"Бектест"};
const REASON={stop:"Stop Loss",target:"Take Profit",liquidation:"Ліквідація",period_end:"Кінець тесту"};
const TITLES={overview:["Огляд портфелів","Віртуальні ф’ючерсні рахунки · USDT perpetual"],market:["Ринок","Індикатори та стан шести монет"],trades:["Угоди","Журнал закритих paper-позицій"],backtest:["Бектест","Дослідницька перевірка на історії"],diagnostics:["Діагностика","API, база даних, сигнали та повідомлення"]};
const escapeHtml=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmt=(v,d=2)=>typeof v==="number"&&Number.isFinite(v)?v.toLocaleString("uk-UA",{minimumFractionDigits:d,maximumFractionDigits:d}):"—";
const signed=(v,d=2)=>typeof v==="number"&&Number.isFinite(v)?(v>0?"+":"")+fmt(v,d):"—";
const pct=v=>typeof v==="number"&&Number.isFinite(v)?fmt(v)+"%":"—";
const signedPct=v=>typeof v==="number"&&Number.isFinite(v)?signed(v)+"%":"—";
const color=v=>v>1e-9?"positive":v<-1e-9?"negative":"neutral-text";
const price=v=>typeof v==="number"?fmt(v,v>=1000?2:v>=1?3:5):"—";
const dt=t=>t?new Date(t).toLocaleString("uk-UA",{timeZone:"UTC",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit"}):"—";
const side=v=>'<span class="side-label '+(v>0?"long":"short")+'">'+(v>0?"LONG":"SHORT")+"</span>";
const strategy=v=>NAMES[v]||v;
let current="overview",state=null,diag=null,tradeOffset=0,tradeTotal=0,backtest=null,backtestState="idle",historySeries=[],btSeries=[],busyStatus=false,busyBT=false,lastHistory=0;

async function api(path,payload){
  const opts=payload===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json","X-Ayla-Request":"1"},body:JSON.stringify(payload)};
  const r=await fetch(path,opts);const j=await r.json();
  if(!r.ok)throw new Error(j.error||"Помилка "+r.status);return j;
}
function notice(text){$("notice").hidden=!text;$("notice").textContent=text||"";}
function tr(cells){return "<tr>"+cells.map(x=>"<td>"+x+"</td>").join("")+"</tr>";}
function safe(v){return escapeHtml(v);}
function value(v,format=signed){return '<span class="'+color(v)+'">'+format(v)+"</span>";}
function setDot(id,status){$(id).className="dot "+(["ready","demo_done"].includes(status)?"good":["error","degraded"].includes(status)?"bad":["paused","catchup","scanning","starting","demo_running"].includes(status)?"warn":"");}
function cards(container,rows,isBT=false){
  $(container).innerHTML=rows.map(x=>{
    const desc=isBT?"Історичний результат":x.desc;
    const metrics=[
      ["Угоди",fmt(x.trades,0)],["Win Rate",pct(x.winrate)],["Profit Factor",fmt(x.pf)],
      [isBT?"DD портфеля":"Max DD монети",pct(isBT?x.portfolio_dd:x.max_coin_dd)],
      [isBT?"Прибуткові монети":"Відкриті",isBT?x.profitable_coins+"/"+x.coins:fmt(x.open_positions,0)],
      ["Ліквідації",fmt(x.liquidations,0)]
    ];
    return '<article class="panel strategy-card"><div class="strategy-title"><h3>'+safe(x.name)+'</h3><span class="pill neutral">'+safe(isBT?"TEST":"PAPER")+'</span></div><p class="str-desc">'+safe(desc)+'</p><div class="metric '+color(x.return_pct)+'">'+signedPct(x.return_pct)+'</div><div class="metric-caption">'+fmt(x.equity)+' USDT · PnL '+signed(x.pnl)+' USDT</div><div class="mini-grid">'+metrics.map(([a,b])=>'<div><span>'+safe(a)+'</span><strong>'+safe(b)+'</strong></div>').join("")+'</div></article>';
  }).join("");
}
function renderStatus(s){
  state=s;
  const scan=s.scanner,st=scan.status,mode=s.mode;
  $("mode").textContent=mode==="demo"?"DEMO · PAPER":mode==="offline"?"OFFLINE · PAPER":"LIVE DATA · PAPER";
  $("version").textContent="v"+s.version;
  $("side-status").textContent=STATUS[st]||st;setDot("side-dot",st);setDot("main-dot",st);
  $("scanner-status").textContent=STATUS[st]||st;
  $("scan-detail").textContent=(scan.last_scan?"Оновлено: "+dt(scan.last_scan)+" UTC":"Ще не було циклу")+(scan.last_duration!=null?" · "+fmt(scan.last_duration,1)+" с":"")+(scan.last_error?" · "+scan.last_error:"");
  $("pause").textContent=scan.paused?"Відновити":"Пауза";$("pause").disabled=mode!=="live";$("scan").disabled=mode!=="live"||scan.paused||st==="scanning";
  $("risk-summary").textContent="x"+s.risk.leverage+" · "+fmt(s.risk.margin*100,0)+"% маржі · "+fmt(s.capital,0)+" USDT / стратегія";
  cards("strategy-cards",s.strategies);
  $("position-count").textContent=s.positions.length;
  $("positions").innerHTML=s.positions.map(x=>tr([safe(strategy(x.strategy)),safe(x.symbol),side(x.position.side),price(x.position.entry),fmt(x.position.margin),price(x.position.sl)+" / "+price(x.position.tp),value(x.unrealized),safe(SOURCE[x.position.source]||x.position.source)])).join("");
  $("positions-empty").hidden=s.positions.length>0;
  const bySym=Object.fromEntries(s.markets.map(x=>[x.symbol,x]));
  $("markets").innerHTML=s.symbols.map(sym=>{
    const x=bySym[sym]||{},q=scan.symbols[sym]||{},trend=x.trend===1?"Висхідний":x.trend===-1?"Низхідний":"—";
    const c=x.trend===1?"positive":x.trend===-1?"negative":"neutral-text";
    return tr([safe(sym),price(x.price),x.rsi==null?"—":'<span class="'+(x.rsi>=70?"negative":x.rsi<=30?"positive":"")+'">'+fmt(x.rsi,1)+'</span>',price(x.ema4),'<span class="'+c+'">'+trend+'</span>',dt(x.cursor?x.cursor+900000:0),'<span title="'+safe(q.error||q.detail||"")+'">'+safe(STATUS[q.status]||q.status||"Очікування")+(q.pending?" ("+q.pending+")":"")+'</span>']);
  }).join("");
  $("account-rows").innerHTML=s.accounts.map(x=>tr([safe(strategy(x.strategy)),safe(x.symbol),fmt(x.equity),value(x.pnl),fmt(x.trades,0),pct(x.dd)])).join("");
  if($("trade-symbol").options.length===1)for(const x of s.symbols){const o=document.createElement("option");o.value=x;o.textContent=x;$("trade-symbol").append(o);}
}
function canvasChart(canvas,series,legend){
  const ctx=canvas.getContext("2d"),width=canvas.clientWidth;
  if(width<10)return;
  const height=canvas.clientHeight||230,dpr=Math.min(2,window.devicePixelRatio||1);
  canvas.width=Math.round(width*dpr);canvas.height=Math.round(height*dpr);ctx.setTransform(dpr,0,0,dpr,0,0);
  ctx.clearRect(0,0,width,height);
  const valid=series.filter(s=>s.points.length);
  legend.innerHTML=valid.map(s=>'<span><i class="swatch '+s.id+'"></i>'+safe(strategy(s.id))+"</span>").join("");
  if(!valid.length)return;
  const left=53,right=12,top=10,bottom=30,w=width-left-right,h=height-top-bottom;
  let ymin=Infinity,ymax=-Infinity,xmin=Infinity,xmax=-Infinity;
  for(const s of valid)for(const [x,y] of s.points){if(Number.isFinite(x)&&Number.isFinite(y)){xmin=Math.min(xmin,x);xmax=Math.max(xmax,x);ymin=Math.min(ymin,y);ymax=Math.max(ymax,y);}}
  if(!Number.isFinite(ymin))return;
  if(ymax-ymin<.001){const pad=Math.max(1,Math.abs(ymin)*.02);ymin-=pad;ymax+=pad;}
  else {const pad=(ymax-ymin)*.09;ymin-=pad;ymax+=pad;}
  if(xmax===xmin)xmax=xmin+86400000;
  const px=x=>left+(x-xmin)/(xmax-xmin)*w,py=y=>top+(ymax-y)/(ymax-ymin)*h;
  ctx.font="10px system-ui";ctx.fillStyle="#98a3b3";ctx.strokeStyle="#2b333d";ctx.lineWidth=1;
  for(let i=0;i<=4;i++){const y=top+i*h/4,v=ymax-i*(ymax-ymin)/4;ctx.beginPath();ctx.moveTo(left,y);ctx.lineTo(width-right,y);ctx.stroke();ctx.textAlign="right";ctx.fillText(fmt(v,1),left-7,y+3);}
  const ticks=width<400?3:5;
  for(let i=0;i<ticks;i++){const x=left+i*w/(ticks-1),t=xmin+i*(xmax-xmin)/(ticks-1);ctx.textAlign=i===0?"left":i===ticks-1?"right":"center";ctx.fillText(new Date(t).toISOString().slice(5,10),x,height-8);}
  for(const s of valid){ctx.strokeStyle=COLORS[s.id];ctx.lineWidth=2;ctx.beginPath();let first=true;for(const [x,y] of s.points){if(!Number.isFinite(y)||!Number.isFinite(x))continue;first?ctx.moveTo(px(x),py(y)):ctx.lineTo(px(x),py(y));first=false;}ctx.stroke();if(s.points.length===1){ctx.fillStyle=COLORS[s.id];ctx.beginPath();ctx.arc(px(s.points[0][0]),py(s.points[0][1]),3,0,2*Math.PI);ctx.fill();}}
}
async function history(){
  const rows=await api("/api/history?days="+$("history-days").value);
  historySeries=Object.keys(NAMES).map(id=>({id,points:rows.filter(x=>x.strategy===id).map(x=>[x.t,x.equity])}));
  const has=rows.length>0;$("history-empty").hidden=has;$("history-chart").hidden=!has;
  if(has)canvasChart($("history-chart"),historySeries,$("history-legend"));lastHistory=Date.now();
}
async function loadTrades(){
  const q=new URLSearchParams({limit:"50",offset:String(tradeOffset)});
  if($("trade-strategy").value)q.set("strategy",$("trade-strategy").value);
  if($("trade-symbol").value)q.set("symbol",$("trade-symbol").value);
  const a=await api("/api/trades?"+q);
  tradeTotal=a.total;
  $("trade-rows").innerHTML=a.rows.map(x=>tr([dt(x.exit_t),safe(strategy(x.strategy)),safe(x.symbol),side(x.side),price(x.entry)+" → "+price(x.exit),safe(REASON[x.reason]||x.reason),fmt(x.fees,4),value(x.funding,v=>signed(v,4)),value(x.pnl,v=>signed(v,4)),safe(SOURCE[x.entry_source]||x.entry_source)+(x.entry_source!==x.exit_source?" → "+safe(SOURCE[x.exit_source]||x.exit_source):"")])).join("");
  $("trade-empty").hidden=a.rows.length>0;$("trade-pages").textContent=a.total?(tradeOffset+1)+"–"+Math.min(a.total,tradeOffset+50)+" / "+a.total:"0 угод";
  $("prev").disabled=tradeOffset===0;$("next").disabled=tradeOffset+50>=a.total;
}
async function loadDiag(){
  diag=await api("/api/diagnostics");
  const sc=diag.scanner;
  const rows=[["Режим",diag.mode.toUpperCase()+" PAPER"],["Python",diag.python],["Стан",STATUS[sc.status]||sc.status],["Активний API",sc.endpoint||"—"],["Запити / помилки",sc.requests+" / "+sc.api_errors],["Оновлено UTC",dt(sc.last_scan)],["Час циклу",sc.last_duration==null?"—":fmt(sc.last_duration,2)+" с"],["Uptime",fmt(sc.uptime/60,1)+" хв"],["Розмір SQLite",fmt(diag.db_bytes/1048576,2)+" МБ"],["Цілісність БД",diag.integrity],["Угоди / сигнали",diag.counts.trades+" / "+diag.counts.signals],["Семпли капіталу",diag.counts.samples],["Остання помилка",sc.last_error||"—"]];
  $("diag-grid").innerHTML=rows.map(([k,v])=>'<div class="detail-cell"><span>'+safe(k)+'</span><strong>'+safe(v)+'</strong></div>').join("");
  $("diag-signals").innerHTML=diag.signals.map(x=>tr([dt(x.t),safe(strategy(x.strategy)),safe(x.symbol),side(x.side),fmt(x.rsi,1),safe(SOURCE[x.source]||x.source)])).join("");
  $("signals-empty").hidden=diag.signals.length>0;
  $("diag-events").innerHTML=diag.events.length?diag.events.map(e=>'<div class="log"><time>'+dt(e.t)+'</time><span class="'+(e.level==="error"?"negative":"neutral-text")+'">'+safe(e.level.toUpperCase())+'</span><span>'+safe(e.message)+'</span></div>').join(""):'<div class="empty">Немає повідомлень.</div>';
}
function downloadJSON(name,data){const b=new Blob([JSON.stringify(data,null,2)],{type:"application/json"});const url=URL.createObjectURL(b),a=document.createElement("a");a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
function renderBT(result){
  backtest=result;$("bt-results").hidden=false;$("bt-result-title").textContent="Результати · "+result.start+" — "+result.end+" · x"+result.leverage;
  cards("bt-cards",result.results,true);
  btSeries=result.results.map(x=>({id:x.id,points:x.daily.map(p=>[Date.parse(p[0]+"T00:00:00Z"),p[1]])}));
  canvasChart($("bt-chart"),btSeries,$("bt-legend"));
  $("bt-coin-rows").innerHTML=result.results.flatMap(x=>x.per_coin.map(c=>tr([safe(x.name),safe(c.symbol),value(c.return_pct,signedPct),fmt(c.trades,0),pct(c.winrate),fmt(c.pf),pct(c.max_coin_dd),fmt(c.liquidations,0)]))).join("");
  const months=[...new Set(result.results.flatMap(x=>x.monthly.map(m=>m.month)))].sort();
  $("bt-month-head").innerHTML="<tr><th>Місяць</th>"+result.results.map(x=>"<th>"+safe(x.name)+"</th>").join("")+"</tr>";
  $("bt-month-rows").innerHTML=months.map(m=>tr([safe(m),...result.results.map(x=>{const v=x.monthly.find(q=>q.month===m);return v?value(v.return_pct,signedPct):"—";})])).join("");
}
async function pollBT(){
  if(busyBT)return;busyBT=true;
  try {
    const x=await api("/api/backtest");backtestState=x.status;
    $("bt-run").disabled=x.status==="running";$("bt-progress").hidden=x.status!=="running";$("bt-progress").value=x.percent||0;
    if(x.status==="running"){$("bt-state").textContent="Обчислення "+fmt(x.percent||0,0)+"% "+(x.symbol||"");}
    else if(x.status==="done"){$("bt-state").textContent="Готово";if(!backtest||x.result.start!==backtest.start||x.finished!==pollBT.finished){renderBT(x.result);pollBT.finished=x.finished;}}
    else if(x.status==="error"){$("bt-state").textContent="Помилка: "+x.error;}
    else $("bt-state").textContent="";
  }catch(e){notice(e.message);}finally{busyBT=false;}
}
async function refresh(force=false){
  if(busyStatus)return;busyStatus=true;
  try{
    renderStatus(await api("/api/status"));notice("");
    if(current==="overview"&&(force||Date.now()-lastHistory>30000))await history();
    if(current==="trades")await loadTrades();
    if(current==="diagnostics"&&force)await loadDiag();
    if(current==="backtest"&&force)await pollBT();
  }catch(e){notice("З’єднання: "+e.message);}finally{busyStatus=false;}
}
async function navigate(tab){
  current=tab;document.querySelectorAll(".tab").forEach(el=>el.classList.toggle("active",el.id===tab));
  document.querySelectorAll(".nav").forEach(el=>el.classList.toggle("active",el.dataset.tab===tab));
  $("page-title").textContent=TITLES[tab][0];$("page-subtitle").textContent=TITLES[tab][1];
  try{
   if(tab==="overview"){await history();}
   if(tab==="trades")await loadTrades();
   if(tab==="diagnostics")await loadDiag();
   if(tab==="backtest"){await pollBT();if(backtest)canvasChart($("bt-chart"),btSeries,$("bt-legend"));}
  }catch(e){notice(e.message);}
}
document.querySelectorAll(".nav").forEach(b=>b.addEventListener("click",()=>navigate(b.dataset.tab)));
$("refresh").addEventListener("click",()=>refresh(true));
$("history-days").addEventListener("change",()=>history().catch(e=>notice(e.message)));
$("pause").addEventListener("click",async()=>{if(!state)return;try{await api("/api/control",{action:state.scanner.paused?"resume":"pause"});await refresh(true);}catch(e){notice(e.message);}});
$("scan").addEventListener("click",async()=>{try{await api("/api/control",{action:"scan"});await refresh(true);}catch(e){notice(e.message);}});
["trade-strategy","trade-symbol"].forEach(id=>$(id).addEventListener("change",()=>{tradeOffset=0;loadTrades().catch(e=>notice(e.message));}));
$("prev").addEventListener("click",()=>{tradeOffset=Math.max(0,tradeOffset-50);loadTrades().catch(e=>notice(e.message));});
$("next").addEventListener("click",()=>{if(tradeOffset+50<tradeTotal){tradeOffset+=50;loadTrades().catch(e=>notice(e.message));}});
$("diag-export").addEventListener("click",async()=>{try{await loadDiag();downloadJSON("ayla-rsi-diagnostics.json",diag);}catch(e){notice(e.message);}});
$("bt-export").addEventListener("click",()=>{if(backtest)downloadJSON("ayla-rsi-backtest.json",backtest);});
for(const sym of ["BTCUSDT","ETHUSDT","SOLUSDT","XRPUSDT","DOGEUSDT","BNBUSDT"]){const label=document.createElement("label"),input=document.createElement("input");input.type="checkbox";input.name="coin";input.value=sym;input.checked=true;label.append(input,document.createTextNode(sym));$("bt-coins").append(label);}
document.querySelectorAll(".preset").forEach(b=>b.addEventListener("click",()=>{$("bt-start").value=b.dataset.start;$("bt-end").value=b.dataset.end;}));
$("backtest-form").addEventListener("submit",async e=>{
  e.preventDefault();$("bt-run").disabled=true;
  try {
    await api("/api/backtest",{start:$("bt-start").value,end:$("bt-end").value,capital:Number($("bt-capital").value),leverage:Number($("bt-leverage").value),margin:Number($("bt-margin").value)/100,slippage:Number($("bt-slip").value)/100,fee:Number($("bt-fee").value)/100,strategies:[...document.querySelectorAll('[name="strategy"]:checked')].map(x=>x.value),symbols:[...document.querySelectorAll('[name="coin"]:checked')].map(x=>x.value)});
    backtestState="running";$("bt-state").textContent="Запуск…";$("bt-progress").hidden=false;
    await pollBT();
  }catch(e){$("bt-run").disabled=false;$("bt-state").textContent=e.message;}
});
window.addEventListener("resize",()=>{
  if(current==="overview"&&historySeries.length)canvasChart($("history-chart"),historySeries,$("history-legend"));
  if(current==="backtest"&&btSeries.length)canvasChart($("bt-chart"),btSeries,$("bt-legend"));
});
setInterval(()=>refresh(false),10000);
setInterval(()=>{if(backtestState==="running")pollBT();},1500);
refresh(true);
