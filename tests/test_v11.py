import json,sqlite3,tempfile,unittest,threading
from dataclasses import asdict
from pathlib import Path
from urllib.request import urlopen,Request
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
from ayla.engine import Risk,STEP,FOUR,HOUR,Bar,STRATEGIES
from ayla.scanner import Scanner
from ayla.store import Store
from app import Application,read_config,handler,ROOT

class FakeMarket:
    active="fake";requests=0;errors=0
    def bars(self,symbol,start,end,warmup=False):
        return [Bar(t,100,101,99,100+((t//STEP)%4)/10,100,101,99,100) for t in range(start,end,STEP)]

class V11(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.db=Path(self.tmp.name)/"paper.sqlite3";self.risk=Risk()
        self.cfg={"warmup_4h_bars":200,"scan_seconds":45,"history_retention_days":180}
        self.target=1798156800000//FOUR*FOUR
    def tearDown(self):self.tmp.cleanup()
    def test_migration_reset_backup_and_restart(self):
        old=Store(self.db,["BTCUSDT"],100,asdict(self.risk))
        sc=Scanner(old,FakeMarket(),self.cfg,self.risk,"archive")
        sc._symbol("BTCUSDT",self.target);sc._symbol("BTCUSDT",self.target+HOUR)
        old.set_meta("last_backtest",{"status":"done","sentinel":True})
        with old.connect() as c:
            c.execute("DELETE FROM candles")
            c.execute("DELETE FROM meta WHERE k='paper_started'")
        updated=Store(self.db,["BTCUSDT"],200,asdict(self.risk),keep_existing_capital=True)
        self.assertEqual(updated.state()["capital"],100)
        self.assertEqual(updated.state()["strategies"][0]["initial"],100)
        sc2=Scanner(updated,FakeMarket(),self.cfg,self.risk,"archive")
        before=updated.read_symbol("BTCUSDT")[0]["indicator"]
        sc2._symbol("BTCUSDT",self.target+HOUR)
        self.assertEqual(updated.read_symbol("BTCUSDT")[0]["indicator"],before)
        points=updated.chart("BTCUSDT","15m",120)
        self.assertEqual(len(points),120);self.assertTrue(points[0]["reconstructed"])
        self.assertFalse(points[-1]["reconstructed"]);self.assertEqual(points[-1]["rsi"],before["h1"]["rsi"])
        sc2.cycle_lock.acquire()
        try:
            with self.assertRaises(RuntimeError):sc2.reset_paper(200)
        finally:sc2.cycle_lock.release()
        snap=sc2.reset_paper(200)
        backup=self.db.parent/"paper_backups"/snap["backup"]
        self.assertTrue(backup.exists())
        with sqlite3.connect(backup) as c:
            self.assertEqual(json.loads(c.execute("SELECT v FROM meta WHERE k='config'").fetchone()[0])["capital"],100)
            self.assertGreater(c.execute("SELECT COUNT(*) FROM samples").fetchone()[0],0)
        self.assertIsNone(updated.read_symbol("BTCUSDT")[0])
        self.assertEqual(updated.state()["capital"],200)
        self.assertEqual(updated.state()["strategies"][0]["equity"],200)
        self.assertEqual(updated.history(),[])
        self.assertTrue(updated.meta("last_backtest")["sentinel"])
        sc2._symbol("BTCUSDT",self.target+2*HOUR)
        self.assertEqual(updated.trades()["total"],0)
        restarted=Store(self.db,["BTCUSDT"],200,asdict(self.risk))
        self.assertEqual(restarted.state()["capital"],200)
        self.assertEqual(restarted.diagnostics()["integrity"],"ok")
    def test_chart_grouping_exact_indicator(self):
        st=Store(self.db,["BTCUSDT"],200,asdict(self.risk));sc=Scanner(st,FakeMarket(),self.cfg,self.risk,"archive")
        sc._symbol("BTCUSDT",self.target+STEP)
        rows=st.chart("BTCUSDT","1h",120);self.assertEqual(len(rows),120)
        self.assertEqual(rows[-1]["t"]+HOUR,self.target)
        self.assertEqual(rows[-1]["h"],101);self.assertEqual(rows[-1]["l"],99)
        self.assertAlmostEqual(rows[-1]["c"],100.3)
        rows=st.chart("BTCUSDT","15m",120);current=st.state()["markets"][0]
        self.assertEqual(rows[-1]["rsi"],current["rsi"]);self.assertEqual(rows[-1]["ema"],current["ema4"])
        self.assertTrue(all(not x["reconstructed"] for x in rows))
        self.assertLessEqual(len(st.chart("BTCUSDT","15m",9999)),14*96+1)
    def test_api(self):
        cfg=read_config(ROOT/"config.json");cfg["symbols"]=["BTCUSDT"]
        app=Application(cfg,self.db,"offline")
        server=ThreadingHTTPServer(("127.0.0.1",0),handler(app));t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        base="http://127.0.0.1:"+str(server.server_port)
        try:
            def get(path):return json.load(urlopen(base+path))
            def post(path,data):return json.load(urlopen(Request(base+path,data=json.dumps(data).encode(),headers={"X-Ayla-Request":"1","Content-Type":"application/json"})))
            self.assertEqual(get("/api/status")["capital"],200)
            self.assertEqual(get("/api/chart?symbol=BTCUSDT&interval=1h")["rows"],[])
            with self.assertRaises(HTTPError) as e:get("/api/chart?symbol=NO&interval=1h")
            self.assertEqual(e.exception.code,400)
            with self.assertRaises(HTTPError) as e:post("/api/paper/reset",{})
            self.assertEqual(e.exception.code,400)
            self.assertEqual(post("/api/paper/reset",{"confirm":"RESET PAPER"})["capital"],200)
        finally:server.shutdown();server.server_close();t.join()
if __name__=="__main__":unittest.main()
