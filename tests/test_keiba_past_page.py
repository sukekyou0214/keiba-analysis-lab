"""馬柱ページ（shutuba_past）から近走を読む・週末一括で db の代わりに使う（実通信なし）。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from keiba_past_page import parse_past_page

CELL = ('<td class="Past Ranking_2"><div class="Data_Item">'
        '<div class="Data01"><span>2026.11.08 京都</span><span class="Num">2</span></div>'
        '<div class="Data02"><a href="https://race.netkeiba.com/race/result.html?race_id=202608050211">みやこＳ</a>'
        '<span class="Icon_GradeType Icon_GradeType3"></span></div>'
        '<div class="Data05">ダ1800 1:50.3 <strong>稍</strong></div>'
        '<div class="Data03">16頭 7番 3人 川田将雅 57.0</div>'
        '<div class="Data06">5-5-4-3 (36.8) 512(+6)</div>'
        '<div class="Data07">サンプルホース(0.1)</div></div></td>')
EMPTY = '<td class="Past Rest"></td>'


def page():
    row1 = ('<tr class="HorseList" id="tr_1"><td class="Horse_Info"><a href="https://db.netkeiba.com/horse/2021105555">テストワン</a></td>'
            + CELL + EMPTY + '</tr>')
    row2 = '<tr class="HorseList" id="tr_2"><td class="Horse_Info"><a href="https://db.netkeiba.com/horse/2023100001">シンバ</a></td>' + EMPTY + '</tr>'
    return f'<table class="Shutuba_Table Shutuba_Past5_Table">{row1}{row2}</table>'


class ParseTests(unittest.TestCase):
    def test_reads_one_run_in_db_columns(self):
        runs, horses = parse_past_page(page())
        self.assertEqual(horses, {'2021105555': 'テストワン', '2023100001': 'シンバ'})
        self.assertEqual(len(runs), 1)
        r = runs.iloc[0]
        self.assertEqual((r['日付'], r['開催'], r['レース名'], r['レースID']), ('2026/11/08', '京都', 'みやこＳ', '202608050211'))
        self.assertEqual((r['距離'], r['馬 場'], r['タイム']), ('ダ1800', '稍', '1:50.3'))
        self.assertEqual((r['頭 数'], r['馬 番'], r['人 気'], r['着 順']), ('16', '7', '3', '2'))
        self.assertEqual((r['騎手'], r['斤 量']), ('川田将雅', '57.0'))
        self.assertEqual((r['通過'], r['上り'], r['馬体重'], r['着差']), ('5-5-4-3', '36.8', '512(+6)', '0.1'))
        self.assertEqual(r['レース格'], 'G3')

    def test_converts_like_db_history(self):
        from keiba_core import convert_auto
        runs, _ = parse_past_page(page())
        c = convert_auto(runs)
        self.assertEqual(c.iloc[0]['コース'], 'ダ')
        self.assertEqual(c.iloc[0]['距離_m'], 1800)
        self.assertEqual(c.iloc[0]['4角順位'], 3)
        self.assertAlmostEqual(c.iloc[0]['上がり3F_秒'], 36.8)


class WeekendUseTests(unittest.TestCase):
    def test_past_rows_used_without_db_request(self):
        import keiba_weekend_batch as wb
        runs, _ = parse_past_page(page())
        past = {h: g for h, g in runs.groupby('馬ID')}
        entries = pd.DataFrame([{'馬ID': '2021105555', '馬名': 'テストワン', 'レースID': '202606050611'},
                                {'馬ID': '2023100001', '馬名': 'シンバ', 'レースID': '202606050611'}])
        races = pd.DataFrame([{'レースID': '202606050611', 'レース名': '2歳1勝クラス'}])
        with tempfile.TemporaryDirectory() as d, patch('keiba_core.get_results') as db, \
                patch('keiba_fetch_policy.POLICY.cooldown_until', return_value=1e12):
            cache = wb.HistoryCache(Path(d))
            wb.fetch_histories(entries, cache, races, past)
            db.assert_not_called()
            self.assertEqual(cache.status('2021105555'), '成功')
            self.assertEqual(cache.status('2023100001'), '取得不可')
            self.assertEqual(len(cache.load('2021105555')), 1)


if __name__ == '__main__':
    unittest.main()


class StatusTests(unittest.TestCase):
    def test_short_status_is_written_out(self):
        html = page().replace('Past Ranking_2', 'Past').replace('<span class="Num">2</span>', '<span class="Num">除</span>')
        runs, _ = parse_past_page(html)
        self.assertEqual(runs.iloc[0]['着 順'], '除外')
