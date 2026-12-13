"""ダート版の模擬レース sim-dirt（docs/accuracy/00 の 2026-12-02 追記どおり）。

sim-jc（jc_simulation.py）と同じ作り方で、使う走を「ダ」に替え、距離の範囲を候補（±400m / ±200m）で選ぶ。
使い方:
  python scripts/dirt_simulation.py select --backtest DIR --out DIR             # 2026-09-12〜10-25 で候補を選ぶ（各2,000回）
  python scripts/dirt_simulation.py check  --backtest DIR --band 200 --out DIR  # 2026-10-31〜11-23 で1回だけ確かめる（各10,000回）
出す割合は模擬レース上の割合で、当たる確率ではない。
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

import jc_simulation as js  # noqa: E402

SELECT, CHECK = ('2026-09-12', '2026-10-25'), ('2026-10-31', '2026-11-23')
NANKAN = ('2025-10-01', '2025-11-30')  # 00 の 2026-12-08 追記2（南関東での較正。各2,000回・D200）


def per_horse(backtest, span, band, n_sim, recent=0):
    """期間内の JRA ダート（新馬戦以外）を並べ、馬ごとの模擬の結果と実際の着順の表を返す。"""
    import v2_candidates as vc
    js.SURFACE, js.BAND_M = 'ダ', band
    season = vc.Season(backtest)
    view = None
    if recent:  # 近5走版：1レースずつ、そのレースの馬柱の近走だけ（00 の 2026-12-13 追記）
        from h5_test import PageView
        view = PageView(season)
    else:
        h_all = js.histories(season.data.bt.raw)
        hist_all = {k: g for k, g in h_all.groupby(h_all['馬ID'].astype(str))}
    rows, skipped = [], []
    for rid in season.ids:
        info = season.data.races.loc[rid]
        if season.data.debut(rid) or not (span[0] <= info['開催日'] <= span[1]):
            continue
        if view:
            view.use(rid)
            h_all = js.histories(season.data.bt.raw)
            hist_all = {k: g for k, g in h_all.groupby(h_all['馬ID'].astype(str))}
        dist = pd.to_numeric(info['距離'], errors='coerce')
        field = season.data.bt.field(rid)
        st = field.loc[field['実出走']].assign(馬ID=lambda x: x['馬ID'].astype(str))
        if pd.isna(dist) or len(st) < 5 or st['着順'].le(3).sum() < 3:
            skipped.append(rid)
            continue
        horses = st['馬ID'].tolist()
        hist = {hid: hist_all[hid] for hid in horses if hid in hist_all}
        per = {}
        allr = []
        for i, s in enumerate(js.SCENARIOS):
            fr = {hid: js.runs_of(hist[hid], info['開催日'], int(dist), s) if hid in hist else pd.DataFrame() for hid in horses}
            allr.append(js.simulate(horses, js.run_values(fr, info['競馬場'], int(dist)), js.SEED + i, n_sim))
        tot = js.summarize(horses, np.vstack(allr))
        rows.append(tot.merge(st[['馬ID', '馬番', '着順', '人気']], on='馬ID').assign(レースID=rid))
    return pd.concat(rows, ignore_index=True), skipped


def race_metrics(tab):
    out = []
    for rid, g in tab.groupby('レースID'):
        top = set(g.loc[g['着順'].le(3), '馬番'])
        sim5 = set(g.sort_values(['3着以内', '平均順位'], ascending=[False, True]).head(5)['馬番'])
        pop5 = set(g.loc[pd.to_numeric(g['人気'], errors='coerce').le(5), '馬番'])
        out.append({'レースID': rid, '含む': len(top & sim5), 'BOX': top <= sim5, '人気含む': len(top & pop5), '人気BOX': top <= pop5})
    return pd.DataFrame(out)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=('select', 'check', 'nankan'))
    ap.add_argument('--backtest', required=True)
    ap.add_argument('--band', type=int)
    ap.add_argument('--out', required=True)
    ap.add_argument('--recent', type=int, default=0, help='各馬そのレースより前の直近N走（馬柱）だけ')
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    from keiba_registry import code_version
    if a.mode == 'select':
        res = {}
        for name, band in (('D400', 400), ('D200', 200)):
            tab, skipped = per_horse(a.backtest, SELECT, band, 2000)
            m = race_metrics(tab)
            res[name] = {'レース': len(m), '含む': float(m['含む'].mean()), 'BOX': float(m['BOX'].mean()), '人気含む': float(m['人気含む'].mean()),
                         '人気BOX': float(m['人気BOX'].mean()), '除いたレース': skipped}
        best = 'D200' if res['D200']['含む'] >= res['D400']['含む'] else 'D400'
        log = {'段階': '選択（2026-09-12〜10-25、各2,000回）', '候補': res, '選んだ候補': best, 'コード版': code_version()}
    else:
        span, n_sim = (NANKAN, 2000) if a.mode == 'nankan' else (CHECK, js.N_SIM)
        tab, skipped = per_horse(a.backtest, span, a.band, n_sim, a.recent)
        tab.to_csv(out / 'check_dirt_per_horse.csv', index=False, encoding='utf-8-sig')
        m = race_metrics(tab)
        p = tab['3着以内'].clip(.001, .999).to_numpy()
        x, y = np.log(p / (1 - p)), tab['着順'].le(3).astype(float).to_numpy()
        b = js.fit_logit(x, y)
        rng = np.random.default_rng(0)
        ids = tab['レースID'].to_numpy()
        uniq = np.unique(ids)
        idx = {r: np.where(ids == r)[0] for r in uniq}
        sl = [js.fit_logit(x[k], y[k])[1] for k in (np.concatenate([idx[r] for r in rng.choice(uniq, len(uniq))]) for _ in range(2000))]
        lo, hi = float(np.quantile(sl, .025)), float(np.quantile(sl, .975))
        bins = [0, .1, .2, .3, .4, .5, 1.01]
        labels = ['0〜10%', '10〜20%', '20〜30%', '30〜40%', '40〜50%', '50%以上']
        tab['区間'] = pd.cut(tab['3着以内'], bins, right=False, labels=labels)
        cal = tab.assign(実=tab['着順'].le(3).astype(float)).groupby('区間', observed=False).agg(頭数=('実', 'size'), 模擬=('3着以内', 'mean'), 実際=('実', 'mean')).reset_index()
        stage = ('南関東での較正（2025-10-01〜11-30・1回だけ、各2,000回）' if a.mode == 'nankan'
                 else '確認（2026-10-31〜11-23・1回だけ、各10,000回）')
        log = {'段階': stage, '戦績': f'近{a.recent}走（馬柱）' if a.recent else '取得した戦績すべて', '距離の範囲': a.band, 'レース': len(m), '馬': len(tab), '除いたレース': skipped,
               '較正の切片と傾き': [float(b[0]), float(b[1])], '傾きの95%区間': [lo, hi],
               '判定': '合格（模擬レース上の割合として出す）' if lo <= 1 <= hi else '不合格（出さない）',
               '較正の表': cal.to_dict('records'),
               '比べる相手': {'模擬 含む': float(m['含む'].mean()), '人気 含む': float(m['人気含む'].mean()), '模擬 BOX': float(m['BOX'].mean()), '人気 BOX': float(m['人気BOX'].mean())},
               '想定ペース': '過去走の公表ペースがないため全馬同じ値', 'コード版': code_version()}
    (out / f'run_log_{a.mode}_dirt.json').write_text(json.dumps(log, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps(log, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
