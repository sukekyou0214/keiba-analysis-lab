import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts' / 'ops'))

import eval_h5_day  # noqa: E402


class FillNumbersTest(unittest.TestCase):
    def test_empty_numbers_are_filled_by_horse_id(self):
        with tempfile.TemporaryDirectory() as d:
            pd.DataFrame({'レースID': ['R1', 'R1'], '馬ID': ['A', 'B'], '馬名': ['a', 'b'], '馬番': [3, 7]}) \
                .to_csv(Path(d) / 'R1.csv', index=False, encoding='utf-8-sig')
            eval_h5_day.NUMBERS.clear()
            eval_h5_day.NUMBERS.update(eval_h5_day.load_numbers(d))
        rec = pd.DataFrame({'レースID': ['R1', 'R1', 'R1'], '馬ID': ['B', 'A', 'C'],
                            '馬番': [None, '5', None], '順位': ['1', '2', '3']})
        out = eval_h5_day.fill_numbers(rec)
        eval_h5_day.NUMBERS.clear()
        self.assertEqual(out['馬番'].tolist()[:2], ['7', '5'])  # 既にある馬番は変えない
        self.assertTrue(pd.isna(out['馬番'].iloc[2]))
        self.assertEqual(eval_h5_day.order_of(out), [7, 5])


if __name__ == '__main__':
    unittest.main()
