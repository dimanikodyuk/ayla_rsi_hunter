"use strict";
const $=id=>document.getElementById(id);
const FAMILIES={rsi_short:"RSI Short",trend_short:"RSI Trend Short",adaptive:"RSI Adaptive"};
const PROFILES={soft:"М’які",medium:"Середні",strict:"Жорсткі"};
const NAMES={},COLORS={},SPECS={};
const PALETTE={rsi_short:["#71d9a5","#a4de80","#e2eb9a"],trend_short:["#73c7ef","#8c9df6","#c8b4ff"],adaptive:["#f0bd69","#e69561","#ee8c9b"]};
for(const [family,name] of Object.entries(FAMILIES))Object.keys(PROFILES).forEach((profile,i)=>{
  const id=profile==="strict"?family:family+"_"+profile;
  NAMES[id]=name+" · "+PROFILES[profile];COLORS[id]=PALETTE[family][i];SPECS[id]={family,profile};
});
const DECISION={not_ready:"Недостатньо RSI",no_cross:"Немає перетину RSI",ema_block:"Блокування EMA200",busy:"Позиція / вихід на цій свічці",no_balance:"Недостатній баланс",execution_block:"Інше обмеження",entered:"Вхід виконано"};
const matches=(id,selected)=>!selected||(selected.startsWith("family:")?SPECS[id]?.family===selected.slice(7):id===selected);
function grouped(rows,render){
 const families=Object.keys(FAMILIES);
 return families.map(f=>{const group=rows.filter(x=>(x.family||SPECS[x.id]?.family)===f);return group.length?'<section class="profile-family"><h3 class="family-title">'+FAMILIES[f]+'</h3><div class="strategy-grid">'+group.map(render).join("")+'</div></section>':"";}).join("");
}
const STATUS={starting:"Запуск",waiting:"Очікування",warming:"Підготовка RSI/EMA",syncing:"Синхронізація",scanning:"Сканування активне",ready:"Оновлено",paused:"Пауза",catchup:"Відновлення історії",degraded:"Частково доступно",error:"Помилка даних",offline:"Офлайн",demo_running:"Демо: відтворення",demo_done:"Демо завершено",stopped:"Зупинено"};
const SOURCE={live:"Поточна свічка",catchup:"Відтворення",demo:"Демо",backtest:"Бектест"};
const REASON={stop:"Stop Loss",target:"Take Profit",liquidation:"Ліквідація",period_end:"Кінець тесту"};
const TITLES={overview:["Огляд портфелів","Віртуальні ф’ючерсні рахунки · USDT perpetual"],market:["Ринок","Індикатори та стан шести монет"],paper:["Paper Trading","Віртуальні рахунки, PnL та історія угод"],trades:["Угоди","Журнал закритих paper-позицій"],backtest:["Бектест","Дослідницька перевірка на історії"],lab:["Лабораторія","Аналітика профілів, режимів ринку та сигналів"],diagnostics:["Діагностика","API, база даних, сигнали та повідомлення"]};
const escapeHtml=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmt=(v,d=2)=>typeof v==="number"&&Number.isFinite(v)?v.toLocaleString("uk-UA",{minimumFractionDigits:d,maximumFractionDigits:d}):"—";
const signed=(v,d=2)=>typeof v==="number"&&Number.isFinite(v)?(v>0?"+":"")+fmt(v,d):"—";
const pct=v=>typeof v==="number"&&Number.isFinite(v)?fmt(v)+"%":"—";
const signedPct=v=>typeof v==="number"&&Number.isFinite(v)?signed(v)+"%":"—";
const color=v=>v>1e-9?"positive":v<-1e-9?"negative":"neutral-text";
const price=v=>typeof v==="number"?fmt(v,v>=1000?2:v>=1?3:5):"—";
const KYIV="Europe/Kyiv";
const clock=new Intl.DateTimeFormat("uk-UA",{timeZone:KYIV,year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hourCycle:"h23"});
const axisClock=new Intl.DateTimeFormat("uk-UA",{timeZone:KYIV,day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit",hourCycle:"h23"});
const axisDay=new Intl.DateTimeFormat("uk-UA",{timeZone:KYIV,day:"2-digit",month:"2-digit"});
const dt=t=>t?clock.format(t):"—";
const side=v=>'<span class="side-label '+(v>0?"long":"short")+'">'+(v>0?"LONG":"SHORT")+"</span>";
const strategy=v=>NAMES[v]||v;
let current="overview",state=null,diag=null,tradeOffset=0,tradeTotal=0,backtest=null,backtestState="idle",historySeries=[],btSeries=[],busyStatus=false,busyBT=false,lastHistory=0;

async function api(path,payload){
  const opts=payload===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json","X-Ayla-Request":"1"},body:JSON.stringify(payload)};
  const ctl=typeof AbortController==="undefined"?null:new AbortController();
  const timer=ctl?setTimeout(()=>ctl.abort(),45000):null;
  if(ctl)opts.signal=ctl.signal;
  try{const r=await fetch(path,opts);const j=await r.json();if(!r.ok)throw new Error(j.error||"Помилка "+r.status);return j;}
  finally{if(timer!=null)clearTimeout(timer);}
}
function notice(text){$("notice").hidden=!text;$("notice").textContent=text||"";}
function tr(cells){return "<tr>"+cells.map(x=>"<td>"+x+"</td>").join("")+"</tr>";}
function labelTables(){
  document.querySelectorAll("table.mobile-cards").forEach(table=>{
    const headers=[...table.querySelectorAll("thead th")].map(x=>x.textContent);
    table.querySelectorAll("tbody tr").forEach(row=>[...row.cells].forEach((cell,i)=>cell.dataset.label=headers[i]||""));
  });
}
function safe(v){return escapeHtml(v);}
function value(v,format=signed){return '<span class="'+color(v)+'">'+format(v)+"</span>";}
function setDot(id,status){$(id).className="dot "+(["ready","demo_done"].includes(status)?"good":["error","degraded"].includes(status)?"bad":["paused","catchup","scanning","starting","demo_running"].includes(status)?"warn":"");}
function cards(container,rows,isBT=false){
  $(container).innerHTML=grouped(rows,x=>{
    const desc=x.desc||"Історичний результат";
    const metrics=[
      ["Угоди",fmt(x.trades,0)],["Win Rate",pct(x.winrate)],["Profit Factor",fmt(x.pf)],
      [isBT?"DD портфеля":"Max DD монети",pct(isBT?x.portfolio_dd:x.max_coin_dd)],
      [isBT?"Прибуткові монети":"Відкриті",isBT?x.profitable_coins+"/"+x.coins:fmt(x.open_positions,0)],
      ["Ліквідації",fmt(x.liquidations,0)]
    ];
    return '<article class="panel strategy-card profile-'+safe(x.profile||SPECS[x.id]?.profile||"strict")+'"><div class="strategy-title"><h3>'+safe(x.profile_label||PROFILES[SPECS[x.id]?.profile]||x.name)+'</h3><span class="pill neutral">'+safe(isBT?"TEST":"PAPER")+'</span></div><p class="str-desc">'+safe(desc)+'</p><div class="metric '+color(x.return_pct)+'">'+signedPct(x.return_pct)+'</div><div class="metric-caption">'+fmt(x.equity)+' USDT · PnL '+signed(x.pnl)+' USDT</div><div class="mini-grid">'+metrics.map(([a,b])=>'<div><span>'+safe(a)+'</span><strong>'+safe(b)+'</strong></div>').join("")+'</div></article>';
  });
}
function renderStatus(s){
  state=s;
  const scan=s.scanner,st=scan.status,mode=s.mode;
  $("mode").textContent=mode==="demo"?"DEMO · PAPER":mode==="offline"?"OFFLINE · PAPER":"LIVE DATA · PAPER";
  $("version").textContent="v"+s.version;
  $("side-status").textContent=STATUS[st]||st;setDot("side-dot",st);setDot("main-dot",st);
  $("scanner-status").textContent=STATUS[st]||st;
  $("scan-detail").textContent=(scan.last_scan?"Оновлено: "+dt(scan.last_scan)+" · Київ":"Ще не було циклу")+(scan.last_duration!=null?" · "+fmt(scan.last_duration,1)+" с":"")+(scan.last_error?" · "+scan.last_error:"");
  $("pause").textContent=scan.paused?"Відновити":"Пауза";$("pause").disabled=mode!=="live";$("scan").disabled=mode!=="live"||scan.paused||st==="scanning";
  $("risk-summary").textContent="x"+s.risk.leverage+" · "+fmt(s.risk.margin*100,0)+"% маржі · "+fmt(s.capital,0)+" USDT / стратегія";
  cards("strategy-cards",s.strategies);
  $("comparison-note").textContent="9 незалежних paper-портфелів · 60/40, 65/35, 70/30 RSI. SL/TP, фільтр EMA та витрати однакові в межах стратегії."+(s.migration_backup?" Жорсткі портфелі збережено з v1.1; нові стартували "+dt(s.comparison_started)+". Для однакового періоду використайте бектест або добровільне скидання всіх paper-рахунків.":"");
  $("position-count").textContent=s.positions.length;
  $("positions").innerHTML=s.positions.map(x=>tr([safe(strategy(x.strategy)),safe(x.symbol),side(x.position.side),price(x.position.entry),fmt(x.position.margin),price(x.position.sl)+" / "+price(x.position.tp),value(x.unrealized),safe(SOURCE[x.position.source]||x.position.source)])).join("");
  $("positions-empty").hidden=s.positions.length>0;
  const bySym=Object.fromEntries(s.markets.map(x=>[x.symbol,x]));
  $("markets").innerHTML=s.symbols.map(sym=>{
    const x=bySym[sym]||{},q=scan.symbols[sym]||{},trend=x.trend===1?"Висхідний":x.trend===-1?"Низхідний":"—";
    const c=x.trend===1?"positive":x.trend===-1?"negative":"neutral-text";
    return tr(['<button class="market-link" data-symbol="'+safe(sym)+'">'+safe(sym)+'</button>',price(x.price),x.rsi==null?"—":'<span class="'+(x.rsi>=70?"negative":x.rsi<=30?"positive":"")+'">'+fmt(x.rsi,1)+'</span>',price(x.ema4),'<span class="'+c+'">'+trend+(x.regime?' · '+safe(REGIME[x.regime]||x.regime):'')+'</span>',dt(x.cursor?x.cursor+900000:0),'<span title="'+safe(q.error||q.detail||"")+'">'+safe(STATUS[q.status]||q.status||"Очікування")+(q.pending?" ("+q.pending+")":"")+'</span>']);
  }).join("");
  $("account-rows").innerHTML=s.accounts.map(x=>tr([safe(strategy(x.strategy)),safe(x.symbol),fmt(x.equity),value(x.pnl),fmt(x.trades,0),pct(x.dd)])).join("");
  if($("chart-symbol").options.length===0)for(const x of s.symbols){const o=document.createElement("option");o.value=x;o.textContent=x;$("chart-symbol").append(o);}
  if(current==="market")renderSignal();
  if(s.autonomous)renderHealth(s.autonomous);
  if(current==="paper")renderPaper(s);
  if($("trade-symbol").options.length===1)for(const x of s.symbols){const o=document.createElement("option");o.value=x;o.textContent=x;$("trade-symbol").append(o);}
  if($("lab-symbol").options.length<=1)for(const x of s.symbols){const o=document.createElement("option");o.value=x;o.textContent=x;$("lab-symbol").append(o);}
  if(!labOptionsReady){for(const [id,name] of Object.entries(NAMES)){const o=document.createElement("option");o.value=id;o.textContent=name;$("lab-strategy").append(o);}labOptionsReady=true;}
  labelTables();
}
function canvasChart(canvas,series,legend){
  const ctx=canvas.getContext("2d"),width=canvas.clientWidth;
  if(width<10)return;
  const height=canvas.clientHeight||230,dpr=Math.min(2,window.devicePixelRatio||1);
  canvas.width=Math.round(width*dpr);canvas.height=Math.round(height*dpr);ctx.setTransform(dpr,0,0,dpr,0,0);
  ctx.clearRect(0,0,width,height);
  const valid=series.filter(s=>s.points.length);
  legend.innerHTML=valid.map(s=>'<span><i class="swatch color-'+s.id+'"></i>'+safe(strategy(s.id))+"</span>").join("");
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
  for(let i=0;i<ticks;i++){const x=left+i*w/(ticks-1),t=xmin+i*(xmax-xmin)/(ticks-1);ctx.textAlign=i===0?"left":i===ticks-1?"right":"center";ctx.fillText((xmax-xmin<3*86400000?axisClock:axisDay).format(t),x,height-8);}
  for(const s of valid){ctx.strokeStyle=COLORS[s.id];ctx.lineWidth=2;ctx.beginPath();let first=true;for(const [x,y] of s.points){if(!Number.isFinite(y)||!Number.isFinite(x))continue;first?ctx.moveTo(px(x),py(y)):ctx.lineTo(px(x),py(y));first=false;}ctx.stroke();if(s.points.length===1){ctx.fillStyle=COLORS[s.id];ctx.beginPath();ctx.arc(px(s.points[0][0]),py(s.points[0][1]),3,0,2*Math.PI);ctx.fill();}}
}
async function history(){
  const rows=await api("/api/history?days="+$("history-days").value);
  historySeries=Object.keys(NAMES).filter(id=>!$("history-family").value||SPECS[id].family===$("history-family").value).map(id=>({id,points:rows.filter(x=>x.strategy===id).map(x=>[x.t,x.equity])}));
  const has=historySeries.some(x=>x.points.length);$("history-empty").hidden=has;$("history-chart").hidden=!has;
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
  $("prev").disabled=tradeOffset===0;$("next").disabled=tradeOffset+50>=a.total;labelTables();
}
let lastDiag=0;
function renderFunnel(){
  if(!diag)return;
  const profiles=diag.entry_diagnostics||[],sym=$("diag-symbol").value;
  if($("diag-symbol").options.length===1)for(const m of diag.markets||[]){const o=document.createElement("option");o.value=m.symbol;o.textContent=m.symbol;$("diag-symbol").append(o);}
  const rows=profiles.map(p=>{
    const c=sym?p.coins.find(x=>x.symbol===sym):p;if(!c)return "";
    const q=c.counts;
    return tr([safe(p.name),fmt(c.checks,0),fmt(q.not_ready,0),fmt(q.no_cross,0),fmt(q.ema_block,0),fmt(q.busy,0),fmt(q.no_balance+q.execution_block,0),fmt(q.entered,0),c.checks?pct(100*q.entered/c.checks):"—"]);
  });
  $("diag-funnel").innerHTML=rows.join("");
  $("diag-last").innerHTML=profiles.flatMap(p=>p.coins.filter(c=>!sym||c.symbol===sym).map(c=>{
    const x=c.last;
    return tr([safe(p.name),safe(c.symbol),x?dt(x.t):"—",x?fmt(x.prior_rsi,1)+" → "+fmt(x.rsi,1):"—",safe(x?DECISION[x.reason]||x.reason:"Ще не перевірено"),safe(x?SOURCE[x.source]||x.source:"—")]);
  })).join("");
  const totals=profiles.reduce((a,p)=>{Object.entries(p.sources||{}).forEach(([k,v])=>a[k]=(a[k]||0)+v);return a;},{});
  $("diag-funnel-note").textContent="Лічильники від v1.2 (або останнього скидання). Усі монети: live "+(totals.live||0)+" · відтворення "+(totals.catchup||0)+" · демо "+(totals.demo||0)+".";
}
$("diag-symbol").addEventListener("change",renderFunnel);
async function loadDiag(){
  diag=await api("/api/diagnostics");lastDiag=Date.now();renderFunnel();if(diag.autonomous)renderHealth(diag.autonomous);
  const sc=diag.scanner;
  const rows=[["Режим",diag.mode.toUpperCase()+" PAPER"],["Python",diag.python],["Стан",STATUS[sc.status]||sc.status],["Активний API",sc.endpoint||"—"],["Запити / помилки",sc.requests+" / "+sc.api_errors],["Оновлено · Київ",dt(sc.last_scan)],["Час циклу",sc.last_duration==null?"—":fmt(sc.last_duration,2)+" с"],["Uptime",fmt(sc.uptime/60,1)+" хв"],["Розмір SQLite",fmt(diag.db_bytes/1048576,2)+" МБ"],["Цілісність БД",diag.integrity],["Угоди / сигнали",diag.counts.trades+" / "+diag.counts.signals],["Семпли капіталу",diag.counts.samples],["Остання помилка",sc.last_error||"—"]];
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
const REGIME={up:"Зростання",down:"Падіння",flat:"Зона флету",unknown:"Невідомо"};
const SAMPLE={none:"Немає",small:"Мала (<30)",preliminary:"Попередня (30–99)",accumulated:"100–299",extended:"300+"};
let labOptionsReady=false,labData=null,lastLab=0,labRequest=0;
function renderHealth(a){
 const r=a.resources||{},rows=[["Режим",a.enabled?"Автономний":"Неактивний (офлайн/демо)"],["Навантаження 1 хв / CPU",fmt(r.load_1m,2)+" / "+(r.cpu_count??"—")],["CPU використання",pct(r.cpu_busy_pct)],["RAM доступна / всього",fmt(r.ram_available_mib,0)+" / "+fmt(r.ram_total_mib,0)+" МіБ"],["RAM процесу",fmt(r.process_rss_mib,1)+" МіБ"],["Температура thermal zone",r.temperature_c==null?"—":fmt(r.temperature_c,1)+" °C"],["Диск вільний / всього",fmt(r.disk_free_gib)+" / "+fmt(r.disk_total_gib)+" ГіБ"],["Watchdog",fmt(a.watchdog_timeout_s/60,0)+" хв без heartbeat"],["Backup UTC",a.backup||"Ще немає"],["Звіт UTC",a.report||"Ще немає"],["Telegram",({disabled:"Не налаштовано",configured:"Налаштовано",ok:"OK",error:"Помилка доставки"})[a.telegram]||"—"]];
 $("health-grid").innerHTML=rows.map(([k,v])=>'<div class="detail-cell"><span>'+safe(k)+'</span><strong>'+safe(v)+'</strong></div>').join("");
 $("daily-report").hidden=!a.report;
 $("health-note").textContent=(a.maintenance_error?"Проблема обслуговування: "+a.maintenance_error+" · ":"")+"Зберігається до "+a.backup_keep+" автоматичних копій і "+a.report_keep+" щоденних JSON. Ручні копії не видаляються. Заміри: "+dt(r.ts);
}
function renderHeat(){
 if(!labData)return;
 const metric=$("heat-metric").value||"pnl",cells=labData.heatmap;
 const cellValue=c=>metric==="wins"?(c.trades?100*c.wins/c.trades:null):metric==="candidates"?c.candidates:metric==="trades"?c.trades:c.pnl;
 const seen=c=>metric==="candidates"?c.candidates>0:c.trades>0;
 const max=Math.max(1e-9,...cells.filter(seen).map(c=>Math.abs(metric==="wins"?cellValue(c)-50:cellValue(c))));
 $("heat-head").innerHTML="<tr><th>День</th>"+Array.from({length:24},(_,h)=>"<th>"+String(h).padStart(2,"0")+"</th>").join("")+"</tr>";
 $("heat-rows").innerHTML=["Пн","Вт","Ср","Чт","Пт","Сб","Нд"].map((d,i)=>"<tr><th>"+d+"</th>"+cells.filter(c=>c.day===i).map(c=>{
  const v=cellValue(c),has=seen(c),signedVal=metric==="wins"?v-50:v;
  const intensity=Math.max(1,Math.min(3,Math.ceil(3*Math.abs(signedVal)/max)));
  const cls=has?(signedVal<0?"heat-d":signedVal>0?"heat-u":"heat-zero")+((signedVal===0)?"":intensity):"heat-empty";
  const label=has?(metric==="pnl"?signed(v,1):metric==="wins"?fmt(v,0)+"%":fmt(v,0)):"—";
  const title=d+" "+String(c.hour).padStart(2,"0")+":00 · угод "+c.trades+" · PnL "+signed(c.pnl)+" · RSI-перетинів "+c.candidates;
  return '<td class="'+cls+'" title="'+safe(title)+'">'+safe(label)+'</td>';
 }).join("")+"</tr>").join("");
 $("heat-note").textContent="Час входу · "+labData.timezone+" · "+(metric==="pnl"?"USDT, закриті угоди":metric==="wins"?"Win Rate, % (50% — нейтрально)":metric==="candidates"?"RSI-перетини (події профілів)":"Кількість закритих угод");
}
function horizon(h){return h.n?value(h.avg,signedPct)+" / "+fmt(h.n,0):"— / 0";}
function renderLab(x){
 labData=x;
 $("lab-window").textContent=(x.anchor&&x.anchor>=x.cutoff?"Період за ринковими даними: "+dt(x.cutoff)+" — "+dt(x.anchor):"Очікування першої свічки в цьому періоді.")+" · "+(x.scope==="forward"?"Нові входи після v1.3; попередні позиції не змішуються.":"Вся історія входів у вибраному періоді.")+" · PF — лише за наявності збитків. Завершені сигнали зберігаються "+(x.research_retention_days??"—")+" днів; давніші періоди можуть мати неповне покриття.";
 $("lab-summary").innerHTML=[["Закриті угоди",fmt(x.trades,0)],["RSI-перетини",fmt(x.candidates,0)],["Профілі",fmt(x.strategies.length,0)]].map(([a,b])=>'<div class="detail-cell"><span>'+safe(a)+'</span><strong>'+safe(b)+'</strong></div>').join("");
 $("lab-ranking").innerHTML=x.strategies.map(r=>tr([safe(r.name),fmt(r.n,0),value(r.pnl),pct(r.win_rate),fmt(r.pf),value(r.avg),fmt(r.duration_h),fmt(r.avg_win),fmt(r.avg_loss),fmt(r.max_loss_streak,0),fmt(r.max_win_streak,0),fmt(r.closed_dd_usdt),fmt(r.fees),signed(r.funding),safe(SAMPLE[r.sample]||r.sample)])).join("");
 const smallRows=(rows,label)=>rows.map(r=>tr([safe(label(r)),fmt(r.n,0),value(r.pnl),pct(r.win_rate),fmt(r.pf)])).join("");
 $("lab-coins").innerHTML=smallRows(x.coins,r=>r.symbol);
 $("lab-regimes").innerHTML=smallRows(x.regimes,r=>REGIME[r.regime]||r.regime);
 $("lab-research").innerHTML=x.research.map(r=>tr([safe(r.name),fmt(r.candidates,0),fmt(r.entered,0),fmt(r.replayed,0),...["h1","h4","h24"].map(k=>horizon(r[k])),pct(r.h24.positive_rate)])).join("");
 $("lab-reasons").innerHTML=x.reasons.map(r=>tr([safe(DECISION[r.reason]||r.reason),fmt(r.candidates,0),...["h1","h4","h24"].map(k=>horizon(r[k]))])).join("");
 renderHeat();labelTables();
}
async function loadLab(){
 const token=++labRequest,params=new URLSearchParams({days:$("lab-days").value||"30",scope:$("lab-scope").value||"forward",source:$("lab-source").value||"all",strategy:$("lab-strategy").value,symbol:$("lab-symbol").value});
 try{const data=await api("/api/lab?"+params);if(token!==labRequest)return;lastLab=Date.now();renderLab(data);}
 catch(e){if(token===labRequest)$("lab-window").textContent="Помилка: "+e.message;}
}
["lab-days","lab-scope","lab-source","lab-strategy","lab-symbol"].forEach(id=>$(id).addEventListener("change",loadLab));
$("heat-metric").addEventListener("change",renderHeat);
async function refresh(force=false){
  if(busyStatus)return;busyStatus=true;
  try{
    renderStatus(await api("/api/status"));notice("");
    if(current==="overview"&&(force||Date.now()-lastHistory>30000))await history();
    if(current==="trades")await loadTrades();
    if(current==="market"&&(force||Date.now()-lastChart>30000))await loadChart();
    if(current==="paper"&&(force||Date.now()-lastPaper>30000))await loadPaper();
    if(current==="diagnostics"&&(force||Date.now()-lastDiag>30000))await loadDiag();
    if(current==="lab"&&(force||Date.now()-lastLab>60000))await loadLab();
    if(current==="backtest"&&force)await pollBT();
  }catch(e){notice("З’єднання: "+e.message);}finally{busyStatus=false;}
}
async function navigate(tab){
  current=tab;document.querySelectorAll(".tab").forEach(el=>el.classList.toggle("active",el.id===tab));
  document.querySelectorAll(".nav").forEach(el=>{el.classList.toggle("active",el.dataset.tab===tab);el.classList.toggle("mobile-active",(tab==="trades"&&el.dataset.tab==="paper")||(tab==="backtest"&&el.dataset.tab==="lab"));});
  $("page-title").textContent=TITLES[tab][0];$("page-subtitle").textContent=TITLES[tab][1];
  try{
   if(tab==="overview"){await history();}
   if(tab==="trades")await loadTrades();
   if(tab==="market"){renderSignal();await loadChart();}
   if(tab==="paper"){if(state)renderPaper(state);await loadPaper();}
   if(tab==="diagnostics")await loadDiag();
   if(tab==="lab")await loadLab();
   if(tab==="backtest"){await pollBT();if(backtest)canvasChart($("bt-chart"),btSeries,$("bt-legend"));}
  }catch(e){notice(e.message);}
}
document.querySelectorAll(".nav").forEach(b=>b.addEventListener("click",()=>navigate(b.dataset.tab)));
document.querySelectorAll("[data-jump]").forEach(b=>b.addEventListener("click",()=>navigate(b.dataset.jump)));
$("refresh").addEventListener("click",()=>refresh(true));
["history-days","history-family"].forEach(id=>$(id).addEventListener("change",()=>history().catch(e=>notice(e.message))));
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
  if(current==="market")drawMarket();
  if(current==="paper"&&paperSeries.length)canvasChart($("paper-chart"),paperSeries,$("paper-legend"));
  if(current==="backtest"&&btSeries.length)canvasChart($("bt-chart"),btSeries,$("bt-legend"));
});
let chartRows=[],chartRequest=0,lastChart=0,hoverIndex=-1,paperSeries=[],lastPaper=0,paperRequest=0,resetting=false;
const marketCanvas=$("market-chart");
function renderSignal(){
  const sym=$("chart-symbol").value;if(!state||!sym)return;
  const m=state.markets.find(x=>x.symbol===sym),scanner=state.scanner;
  $("signal-grid").innerHTML=grouped(state.strategies,x=>{
    const id=x.id,spec=x,threshold=spec.short_rsi??70,lower=spec.long_rsi??30;
    const stats=state.entry_diagnostics?.find(z=>z.id===id)?.coins.find(c=>c.symbol===sym),last=stats?.last;
    const title=spec.profile_label||PROFILES[SPECS[id]?.profile]||x.name;
    if(!m||!m.ready)return '<article class="signal-card"><h3>'+safe(title)+'</h3><p class="muted">Очікуємо RSI та EMA200.</p></article>';
    const short=m.prior_rsi!=null&&m.prior_rsi>=threshold&&m.rsi<threshold;
    const long=spec.both&&m.prior_rsi!=null&&m.prior_rsi<=lower&&m.rsi>lower;
    const pos=state.positions.find(x=>x.strategy===id&&x.symbol===sym);
    const trend=m.trend>0?"вище EMA200":m.trend<0?"нижче EMA200":"нейтральний";
    const reason=pos?"Відкрита "+(pos.position.side>0?"LONG":"SHORT")+" позиція":last?DECISION[last.reason]||last.reason:"Ще не перевірено після оновлення";
    return '<article class="signal-card profile-'+safe(spec.profile||"strict")+'"><h3>'+safe(title)+'</h3><p class="'+(pos||last?.reason==="entered"?"positive":"warn-text")+'">'+safe((scanner.paused?"Пауза · ":"")+reason)+'</p><ul><li>RSI 1H: '+fmt(m.prior_rsi,2)+' → '+fmt(m.rsi,2)+'</li><li>SHORT: перетин '+threshold+' вниз · '+(short?"так":"ні")+'</li>'+(spec.both?'<li>LONG: перетин '+lower+' вгору · '+(long?"так":"ні")+'</li>':"")+'<li>Відстань RSI до SHORT-порога: '+fmt(Math.abs(m.rsi-threshold),1)+'</li>'+(spec.both?'<li>Відстань до LONG-порога: '+fmt(Math.abs(m.rsi-lower),1)+'</li>':"")+'<li>Тренд 4H: '+(spec.filter?trend:"не використовується")+'</li><li>Останнє рішення: '+(last?dt(last.t):"—")+' · перевірок '+(stats?.checks||0)+'</li></ul></article>';
  });
  const end=m?Math.floor((m.cursor+900000)/3600000)*3600000:0;
  $("signal-update").textContent=m&&m.ready?sym+" · остання підтверджена 1H: "+dt(end)+" · наступне закриття 1H: "+dt(end+3600000)+" · Київ. Умови оцінюються за закритою 1H, це не новий ордер.":"Очікування підтверджених індикаторів.";
}
async function loadChart(){
  const sym=$("chart-symbol").value,interval=$("chart-interval").value;if(!sym)return;
  const token=++chartRequest;
  try{
    const data=await api("/api/chart?"+new URLSearchParams({symbol:sym,interval,limit:"120"}));
    if(token!==chartRequest)return;
    chartRows=data.rows;hoverIndex=-1;lastChart=Date.now();
    $("chart-empty").hidden=chartRows.length>0;marketCanvas.hidden=!chartRows.length;
    const last=chartRows.at(-1),m=state?.markets.find(x=>x.symbol===sym);
    $("chart-quote").innerHTML='<strong>'+safe(sym)+' '+price(m?.price??last?.c)+'</strong><span>RSI 1H: '+fmt(m?.rsi??last?.rsi,2)+'</span><span>EMA200 4H: '+price(m?.ema4??last?.ema)+'</span><span>Остання 15m: '+dt(m?m.cursor+900000:0)+'</span>';
    $("chart-source").textContent=(data.mode==="demo"?"Історичне демо. ":data.mode==="offline"?"Офлайн: збережені дані. ":"Дані Bybit до останньої закритої свічки. Незакрита свічка не показується. ")+(chartRows.some(x=>x.reconstructed)?"Частина індикаторів до оновлення v1.1 відновлена з історії, тому можливі невеликі відмінності. ":"")+"RSI та EMA показані станом на кінець обраної свічки.";
    $("chart-hover").textContent="Наведи на свічку або торкнись її, щоб побачити OHLC та індикатори.";
    drawMarket();
  }catch(e){if(token===chartRequest){$("chart-source").textContent="Не вдалося оновити графік: "+e.message;lastChart=Date.now();}}
}
function drawMarket(){
  const rows=chartRows,W=marketCanvas.clientWidth,H=marketCanvas.clientHeight;
  if(!rows.length||W<100||H<150)return;
  const ctx=marketCanvas.getContext("2d"),d=Math.min(2,window.devicePixelRatio||1);
  marketCanvas.width=Math.round(W*d);marketCanvas.height=Math.round(H*d);ctx.setTransform(d,0,0,d,0,0);
  const L=W<500?48:62,R=12,T=14,B=28,sep=23,rsiH=Math.max(80,H*.25),priceBottom=H-B-rsiH-sep,rsiTop=priceBottom+sep,rsiBottom=H-B,w=W-L-R,n=rows.length;
  const valid=rows.flatMap(x=>[x.l,x.h,...(x.ema==null?[]:[x.ema])]);
  let min=Math.min(...valid),max=Math.max(...valid);const pad=Math.max((max-min)*.06,max*.0005);min-=pad;max+=pad;
  const px=i=>L+(i+.5)*w/n,py=y=>T+(max-y)/(max-min)*(priceBottom-T),ry=y=>rsiBottom-y/100*rsiH;
  const line=(x1,y1,x2,y2,c)=>{ctx.strokeStyle=c;ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(x1,y1);ctx.lineTo(x2,y2);ctx.stroke();};
  ctx.font="10px system-ui";ctx.fillStyle="#98a3b3";ctx.textAlign="right";
  for(let i=0;i<=4;i++){const v=max-(max-min)*i/4,y=py(v);line(L,y,W-R,y,"#2b333d");ctx.fillText(price(v),L-5,y+3);}
  ctx.fillStyle="#ef7d8213";ctx.fillRect(L,ry(100),w,ry(70)-ry(100));ctx.fillStyle="#72cf9b13";ctx.fillRect(L,ry(30),w,ry(0)-ry(30));
  for(const y of [0,30,50,70,100]){line(L,ry(y),W-R,ry(y),y===30?"#52765f":y===70?"#81505c":"#2b333d");ctx.fillStyle="#98a3b3";ctx.fillText(String(y),L-5,ry(y)+3);}
  const body=Math.max(1,Math.min(14,w/n*.65));
  rows.forEach((b,i)=>{
    const c=b.c>=b.o?"#72cf9b":"#ef7d82",x=px(i);
    line(x,py(b.h),x,py(b.l),c);ctx.fillStyle=c;
    ctx.fillRect(x-body/2,Math.min(py(b.o),py(b.c)),body,Math.max(1,Math.abs(py(b.o)-py(b.c))));
  });
  function overlay(key,map,c){ctx.strokeStyle=c;ctx.lineWidth=1.6;ctx.beginPath();let prev=false;rows.forEach((r,i)=>{if(r[key]==null){prev=false;return;}const x=px(i),y=map(r[key]);if(prev)ctx.lineTo(x,y);else ctx.moveTo(x,y);prev=true;});ctx.stroke();}
  overlay("ema",py,"#f0bd69");overlay("rsi",ry,"#7cb7ee");
  const ticks=W<480?3:5;
  for(let i=0;i<ticks;i++){const idx=Math.round((n-1)*i/(ticks-1));ctx.fillStyle="#98a3b3";ctx.textAlign=i===0?"left":i===ticks-1?"right":"center";ctx.fillText(axisClock.format(rows[idx].t),i===0?L:i===ticks-1?W-R:px(idx),H-7);}
  if(hoverIndex>=0&&hoverIndex<n){const x=px(hoverIndex);line(x,T,x,rsiBottom,"#b5bdca");ctx.beginPath();ctx.arc(x,py(rows[hoverIndex].c),3,0,Math.PI*2);ctx.fillStyle="#e9eef4";ctx.fill();}
  drawMarket.bounds={L,w,n};
}
function marketHover(e){
  const b=drawMarket.bounds;if(!b||!chartRows.length)return;
  const x=e.clientX-marketCanvas.getBoundingClientRect().left;hoverIndex=Math.max(0,Math.min(b.n-1,Math.floor((x-b.L)/b.w*b.n)));
  const r=chartRows[hoverIndex];if(!r)return;
  const end=r.t+({"15m":900000,"1h":3600000,"4h":14400000}[$("chart-interval").value]);
  $("chart-hover").textContent=dt(r.t)+" → "+dt(end)+" · O "+price(r.o)+" · H "+price(r.h)+" · L "+price(r.l)+" · C "+price(r.c)+" · RSI "+fmt(r.rsi,2)+" · EMA "+price(r.ema)+(r.reconstructed?" · відновлено":"");
  drawMarket();
}
marketCanvas.addEventListener("pointermove",marketHover);
marketCanvas.addEventListener("pointerdown",marketHover);
marketCanvas.addEventListener("pointerleave",()=>{hoverIndex=-1;drawMarket();});
function changeChart(){chartRows=[];hoverIndex=-1;marketCanvas.hidden=true;$("chart-empty").hidden=false;renderSignal();loadChart();}
["chart-symbol","chart-interval"].forEach(id=>$(id).addEventListener("change",changeChart));
$("markets").addEventListener("click",e=>{const b=e.target.closest("button[data-symbol]");if(b){$("chart-symbol").value=b.dataset.symbol;changeChart();$("market-chart").scrollIntoView({block:"nearest",behavior:"smooth"});}});
function renderPaper(s){
  const selected=$("paper-strategy").value;
  $("paper-session").textContent=fmt(s.capital,2)+" USDT / стратегія · "+(s.paper_started?"Старт: "+dt(s.paper_started)+" · Київ":"Попередній рахунок (точний час старту не збережено)")+(s.mode==="demo"?" · Історичне демо":"");
  $("paper-reset-note").textContent="Дев’ять незалежних портфелів для порівняння, не спільний депозит. Скидання повертає кожен до "+fmt(s.reset_capital,2)+" USDT; угоди, позиції та графіки PnL очищаються після резервної копії. Бектест зберігається.";
  $("paper-reset").disabled=resetting||s.mode==="demo";
  $("paper-cards").innerHTML=grouped(s.strategies.filter(x=>matches(x.id,selected)),x=>{
    const metrics=[["Баланс",fmt(x.balance)],["Закритий PnL",signed(x.closed_pnl)],["Відкритий PnL¹",signed(x.open_pnl)],["Комісії",fmt(x.fees,4)],["Funding",signed(x.funding,4)],["Маржа",fmt(x.margin_used,2)],["Угоди",fmt(x.trades,0)],["Win Rate",pct(x.winrate)],["Profit Factor",fmt(x.pf)],["Max DD монети",pct(x.max_coin_dd)]];
    return '<article class="panel strategy-card paper-card profile-'+safe(x.profile||SPECS[x.id]?.profile||"strict")+'"><div class="strategy-title"><h3>'+safe(x.profile_label||PROFILES[SPECS[x.id]?.profile]||x.name)+'</h3><span class="pill neutral">USDT</span></div><div class="metric">'+fmt(x.equity)+'</div><div class="metric-caption">Equity · '+fmt(x.initial)+' старт</div><p class="str-desc">'+safe(x.desc||"")+'<br>Старт: '+(s.mode==="demo"?"архів":dt(x.started))+'</p><div class="metric '+color(x.pnl)+'">'+signed(x.pnl)+' <small>USDT</small></div><div class="metric-caption">Чистий PnL · '+signedPct(x.return_pct)+'</div><div class="mini-grid">'+metrics.map(([a,b])=>'<div><span>'+a+'</span><strong>'+safe(b)+'</strong></div>').join("")+'</div><p class="footnote">¹ Відкритий PnL включає витрати поточних позицій.</p></article>';
  });
  const pos=s.positions.filter(x=>matches(x.strategy,selected));$("paper-open-n").textContent=pos.length;
  $("paper-positions").innerHTML=pos.map(x=>tr([safe(strategy(x.strategy)),safe(x.symbol),dt(x.position.t),side(x.position.side),price(x.position.entry),fmt(x.position.margin),price(x.position.sl)+" / "+price(x.position.tp),value(x.unrealized)])).join("");
  $("paper-pos-empty").hidden=pos.length>0;labelTables();
}
async function loadPaper(){
  if(!state)return;const token=++paperRequest,selected=$("paper-strategy").value,metric=$("paper-metric").value,days=Number($("paper-days").value);
  const q=new URLSearchParams({limit:"20"});if(selected.startsWith("family:"))q.set("family",selected.slice(7));else if(selected)q.set("strategy",selected);
  const [rows,log]=await Promise.all([api("/api/history?days="+days),api("/api/trades?"+q)]);
  if(token!==paperRequest||resetting)return;
  const strategies=state.strategies.filter(x=>matches(x.id,selected));
  paperSeries=strategies.map(s=>{
    const f=equity=>metric==="pnl"?equity-s.initial:metric==="pct"?100*(equity/s.initial-1):equity;
    const points=rows.filter(x=>x.strategy===s.id).map(x=>[x.t,f(x.equity)]);
    // New session baseline is real recorded metadata, not an invented historical price.
    const started=s.started??state.paper_started;
    if(started&&state.mode!=="demo"&&(!points.length||started<points[0][0])&&started>=Date.now()-days*86400000)points.unshift([started,f(s.initial)]);
    return {id:s.id,points};
  });
  $("paper-chart-title").textContent=metric==="equity"?"Динаміка equity, USDT":metric==="pnl"?"Чистий PnL, USDT":"Дохідність, %";
  const has=paperSeries.some(s=>s.points.length);$("paper-chart").hidden=!has;$("paper-empty").hidden=has;
  if(has)canvasChart($("paper-chart"),paperSeries,$("paper-legend"));else $("paper-legend").innerHTML="";
  const visible=log.rows.filter(x=>matches(x.strategy,selected)).slice(0,20);
  $("paper-trades").innerHTML=visible.map(x=>tr([dt(x.exit_t),safe(strategy(x.strategy)),safe(x.symbol),side(x.side),safe(REASON[x.reason]||x.reason),value(x.pnl,v=>signed(v,4))])).join("");
  $("paper-trade-empty").hidden=visible.length>0;lastPaper=Date.now();labelTables();
}
["paper-strategy","paper-metric","paper-days"].forEach(id=>$(id).addEventListener("change",()=>{if(state)renderPaper(state);loadPaper().catch(e=>notice(e.message));}));
$("paper-all-trades").addEventListener("click",()=>navigate("trades"));
$("paper-reset").addEventListener("click",async()=>{
  if(!state||resetting)return;
  if(!window.confirm("Скинути всі paper-портфелі до "+fmt(state.reset_capital,2)+" USDT кожен? Угоди, відкриті позиції та PnL буде очищено. Перед скиданням буде створено резервну копію БД."))return;
  resetting=true;++paperRequest;$("paper-reset").disabled=true;$("paper-reset-result").textContent="Створюємо резервну копію та скидаємо…";
  try{
    const x=await api("/api/paper/reset",{confirm:"RESET PAPER"});
    $("paper-reset-result").textContent="Скинуто · "+dt(x.started)+" · Резервна копія: data/paper_backups/"+x.backup;
    tradeOffset=0;lastHistory=0;lastPaper=0;chartRows=[];lastChart=0;resetting=false;
    renderStatus(await api("/api/status"));await loadPaper();
  }catch(e){$("paper-reset-result").textContent="Помилка: "+e.message;}
  finally{resetting=false;if(state)renderPaper(state);}
});

document.addEventListener?.("visibilitychange",()=>{if(!document.hidden)refresh(true);});
setInterval(()=>{if(!document.hidden)refresh(false);},15000);
setInterval(()=>{if(backtestState==="running"&&!document.hidden)pollBT();},1500);
refresh(true);
