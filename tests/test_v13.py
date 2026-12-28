import json,sqlite3,tempfile,unittest,time,threading
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from urllib.request import urlopen
from ayla.engine import *
from ayla.store import Store
from ayla.scanner import Scanner
from ayla.research import analysis,regime,make_candidate,observe
from ayla.maintenance import Autonomous
from app import Application,handler,read_config,ROOT

class FakeMarket:
    active="fake";requests=errors=0

class V13(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"paper.sqlite3"
        self.risk=Risk();self.store=Store(self.path,["BTCUSDT"],100,asdict(self.risk),historical=True)
    def tearDown(self):self.tmp.cleanup()
    def bar(self,t,o=100,c=100):
        return Bar(t,o,max(o,c),min(o,c),c,o,max(o,c),min(o,c),c)
    def test_horizons_and_restart_without_lookahead(self):
        st=self.store;_,accounts=st.read_symbol("BTCUSDT")
        ind=new_indicators();ind["last"]=HOUR-STEP
        ind["h1"].update(rsi=59,prior_rsi=61)
        ind["h4"].update(ema=90,close=100)
        self.assertEqual(regime(ind),"up")
        st.commit("BTCUSDT",None,HOUR-STEP,ind,100,100,accounts,[],[],[])
        sc=Scanner(st,FakeMarket(),{},self.risk,"archive")
        row,accounts=st.read_symbol("BTCUSDT")
        sc._process("BTCUSDT",row,accounts,[self.bar(HOUR)],HOUR+STEP,"live")
        candidates=st.pending_research("BTCUSDT")
        self.assertEqual(len(candidates),3)
        self.assertEqual({x["reason"] for x in candidates},{"entered","ema_block"})
        self.assertTrue(all(x["r1"] is None for x in candidates))
        restarted=Store(self.path,["BTCUSDT"],100,asdict(self.risk),historical=True)
        sc2=Scanner(restarted,FakeMarket(),{},self.risk,"archive")
        row,accounts=restarted.read_symbol("BTCUSDT")
        bars=[self.bar(t,100,100) for t in range(HOUR+STEP,2*HOUR,STEP)]
        bars[-1]=self.bar(2*HOUR-STEP,100,99)
        sc2._process("BTCUSDT",row,accounts,bars,2*HOUR,"catchup")
        c=[x for x in restarted.pending_research("BTCUSDT") if x["t"]==HOUR]
        self.assertTrue(all(abs(x["r1"]-1)<1e-9 and x["r4"] is None and x["replayed"] for x in c))
        row,accounts=restarted.read_symbol("BTCUSDT")
        sc2._process("BTCUSDT",row,accounts,[self.bar(t) for t in range(2*HOUR,25*HOUR,STEP)],25*HOUR,"live")
        with restarted.connect() as db:
            old=[json.loads(x[0]) for x in db.execute("select data from research where t=?",(HOUR,))]
            self.assertEqual(len(old),3)
            self.assertTrue(all(x["r4"]==0 and x["r24"]==0 for x in old))
        report=analysis(restarted,30,scope="forward")
        self.assertGreaterEqual(report["candidates"],3)
        self.assertEqual(len(report["heatmap"]),168)
        self.assertEqual(sum(x["candidates"] for x in report["heatmap"]),report["candidates"])

    def test_analysis_scopes_and_regime_heatmap(self):
        st=self.store;st.set_meta("lab_started",2*HOUR)
        _,a=st.read_symbol("BTCUSDT");ind=new_indicators()
        trade=lambda t,p,rg,source:dict(strategy="rsi_short",symbol="BTCUSDT",entry_t=t,exit_t=t+STEP,pnl=p,regime=rg,entry_source=source,fees=.1,funding=0)
        rows=[trade(HOUR,2,"up","live"),trade(2*HOUR,-1,"down","catchup"),trade(3*HOUR,3,"flat","live")]
        st.commit("BTCUSDT",None,4*HOUR,ind,100,100,a,rows,[],[])
        f=analysis(st,30,scope="forward")
        self.assertEqual(f["trades"],2)
        self.assertEqual(sum(x["pnl"] for x in f["heatmap"]),2)
        self.assertEqual(next(x for x in f["strategies"] if x["id"]=="rsi_short")["pf"],3)
        self.assertEqual(analysis(st,30,scope="all",source="live")["trades"],2)
        self.assertEqual(analysis(st,30,scope="forward",source="live")["trades"],1)
        self.assertEqual(analysis(st,30,strategy="adaptive")["trades"],0)
        with self.assertRaises(ValueError):analysis(st,0)

    def test_schema_additive_for_v12(self):
        st=self.store;st.set_meta("sentinel",{"persist":True})
        _,a=st.read_symbol("BTCUSDT");a["rsi_short"]["balance"]=123
        st.commit("BTCUSDT",None,HOUR,new_indicators(),100,100,a,[],[],[])
        with st.connect() as c:
            c.execute("DROP TABLE research")
            c.execute("DELETE FROM meta WHERE k='lab_started'")
        upgraded=Store(self.path,["BTCUSDT"],100,asdict(self.risk),historical=True)
        self.assertEqual(upgraded.read_symbol("BTCUSDT")[1]["rsi_short"]["balance"],123)
        self.assertTrue(upgraded.meta("sentinel")["persist"])
        self.assertEqual(upgraded.meta("lab_started"),HOUR+STEP)
        self.assertEqual(upgraded.diagnostics()["counts"]["research"],0)
        # Reset clears the research epoch but preserves the old DB in manual backup.
        upgraded.reset_paper(100)
        self.assertGreater(upgraded.meta("lab_started"),HOUR)

    def test_daily_sqlite_backup_atomic_report_rotation_and_watchdog(self):
        app=SimpleNamespace(store=self.store,scanner=SimpleNamespace(stop_event=threading.Event(),paused=False,thread=None,heartbeat=time.monotonic()),mode="live",config={"scan_seconds":45})
        app.diagnostics=lambda:{"ok":True,"secret_free":True}
        a=Autonomous(app)
        for d in range(1,16):
            b,r=a.daily(f"2026-12-{d:02d}")
        self.assertEqual(len(list(a.backup_dir.glob("*.sqlite3"))),7)
        self.assertEqual(len(list(a.report_dir.glob("*.json"))),14)
        with sqlite3.connect(b) as c:
            self.assertEqual(c.execute("pragma quick_check").fetchone()[0],"ok")
            self.assertEqual(c.execute("select count(*) from accounts").fetchone()[0],9)
        self.assertTrue(json.loads(r.read_text())["ok"])
        self.assertEqual(a.report_file(),r)
        self.assertIsNone(a.watchdog_fault());app.scanner.heartbeat-=1000
        self.assertIsNotNone(a.watchdog_fault());app.scanner.paused=True;self.assertIsNone(a.watchdog_fault())
        with patch.object(a,"_backup",side_effect=AssertionError("must not duplicate")):a.daily("2026-12-15")

    def test_lab_http_and_manifest(self):
        cfg=read_config(ROOT/"config.json");cfg["symbols"]=["BTCUSDT"]
        app=Application(cfg,self.path,"offline")
        # Existing Store capital retained by app.
        server=ThreadingHTTPServer(("127.0.0.1",0),handler(app))
        t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        base="http://127.0.0.1:"+str(server.server_port)
        try:
            def get(path):return json.load(urlopen(base+path))
            self.assertEqual(len(get("/api/lab")["strategies"]),9)
            self.assertEqual(len(get("/api/lab?strategy=rsi_short")["strategies"]),1)
            self.assertIn("laboratory",get("/api/diagnostics"))
            self.assertEqual(get("/manifest.webmanifest")["display"],"standalone")
            with urlopen(base+"/icon.png") as r:self.assertEqual(r.read(8),b"\x89PNG\r\n\x1a\n")
        finally:server.shutdown();server.server_close();t.join()

if __name__=="__main__":unittest.main()
