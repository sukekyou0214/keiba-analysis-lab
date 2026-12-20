import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import g1_compare  # noqa: E402


class G1CompareTest(unittest.TestCase):
    def test_features_count_facts_from_last_five_runs(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'h.csv'
            pd.DataFrame({
                '日付': ['2026/11/29', '2026/11/01', '2026/06/14', '2025/12/28', '2025/10/01', '2025/05/01'],
                '開催': ['東京', '東京', '阪神', '中山', '中山', '京都'],
                'レース名': ['ジャパンC GI', '天皇賞(秋 GI', '宝塚記念 GI', '有馬記念 GI', '条件', '古い'],
                '頭 数': ['18', '17', '18', '16', '10', '10'], '着 順': ['3', '1', '中止', '2', '1', '1'],
                '距離': ['芝2400', '芝2000', '芝2200', '芝2500', 'ダ2400', '芝2500'],
                '着差': ['0.4', '-0.4', '', '0.1', '-0.2', '0'],
                '通過': ['11-13', '14-16', '', '2-2', '1-1', '1-1'],
                'レース格': ['G1', 'G1', 'G1', 'G1', '', ''],
            }).to_csv(p, index=False, encoding='utf-8-sig')
            runs = g1_compare.runs_of(p)
        self.assertEqual(len(runs), 5)  # 近5走だけ
        f = g1_compare.features(runs, '中山', '芝', 2500, pd.Timestamp('2026-12-27'))
        self.assertEqual(f['G1最高'], '1着（3戦）')   # 中止は着順なし
        self.assertEqual(f['重賞3着内'], '3/4')
        self.assertEqual(f['距離'], '2着（2戦）')     # 芝2400・芝2500（ダ2400 は数えない）
        self.assertEqual(f['コース'], '1/1')          # 中山の芝だけ
        self.assertEqual(f['着差中央値'], '-0.1')  # 0.4・-0.4・0.1・-0.2 の中央値 -0.05
        self.assertTrue(f['前走'].startswith('4週・ジャパンC GI 3着'))


if __name__ == '__main__':
    unittest.main()
