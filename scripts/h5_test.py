"""近5走版 h5（docs/accuracy/00 の 2026-12-12 追記「h5」どおり。1回だけ）。

戦績を馬柱の近走（最大5走）だけにしたとき、v5（models/v5.json の係数のまま、学習し直さない）が
同じ近5走から計算した全馬共通より上手く並べるかを確かめる。
データ：2024-03-30〜06-02 の土日の JRA 芝・平地、新馬戦以外（作業名 h5s24）。
判定：「v5 − 全馬共通」（上位3に勝ち馬）の開催日単位ブートストラップ（2,000回・種0）95%区間の下限＞0 なら v5 を主予測のまま。
使い方: python -I scripts/h5_test.py --backtest DIR --out DIR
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

ROOT = Path(__file__).resolve().parents[1]


def day_boot(a, b, column='上位3勝ち馬', n=2000, seed=0):
    """同じレースで比べた差（a−b）の、開催日単位ブートストラップ95%区間。a・b は レースID・開催日・column の表。"""
    j = a[['レースID', '開催日', column]].merge(b[['レースID', column]], on='レースID', suffixes=('_a', '_b'))
    j['差'] = j[column + '_a'].astype(float) - j[column + '_b'].astype(float)
    by = {d: g['差'].to_numpy() for d, g in j.groupby('開催日')}
    days = sorted(by)
    rng = np.random.default_rng(seed)
    samples = []
    for _ in range(n):
        pick = rng.integers(0, len(days), len(days))
        samples.append(np.concatenate([by[days[i]] for i in pick]).mean())
    return {'レース数': len(j), '開催日': len(days), '差': float(j['差'].mean()),
            '下限': float(np.percentile(samples, 2.5)), '上限': float(np.percentile(samples, 97.5))}


PAGE_RUNS = 5  # 馬柱に載る近走の数


def last_runs(frame, horses, day, n=PAGE_RUNS):
    """horses の、day より前の直近 n 走だけ（＝そのレースの馬柱に載る近走）。日付の列は「日付」。"""
    f = frame.loc[frame['馬ID'].astype(str).isin(horses)]
    d = pd.to_datetime(f['日付'], errors='coerce')
    f = f.assign(_d=d).loc[d.lt(day)].sort_values('_d', ascending=False)
    return f.groupby(f['馬ID'].astype(str), sort=False).head(n).drop(columns='_d')


class PageView:
    """馬柱を何枚か合わせた戦績から、1レースずつ「そのレースの馬柱の近走」だけを見せる。"""

    def __init__(self, season):
        self.season = season
        self.raw = season.data.bt.raw
        self.history = season.data.bt.history

    def use(self, rid):
        data = self.season.data
        day = pd.Timestamp(data.races.loc[rid, '開催日'])
        horses = set(data.bt.field(rid)['馬ID'].astype(str))
        data.bt.raw = last_runs(self.raw, horses, day)
        hist = last_runs(self.history, horses, day)
        data.by_horse = {k: g for k, g in hist.groupby('馬ID')}
        return hist


def predict_by_page(season, ids, params, beta):
    """全馬共通・v5 を1レースずつ、そのレースの馬柱の近走だけで計算する。各馬の近走の数も返す。"""
    import v4_test as v4
    view = PageView(season)
    common, v5, depth = [], [], []
    for rid in ids:
        hist = view.use(rid)
        common.append(season.common(rid))
        v5.append(v4.predict(season, [rid], params, beta))
        field = season.data.bt.field(rid)
        counts = hist.groupby(hist['馬ID'].astype(str)).size()
        depth += [int(counts.get(h, 0)) for h in field.loc[field['実出走'], '馬ID'].astype(str)]
    s = pd.Series(depth)
    summary = {'馬の数': int(len(s)), '近走の数の平均': float(s.mean()), '最大': int(s.max()) if len(s) else 0,
               '近走0の馬': int(s.eq(0).sum())}
    return pd.concat(common, ignore_index=True), pd.concat(v5, ignore_index=True), summary


def box_tiers(season, ids, pred):
    """box-v1 の区分（各日、頭数の少ない順・同じなら B2 の大きい順。A＝上位3、B＝4〜6、C＝7以下）ごとの v5 上位5頭ボックス的中。"""
    rows = []
    for rid in ids:
        p = pred.loc[pred['レースID'].eq(rid)]
        p = p.assign(_r=pd.to_numeric(p['順位'], errors='coerce')).dropna(subset=['_r']).sort_values('_r')
        if len(p) < 5:
            continue
        field = season.data.bt.field(rid)
        starters = field.loc[field['実出走']]
        top3 = starters.loc[pd.to_numeric(starters['着順'], errors='coerce').le(3), '馬ID'].astype(str)
        vals = kb.race_values(p[['順位', '点数']])
        rows.append({'レースID': rid, '日付': season.data.races.loc[rid, '開催日'], '頭数': len(starters), 'B2': vals['B2'], 'B3': vals['B3'],
                     '的中': bool(len(top3) == 3 and set(top3) <= set(p['馬ID'].astype(str).head(5)))})
    o = kb.order(pd.DataFrame(rows), 'B1')
    o['区分'] = np.where(o['ボックス向き順'] <= 3, 'A', np.where(o['ボックス向き順'] <= 6, 'B', 'C'))
    return {k: {'レース': int(len(g)), '的中': int(g['的中'].sum()), '的中率': float(g['的中'].mean())}
            for k, g in o.groupby('区分')} | {'全体': {'レース': int(len(o)), '的中': int(o['的中'].sum()),
                                                    '的中率': float(o['的中'].mean()) if len(o) else np.nan}}


def main(argv=None):
    import v2_candidates as vc
    import v5_test as v5
    ap = argparse.ArgumentParser()
    ap.add_argument('--backtest', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    season = vc.Season(args.backtest)
    params, beta, _ = v1.load_artifact(ROOT / 'models' / 'v5.json')
    # 取得が壊れたレース（距離が読めない）と新馬戦は除く（結果を見る前に決めた除外。件数は run_log に残す）
    broken = [r for r in season.ids if pd.isna(pd.to_numeric(season.data.races.loc[r, '距離'], errors='coerce'))]
    ids = [r for r in season.ids if r not in broken and not season.data.debut(r)]
    common, pred5, depth = predict_by_page(season, ids, params, beta)
    preds = {'全馬共通': common, 'v5': pred5, '参考：当日の人気': v5.market(season, ids)}
    per = pd.concat([vc.evaluate(season, ids, p).assign(モデル=m) for m, p in preds.items()], ignore_index=True)
    per.to_csv(out / 'per_race_metrics.csv', index=False, encoding='utf-8-sig')
    summary = per.groupby('モデル').apply(keiba_eval.summarize, include_groups=False).reset_index()
    summary.to_csv(out / 'summary.csv', index=False, encoding='utf-8-sig')
    by = {m: per.loc[per['モデル'].eq(m) & per['勝ち馬あり']] for m in preds}
    log = {'評価レース（新馬戦以外）': len(ids), '取得が壊れて除いたレース': broken,
           '開催日': sorted(map(str, season.data.races.loc[ids, '開催日'].unique())),
           '戦績の深さ（そのレースの馬柱の近走）': depth,
           'v5−全馬共通（判定）': day_boot(by['v5'], by['全馬共通'])}
    log['判定'] = ('近5走の期間も v5 を主予測のままにする' if log['v5−全馬共通（判定）']['下限'] > 0
                 else '近5走の期間は全馬共通を主予測にし、v5 は影の予測にする')
    log['記録だけ：v5−当日の人気'] = day_boot(by['v5'], by['参考：当日の人気'])
    log['記録だけ：box-v1 区分ごとの v5 上位5頭ボックス'] = box_tiers(season, ids, preds['v5'])
    from keiba_registry import code_version
    log['コード版'] = code_version()
    (out / 'run_log.json').write_text(json.dumps(log, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    cols = [c for c in ['モデル', 'レース数', '上位3勝ち馬', '上位3勝ち馬率', '首位勝率', '首位3着内率', '三連複5頭的中率'] if c in summary]
    print(summary[cols].to_string())
    print(json.dumps(log, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
