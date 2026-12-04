"""JRA ダートの当たりやすさ区分 box-dirt を1回だけ確かめる（docs/accuracy/00 の 2026-12-04 追記どおり）。

  python scripts/box_dirt_test.py --train <dirt-v1 の学習データ（dirt_x）> --check <2025年秋の JRA ダート（dirt25a）> --out DIR
芝の box-v1（B1）と同じ並べ方で、点を dirt-v1 に替える。的中＝dirt-v1 の上位5頭が1〜3着を占めた（三連複5頭ボックス）。
的中率は過去の割合で、当たる確率ではない。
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

import keiba_box as kb  # noqa: E402
import keiba_eval  # noqa: E402
import keiba_model_v1 as v1  # noqa: E402
from dirt_weekend import fit_dirt  # noqa: E402


def tier_of(n):
    return 'A' if n <= 3 else 'B' if n <= 6 else 'C'


def races_table(check, p, beta):
    import accuracy_experiment as ax
    data = ax.Data(keiba_eval.Backtest(check))
    rows, skipped = [], []
    for rid in data.races.index:
        info = data.races.loc[rid]
        if data.debut(rid):
            continue
        if rid not in data.complete:
            skipped.append({'レースID': rid, '理由': '戦績がそろっていない'})
            continue
        f = data.features(rid, p)
        r = v1.rank_race(f, beta, p)
        field = data.bt.field(rid)
        st = field.loc[field['実出走']].assign(馬ID=lambda x: x['馬ID'].astype(str))
        top = set(st.loc[st['着順'].le(3), '馬ID'])
        if len(st) < 5 or len(top) < 3:
            skipped.append({'レースID': rid, '理由': '5頭未満か1〜3着がそろわない'})
            continue
        r = r.assign(馬ID=r['馬ID'].astype(str)).loc[lambda x: x['馬ID'].isin(set(st['馬ID']))]
        top5 = set(r.sort_values('順位').head(5)['馬ID'])
        pop5 = set(st.loc[pd.to_numeric(st['人気'], errors='coerce').le(5), '馬ID'])
        rows.append({'日付': info['開催日'], 'レースID': rid, **kb.race_values(r), '的中': top <= top5, '人気的中': top <= pop5})
    return pd.DataFrame(rows), skipped


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--train', required=True)
    ap.add_argument('--check', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    p, beta, n = fit_dirt(a.train)
    t, skipped = races_table(a.check, p, beta)
    o = kb.order(t, 'B1')
    o['区分'] = o['ボックス向き順'].map(tier_of)
    o.sort_values(['日付', 'ボックス向き順']).to_csv(out / 'box_dirt_check.csv', index=False, encoding='utf-8-sig')
    days = o['日付'].unique()
    by_day = {d: g for d, g in o.groupby('日付')}
    rng = np.random.default_rng(0)
    diffs = []
    for _ in range(2000):
        s = pd.concat([by_day[d] for d in rng.choice(days, len(days))])
        diffs.append(s.loc[s['区分'].eq('A'), '的中'].mean() - s['的中'].mean())
    a_rate, all_rate = o.loc[o['区分'].eq('A'), '的中'].mean(), o['的中'].mean()
    lo, hi = float(np.nanpercentile(diffs, 2.5)), float(np.nanpercentile(diffs, 97.5))
    per = o.groupby('区分').agg(レース=('的中', 'size'), 的中率=('的中', 'mean'), 人気上位5の的中率=('人気的中', 'mean')).reset_index()
    from keiba_registry import code_version
    log = {'段階': '確認（2025年秋・1回だけ）', 'dirt-v1 学習レース': n, '開催日': len(days), 'レース': len(o),
           'A の的中率': float(a_rate), '全レースの的中率': float(all_rate), '差': float(a_rate - all_rate), '差の95%区間': [lo, hi],
           '判定': '合格（ダートにも区分を出す）' if lo > 0 else '不合格（ダートには区分を出さない）',
           '区分別': per.to_dict('records'), '全レースの人気上位5の的中率': float(o['人気的中'].mean()),
           '除いたレース': skipped, 'コード版': code_version()}
    (out / 'run_log_box_dirt.json').write_text(json.dumps(log, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps({k: v for k, v in log.items() if k != '除いたレース'} | {'除いたレース数': len(skipped)}, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
