import json,sqlite3,tempfile,unittest
from dataclasses import asdict
from pathlib import Path
from ayla.engine import *
from ayla.store import Store
from ayla.scanner import Scanner

class FakeMarket:
    active="fake";requests=0;errors=0

class V12(unittest.TestCase):
    def test_profiles_and_unchanged_exit_rules(self):
        self.assertEqual(len(STRATEGIES),9)
        for family in BASE_STRATEGIES:
            soft,medium,strict=(family+"_soft",family+"_medium",family)
            for s in (soft,medium,strict):
                self.assertEqual(STRATEGIES[s]["stop"],BASE_STRATEGIES[family]["stop"])
                self.assertEqual(STRATEGIES[s]["target"],BASE_STRATEGIES[family]["target"])
                self.assertEqual(STRATEGIES[s]["filter"],BASE_STRATEGIES[family]["filter"])
            self.assertEqual([entry_signal(s,(59,61,-1)) for s in (soft,medium,strict)],[-1,0,0])
            self.assertEqual([entry_signal(s,(64,66,-1)) for s in (soft,medium,strict)],[0,-1,0])
            self.assertEqual([entry_signal(s,(69,71,-1)) for s in (soft,medium,strict)],[0,0,-1])
        self.assertEqual(entry_signal("adaptive_soft",(41,39,1)),1)
        self.assertEqual(entry_signal("adaptive_medium",(36,34,1)),1)
        self.assertEqual(entry_signal("adaptive",(31,29,1)),1)
        self.assertEqual(evaluate_entry("trend_short_soft",(59,61,1)),(-1,"ema_block"))
        self.assertEqual(evaluate_entry("rsi_short_soft",(59,61,1)),(-1,"eligible"))

    def test_v11_database_migration_keeps_original_and_new_profiles(self):
        with tempfile.TemporaryDirectory() as td:
            db=Path(td)/"paper.sqlite3";risk=Risk();symbols=["BTCUSDT","ETHUSDT"]
            old=Store(db,symbols,100,asdict(risk))
            # Reconstruct the exact v1.1 stored definitions and account layout.
            with old.connect() as c:
                cfg=old.meta("config");cfg["strategies"]=BASE_STRATEGIES
                c.execute("UPDATE meta SET v=? WHERE k='config'",(json.dumps(cfg),))
                for s in set(STRATEGIES)-set(BASE_STRATEGIES):c.execute("DELETE FROM accounts WHERE strategy=?",(s,))
                c.execute("DELETE FROM meta WHERE k IN ('profile_started','comparison_started')")
                a=make_account(50);a["balance"]=51;a["equity"]=51;a["trades"]=1
                c.execute("UPDATE accounts SET state=? WHERE strategy='rsi_short' AND symbol='BTCUSDT'",(json.dumps(a),))
                c.execute("INSERT INTO samples VALUES('rsi_short','BTCUSDT',?,51)",(HOUR,))
                c.execute("INSERT INTO market VALUES(?,?,?,?,?,?)",("BTCUSDT",HOUR-STEP,json.dumps(new_indicators()),100,100,HOUR))
            old.set_meta("last_backtest",{"sentinel":True})
            migrated=Store(db,symbols,200,asdict(risk),keep_existing_capital=True,historical=True)
            self.assertEqual(migrated.capital,100)
            row,a=migrated.read_symbol("BTCUSDT")
            self.assertEqual(len(a),9);self.assertEqual(a["rsi_short"]["balance"],51)
            self.assertEqual(a["rsi_short_soft"]["balance"],50)
            self.assertEqual(a["rsi_short_soft"]["active_from"],HOUR)
            self.assertEqual(row["cursor"],HOUR-STEP)
            self.assertTrue(migrated.meta("last_backtest")["sentinel"])
            backup=db.parent/"paper_backups"/migrated.meta("migration_backup")
            with sqlite3.connect(backup) as c:
                self.assertEqual(c.execute("SELECT COUNT(*) FROM accounts").fetchone()[0],6)
                self.assertEqual(c.execute("SELECT COUNT(*) FROM samples").fetchone()[0],1)
            again=Store(db,symbols,200,asdict(risk),keep_existing_capital=True)
            self.assertEqual(again.meta("migration_backup"),backup.name)
            self.assertEqual(len(list(backup.parent.glob("*pre-v12-*.sqlite3"))),1)

    def test_hourly_diagnostics_and_atomic_restart(self):
        with tempfile.TemporaryDirectory() as td:
            db=Path(td)/"p.sqlite3";risk=Risk();s=Store(db,["BTCUSDT"],100,asdict(risk))
            _,accounts=s.read_symbol("BTCUSDT")
            ind=new_indicators()
            ind["last"]=HOUR-STEP
            ind["h1"].update(rsi=59,prior_rsi=61)
            ind["h4"].update(ema=110,close=100)
            s.commit("BTCUSDT",None,HOUR-STEP,ind,100,100,accounts,[],[],[])
            sc=Scanner(s,FakeMarket(),{},risk,"archive")
            row,accounts=s.read_symbol("BTCUSDT")
            bars=[Bar(t,100,100.1,99.9,100,100,100.1,99.9,100) for t in range(HOUR,HOUR+4*STEP,STEP)]
            sc._process("BTCUSDT",row,accounts,bars,2*HOUR,"live")
            details={x["id"]:x for x in s.entry_diagnostics()}
            self.assertEqual(details["rsi_short_soft"]["counts"]["entered"],1)
            self.assertEqual(details["rsi_short"]["counts"]["no_cross"],1)
            self.assertTrue(all(x["checks"]==1 for x in details.values()))
            again=Store(db,["BTCUSDT"],100,asdict(risk))
            self.assertEqual(again.entry_diagnostics(),s.entry_diagnostics())
            self.assertEqual(again.diagnostics()["counts"]["signals"],3)
            self.assertEqual(len(again.state()["positions"]),3)
            again.reset_paper(100)
            self.assertTrue(all(p["checks"]==0 for p in again.entry_diagnostics()))
            self.assertEqual(again.diagnostics()["counts"]["accounts"],9)

if __name__=="__main__":unittest.main()
