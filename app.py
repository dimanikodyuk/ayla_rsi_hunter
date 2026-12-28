#!/usr/bin/env python3
import argparse,csv,io,json,os,re,signal,sys,threading,time,webbrowser
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from ayla import __version__
from ayla.engine import Risk,SYMBOLS,STRATEGIES,BASE_STRATEGIES
from ayla.market import Bybit
from ayla.store import Store
from ayla.scanner import Scanner
from ayla.backtest import BacktestJob
from ayla.archive import manifest
from ayla.research import analysis
from ayla.maintenance import Autonomous

ROOT=Path(__file__).resolve().parent

def read_config(path):
    c=json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not 10<=float(c["paper_capital"])<=1_000_000:raise ValueError("paper_capital: 10..1000000")
    if not isinstance(c["symbols"],list) or not c["symbols"] or len(c["symbols"])!=len(set(c["symbols"])) or not set(c["symbols"])<=set(SYMBOLS):raise ValueError("Невірний перелік монет")
    if not 15<=int(c["scan_seconds"])<=3600:raise ValueError("scan_seconds: 15..3600")
    if not 200<=int(c["warmup_4h_bars"])<=800:raise ValueError("warmup_4h_bars: 200..800")
    if not 7<=int(c["history_retention_days"])<=730:raise ValueError("history_retention_days: 7..730")
    if not isinstance(c["bybit_endpoints"],list) or not c["bybit_endpoints"] or any(x not in ["https://api.bybit.com","https://api.bybit.nl","https://api.bybit.ae","https://api.bybit.kz"] for x in c["bybit_endpoints"]):raise ValueError("Недозволений публічний Bybit endpoint")
    for key in ("port","scan_seconds","warmup_4h_bars","history_retention_days"):c[key]=int(c[key])
    if not 1<=c["port"]<=65535:raise ValueError("port: 1..65535")
    return c

class Application:
    def __init__(self,config,db,mode):
        self.config=config;self.mode=mode
        self.risk=Risk(float(config["leverage"]),float(config["margin_fraction"]),float(config["fee"]),float(config["slippage"]),float(config["maintenance_margin"])).validate()
        self.store=Store(db,config["symbols"],float(config["paper_capital"]),asdict(self.risk),keep_existing_capital=True,historical=mode=="demo")
        self.market=Bybit(config["bybit_endpoints"])
        self.scanner=Scanner(self.store,self.market,config,self.risk,ROOT/"archive",mode)
        self.backtest=BacktestJob(ROOT/"archive",self.store)
        self.archive=manifest(ROOT/"archive")
        self.autonomous=Autonomous(self)
    def status(self):
        return {"version":__version__,"paper_only":True,"mode":self.mode,"risk":asdict(self.risk),"reset_capital":self.config["paper_capital"],
                "symbols":self.config["symbols"],"scanner":self.scanner.snapshot(),"autonomous":self.autonomous.snapshot(),"entry_diagnostics":self.store.entry_diagnostics(),**self.store.state()}
    def diagnostics(self):
        return {"version":__version__,"python":sys.version.split()[0],"platform":sys.platform,"mode":self.mode,
                "scanner":self.scanner.snapshot(),"risk":asdict(self.risk),"archive":self.archive,"autonomous":self.autonomous.snapshot(),
                "laboratory":{**analysis(self.store,30,scope="forward"),"research_retention_days":self.config["history_retention_days"]},**self.store.diagnostics()}

def handler(app):
    class Handler(BaseHTTPRequestHandler):
        server_version="AylaRSI/1.3"
        def log_message(self,fmt,*args):
            if self.path.startswith("/api") and " 200 " in fmt%args:return
            super().log_message(fmt,*args)
        def respond(self,body,status=200,ctype="application/json; charset=utf-8",extra=None):
            if isinstance(body,(dict,list)):body=json.dumps(body,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode("utf-8")
            if isinstance(body,str):body=body.encode("utf-8")
            self.send_response(status);self.send_header("Content-Type",ctype)
            self.send_header("Content-Length",str(len(body)));self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff");self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            if extra:
                for k,v in extra.items():self.send_header(k,v)
            self.end_headers()
            try:self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):pass
        def do_GET(self):
            try:
                u=urlsplit(self.path);q=parse_qs(u.query);path=u.path
                if path=="/api/status":return self.respond(app.status())
                if path=="/api/history":return self.respond(app.store.history(max(1,min(180,int(q.get("days",["30"])[0])))))
                if path=="/api/chart":
                    sym=q.get("symbol",["BTCUSDT"])[0];interval=q.get("interval",["1h"])[0]
                    if sym not in app.config["symbols"] or interval not in ("15m","1h","4h"):raise ValueError("Невідома монета або інтервал")
                    limit=max(20,min(300,int(q.get("limit",["120"])[0])))
                    return self.respond({"symbol":sym,"interval":interval,"rows":app.store.chart(sym,interval,limit),"mode":app.mode})
                if path=="/api/trades":
                    st=q.get("strategy",[None])[0];sym=q.get("symbol",[None])[0];family=q.get("family",[None])[0]
                    if st and st not in STRATEGIES:raise ValueError("Невідома стратегія")
                    if family and family not in BASE_STRATEGIES:raise ValueError("Невідома родина стратегій")
                    if sym and sym not in app.config["symbols"]:raise ValueError("Невідома монета")
                    limit=max(1,min(200,int(q.get("limit",["50"])[0])));offset=max(0,int(q.get("offset",["0"])[0]))
                    return self.respond(app.store.trades(st,sym,limit,offset,family))
                if path=="/api/trades.csv":
                    rows=app.store.trades(limit=10000)["rows"];out=io.StringIO()
                    cols=["strategy","symbol","side","entry_t","exit_t","entry","exit","qty","margin","notional","pnl","fees","funding","reason","entry_source","exit_source","balance","regime"]
                    w=csv.DictWriter(out,fieldnames=cols,extrasaction="ignore");w.writeheader();w.writerows(rows)
                    return self.respond("\ufeff"+out.getvalue(),ctype="text/csv; charset=utf-8",extra={"Content-Disposition":"attachment; filename=ayla_trades.csv"})
                if path=="/api/diagnostics":return self.respond(app.diagnostics())
                if path=="/api/lab":
                    return self.respond({**analysis(app.store,int(q.get("days",["30"])[0]),q.get("strategy",[None])[0] or None,
                                  q.get("symbol",[None])[0] or None,q.get("scope",["forward"])[0],q.get("source",["all"])[0]),"research_retention_days":app.config["history_retention_days"]})
                if path=="/api/report/latest":
                    report=app.autonomous.report_file()
                    if not report:return self.respond({"error":"Щоденний звіт ще не створено"},404)
                    return self.respond(report.read_bytes(),extra={"Content-Disposition":"attachment; filename=ayla-rsi-"+report.name})
                if path=="/api/backtest":return self.respond(app.backtest.snapshot())
                if path=="/api/archive":return self.respond(app.archive)
                static={"/":("index.html","text/html; charset=utf-8"),"/style.css":("style.css","text/css; charset=utf-8"),"/app.js":("app.js","application/javascript; charset=utf-8"),"/manifest.webmanifest":("manifest.webmanifest","application/manifest+json"),"/icon.png":("icon.png","image/png"),"/icon-512.png":("icon-512.png","image/png")}
                if path in static:
                    fn,ct=static[path];return self.respond((ROOT/"web"/fn).read_bytes(),ctype=ct)
                return self.respond({"error":"Не знайдено"},404)
            except (ValueError,TypeError,KeyError) as e:return self.respond({"error":str(e)},400)
            except Exception as e:
                return self.respond({"error":str(e)},500)
        def do_POST(self):
            try:
                # A custom header and Origin validation block simple cross-site form submissions.
                if self.headers.get("X-Ayla-Request")!="1":return self.respond({"error":"Недозволений запит"},403)
                origin=self.headers.get("Origin")
                if origin and urlsplit(origin).netloc!=self.headers.get("Host"):return self.respond({"error":"Недозволений Origin"},403)
                n=int(self.headers.get("Content-Length","0"))
                if n>16384 or n<0:return self.respond({"error":"Запит завеликий"},413)
                payload=json.loads(self.rfile.read(n) or b"{}")
                if self.path=="/api/control":
                    app.scanner.control(payload.get("action"));return self.respond({"ok":True})
                if self.path=="/api/paper/reset":
                    if payload.get("confirm")!="RESET PAPER":raise ValueError("Потрібне підтвердження скидання")
                    return self.respond(app.scanner.reset_paper(float(app.config["paper_capital"])))
                if self.path=="/api/backtest":
                    app.backtest.start(payload);return self.respond({"ok":True},202)
                return self.respond({"error":"Не знайдено"},404)
            except (ValueError,TypeError,KeyError,AttributeError) as e:return self.respond({"error":str(e)},400)
            except RuntimeError as e:return self.respond({"error":str(e)},409)
            except Exception as e:return self.respond({"error":str(e)},500)
    return Handler

def main():
    p=argparse.ArgumentParser(description="Ayla RSI Hunter — тільки paper trading")
    p.add_argument("--config",default=str(ROOT/"config.json"));p.add_argument("--host");p.add_argument("--port",type=int)
    m=p.add_mutually_exclusive_group();m.add_argument("--demo",action="store_true");m.add_argument("--offline",action="store_true")
    p.add_argument("--db",help="Шлях окремої SQLite БД для нового paper-рахунку")
    p.add_argument("--open",action="store_true",help="Відкрити локальну вебпанель")
    args=p.parse_args();config=read_config(args.config)
    mode="demo" if args.demo else "offline" if args.offline else "live"
    if mode=="demo" and args.db:raise ValueError("Demo завжди використовує окрему data/demo.sqlite3")
    db=Path(args.db).resolve() if args.db else ROOT/"data"/("demo.sqlite3" if mode=="demo" else "paper.sqlite3")
    app=Application(config,db,mode)
    host=args.host or config["host"];port=args.port if args.port is not None else int(config["port"])
    server=ThreadingHTTPServer((host,port),handler(app));server.daemon_threads=True
    def stop(signum,frame):threading.Thread(target=server.shutdown,daemon=True).start()
    signal.signal(signal.SIGTERM,stop)
    try:
        print(f"AYLA RSI HUNTER {__version__} | PAPER ONLY | {mode.upper()}",flush=True)
        print(f"Локальна вебпанель: http://127.0.0.1:{server.server_port}",flush=True)
        if host=="0.0.0.0":print(f"LAN: http://<IP-комп'ютера>:{server.server_port} (не відкривайте порт в інтернет)",flush=True)
        app.scanner.start();app.autonomous.start()
        if args.open:threading.Timer(.5,lambda:webbrowser.open(f"http://127.0.0.1:{server.server_port}")).start()
        server.serve_forever(poll_interval=.5)
    except KeyboardInterrupt:pass
    finally:server.server_close();app.autonomous.close();app.scanner.close()
if __name__=="__main__":
    main()
