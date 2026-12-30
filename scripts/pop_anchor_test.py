"""pop-anchor（人気を出発点にした方式）の学習と検証（docs/accuracy/00 の 2026-12-31 追記どおり。検証は1回だけ）。

各馬の入力：log(当日の人気)、v5 の項目（models/v5.json と同じ作り方）、全馬共通の点数。
1着馬を当てる条件付きロジット（レース内ソフトマックス、L2=1.0）で学び、点数の高い順に並べる。勝率は出さない。
学習：2025-06-07〜2026-11-29、検証：2026-12-05〜2026-12-28（JRA 芝・平地、新馬戦以外）。
判定：「pop-anchor − 当日の人気」（上位3に勝ち馬）の開催日単位ブートストラップ（2,000回・種0）95%区間の下限＞0 なら採用。
使い方: python -I scripts/pop_anchor_test.py --backtest <jra_archive の出力> --out <出力>
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import keiba_eval  # noqa: E402
import keiba_model_v1 as v1  # noqa: E402
from h5_test import day_boot  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TRAIN = ('2025-06-07', '2026-11-29')
TEST = ('2026-12-05', '2026-12-28')
L2 = 1.0


def rows(season, ids, params):
    """レースごとの入力表（実出走の馬だけ）。勝ち＝1着。"""
    import v2_candidates as vc
    out = []
    for rid in ids:
        f = season.features(rid, params)
        field = season.data.bt.field(rid)
        field = field.loc[field['実出走']].assign(馬ID=lambda x: x['馬ID'].astype(str))
        res = field[['馬ID', '人気', '着順']].rename(columns={'人気': '当日人気', '着順': '結果着順'})
        g = f.assign(馬ID=f['馬ID'].astype(str)).merge(res, on='馬ID', how='inner')
        pop = pd.to_numeric(g['当日人気'], errors='coerce')
        g['log人気'] = np.log(pop.fillna(len(g)).clip(lower=1))
        g['勝ち'] = pd.to_numeric(g['結果着順'], errors='coerce').eq(1).astype(float)
        out.append(g.assign(レースID=rid)[['レースID', '馬ID', 'log人気', vc.COMMON, *params.features, '勝ち']])
    return pd.concat(out, ignore_index=True)


def fit(train, cols):
    """欠損＝学習期間の中央値、標準化＝学習期間の平均・標準偏差。条件付きロジットをニュートン法で学ぶ。"""
    x = train[cols].apply(pd.to_numeric, errors='coerce')
    med = x.median()
    x = x.fillna(med)
    mean, std = x.mean(), x.std().replace(0, 1.0)
    z = ((x - mean) / std).to_numpy(float)
    y = train['勝ち'].to_numpy(float)
    groups = [np.asarray(v) for v in train.reset_index(drop=True).groupby('レースID').indices.values()]
    groups = [g for g in groups if y[g].sum() == 1]
    beta = np.zeros(len(cols))
    for _ in range(50):
        grad, hess = -L2 * beta, -L2 * np.eye(len(cols))
        for g in groups:
            s = z[g] @ beta
            p = np.exp(s - s.max())
            p /= p.sum()
            zg = z[g]
            mu = p @ zg
            grad += y[g] @ zg - mu
            hess -= (zg * p[:, None]).T @ zg - np.outer(mu, mu)
        step = np.linalg.solve(hess, grad)
        beta -= step
        if np.abs(step).max() < 1e-8:
            break
    priors = {'median': med.to_dict(), 'mean': mean.to_dict(), 'std': std.to_dict()}
    return beta, priors, len(groups)


def score(frame, cols, beta, priors):
    x = frame[cols].apply(pd.to_numeric, errors='coerce').fillna(pd.Series(priors['median']))
    z = ((x - pd.Series(priors['mean'])) / pd.Series(priors['std'])).to_numpy(float)
    s = z @ beta
    out = frame[['レースID', '馬ID']].assign(点数=s)
    out['順位'] = out.groupby('レースID')['点数'].rank(ascending=False, method='first').astype(int)
    return out


def main(argv=None):
    import v2_candidates as vc
    import v5_test as v5
    ap = argparse.ArgumentParser()
    ap.add_argument('--backtest', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    season = vc.Season(a.backtest)
    params, _, _ = v1.load_artifact(ROOT / 'models' / 'v5.json')
    races = season.data.races
    ok = [r for r in races.index if races.loc[r, 'コース'] == '芝' and not season.data.debut(r)
          and pd.notna(pd.to_numeric(races.loc[r, '距離'], errors='coerce'))]
    within = lambda r, p: p[0] <= str(races.loc[r, '開催日'])[:10] <= p[1]  # noqa: E731
    train_ids = [r for r in ok if within(r, TRAIN)]
    test_ids = [r for r in ok if within(r, TEST)]
    cols = ['log人気', vc.COMMON, *params.features]
    train = rows(season, train_ids, params)
    beta, priors, n = fit(train, cols)
    test = rows(season, test_ids, params)
    pa = score(test, cols, beta, priors)
    common = pd.concat([season.common(r) for r in test_ids], ignore_index=True)
    preds = {'pop-anchor': pa, '全馬共通（全戦績）': common, '参考：当日の人気': v5.market(season, test_ids)}
    per = pd.concat([vc.evaluate(season, test_ids, p).assign(モデル=m) for m, p in preds.items()], ignore_index=True)
    per.to_csv(out / 'per_race_metrics.csv', index=False, encoding='utf-8-sig')
    summary = per.groupby('モデル').apply(keiba_eval.summarize, include_groups=False).reset_index()
    summary.to_csv(out / 'summary.csv', index=False, encoding='utf-8-sig')
    by = {m: per.loc[per['モデル'].eq(m) & per['勝ち馬あり']] for m in preds}
    log = {'学習レース': n, '学習期間': TRAIN, '検証レース': len(test_ids), '検証期間': TEST,
           '開催日': sorted(map(str, races.loc[test_ids, '開催日'].unique())),
           '係数（標準化した項目に対して）': dict(zip(cols, map(float, beta))), 'priors': priors,
           'pop-anchor−当日の人気（判定）': day_boot(by['pop-anchor'], by['参考：当日の人気'])}
    if len(test_ids) < 60:
        log['判定'] = '判定保留（検証が60レース未満）'
    else:
        log['判定'] = ('2027-01-04 から pop-anchor を主予測にする' if log['pop-anchor−当日の人気（判定）']['下限'] > 0
                     else 'pop-anchor は採らない（主予測は全馬共通 JRA全戦績版のまま）')
    log['記録だけ：pop-anchor−全馬共通'] = day_boot(by['pop-anchor'], by['全馬共通（全戦績）'])
    from keiba_registry import code_version
    log['コード版'] = code_version()
    (out / 'run_log.json').write_text(json.dumps(log, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    cols_s = [c for c in ['モデル', 'レース数', '上位3勝ち馬', '上位3勝ち馬率', '首位勝率', '首位3着内率', '三連複5頭的中率'] if c in summary]
    print(summary[cols_s].to_string())
    print(json.dumps({k: v for k, v in log.items() if k != 'priors'}, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
