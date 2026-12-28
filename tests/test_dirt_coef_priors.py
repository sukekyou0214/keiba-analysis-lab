import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT))


def _saved(folder, priors):
    from dirt_test import params
    d = {'係数': {f: 0.1 for f in params().features}, '学習レース': 10}
    if priors is not None:
        d['priors'] = priors
    f = Path(folder) / 'run_log_dirt.json'
    f.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    return f


class CoefPriorsTests(unittest.TestCase):
    def test_coef_without_priors_is_refused(self):
        import nar_g1_race
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SystemExit):
                nar_g1_race.coefficients(_saved(d, None))

    def test_coef_with_priors_restores_them(self):
        import nar_g1_race
        from dirt_test import params
        cols = list(params().features)
        pri = {'top3': 0.2, 'median': {c: 1.0 for c in cols}, 'mean': {c: 2.0 for c in cols}, 'std': {c: 3.0 for c in cols}}
        with tempfile.TemporaryDirectory() as d:
            p, beta, n = nar_g1_race.coefficients(_saved(d, pri))
        self.assertEqual(p.priors['mean'][cols[0]], 2.0)
        self.assertEqual(n, 10)
        self.assertEqual(len(beta), len(cols))


if __name__ == '__main__':
    unittest.main()
