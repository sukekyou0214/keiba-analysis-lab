import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import g1_page  # noqa: E402


class G1PageTest(unittest.TestCase):
    def test_before_draw_rows_are_joined_by_name(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for folder, ranks in (('common-M@x', [1, 2]), ('shadow-v5-y', [2, 1])):
                (d / folder).mkdir()
                pd.DataFrame({'馬番': ['', ''], '馬名': ['アー', 'ベー'], '順位': ranks, '判定': ['a', 'b']}).to_csv(
                    d / folder / 'R1.csv', index=False)
            sim = d / 'sim.csv'
            pd.DataFrame({'仮定': ['総合', '総合'], '馬番': ['', ''], '馬名': ['ベー', 'アー'], '平均順位': [3.0, 5.0],
                          '3着以内': [0.4, 0.2]}).to_csv(sim, index=False)
            page = g1_page.build(d, 'R1', 'テスト', sim)
        self.assertIn('<tr><td>—</td><td class=n>アー</td><td>1</td><td>2</td><td>5.0</td><td>20%</td>', page)
        self.assertIn('<tr><td>—</td><td class=n>ベー</td><td>2</td><td>1</td><td>3.0</td><td>40%</td>', page)
        self.assertIn('上位5頭：アー、ベー', page)
        self.assertNotIn('nan', page)


if __name__ == '__main__':
    unittest.main()
