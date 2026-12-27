import unittest,tempfile,json
from dataclasses import asdict
from pathlib import Path
from ayla.engine import *
from ayla.store import Store
from ayla.scanner import Scanner

def bar(t=0,o=100,h=100.1,l=99.9,c=100,f=0.):
    return Bar(t,o,h,l,c,o,h,l,c,f)
class EngineTests(unittest.TestCase):
    def test_signals_are_confirmed(self):
        self.assertEqual(entry_signal("rsi_short",(69,71,1)),-1)
        self.assertEqual(entry_signal("rsi_short",(71,72,-1)),0)
        self.assertEqual(entry_signal("trend_short",(69,71,1)),0)
        self.assertEqual(entry_signal("trend_short",(69,71,-1)),-1)
        self.assertEqual(entry_signal("adaptive",(31,29,1)),1)
        self.assertEqual(entry_signal("adaptive",(31,29,-1)),0)
    def test_short_target(self):
        a=make_account(100);r=Risk(7,.1,0,0)
        closed,_=step(a,"rsi_short","BTCUSDT",bar(h=100.1,l=96,c=97),(69,71,-1),r)
        self.assertAlmostEqual(a["balance"],102.1)
        self.assertEqual(closed[0]["reason"],"target")
    def test_stop_priority(self):
        a=make_account(100);r=Risk(7,.1,0,0)
        closed,_=step(a,"rsi_short","BTCUSDT",bar(h=103,l=96,c=100),(69,71,-1),r)
        self.assertAlmostEqual(a["balance"],98.6)
        self.assertEqual(closed[0]["reason"],"stop")
    def test_funding_and_fees(self):
        a=make_account(100);r=Risk(7,.1,.00055,0)
        step(a,"rsi_short","BTCUSDT",bar(),(69,71,-1),r)
        self.assertAlmostEqual(a["balance"],100-.0385)
        trades,_=step(a,"rsi_short","BTCUSDT",bar(STEP,f=.001),(None,None,-1),r,force_end=True)
        self.assertAlmostEqual(a["balance"],100-.077+.07)
        self.assertAlmostEqual(trades[0]["funding"],.07)
        self.assertEqual(trades[0]["reason"],"period_end")
    def test_liquidation(self):
        a=make_account(100);r=Risk(7,.1,0,0)
        closed,_=step(a,"rsi_short","BTCUSDT",bar(h=120,l=99,c=115),(69,71,-1),r)
        self.assertEqual(a["liquidations"],1)
        self.assertAlmostEqual(a["balance"],90)
    def test_continuity_and_signal_is_previous_close(self):
        ind=new_indicators()
        for i in range(80):
            b=bar(i*STEP,100+i,100+i+1,99+i,100+i)
            if i%4==0 and i:
                self.assertEqual(ind["last"],b.t-STEP)
                if ind["h1"]["rsi"] is not None:self.assertEqual(signal(ind,b.t)[0],100)
            feed(ind,b)
        with self.assertRaises(ValueError):feed(ind,bar(81*STEP))
    def test_ema_seed(self):
        d=indicator()
        for i in range(200):feed_close(d,float(100+i))
        self.assertAlmostEqual(d["ema"],199.5)
        feed_close(d,300);self.assertAlmostEqual(d["ema"],200.5)
    def test_atomic_restart_and_duplicate_protection(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"test.sqlite3";risk=Risk()
            s=Store(db,["BTCUSDT"],100,asdict(risk))
            row,a=s.read_symbol("BTCUSDT");self.assertIsNone(row)
            ind=new_indicators();feed(ind,bar())
            # Persist a position and cursor atomically.
            ind["h1"]["rsi"]=69;ind["h1"]["prior_rsi"]=71
            step(a["rsi_short"],"rsi_short","BTCUSDT",bar(STEP),(69,71,-1),risk)
            feed(ind,bar(STEP))
            s.commit("BTCUSDT",None,STEP,ind,100,100,a,[],[],[])
            s2=Store(db,["BTCUSDT"],100,asdict(risk))
            row2,b=s2.read_symbol("BTCUSDT")
            self.assertEqual(row2["cursor"],STEP);self.assertIsNotNone(b["rsi_short"]["position"])
            closed,_=step(b["rsi_short"],"rsi_short","BTCUSDT",bar(2*STEP,h=100,l=96,c=97),(None,None,-1),risk)
            feed(row2["indicator"],bar(2*STEP,h=100,l=96,c=97))
            s2.commit("BTCUSDT",STEP,2*STEP,row2["indicator"],97,97,b,closed,[],[])
            with self.assertRaises(RuntimeError):s2.commit("BTCUSDT",STEP,2*STEP,row2["indicator"],97,97,b,closed,[],[])
            self.assertEqual(s2.trades()["total"],1)
            self.assertEqual(s2.diagnostics()["integrity"],"ok")
    def test_configuration_change_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"t.sqlite3";Store(db,["BTCUSDT"],100,asdict(Risk()))
            with self.assertRaises(RuntimeError):Store(db,["BTCUSDT"],200,asdict(Risk()))

if __name__=="__main__":unittest.main()
