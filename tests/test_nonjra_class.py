import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from keiba_model_v1 import nonjra_class  # noqa: E402


class NonJraClassTests(unittest.TestCase):
    def test_overseas_grades(self):
        self.assertEqual(nonjra_class('BCクラシ GI', 'キーンランド'), 'G1')
        self.assertEqual(nonjra_class('サウジC GI', ''), 'G1')
        self.assertEqual(nonjra_class('コリアC GII', 'ソウル'), 'G2')
        self.assertEqual(nonjra_class('コリアC GIII', 'ソウル'), 'G3')

    def test_south_america_g1_is_read_as_g3(self):
        self.assertEqual(nonjra_class('ナシオナル GI', 'チリ'), 'G3')

    def test_jpn_and_unknown(self):
        self.assertEqual(nonjra_class('川崎記念 Jpn1'), 'G1')
        self.assertEqual(nonjra_class('白山大賞典 Jpn3'), 'G3')
        self.assertIsNone(nonjra_class('勝島王冠競 重賞'))
        self.assertIsNone(nonjra_class('師走特別(B1)'))
        self.assertIsNone(nonjra_class('GIの日特別'))


if __name__ == '__main__':
    unittest.main()
