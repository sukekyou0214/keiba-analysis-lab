import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import v9_test as v9  # noqa: E402


def raw_rows(rows):
    return pd.DataFrame([{'馬ID': h, 'レースID': r, '日付': d, '開催': '中山', '距離': dist, '馬 場': g, '着 順': f,
                          'タイム': t, '上り': u} for h, r, d, dist, g, f, t, u in rows])


class SpeedIndexTest(unittest.TestCase):
    def test_seconds(self):
        self.assertAlmostEqual(v9.seconds('1:48.3'), 108.3)
        self.assertAlmostEqual(v9.seconds('58.9'), 58.9)
        self.assertTrue(np.isnan(v9.seconds('')))

    def test_runs_table_drops_jumps_and_non_numeric_finish(self):
        t = v9.runs_table(raw_rows([('1', 'a', '2024/01/01', '芝1800', '良', '1', '1:48.0', '35.0'),
                                    ('1', 'b', '2024/01/02', '障3000', '良', '1', '3:20.0', '13.0'),
                                    ('1', 'c', '2024/01/03', '芝1800', '良', '中', '', ''),
                                    ('1', 'a', '2024/01/01', '芝1800', '良', '1', '1:48.0', '35.0')]))
        self.assertEqual(list(t['レースID']), ['a'])

    def test_index_faster_is_larger_and_needs_min_runs(self):
        rows = [(str(i), f'r{i}', '2024/01/01', '芝1800', '良', '1', '1:48.0', '35.0') for i in range(20)]
        rows += [('x', 'rx', '2024/01/01', '芝2000', '良', '1', '2:00.0', '35.0')]  # 20走に満たない組
        idx = v9.Index(v9.runs_table(raw_rows(rows)))
        t = idx.apply(v9.runs_table(raw_rows([('h', 'q1', '2024/07/01', '芝1800', '良', '1', '1:47.1', '34.0'),
                                              ('h', 'q2', '2024/07/02', '芝2000', '良', '1', '2:00.0', '34.0')])))
        self.assertAlmostEqual(t.loc[t['レースID'].eq('q1'), '指数'].iloc[0], 0.5)
        self.assertGreater(t.loc[t['レースID'].eq('q1'), '上がり指数'].iloc[0], 0)
        self.assertTrue(np.isnan(t.loc[t['レースID'].eq('q2'), '指数'].iloc[0]))

    def test_pool_ignores_runs_on_or_after_pool_end(self):
        rows = [(str(i), f'r{i}', '2024/06/08', '芝1800', '良', '1', '1:48.0', '35.0') for i in range(30)]
        self.assertEqual(v9.Index(v9.runs_table(raw_rows(rows))).base['タイム'], {})

    def test_speed_features_turf_only_latest_first(self):
        prior = pd.DataFrame({'コース': ['ダ', '芝', '芝'], '指数': [9.0, 1.0, 2.0], '上がり指数': [9.0, 0.5, 0.1]})
        f = v9.speed_features(prior)
        self.assertEqual(f, {'指数最高': 2.0, '前走指数': 1.0, '上がり指数最高': 0.5})
        self.assertTrue(all(np.isnan(v) for v in v9.speed_features(None).values()))


if __name__ == '__main__':
    unittest.main()
