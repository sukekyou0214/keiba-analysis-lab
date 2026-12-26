import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import jra_career as jc  # noqa: E402

RESULT = """<html><body><table><tr><th>着順</th></tr>
<tr><td class="place">1</td><td class="num">8</td><td class="horse"><a>アー</a></td><td class="time">2:22.7</td><td class="margin"></td>
<td class="corner"><ul><li>7</li><li>7</li></ul></td><td class="f_time">34.4</td></tr>
<tr><td class="place">2</td><td class="num">9</td><td class="horse"><a>イー</a></td><td class="time">2:23.0</td><td class="margin">1 1/2</td>
<td class="corner"><ul><li>11</li><li>11</li></ul></td><td class="f_time">34.2</td></tr>
<tr><td class="place">中止</td><td class="num">3</td><td class="horse"><a>ウー</a></td><td class="time"></td><td class="margin"></td>
<td class="corner"><ul><li>1</li></ul></td><td class="f_time"></td></tr>
</table><table><tr><th>ハロンタイム</th><td>12.5 - 11.1</td></tr><tr><th>上り</th><td>4F 47.6 - 3F 35.9</td></tr></table></body></html>"""


class ResultTest(unittest.TestCase):
    def test_margin_corner_and_closing_rank(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'r.html'
            p.write_bytes(RESULT.encode('shift_jis'))
            df, info = jc.read_result(p)
        a, b, c = df.to_dict('records')
        self.assertEqual(a['着差秒'], -0.3)   # 勝ち馬は2着との差をマイナスで
        self.assertEqual(b['着差秒'], 0.3)
        self.assertEqual(a['通過'], '7-7')
        self.assertEqual(b['上がり順位'], 1)  # 推定上りの速い順（算出値）
        self.assertEqual(a['上がり順位'], 2)
        self.assertTrue(c['着順表記'] == '中止' and str(c['上がり順位']) == 'nan')
        self.assertEqual(info['上り'], '4F 47.6 - 3F 35.9')
        self.assertEqual(jc.secs('1:56.7'), 116.7)
