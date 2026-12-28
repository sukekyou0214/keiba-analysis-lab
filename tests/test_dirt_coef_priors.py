import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT))


def _saved(tmp_path, priors):
    from dirt_test import params
    p = params()
    d = {'係数': {f: 0.1 for f in p.features}, '学習レース': 10}
    if priors is not None:
        d['priors'] = priors
    f = tmp_path / 'run_log_dirt.json'
    f.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    return f, p.features


def test_nar_coef_without_priors_is_refused(tmp_path):
    import nar_g1_race
    f, _ = _saved(tmp_path, None)
    with pytest.raises(SystemExit):
        nar_g1_race.coefficients(f)


def test_nar_coef_with_priors_restores_them(tmp_path):
    import nar_g1_race
    from dirt_test import params
    cols = list(params().features)
    pri = {'top3': 0.2, 'median': {c: 1.0 for c in cols}, 'mean': {c: 2.0 for c in cols}, 'std': {c: 3.0 for c in cols}}
    f, _ = _saved(tmp_path, pri)
    p, beta, n = nar_g1_race.coefficients(f)
    assert p.priors['mean'][cols[0]] == 2.0 and n == 10 and len(beta) == len(cols)
