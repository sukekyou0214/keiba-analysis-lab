import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import g1_course_record as cr  # noqa: E402


class CourseRecordTest(unittest.TestCase):
    def test_joins_snapshots_without_duplicates_and_counts(self):
        a = pd.DataFrame({'日付': ['2025/12/28', '2025/09/27'], '開催': ['中山', '中山'], 'レース名': ['有馬記念 GI', 'オールカマー GII'],
                          '距離': ['芝2500', '芝2200'], '着 順': ['3', '1'], 'レースID': ['202506050811', '202506040711']})
        b = pd.DataFrame({'日付': ['2026/11/29', '2025/12/28', '2026/07/25', '2026/06/14'], '開催': ['東京', '中山', 'アスコット', '阪神'],
                          'レース名': ['ジャパンC GI', '有馬記念 GI', 'キングジョ GI', '宝塚記念 GI'], '距離': ['芝2400', '芝2500', '芝2390', '芝2200'],
                          '着 順': ['中止', '3', '5', '取消'], 'レースID': ['202605050812', '202506050811', None, '202609030411']})
        with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
            a.to_csv(Path(d1) / 'horse_X.csv', index=False)
            b.to_csv(Path(d2) / 'horse_X.csv', index=False)
            runs = cr.collect(['X'], [d1, d2])['X']
        self.assertEqual(len(runs), 5)  # 有馬記念は1回だけ
        t = cr.table(runs)
        self.assertEqual(t['中山・芝'], '1-0-1-0')
        self.assertEqual(t['中山芝2500m'], '0-0-1-0')
        self.assertEqual(t['芝2300〜2600m 全場'], '0-0-1-2')     # 有馬3着・JC中止・キングジョージ5着
        self.assertEqual(t['芝2300〜2600m 中山以外'], '0-0-0-2')
        self.assertEqual(t['芝2000〜2200m 中山以外'], '0-0-0-0')  # 取消は数えない


if __name__ == '__main__':
    unittest.main()


class CheckTotalTest(unittest.TestCase):
    def test_total_matches_jra_and_skips_scratches(self):
        runs = pd.DataFrame({'着順': ['1', '3', '除外', '中止', '12'], '競馬場': ['中山'] * 5, '距離表記': ['芝2500'] * 5, '日付': ['2026/01/01'] * 5})
        self.assertEqual(cr.line(runs), '1-0-1-2')
        self.assertTrue(cr.check_total(runs, [1, 0, 1, 2, 4]))
        self.assertFalse(cr.check_total(runs, [1, 0, 1, 2, 5]))
        self.assertFalse(cr.check_total(runs, None))
