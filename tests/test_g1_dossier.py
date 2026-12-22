import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import g1_dossier as gd  # noqa: E402


def runners():
    return pd.DataFrame({'馬ID': ['A', 'B', 'C', 'D'], '着順原文': ['1', '2', '3', '取消'], '馬番': ['3', '1', '2', '4'],
                         '人気': ['2', '1', '3', ''], 'タイム': ['2:31.6', '2:31.7', '2:31.9', ''], '後3F': ['35.0', '34.6', '35.0', ''],
                         '通過': ['9-9-8-7', '12-12-12-10', '2-2-2-2', ''], '斤量': ['58.0', '56.0', '58.0', '58.0'],
                         '馬体重': ['514 (+6)', '470 (0)', '500 (-2)', ''], '騎手': ['戸崎圭', 'ルメール', '武豊', '']})


class DossierTest(unittest.TestCase):
    def test_agari_rank_uses_finishers_only_and_ties_share_rank(self):
        self.assertEqual(gd.agari_rank(runners(), 'B'), 1)
        self.assertEqual(gd.agari_rank(runners(), 'A'), 2)
        self.assertEqual(gd.agari_rank(runners(), 'C'), 2)
        r = runners()
        r.loc[2, '後3F'] = ''
        self.assertIsNone(gd.agari_rank(r, 'A'))  # 1頭でも上がりが読めなければ出さない

    def test_verify_matches_items_and_short_jockey_names(self):
        run = {'着順': '1', '馬番': '3', '人気': '2', '走破タイム': '2:31.6', '上がり3F': '35.0', '通過': '9-9-8-7', '斤量': '58.0',
               '馬体重': '514(+6)', '頭数': '4', '馬場': '良', '距離表記': '芝2500', '日付': '2025/12/28', '騎手': '戸崎圭太', 'レースID': 'X'}
        info = {'頭数': 4, '馬場': '', '条件欄1': '15:40発走 / 芝2500m 右 A / 良', '距離': 2500, 'ページの開催日': '2025-12-28'}
        v = gd.verify_run(run, 'A', info, runners())
        self.assertTrue(all(s.startswith('一致') for s, _, _ in v.values()), v)
        self.assertEqual(v['騎手'][0], '一致（略称）')
        self.assertEqual(v['馬場'][0], '一致')
        run['上がり3F'] = '35.1'
        self.assertEqual(gd.verify_run(run, 'A', info, runners())['上がり3F'][0], '不一致')

    def test_overseas_run_is_not_verified(self):
        run = {'着順': '5', '走破タイム': '2:29.5', '上がり3F': None, 'レースID': None}
        v = gd.verify_run(run, 'A', None, None)
        self.assertEqual({s for s, _, _ in v.values()}, {'照合不可'})

    def test_common_races_by_race_id_or_overseas_key(self):
        R = pd.DataFrame({'馬名': ['a', 'b', 'c', 'a', 'b'], '馬ID': ['1', '2', '3', '1', '2'],
                          'レースID': ['202605050812', '202605050812', '202605050812', None, None],
                          '日付': ['2026/11/29'] * 3 + ['2026/07/25'] * 2, '競馬場': ['東京'] * 3 + ['アスコット'] * 2,
                          'レース名': ['ジャパンC GI'] * 3 + ['キングジョ GI'] * 2, '着順': ['3', '1', '取消', '5', '2']})
        C = gd.common_races(R, None)
        self.assertEqual(C['_key'].nunique(), 2)
        M = gd.matrix(C, ['a', 'b', 'c'])
        ab = M.loc[M['馬'].eq('a') & M['相手'].eq('b')].iloc[0]
        self.assertEqual((ab['対戦'], ab['先着'], ab['後着']), (2, 0, 2))
        ac = M.loc[M['馬'].eq('a') & M['相手'].eq('c')].iloc[0]
        self.assertEqual((ac['対戦'], ac['先着']), (1, 1))  # 相手が取消（着順なし）なら先着として数える

    def test_provisional_counts_fan_vote_foreign_then_prize(self):
        H = pd.DataFrame({'馬名': list('abcde'), '決定順': ['1', '2', '外', '3', '4'],
                          '区分': ['ファン投票', 'ファン投票', '外国馬', '賞金順', '賞金順']})
        p = gd.provisional(H, slots=4)
        self.assertEqual(list(p.loc[p['暫定'].eq('暫定16頭'), '馬名']), ['a', 'b', 'c', 'd'])
        self.assertEqual(set(p.loc[p['境界'], '馬名']), {'c', 'e'})


if __name__ == '__main__':
    unittest.main()
