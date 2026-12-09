"""ジャパンC データ上の模擬レース sim-jc（docs/accuracy/00 の 2026-11-29 追記どおり）。

各馬の「その日の走り」を、その馬の芝の窓（主予測＝全馬共通と同じ：対象日前の芝の直近10走）から1つずつ無作為に引き、
値の大きい順に並べる。点に揺れを足す方法・softmax は使わない。走の値は全馬共通と同じ項目・同じ重み。
使い方:
  python scripts/jc_simulation.py jc --work DIR --out DIR              # ジャパンC（取得済みのデータだけ）
  python scripts/jc_simulation.py race --work DIR --race-id ID --date YYYY-MM-DD --venue 中山 --distance 2500 --out DIR
                                                                      # ほかの芝のレース（有馬記念・ホープフルS。作り方はジャパンCと同じ）
  python scripts/jc_simulation.py check --backtest DIR --out DIR       # 2025年夏で1回だけ較正を確かめる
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

from keiba_common_ranking import LEVELS, BAND, run_level  # noqa: E402

N_SIM, K, FEW = 10_000, 3, 5
SEED = 20261129
SCENARIOS = ('0', 'A', 'B', 'C', 'D', 'E')
NAMES = {'0': '今のまま', 'A': '南米G1をG3扱い', 'B': '直近5走だけ', 'C': '2000〜2800mの走だけ', 'D': '8頭立て以下の走を除く', 'E': 'A＋C＋D'}
SOUTH_AMERICA = ('チリ', 'ペルー')
SURFACE, BAND_M = '芝', BAND  # ダート版（sim-dirt）は 'ダ' と距離の範囲を差し替える（既定は sim-jc のまま）
W = {'着順点': .30, '格': .25, '同場距離帯': .15, '距離帯': .10, '同場': .05, '想定ペース': .15}


def runs_of(h, cutoff, distance, scen):
    """1頭の芝の窓（有効な走だけ）。scen で使う走の範囲を変える。"""
    h = h.loc[h['日付'].lt(pd.Timestamp(cutoff)) & h['コース'].eq(SURFACE)].copy()
    if scen in ('A', 'E'):
        sa = h['競馬場'].isin(SOUTH_AMERICA) & h['レース格'].eq('G1')
        h.loc[sa, 'レース格'] = 'G3'
    if scen in ('C', 'E'):
        h = h.loc[(h['距離_m'] - distance).abs().le(BAND_M)]
    if scen in ('D', 'E'):
        h = h.loc[h['頭数'].gt(8)]
    h = h.sort_values('日付', ascending=False).head(5 if scen == 'B' else 10)
    f, n = h['着順_数値'], h['頭数']
    return h.loc[f.ge(1) & f.le(n) & f.mod(1).eq(0) & n.gt(1)]


def run_values(field_runs, venue, distance):
    """field_runs：{馬ID: 有効な走}。各走の値（全馬共通と同じ項目・重み。分類外の項目は出走馬全体の値）。"""
    rows = []
    for hid, w in field_runs.items():
        if w.empty:
            continue
        top3 = w['着順_数値'].le(3).astype(float) * 100
        near = (w['距離_m'] - distance).abs().le(BAND_M)
        same = w['競馬場'].eq(venue)
        lv = [run_level(a, b) for a, b in zip(w.get('レース名', pd.Series('', index=w.index)), w.get('レース格', pd.Series('', index=w.index)))]
        rows.append(pd.DataFrame({'馬ID': hid, '着順点': (1 - (w['着順_数値'] - 1) / (w['頭数'] - 1)) * 100,
                                  '格': [LEVELS[x] / 7 * 100 if x else np.nan for x in lv],
                                  '同場距離帯': top3.where(same & near), '距離帯': top3.where(near), '同場': top3.where(same),
                                  '想定ペース': top3.where(w['ペース区分'].eq('M').fillna(False))}))
    if not rows:
        return pd.DataFrame(columns=['馬ID', '値'])
    t = pd.concat(rows, ignore_index=True)
    for c in ('格', '同場距離帯', '距離帯', '同場', '想定ペース'):
        prior = t[c].mean() if t[c].notna().any() else 0.0  # 総和÷総走数（common_rank の縮小の目標と同じ）
        t[c] = t[c].fillna(prior)
    t['値'] = sum(t[c] * w for c, w in W.items())
    return t[['馬ID', '値']]


def simulate(horses, values, seed, n_sim=N_SIM):
    """horses：馬IDの並び。values：馬ID・値。戻り値：(n_sim × 頭数) の順位（1始まり）。"""
    rng = np.random.default_rng(seed)
    pool = values['値'].to_numpy(float)
    draws = np.empty((n_sim, len(horses)))
    for j, hid in enumerate(horses):
        own = values.loc[values['馬ID'].eq(hid), '値'].to_numpy(float)
        if len(own) == 0:
            draws[:, j] = pool[rng.integers(0, len(pool), n_sim)] if len(pool) else 0.0
            continue
        d = own[rng.integers(0, len(own), n_sim)]
        if len(own) < FEW and len(pool):
            use_pool = rng.random(n_sim) < K / (len(own) + K)  # 仮の3走を足して引くのと同じ
            d = np.where(use_pool, pool[rng.integers(0, len(pool), n_sim)], d)
        draws[:, j] = d
    tie = rng.random(draws.shape)  # 同じ値の並びだけを無作為に決める（値は変えない）
    order = np.lexsort((tie, -draws), axis=1)
    ranks = np.empty_like(order)
    rows = np.arange(n_sim)[:, None]
    ranks[rows, order] = np.arange(1, len(horses) + 1)
    return ranks


def summarize(horses, ranks):
    return pd.DataFrame({'馬ID': horses, '平均順位': ranks.mean(0), '順位10%': np.percentile(ranks, 10, 0),
                         '順位90%': np.percentile(ranks, 90, 0), '1着': (ranks == 1).mean(0),
                         '3着以内': (ranks <= 3).mean(0), '5着以内': (ranks <= 5).mean(0)})


def race_sim(hist, horses, cutoff, venue, distance):
    """6仮定のそれぞれと総合（同じ重みの平均）。"""
    per, allranks = {}, []
    for i, s in enumerate(SCENARIOS):
        field_runs = {hid: runs_of(hist[hid], cutoff, distance, s) if hid in hist else pd.DataFrame() for hid in horses}
        vals = run_values(field_runs, venue, distance)
        r = simulate(horses, vals, SEED + i)
        allranks.append(r)
        per[s] = summarize(horses, r).assign(有効走=[len(field_runs[h]) for h in horses])
    # 総合：6通り×10,000回を同じ重みでまとめる（平均・割合は各仮定の平均と同じ。幅はまとめた順位から）
    total = summarize(horses, np.vstack(allranks))
    return per, total


def histories(raw):
    from keiba_core import convert_auto, prepare
    from keiba_v22 import history_frame
    return history_frame(prepare(convert_auto(raw)))


# ---------------- ジャパンC ----------------
def run_jc(work, out, rid='202605050812', day='2026-11-29', venue='東京', distance=2400):
    from keiba_core import apply_netkeiba_pace, convert_auto, prepare
    from keiba_v22 import history_frame
    work = Path(work)
    e = pd.read_csv(work / 'entries' / f'{rid}.csv', dtype=str)
    e = e.loc[e['状態'].eq('出走予定')]
    data = prepare(pd.concat([convert_auto(pd.read_csv(work / 'horses' / f'horse_{h}.csv', dtype=str).assign(馬ID=h)) for h in e['馬ID']],
                             ignore_index=True))
    p = pd.read_csv(work / 'pace.csv', dtype=str)
    p = p.loc[p['状態'].eq('成功')]
    data = apply_netkeiba_pace(data, dict(zip(p['レースID'], p['netkeibaペース'])))
    h = history_frame(data)
    hist = {hid: g for hid, g in h.groupby(h['馬ID'].astype(str))}
    horses = e['馬ID'].astype(str).tolist()
    per, total = race_sim(hist, horses, day, venue, distance)
    names = e.set_index('馬ID')[['馬番', '馬名']]
    frames = []
    for s in SCENARIOS:
        frames.append(per[s].assign(仮定=s + ' ' + NAMES[s]))
    frames.append(total.assign(仮定='総合（6通りの平均）', 有効走=np.nan))
    res = pd.concat(frames, ignore_index=True).join(names, on='馬ID')
    res.to_csv(Path(out) / 'jc_simulation.csv', index=False, encoding='utf-8-sig')
    return res


# ---------------- 2025年夏で1回だけ ----------------
def fit_logit(x, y, iters=30):
    X = np.column_stack([np.ones_like(x), x])
    b = np.zeros(2)
    for _ in range(iters):
        p = 1 / (1 + np.exp(-X @ b))
        g = X.T @ (y - p)
        H = -(X * (p * (1 - p))[:, None]).T @ X
        step = np.linalg.solve(H, g)
        b -= step
        if np.abs(step).max() < 1e-10:
            break
    return b


def run_check(backtest, out, limit=None):
    import v2_candidates as vc
    season = vc.Season(backtest)
    if limit:
        season.ids = season.ids[:limit]  # 動作確認用（判定には使わない）
    infos = {pp.stem: json.loads(pp.read_text(encoding='utf-8')) for pp in (Path(backtest) / 'races').glob('*.json')}
    rows, broken, races = [], [], []
    for rid in season.ids:
        if season.data.debut(rid):
            continue
        info = season.data.races.loc[rid]
        dist = pd.to_numeric(info['距離'], errors='coerce')
        if pd.isna(dist):
            broken.append(rid)
            continue
        field = season.data.bt.field(rid)
        st = field.loc[field['実出走']].assign(馬ID=lambda x: x['馬ID'].astype(str))
        if len(st) < 5 or st['着順'].le(3).sum() < 3:
            broken.append(rid)
            continue
        raw = season.data.bt.raw
        raw = raw.loc[raw['馬ID'].astype(str).isin(st['馬ID'])]
        h = histories(raw) if not raw.empty else pd.DataFrame()
        hist = {hid: g for hid, g in h.groupby(h['馬ID'].astype(str))} if not h.empty else {}
        horses = st['馬ID'].tolist()
        _, total = race_sim(hist, horses, info['開催日'], info['競馬場'], int(dist))
        t = total.merge(st[['馬ID', '馬番', '着順', '人気']], on='馬ID')
        t['レースID'] = rid
        rows.append(t)
        pays = [x for x in (infos.get(rid, {}).get('払戻') or []) if x.get('券種') == '三連複']
        races.append({'レースID': rid, '払戻あり': bool(pays)})
    tab = pd.concat(rows, ignore_index=True)
    tab['実3着内'] = tab['着順'].le(3).astype(float)
    tab.to_csv(Path(out) / 'check_per_horse.csv', index=False, encoding='utf-8-sig')
    p = tab['3着以内'].clip(.001, .999).to_numpy()
    x, y = np.log(p / (1 - p)), tab['実3着内'].to_numpy()
    b = fit_logit(x, y)
    rng = np.random.default_rng(0)
    ids = tab['レースID'].to_numpy()
    uniq = np.unique(ids)
    idx_of = {r: np.where(ids == r)[0] for r in uniq}
    slopes = []
    for _ in range(2000):
        pick = np.concatenate([idx_of[r] for r in rng.choice(uniq, len(uniq))])
        slopes.append(fit_logit(x[pick], y[pick])[1])
    lo, hi = np.quantile(slopes, [.025, .975])
    bins = [0, .1, .2, .3, .4, .5, 1.01]
    labels = ['0〜10%', '10〜20%', '20〜30%', '30〜40%', '40〜50%', '50%以上']
    tab['区間'] = pd.cut(tab['3着以内'], bins, right=False, labels=labels)
    cal = tab.groupby('区間', observed=False).agg(頭数=('実3着内', 'size'), 模擬の平均=('3着以内', 'mean'), 実際=('実3着内', 'mean')).reset_index()
    # 比べる相手（記録だけ）
    comp = []
    for rid, g in tab.groupby('レースID'):
        top = set(g.loc[g['着順'].le(3), '馬番'])
        sim5 = set(g.sort_values(['3着以内', '平均順位'], ascending=[False, True]).head(5)['馬番'])
        pop5 = set(g.loc[pd.to_numeric(g['人気'], errors='coerce').le(5), '馬番'])
        comp.append({'模擬_BOX': top <= sim5, '人気_BOX': top <= pop5, '模擬_含む': len(top & sim5), '人気_含む': len(top & pop5)})
    comp = pd.DataFrame(comp)
    log = {'期間': str(backtest), 'レース': int(tab['レースID'].nunique()), '馬': len(tab), '除いたレース': broken,
           '回数': N_SIM, '種': {s: SEED + i for i, s in enumerate(SCENARIOS)}, '想定ペース': '過去走の公表ペースがないため全馬「全体の値」',
           '較正の切片と傾き': [float(b[0]), float(b[1])], '傾きの95%区間': [float(lo), float(hi)],
           '判定': '合う（割合を模擬レース上の割合として表示）' if lo <= 1 <= hi else '合わない（割合は出さず、平均順位と幅だけ）',
           '較正の表': cal.to_dict('records'),
           '比べる相手': {'模擬上位5の三連複5頭ボックス': float(comp['模擬_BOX'].mean()), '人気上位5の三連複5頭ボックス': float(comp['人気_BOX'].mean()),
                      '模擬上位5が含む1〜3着の平均': float(comp['模擬_含む'].mean()), '人気上位5が含む1〜3着の平均': float(comp['人気_含む'].mean())}}
    return log


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=('jc', 'race', 'check'))
    ap.add_argument('--race-id', help='race：出馬表の レースID（entries/ID.csv）')
    ap.add_argument('--date', help='race：開催日 YYYY-MM-DD（この日より前の走だけ使う）')
    ap.add_argument('--venue', help='race：競馬場（例 中山）')
    ap.add_argument('--distance', type=int, help='race：距離（m）')
    ap.add_argument('--work')
    ap.add_argument('--backtest')
    ap.add_argument('--out', required=True)
    ap.add_argument('--limit', type=int, help='動作確認だけ（別の期間で、判定には使わない）')
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    from keiba_registry import code_version
    if a.mode in ('jc', 'race'):
        res = run_jc(a.work, out) if a.mode == 'jc' else run_jc(a.work, out, a.race_id, a.date, a.venue, a.distance)
        log = {'段階': 'ジャパンC' if a.mode == 'jc' else f'{a.race_id} {a.date} {a.venue}{a.distance}m', '回数': N_SIM, '種': {s: SEED + i for i, s in enumerate(SCENARIOS)}, '仮定': NAMES, 'コード版': code_version()}
        (out / 'run_log_jc.json').write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding='utf-8')
        print(res.loc[res['仮定'].str.startswith('総合')].sort_values('平均順位')[['馬番', '馬名', '平均順位', '順位10%', '順位90%', '1着', '3着以内', '5着以内']].to_string(index=False))
    else:
        log = run_check(a.backtest, out, a.limit) | {'段階': '2025年夏で1回だけ', 'コード版': code_version()}
        (out / 'run_log_check.json').write_text(json.dumps(log, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
        print(json.dumps(log, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
