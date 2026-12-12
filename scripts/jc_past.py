"""sim-jc を過去のジャパンCに当てはめる（docs/accuracy/00 の 2026-11-29 追記「過去10年」どおり。参考、判定なし）。

使い方: python scripts/jc_past.py --backtest DIR [DIR ...] --out DIR [--name 有馬記念]
各 DIR の races/*.json から --name（既定「ジャパンC」。有馬記念・ホープフルS にも使う。00 の 2026-12-08 追記2）で始まるレースを探し、jc_simulation.py と同じ作り方（6仮定×各10,000回・同じ種）で並べる。
出す割合は模擬レース上の割合で、当たる確率ではない。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd  # noqa: E402

import jc_simulation as js  # noqa: E402
import keiba_model_v1 as v1  # noqa: E402
import v4_test as v4  # noqa: E402
from h5_test import PageView  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def one_race(season, rid):
    info = season.data.races.loc[rid]
    field = season.data.bt.field(rid)
    st = field.loc[field['実出走']].assign(馬ID=lambda x: x['馬ID'].astype(str))
    raw = season.data.bt.raw
    raw = raw.loc[raw['馬ID'].astype(str).isin(st['馬ID'])]
    h = js.histories(raw) if not raw.empty else pd.DataFrame()
    hist = {k: g for k, g in h.groupby(h['馬ID'].astype(str))} if not h.empty else {}
    _, total = js.race_sim(hist, st['馬ID'].tolist(), info['開催日'], info['競馬場'], int(float(info['距離'])))
    return total.merge(st[['馬ID', '馬名', '馬番', '着順', '人気']], on='馬ID').assign(レースID=rid, 開催日=info['開催日'])


def main(argv=None):
    import v2_candidates as vc
    ap = argparse.ArgumentParser()
    ap.add_argument('--backtest', nargs='+', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--name', default='ジャパンC', help='レース名の先頭（例：有馬記念、ホープフルS）')
    ap.add_argument('--recent', type=int, default=0,
                    help='戦績を各馬そのレースより前の直近N走だけにする（馬柱の近5走版は 5）。全馬共通・v5 の上位5頭も参考に出す')
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    per, summary = [], []
    for path in a.backtest:
        ids = [p.stem for p in (Path(path) / 'races').glob('*.json')
               if json.loads(p.read_text(encoding='utf-8')).get('レース名', '').startswith(a.name)]
        if not ids:
            continue
        season = vc.Season(path)
        view = PageView(season) if a.recent else None
        for rid in ids:
            if rid not in season.data.races.index:
                summary.append({'レースID': rid, '状態': '戦績がそろわず計算できない'})
                continue
            if view:
                view.use(rid)
            t = one_race(season, rid)
            per.append(t)
            top = t.loc[t['着順'].le(3)].sort_values('着順')
            sim5 = set(t.sort_values(['3着以内', '平均順位'], ascending=[False, True]).head(5)['馬番'])
            pop5 = set(t.loc[pd.to_numeric(t['人気'], errors='coerce').le(5), '馬番'])
            topn = set(top['馬番'])
            row = {'レースID': rid, '開催日': t['開催日'].iloc[0], '頭数': len(t), '状態': '計算した',
                   '模擬上位5が含む1〜3着': len(topn & sim5), '人気上位5が含む1〜3着': len(topn & pop5),
                   '模擬上位5のボックス': topn <= sim5, '人気上位5のボックス': topn <= pop5,
                   '模擬の平均順位1位': t.sort_values('平均順位').iloc[0]['馬名']}
            sim_rank = t['平均順位'].rank(method='min')
            row['1〜3着'] = ' ／ '.join(
                f"{int(x['着順'])}着 {x['馬名']}（{int(x['人気']) if pd.notna(pd.to_numeric(x['人気'], errors='coerce')) else '-'}番人気・模擬{int(sim_rank.loc[i])}位・3着内{x['3着以内']*100:.0f}%）"
                for i, x in top.iterrows())  # 同着は同じ着順で並べる
            if view:  # 参考：同じ近走から計算した全馬共通・v5（models/v5.json）の上位5頭
                params, beta, _ = v1.load_artifact(ROOT / 'models' / 'v5.json')
                num = t.set_index('馬ID')['馬番']
                for label, pred in (('全馬共通', season.common(rid)), ('v5', v4.predict(season, [rid], params, beta))):
                    r = pred.assign(_r=pd.to_numeric(pred['順位'], errors='coerce')).dropna(subset=['_r']).sort_values('_r')
                    top5 = set(r['馬ID'].astype(str).head(5).map(num))
                    row[f'{label}上位5が含む1〜3着'] = len(topn & top5)
                    row[f'{label}上位5のボックス'] = topn <= top5
                    win = top.loc[top['着順'].eq(1), '馬ID'].astype(str)
                    ranks = r.set_index(r['馬ID'].astype(str))['_r']
                    row[f'{label}の勝ち馬の順位'] = int(ranks.get(win.iloc[0])) if len(win) and win.iloc[0] in ranks else None
            summary.append(row)
    if per:
        pd.concat(per, ignore_index=True).to_csv(out / 'jc_past_per_horse.csv', index=False, encoding='utf-8-sig')
    s = pd.DataFrame(summary).sort_values('開催日') if summary else pd.DataFrame()
    s.to_csv(out / 'jc_past_summary.csv', index=False, encoding='utf-8-sig')
    from keiba_registry import code_version
    log = {'回数': js.N_SIM, '種': {x: js.SEED + i for i, x in enumerate(js.SCENARIOS)}, 'レース': len(per), 'コード版': code_version(),
           'レース名': a.name, '注記': '参考。判定なし（表示の可否は 2025年夏の確認のまま）。想定ペースの項目は全馬同じ値。',
           '戦績': f'各馬そのレースより前の直近{a.recent}走（馬柱）' if a.recent else '取得した戦績すべて'}
    (out / 'run_log_past.json').write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding='utf-8')
    print(s.to_string(index=False))


if __name__ == '__main__':
    main()
