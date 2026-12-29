"""チャンピオンズC（ダート）の dirt-v1 順位と模擬レース sim-dirt（docs/accuracy/00 の 2026-12-02 追記どおり）。

  python scripts/cc_sim.py race --backtest <JRAダート収集> --work <週末のラボ取得データを展開> --race-id ID --out DIR
      今年のレース：dirt-v1（参考）と sim-dirt（D200、6仮定×各10,000回）を出す。
  python scripts/cc_sim.py past --backtest <JRAダート収集> --past <cc10 を展開> --out DIR
      過去のチャンピオンズC（参考、判定なし）：dirt-v1 と sim-dirt を当てはめ、実際の着順と並べる。
割合・点は勝つ確率ではない。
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
import keiba_model_v1 as v1  # noqa: E402
from dirt_weekend import fit_dirt  # noqa: E402

BAND = 200  # sim-dirt の選択（D200）


def sim(hist, horses, date, venue, dist):
    js.SURFACE, js.BAND_M = 'ダ', BAND
    per, allr = {}, []
    for i, s in enumerate(js.SCENARIOS):
        fr = {h: js.runs_of(hist[h], date, dist, s) if h in hist else pd.DataFrame() for h in horses}
        r = js.simulate(horses, js.run_values(fr, venue, dist), js.SEED + i)
        allr.append(r)
        per[s] = js.summarize(horses, r)
    return per, js.summarize(horses, np.vstack(allr)), np.vstack(allr)


def dirt_rank(feats, p, beta):
    r = v1.rank_race(feats, beta, p)
    s = v1.design(feats, p) @ beta
    lo, hi = s.min(), s.max()
    r['dirt点'] = ((s - lo) / (hi - lo) * 100).round(1) if hi > lo else 100.0
    return r[['馬ID', '順位', 'dirt点']].rename(columns={'順位': 'dirt順位'})


def run_race(a, p, beta):
    from keiba_model_data import normalize_history
    from keiba_shadow import _class_of
    work = Path(a.work)
    info = next(i for i in json.loads((work / 'dirt_races.json').read_text(encoding='utf-8')) if i['レースID'] == a.race_id)
    ent = pd.read_csv(work / 'entries' / f'{a.race_id}.csv', dtype={'馬ID': str, 'レースID': str})
    ent = ent.loc[ent['状態'].eq('出走予定')]
    raw = pd.concat([pd.read_csv(f, dtype=str).assign(馬ID=f.stem.replace('horse_', '')) for f in (work / 'horses').glob('horse_*.csv')
                     if f.stem.replace('horse_', '') in set(ent['馬ID'])], ignore_index=True)
    race = {'レースID': a.race_id, '開催日': info['開催日'], '競馬場': info.get('競馬場'), '距離': int(info['距離']), 'クラス': _class_of(info), '馬場': None}
    feats = v1.build_features(ent, normalize_history(raw), race, p)
    h = js.histories(raw)
    hist = {k: g for k, g in h.groupby(h['馬ID'].astype(str))}
    per, tot, ranks = sim(hist, ent['馬ID'].tolist(), info['開催日'], info.get('競馬場'), int(info['距離']))
    t = tot.merge(dirt_rank(feats, p, beta), on='馬ID').merge(ent[['馬ID', '馬番', '馬名', '騎手']], on='馬ID')
    sc = pd.concat([per[s].assign(仮定=s) for s in js.SCENARIOS], ignore_index=True).merge(ent[['馬ID', '馬名']], on='馬ID')
    return info, race, t.sort_values('dirt順位'), sc, ranks, ent


def run_past(a, p, beta):
    import v2_candidates as vc
    js.SURFACE, js.BAND_M = 'ダ', BAND
    season = vc.Season(a.past)
    ids = [x.stem for x in (Path(a.past) / 'races').glob('*.json')
           if json.loads(x.read_text(encoding='utf-8')).get('レース名', '').startswith(a.name)]
    view = None
    if a.recent:  # 近5走版：1レースずつ、そのレースの馬柱の近走だけ
        from h5_test import PageView
        view = PageView(season)
    else:
        h_all = js.histories(season.data.bt.raw)
        hist_all = {k: g for k, g in h_all.groupby(h_all['馬ID'].astype(str))}
    rows, per_horse = [], []
    for rid in sorted(ids):
        if rid not in season.data.races.index:
            rows.append({'レースID': rid, '状態': '戦績がそろわず計算できない'})
            continue
        if view:
            view.use(rid)
            h_all = js.histories(season.data.bt.raw)
            hist_all = {k: g for k, g in h_all.groupby(h_all['馬ID'].astype(str))}
        info = season.data.races.loc[rid]
        field = season.data.bt.field(rid)
        st = field.loc[field['実出走']].assign(馬ID=lambda x: x['馬ID'].astype(str))
        horses = st['馬ID'].tolist()
        _, tot, _ = sim({h: hist_all[h] for h in horses if h in hist_all}, horses, info['開催日'], info['競馬場'], int(float(info['距離'])))
        feats = season.data.features(rid, p)
        t = tot.merge(dirt_rank(feats, p, beta), on='馬ID', how='left').merge(st[['馬ID', '馬名', '馬番', '着順', '人気']], on='馬ID')
        t['模擬順位'] = t['平均順位'].rank(method='min').astype(int)
        per_horse.append(t.assign(レースID=rid, 開催日=info['開催日']))
        top = t.loc[t['着順'].le(3)].sort_values('着順')
        topn = set(top['馬番'])
        sets = {'dirt-v1': set(t.sort_values('dirt順位').head(5)['馬番']),
                '模擬': set(t.sort_values(['3着以内', '平均順位'], ascending=[False, True]).head(5)['馬番']),
                '人気': set(t.loc[pd.to_numeric(t['人気'], errors='coerce').le(5), '馬番'])}
        row = {'レースID': rid, '開催日': info['開催日'], '頭数': len(t), '状態': '計算した',
               '1〜3着': ' ／ '.join(f"{int(x['着順'])}着 {x['馬名']}（{int(x['人気'])}人気・dirt{int(x['dirt順位']) if pd.notna(x['dirt順位']) else '-'}位・模擬{int(x['模擬順位'])}位・3着内{x['3着以内']*100:.0f}%）" for _, x in top.iterrows())}
        for k, s5 in sets.items():
            row[f'{k}上位5が含む'] = len(topn & s5)
            row[f'{k}ボックス'] = topn <= s5
        rows.append(row)
    return pd.DataFrame(rows), (pd.concat(per_horse, ignore_index=True) if per_horse else pd.DataFrame())


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=('race', 'past'))
    ap.add_argument('--backtest', help='dirt-v1 を学習する JRA ダートの収集（--coef がないとき）')
    ap.add_argument('--coef', help='保存した run_log_dirt.json の係数をそのまま使う')
    ap.add_argument('--name', default='チャンピオンズC', help='past：レース名の先頭（例：東京大賞典）')
    ap.add_argument('--recent', type=int, default=0, help='past：戦績を各馬そのレースより前の直近N走（馬柱）にする')
    ap.add_argument('--work')
    ap.add_argument('--race-id')
    ap.add_argument('--past')
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.coef:
        from dirt_test import params
        saved = json.loads(Path(a.coef).read_text(encoding='utf-8'))
        p = params()
        if list(saved['係数']) != list(p.features):
            raise SystemExit(f"係数の項目が今の dirt-v1 と違う：{list(saved['係数'])} / {list(p.features)}")
        if not saved.get('priors', {}).get('mean'):
            raise SystemExit('保存した係数に標準化の値（priors）がないため使えません（docs/accuracy/00 の 2026-12-28 追記）。--backtest で学習してください。')
        p.priors = saved['priors']
        beta, n = np.array([saved['係数'][f] for f in p.features], dtype=float), saved['学習レース']
    elif a.backtest:
        p, beta, n = fit_dirt(a.backtest)
    else:
        raise SystemExit('--backtest か --coef が必要')
    from keiba_registry import code_version
    log = {'dirt-v1 学習レース': n, 'sim-dirt': f'D{BAND}・6仮定×各{js.N_SIM}回・種 {js.SEED}〜{js.SEED + 5}', 'コード版': code_version()}
    if a.mode == 'race':
        _info, race, t, sc, ranks, _ent = run_race(a, p, beta)
        t.to_csv(out / 'cc_dirt_sim.csv', index=False, encoding='utf-8-sig')
        sc.to_csv(out / 'cc_sim_scenarios.csv', index=False, encoding='utf-8-sig')
        np.save(out / 'cc_sim_ranks.npy', ranks)
        log |= {'レース': race, '頭数': len(t)}
        print(t[['馬番', '馬名', 'dirt順位', 'dirt点', '平均順位', '順位10%', '順位90%', '1着', '3着以内', '5着以内']].to_string(index=False))
    else:
        s, ph = run_past(a, p, beta)
        s.to_csv(out / 'cc_past_summary.csv', index=False, encoding='utf-8-sig')
        if len(ph):
            ph.to_csv(out / 'cc_past_per_horse.csv', index=False, encoding='utf-8-sig')
        log |= {'過去のレース': int((s.get('状態') == '計算した').sum()) if len(s) else 0, '注記': '参考。判定なし。', 'レース名': a.name,
                '戦績': f'各馬そのレースより前の直近{a.recent}走（馬柱）' if a.recent else '取得した戦績すべて'}
        print(s.to_string(index=False))
    (out / f'run_log_cc_{a.mode}.json').write_text(json.dumps(log, ensure_ascii=False, indent=1, default=str), encoding='utf-8')


if __name__ == '__main__':
    main()
