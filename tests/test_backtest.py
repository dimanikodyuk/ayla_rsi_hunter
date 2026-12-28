import unittest
from pathlib import Path
from ayla.backtest import run

class BacktestRegression(unittest.TestCase):
    def test_original_2026_results(self):
        root=Path(__file__).resolve().parents[1]/"archive"
        result=run(root,{"start":"2026-01-01","end":"2026-12-24","strategies":["rsi_short","trend_short","adaptive"]})
        expected={"rsi_short":(18.7122517948,501),"trend_short":(11.9575825834,210),"adaptive":(18.4960276726,274)}
        for item in result["results"]:
            ret,count=expected[item["id"]]
            self.assertAlmostEqual(item["return_pct"],ret,places=6)
            self.assertEqual(item["trades"],count)
            self.assertEqual(item["liquidations"],0)
if __name__=="__main__":unittest.main()
