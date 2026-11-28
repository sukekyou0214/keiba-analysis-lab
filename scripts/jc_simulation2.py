"""sim-jc2：模擬レースの「1走の値」の改良（docs/accuracy/00 の 2026-11-29 追記「sim-jc2」どおり）。

sim-jc（jc_simulation.py）の作り方は変えず、1走の値だけを差し替える。
  M：実力差（着差と少頭数の割り引き）  H：ハンデ戦の格を OP/L 相当で数える  J：今回の騎手の点（重み w）を毎回同じだけ足す
使い方:
  python scripts/jc_simulation2.py select --backtest DIR --out DIR                       # 2025年春：残す候補を決める（各2,000回）
  python scripts/jc_simulation2.py check  --backtest DIR --variant M,H,J=1.0 --out DIR    # 2024年秋：1回だけ確かめる（各10,000回）
  python scripts/jc_simulation2.py jc     --work DIR --variant M,H,J=1.0 --out DIR
出す割合は模擬レース上の割合で、当たる確率ではない。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import jc_simulation as js  # noqa: E402
from keiba_common_ranking import LEVELS, BAND, run_level  # noqa: E402

MARGIN_ZERO, SMALL_FULL, JOCKEY_K = 1.5, 12, 20.0
JRA_MEET = re.compile(r'^\d+\D+\d+$')
COUNTS = {'着差あり': 0, '着差なし': 0, 'ハンデ戦をOP扱い': 0, '斤量あり': 0}


def parse_variant(text):
    v = {'M': False, 'H': False, 'J': 0.0}
    for part in filter(None, (text or '').split(',')):
        if part.startswith('J='):
            v['J'] = float(part[2:])
        elif part in ('M', 'H'):
            v[part] = True
    return v


def histories(raw):
    """sim-jc と同じ戦績に、戦績ページの騎手・斤量を付ける（馬ID・日付で結ぶ）。"""
    h = js.histories(raw)
    r = raw.assign(馬ID=raw['馬ID'].astype(str), _d=pd.to_datetime(raw['日付'], errors='coerce'))
    extra = r[['馬ID', '_d', '騎手', '斤 量', '開催']].drop_duplicates(['馬ID', '_d'])
    h = h.assign(馬ID=h['馬ID'].astype(str)).merge(extra.rename(columns={'_d': '日付', '騎手': '騎手_戦績', '斤 量': '斤量_戦績', '開催': '開催_戦績'}),
                                                 on=['馬ID', '日付'], how='left')
    return h


def run_values2(field_runs, venue, distance, v, jockey_pts):
    rows = []
    for hid, w in field_runs.items():
        if w.empty:
            continue
        top3 = w['着順_数値'].le(3).astype(float) * 100
        near = (w['距離_m'] - distance).abs().le(BAND)
        same = w['競馬場'].eq(venue)
        rel = (1 - (w['着順_数値'] - 1) / (w['頭数'] - 1)) * 100
        if v['M']:
            rank_pt = 50 + (rel - 50) * np.minimum(1, (w['頭数'] - 1) / (SMALL_FULL - 1))
            margin = pd.to_numeric(w['着差'], errors='coerce')
            margin_pt = 100 * np.maximum(0, 1 - margin.clip(lower=0) / MARGIN_ZERO)
            finish = np.where(margin.notna(), (rank_pt + margin_pt) / 2, rank_pt)
            COUNTS['着差あり'] += int(margin.notna().sum())
            COUNTS['着差なし'] += int(margin.isna().sum())
        else:
            finish = rel
        names = w.get('レース名', pd.Series('', index=w.index)).fillna('')
        lv = []
        for a, b in zip(names, w.get('レース格', pd.Series('', index=w.index))):
            x = run_level(a, b)
            if x is None and v['H'] and 'ハンデ' in str(a):
                x = 'OP/L'
                COUNTS['ハンデ戦をOP扱い'] += 1
            lv.append(x)
        if '斤量_戦績' in w:
            COUNTS['斤量あり'] += int(pd.to_numeric(w['斤量_戦績'], errors='coerce').notna().sum())
        rows.append(pd.DataFrame({'馬ID': hid, '着順点': np.asarray(finish, float), '格': [LEVELS[x] / 7 * 100 if x else np.nan for x in lv],
                                  '同場距離帯': top3.where(same & near).to_numpy(), '距離帯': top3.where(near).to_numpy(),
                                  '同場': top3.where(same).to_numpy(), '想定ペース': top3.where(w['ペース区分'].eq('M').fillna(False)).to_numpy()}))
    if not rows:
        return pd.DataFrame(columns=['馬ID', '値'])
    t = pd.concat(rows, ignore_index=True)
    for c in ('格', '同場距離帯', '距離帯', '同場', '想定ペース'):
        t[c] = t[c].fillna(t[c].mean() if t[c].notna().any() else 0.0)
    t['値'] = sum(t[c] * wt for c, wt in js.W.items())
    if v['J']:
        t['値'] = t['値'] + v['J'] * t['馬ID'].map(jockey_pts).fillna(0.0)
    return t[['馬ID', '値']]


# ---------------- 騎手 ----------------
def jockey_table(h, cutoff):
    """対象日より前の JRA 芝の走（戦績ページ）から、騎手ごとの3着内数と騎乗数。"""
    d = h.loc[h['日付'].lt(pd.Timestamp(cutoff)) & h['コース'].eq('芝') & h['開催_戦績'].fillna('').str.match(JRA_MEET)]
    d = d.dropna(subset=['騎手_戦績', '着順_数値']).drop_duplicates(['馬ID', '日付'])
    g = d.groupby(d['騎手_戦績'].str.replace(r'\s', '', regex=True))['着順_数値'].agg(n='size', top3=lambda s: int((s <= 3).sum()))
    return g, (g['top3'].sum() / g['n'].sum() if g['n'].sum() else 0.0)


def jockey_points(table, overall, names):
    """names：{馬ID: 今回の騎手名}。戻り値：{馬ID: 点}・見つからなかった騎手。"""
    keys = list(table.index)
    pts, missing = {}, []
    for hid, name in names.items():
        n = re.sub(r'\s', '', str(name or ''))
        cands = [k for k in keys if k and n.startswith(k)]
        if not cands:
            n2 = re.sub(r'^[Ａ-Ｚa-zA-Z][．.]', '', n)
            cands = [k for k in keys if k and n2.startswith(re.sub(r'^[Ａ-Ｚa-zA-Z][．.]', '', k)) and len(re.sub(r'^[Ａ-Ｚa-zA-Z][．.]', '', k)) >= 2]
        cands = sorted(set(cands), key=len, reverse=True)
        if len(cands) >= 1 and (len(cands) == 1 or len(cands[0]) > len(cands[1])):
            r = table.loc[cands[0]]
            rate = (r['top3'] + JOCKEY_K * overall) / (r['n'] + JOCKEY_K)
            pts[hid] = (rate - overall) * 100
        else:
            pts[hid] = 0.0
            missing.append(str(name))
    return pts, missing


# ---------------- 1レース ----------------
def race_sim2(hist, horses, cutoff, venue, distance, v, jockey_pts, n_sim):
    allranks, per = [], {}
    for i, s in enumerate(js.SCENARIOS):
        fr = {hid: js.runs_of(hist[hid], cutoff, distance, s) if hid in hist else pd.DataFrame() for hid in horses}
        r = js.simulate(horses, run_values2(fr, venue, distance, v, jockey_pts), js.SEED + i, n_sim)
        allranks.append(r)
        per[s] = js.summarize(horses, r)
    return per, js.summarize(horses, np.vstack(allranks))


def season_races(path):
    import v2_candidates as vc
    season = vc.Season(path)
    out = []
    for rid in season.ids:
        if season.data.debut(rid):
            continue
        info = season.data.races.loc[rid]
        dist = pd.to_numeric(info['距離'], errors='coerce')
        field = season.data.bt.field(rid)
        st = field.loc[field['実出走']].assign(馬ID=lambda x: x['馬ID'].astype(str))
        if pd.isna(dist) or len(st) < 5 or st['着順'].le(3).sum() < 3:
            continue
        out.append((rid, info, int(dist), st))
    return season, out


def eval_variants(path, variants, n_sim, limit=None):
    """variants：{名前: v}。戻り値：馬ごとの表（全 variant）。"""
    season, races = season_races(path)
    races = races[:limit] if limit else races  # 動作確認用
    raw_all = season.data.bt.raw
    h_all = histories(raw_all)
    hist_all = {k: g for k, g in h_all.groupby('馬ID')}
    rows, missing = [], set()
    for rid, info, dist, st in races:
        horses = st['馬ID'].tolist()
        hist = {hid: hist_all[hid] for hid in horses if hid in hist_all}
        need_j = any(v['J'] for v in variants.values())
        jp = {}
        if need_j:
            tab, overall = jockey_table(h_all, info['開催日'])
            # 今回の騎手：その馬の戦績ページの、このレースの行の騎手（レース前に分かる情報）
            names = {}
            for hid in horses:
                g = hist.get(hid)
                row = g.loc[g['レースID'].astype(str).eq(rid)] if g is not None else pd.DataFrame()
                names[hid] = row['騎手_戦績'].iloc[0] if len(row) else ''
            jp, miss = jockey_points(tab, overall, names)
            missing |= set(miss)
        for name, v in variants.items():
            _, tot = race_sim2(hist, horses, info['開催日'], info['競馬場'], dist, v, jp, n_sim)
            t = tot.merge(st[['馬ID', '馬番', '着順', '人気']], on='馬ID').assign(レースID=rid, 版=name)
            rows.append(t)
    return pd.concat(rows, ignore_index=True), sorted(missing)


def race_metrics(tab):
    out = []
    for (ver, rid), g in tab.groupby(['版', 'レースID']):
        top = set(g.loc[g['着順'].le(3), '馬番'])
        sim5 = set(g.sort_values(['3着以内', '平均順位'], ascending=[False, True]).head(5)['馬番'])
        pop5 = set(g.loc[pd.to_numeric(g['人気'], errors='coerce').le(5), '馬番'])
        out.append({'版': ver, 'レースID': rid, '含む': len(top & sim5), 'BOX': top <= sim5, '人気含む': len(top & pop5), '人気BOX': top <= pop5})
    return pd.DataFrame(out)


def calib(t, seed=0):
    p = t['3着以内'].clip(.001, .999).to_numpy()
    x, y = np.log(p / (1 - p)), t['着順'].le(3).astype(float).to_numpy()
    b = js.fit_logit(x, y)
    rng = np.random.default_rng(seed)
    ids = t['レースID'].to_numpy()
    uniq = np.unique(ids)
    idx = {r: np.where(ids == r)[0] for r in uniq}
    s = [js.fit_logit(x[pk], y[pk])[1] for pk in (np.concatenate([idx[r] for r in rng.choice(uniq, len(uniq))]) for _ in range(2000))]
    return float(b[1]), [float(np.quantile(s, .025)), float(np.quantile(s, .975))]


def boot_diff(a, b, seed=0):
    rng = np.random.default_rng(seed)
    a, b = np.asarray(a, float), np.asarray(b, float)
    n = len(a)
    d = [(a[i] - b[i]).mean() for i in (rng.integers(0, n, n) for _ in range(2000))]
    return float((a - b).mean()), [float(np.quantile(d, .025)), float(np.quantile(d, .975))]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=('select', 'check', 'jc'))
    ap.add_argument('--backtest')
    ap.add_argument('--work')
    ap.add_argument('--variant', default='')
    ap.add_argument('--out', required=True)
    ap.add_argument('--limit', type=int)
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    from keiba_registry import code_version
    if a.mode == 'select':
        variants = {'基準': parse_variant(''), 'M': parse_variant('M'), 'H': parse_variant('H'),
                    'J=0.5': parse_variant('J=0.5'), 'J=1.0': parse_variant('J=1.0'), 'J=2.0': parse_variant('J=2.0')}
        tab, missing = eval_variants(a.backtest, variants, 2000, a.limit)
        m = race_metrics(tab)
        means = m.groupby('版')[['含む', 'BOX']].mean()
        base = means.loc['基準', '含む']
        keep = [k for k in ('M', 'H') if means.loc[k, '含む'] > base]
        jbest = max(('J=0.5', 'J=1.0', 'J=2.0'), key=lambda k: means.loc[k, '含む'])
        if means.loc[jbest, '含む'] > base:
            keep.append(jbest)
        log = {'段階': '選択（2025年春、各2,000回）', 'レース': int(m['レースID'].nunique()), '指標（上位5頭が含む1〜3着・BOX）': means.round(4).to_dict('index'),
               '残した候補': keep, 'sim-jc2': ','.join(keep) if keep else '作らない', '見つからなかった騎手': missing, '件数': COUNTS, 'コード版': code_version()}
    elif a.mode == 'check':
        variants = {'sim-jc': parse_variant(''), 'sim-jc2': parse_variant(a.variant)}
        tab, missing = eval_variants(a.backtest, variants, js.N_SIM)
        tab.to_csv(out / 'check2_per_horse.csv', index=False, encoding='utf-8-sig')
        m = race_metrics(tab)
        x, y = (m.loc[m['版'].eq(k)].sort_values('レースID') for k in ('sim-jc2', 'sim-jc'))
        slope, ci = calib(tab.loc[tab['版'].eq('sim-jc2')])
        d_inc, ci_inc = boot_diff(x['含む'], y['含む'])
        d_box, ci_box = boot_diff(x['BOX'], y['BOX'])
        ok = ci[0] <= 1 <= ci[1] and ci_inc[0] > 0
        log = {'段階': '確認（2024年秋・1回だけ、各10,000回）', 'sim-jc2': a.variant, 'レース': int(x['レースID'].nunique()),
               '較正の傾き（sim-jc2）': slope, '傾きの95%区間': ci, '含む頭数 sim-jc2−sim-jc': [d_inc, ci_inc], 'BOX sim-jc2−sim-jc': [d_box, ci_box],
               '平均': {'sim-jc2 含む': float(x['含む'].mean()), 'sim-jc 含む': float(y['含む'].mean()), '人気 含む': float(y['人気含む'].mean()),
                      'sim-jc2 BOX': float(x['BOX'].mean()), 'sim-jc BOX': float(y['BOX'].mean()), '人気 BOX': float(y['人気BOX'].mean())},
               '判定': '合格（ジャパンCに sim-jc2 の列を足す）' if ok else '不合格（ジャパンCには使わない）',
               '見つからなかった騎手': missing, '件数': COUNTS, 'コード版': code_version()}
    else:
        raise SystemExit('jc は合格したときだけ実装する')
    (out / f'run_log_{a.mode}2.json').write_text(json.dumps(log, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps(log, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
