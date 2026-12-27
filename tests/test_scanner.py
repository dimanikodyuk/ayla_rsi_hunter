import tempfile,unittest
from pathlib import Path
from dataclasses import asdict
from ayla.engine import *
from ayla.store import Store
from ayla.scanner import Scanner

class FakeMarket:
    active="fake";requests=0;errors=0
    def bars(self,symbol,start,end,warmup=False):
        return [Bar(t,100,100.2,99.8,100,100,100.2,99.8,100) for t in range(start,end,STEP)]
class ScanTest(unittest.TestCase):
    def test_bootstrap_no_history_trades_and_restart_catchup(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"paper.sqlite3";risk=Risk()
            s=Store(db,["BTCUSDT"],100,asdict(risk))
            target=1_798_156_800_000;target=target//FOUR*FOUR
            cfg={"warmup_4h_bars":200,"scan_seconds":45,"history_retention_days":180}
            sc=Scanner(s,FakeMarket(),cfg,risk,"archive")
            sc._symbol("BTCUSDT",target)
            row,a=s.read_symbol("BTCUSDT")
            self.assertEqual(row["cursor"],target-STEP)
            self.assertIsNotNone(row["indicator"]["h4"]["ema"])
            self.assertEqual(s.trades()["total"],0)
            s2=Store(db,["BTCUSDT"],100,asdict(risk));sc2=Scanner(s2,FakeMarket(),cfg,risk,"archive")
            sc2._symbol("BTCUSDT",target+4*STEP)
            self.assertEqual(s2.read_symbol("BTCUSDT")[0]["cursor"],target+3*STEP)
            count=s2.diagnostics()["counts"]["samples"]
            sc2._symbol("BTCUSDT",target+4*STEP)
            self.assertEqual(count,s2.diagnostics()["counts"]["samples"])
            self.assertEqual(s2.trades()["total"],0)
if __name__=="__main__":unittest.main()
