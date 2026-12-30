"""jra-full の検証（docs/accuracy/00 の 2026-12-30 追記どおり。1回だけ）。

JRA 公式の結果ページから作った全戦績（scripts/jra_archive.py の出力）で、全馬共通と v5（models/v5.json の係数のまま）を
2025-12-06〜2026-02-28 の JRA 芝・平地（新馬戦以外）に当てはめる。
判定：「v5 − 全馬共通」（どちらも全戦績、上位3に勝ち馬）の開催日単位ブートストラップ（2,000回・種0）95%区間の下限＞0 なら
v5 を主予測、そうでなければ全馬共通を主予測にする。
記録だけ：同じデータを直近5走に絞った版、当日の人気、box-v1 区分。
使い方: python -I scripts/jra_full_test.py --backtest <jra_archive の出力> --out <出力>
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd  # noqa: E402

import keiba_eval  # noqa: E402
import keiba_model_v1 as v1  # noqa: E402
from h5_test import box_tiers, day_boot, predict_by_page  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def depth(season, ids):
    """各馬の、そのレースより前の戦績の数（全戦績）。"""
    h = season.data.bt.history
    out = []
    for rid in ids:
        day = pd.Timestamp(season.data.races.loc[rid, '開催日'])
        field = season.data.bt.field(rid)
        horses = field.loc[field['実出走'], '馬ID'].astype(str)
        sub = h.loc[h['馬ID'].astype(str).isin(set(horses)) & h['日付'].lt(day)]
        counts = sub.groupby(sub['馬ID'].astype(str)).size()
        out += [int(counts.get(x, 0)) for x in horses]
    s = pd.Series(out)
    return {'馬の数': int(len(s)), '戦績の数の平均': float(s.mean()) if len(s) else 0.0,
            '最大': int(s.max()) if len(s) else 0, '戦績0の馬': int(s.eq(0).sum())}


def main(argv=None):
    import v2_candidates as vc
    import v4_test as v4
    import v5_test as v5
    ap = argparse.ArgumentParser()
    ap.add_argument('--backtest', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    season = vc.Season(args.backtest)
    params, beta, _ = v1.load_artifact(ROOT / 'models' / 'v5.json')
    broken = [r for r in season.ids if pd.isna(pd.to_numeric(season.data.races.loc[r, '距離'], errors='coerce'))]
    ids = [r for r in season.ids if r not in broken and not season.data.debut(r)
           and season.data.races.loc[r, 'コース'] == '芝']  # 全馬共通・v5 は芝の方式（ダートは dirt-v1 で別に確かめる）
    full_depth = depth(season, ids)
    common_full = pd.concat([season.common(r) for r in ids], ignore_index=True)
    v5_full = v4.predict(season, ids, params, beta)
    season.common_memo, season.memo = {}, {}
    common5, v5_5, depth5 = predict_by_page(season, ids, params, beta)
    preds = {'全馬共通（全戦績）': common_full, 'v5（全戦績）': v5_full, '全馬共通（直近5走）': common5,
             'v5（直近5走）': v5_5, '参考：当日の人気': v5.market(season, ids)}
    per = pd.concat([vc.evaluate(season, ids, p).assign(モデル=m) for m, p in preds.items()], ignore_index=True)
    per.to_csv(out / 'per_race_metrics.csv', index=False, encoding='utf-8-sig')
    summary = per.groupby('モデル').apply(keiba_eval.summarize, include_groups=False).reset_index()
    summary.to_csv(out / 'summary.csv', index=False, encoding='utf-8-sig')
    by = {m: per.loc[per['モデル'].eq(m) & per['勝ち馬あり']] for m in preds}
    log = {'評価レース（芝・新馬戦以外）': len(ids), '取得が壊れて除いたレース': broken,
           '開催日': sorted(map(str, season.data.races.loc[ids, '開催日'].unique())),
           '戦績の深さ（全戦績）': full_depth, '戦績の深さ（直近5走）': depth5,
           'v5−全馬共通（判定、全戦績）': day_boot(by['v5（全戦績）'], by['全馬共通（全戦績）'])}
    log['判定'] = ('2027-01-04 から v5 を主予測にする（JRA全戦績版）' if log['v5−全馬共通（判定、全戦績）']['下限'] > 0
                 else '2027-01-04 から全馬共通を主予測にし、v5 は影の予測にする（JRA全戦績版）')
    log['記録だけ：全馬共通 全戦績−直近5走'] = day_boot(by['全馬共通（全戦績）'], by['全馬共通（直近5走）'])
    log['記録だけ：v5 全戦績−直近5走'] = day_boot(by['v5（全戦績）'], by['v5（直近5走）'])
    log['記録だけ：v5（全戦績）−当日の人気'] = day_boot(by['v5（全戦績）'], by['参考：当日の人気'])
    log['記録だけ：全馬共通（全戦績）−当日の人気'] = day_boot(by['全馬共通（全戦績）'], by['参考：当日の人気'])
    log['記録だけ：box-v1 区分ごとの v5（全戦績）上位5頭ボックス'] = box_tiers(season, ids, preds['v5（全戦績）'])
    from keiba_registry import code_version
    log['コード版'] = code_version()
    (out / 'run_log.json').write_text(json.dumps(log, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    cols = [c for c in ['モデル', 'レース数', '上位3勝ち馬', '上位3勝ち馬率', '首位勝率', '首位3着内率', '三連複5頭的中率'] if c in summary]
    print(summary[cols].to_string())
    print(json.dumps(log, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
