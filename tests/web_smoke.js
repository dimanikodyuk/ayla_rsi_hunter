// Dependency-free JavaScript smoke test for UI logic; not a browser layout test.
const fs=require("fs"),vm=require("vm"),assert=require("assert"),path=require("path");
const root=path.resolve(__dirname,"..");
const html=fs.readFileSync(path.join(root,"web/index.html"),"utf8");
const noop=()=>{};
const ctx2d=new Proxy({}, {get:(target,k)=>target[k]||noop,set:(target,k,v)=>{target[k]=v;return true;}});
class El {
  constructor(id=""){this.id=id;this.options=[];this.value="";this.hidden=false;this.disabled=false;this.innerHTML="";this.textContent="";this.dataset={};this.clientWidth=850;this.clientHeight=410;this.classList={toggle:noop};this.listeners={};}
  addEventListener(name,fn){this.listeners[name]=fn;}
  append(...els){if(this.id.endsWith("symbol")){this.options.push(...els);if(!this.value)this.value=els[0].value;}}
  getContext(){return ctx2d;}
  getBoundingClientRect(){return {left:0};}
  scrollIntoView(){}
}
const els=Object.fromEntries([...html.matchAll(/id="([^"]+)"/g)].map(x=>[x[1],new El(x[1])]));
for(const [id,value] of Object.entries({"history-days":"30","paper-days":"30","paper-metric":"equity","chart-interval":"1h","trade-symbol":"","paper-strategy":""}))els[id].value=value;
els["trade-symbol"].options=[new El()];
const time=Date.parse("2026-12-27T12:00:00Z"),market={symbol:"BTCUSDT",cursor:time-900000,price:100,ema4:110,rsi:69,prior_rsi:71,trend:-1,ready:true};
const names=["rsi_short","trend_short","adaptive"].flatMap(f=>[f+"_soft",f+"_medium",f]);
let capital=100,reset=false;
const fields=id=>{const profile=id.endsWith("_soft")?"soft":id.endsWith("_medium")?"medium":"strict",family=id.replace(/_(soft|medium)$/,"");return {family,profile,short_rsi:profile==="soft"?60:profile==="medium"?65:70,long_rsi:profile==="soft"?40:profile==="medium"?35:30,both:family==="adaptive",filter:family!=="rsi_short",started:time};};
const counts={not_ready:0,no_cross:1,ema_block:0,busy:0,no_balance:0,execution_block:0,entered:0};
const diagnosis=()=>names.map(id=>({id,name:id,...fields(id),counts,checks:1,sources:{live:1},coins:[{symbol:"BTCUSDT",counts,checks:1,last:{t:time,prior_rsi:71,rsi:69,reason:"no_cross",source:"live"}}]}));
const state=()=>({version:"1.3.0",mode:"live",capital,reset_capital:200,paper_started:time,risk:{leverage:7,margin:.1},symbols:["BTCUSDT"],scanner:{status:"ready",symbols:{BTCUSDT:{status:"ready"}},paused:false,last_scan:time},entry_diagnostics:diagnosis(),strategies:names.map(id=>({id,name:id,...fields(id),desc:"test",initial:capital,equity:capital+1,balance:capital,return_pct:1,pnl:1,closed_pnl:0,open_pnl:1,fees:.1,funding:0,margin_used:0,trades:1,wins:1,open_positions:0,max_coin_dd:0})),markets:[market],positions:[],accounts:[]});
const rows=Array.from({length:10},(_,i)=>({t:time-(10-i)*3600000,o:100,h:101,l:99,c:100.1,rsi:69,ema:110,reconstructed:false}));
const stats={n:2,pnl:3,wins:1,win_rate:50,pf:2,avg:1.5,avg_win:6,avg_loss:-3,duration_h:4,fees:.1,max_loss_streak:1,sample:"small"};
const hz={n:1,avg:.5,positive_rate:100};
const lab=()=>({scope:"forward",anchor:time,cutoff:time-86400000,timezone:"Europe/Kyiv",trades:2,candidates:4,
  strategies:names.map(id=>({id,name:id,...stats})),coins:[{symbol:"BTCUSDT",...stats}],regimes:[{regime:"up",...stats}],
  heatmap:Array.from({length:168},(_,i)=>({day:Math.floor(i/24),hour:i%24,pnl:i===0?3:0,trades:i===0?2:0,wins:i===0?1:0,candidates:i===0?4:0})),
  research:names.map(id=>({id,name:id,candidates:4,entered:2,replayed:1,h1:hz,h4:hz,h24:hz})),
  reasons:[{reason:"entered",candidates:2,h1:hz,h4:hz,h24:hz}]});
const fakeFetch=async (u,opts)=>{
  if(u==="/api/paper/reset"){assert.equal(JSON.parse(opts.body).confirm,"RESET PAPER");capital=200;reset=true;return {ok:true,json:async()=>({capital,started:time,backup:"backup.sqlite3"})};}
  if(u==="/api/status")return {ok:true,json:async()=>state()};
  if(u==="/api/diagnostics")return {ok:true,json:async()=>({mode:"live",python:"3.13",scanner:{status:"ready",uptime:1,requests:1,api_errors:0},counts:{trades:0,signals:0,samples:9},db_bytes:100,integrity:"ok",entry_diagnostics:diagnosis(),markets:[market],signals:[],events:[]})};
  if(u.startsWith("/api/lab?"))return {ok:true,json:async()=>lab()};
  if(u.startsWith("/api/chart"))return {ok:true,json:async()=>({rows,mode:"live"})};
  if(u.startsWith("/api/history"))return {ok:true,json:async()=>names.map(strategy=>({strategy,t:time,equity:capital+1}))};
  if(u.startsWith("/api/trades"))return {ok:true,json:async()=>({rows:[],total:0})};
  throw Error(u);
};
const sandbox={console,document:{getElementById:id=>{assert(els[id],"Missing element: "+id);return els[id];},querySelectorAll:()=>[],createElement:()=>new El(),createTextNode:x=>x},window:{addEventListener:noop,confirm:()=>true,devicePixelRatio:1},fetch:fakeFetch,URLSearchParams,setTimeout,clearTimeout,setInterval:noop,Intl,Date,Math,Number};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(root,"web/app.js"),"utf8"),sandbox);
(async()=>{
  await new Promise(r=>setTimeout(r,10));
  assert(vm.runInContext('dt(Date.parse("2026-12-27T12:00:00Z"))',sandbox).includes("14:00"));
  assert(vm.runInContext('dt(Date.parse("2026-07-27T12:00:00Z"))',sandbox).includes("15:00"));
  assert.equal((els["strategy-cards"].innerHTML.match(/strategy-card /g)||[]).length,9);
  await vm.runInContext('navigate("market")',sandbox);
  assert(els["signal-grid"].innerHTML.includes("SHORT"));
  assert(!els["market-chart"].hidden);assert(els["chart-quote"].innerHTML.includes("BTCUSDT"));
  await vm.runInContext('navigate("paper")',sandbox);
  assert(els["paper-cards"].innerHTML.includes("Закритий PnL"));
  assert.equal((els["paper-cards"].innerHTML.match(/paper-card /g)||[]).length,9);
  els["paper-strategy"].value="family:adaptive";await vm.runInContext("renderPaper(state);loadPaper()",sandbox);
  assert.equal((els["paper-cards"].innerHTML.match(/paper-card /g)||[]).length,3);
  els["paper-strategy"].value="";
  await vm.runInContext('navigate("lab")',sandbox);
  assert.equal((els["lab-ranking"].innerHTML.match(/<tr>/g)||[]).length,9);
  assert.equal((els["heat-rows"].innerHTML.match(/<td /g)||[]).length,168);
  assert(els["lab-research"].innerHTML.includes("50")||els["lab-research"].innerHTML.includes("100"));
  els["heat-metric"].value="candidates";vm.runInContext("renderHeat()",sandbox);assert(els["heat-rows"].innerHTML.includes(">4</td>"));
  await vm.runInContext('navigate("diagnostics")',sandbox);
  assert.equal((els["diag-funnel"].innerHTML.match(/<tr>/g)||[]).length,9);
  await vm.runInContext('navigate("paper")',sandbox);
  assert(els["paper-session"].textContent.includes("100"));
  await els["paper-reset"].listeners.click();
  assert(reset);assert(els["paper-session"].textContent.includes("200"));
  assert(els["paper-reset-result"].textContent.includes("backup.sqlite3"));
  console.log("UI smoke: Kyiv, chart, 9 profiles, family filters, decision funnel, Lab heatmap, paper reset OK");
})().catch(e=>{console.error(e);process.exitCode=1;});
