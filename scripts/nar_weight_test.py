"""地方の当日の馬体重の増減 nar-w を1回だけ確かめる（docs/accuracy/00 の 2026-12-08 追記どおり）。

  python scripts/nar_weight_test.py --work <nk25w を展開> --out DIR [--dry]
基準 nar-local-v2（走単位のロジスティック、nar_local と同じ特徴量）と、nar-w（基準＋当日の馬体重の増減の絶対値÷10）を、
2025-09-30 以前の地方の走で学習し、2025-10-01〜11-30 の南関東のレースで「上位3に勝ち馬」を比べる。
--dry は結果を見ずに、データの形（レース数・馬体重が読める割合など）だけを確かめる。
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

import nar_local as nl  # noqa: E402
from keiba_model_data import finish_status  # noqa: E402

CUT = pd.Timestamp('2025-10-01')
CHECK = (pd.Timestamp('2025-10-01'), pd.Timestamp('2025-11-30'))
NANKAN = {'42': '浦和', '43': '船橋', '44': '大井', '45': '川崎'}
BASE = nl.FEATURES + nl.V2_EXTRA
W = BASE + ['馬体重増減']
SPECIAL = re.compile(r'特別|賞|杯|記念|ステークス|カップ|ダービー|オークス|グランプリ|スプリント|マイル|Ｓ|S\b')


def weight_change(text):
    """「460 (-8)」「517(-7)」→ 増減の絶対値÷10。読めなければ0（v8 と同じ）。"""
    hit = re.search(r'\(\s*([+-]?\d+)\s*\)', str(text or ''))
    return abs(int(hit[1])) / 10 if hit else 0.0


def readable(text):
    return bool(re.search(r'\(\s*[+-]?\d+\s*\)', str(text or '')))


def load(work):
    work = Path(work)
    raws = [pd.read_csv(f, dtype=str) for f in (work / 'horses').glob('horse_*.csv') if f.name != 'horse_log.csv']
    raw = pd.concat(raws, ignore_index=True)
    h = nl.load_pool([work])
    wt = raw[['馬ID', 'レースID', '馬体重']].dropna(subset=['レースID']).drop_duplicates(['馬ID', 'レースID'])
    wt['レースID'] = wt['レースID'].astype(str).str.replace(r'\.0$', '', regex=True)
    h = h.merge(wt.rename(columns={'馬体重': '馬体重_原文'}), on=['馬ID', 'レースID'], how='left')
    infos = [json.loads(p.read_text(encoding='utf-8')) for p in sorted((work / 'races').glob('*.json'))]
    races = []
    for info in infos:
        rid = str(info['レースID'])
        if rid[4:6] not in NANKAN:
            continue
        day = pd.Timestamp(info.get('開催日'))
        if not (CHECK[0] <= day <= CHECK[1]):
            continue
        res = pd.read_csv(work / 'races' / f'{rid}.csv', dtype=str)
        races.append((rid, day, info, res))
    return h, races


def race_table(h, races, daily, base, shorts, recent=0):
    out = []
    for rid, day, info, res in races:
        parsed = res['着順原文'].map(finish_status)
        res = res.assign(状態=parsed.map(lambda x: x[0]), 着順=pd.to_numeric(parsed.map(lambda x: x[1]), errors='coerce'))
        st = res.loc[res['状態'].isin(('完走', '中止', '失格', '降着'))].copy()
        if len(st) < 5 or not st['着順'].eq(1).any():
            continue
        name = str(info.get('レース名', ''))
        listed = ' '.join(str(info.get(k, '')) for k in ('一覧表記', 'レース名', 'コース'))
        dist = re.search(r'(\d{3,4})', str(info.get('距離', '')) or listed)
        distance = float(dist[1]) if dist else np.nan
        venue = NANKAN[rid[4:6]]
        feats = []
        for _, e in st.iterrows():
            hid = str(e['馬ID'])
            prior = h.loc[h['馬ID'].eq(hid) & h['日付'].lt(day)]
            if recent:  # 近5走版：そのレースより前の直近N走だけ（00 の 2026-12-13 追記）
                prior = prior.tail(recent)
            jn = nl.match_jockey(str(e.get('騎手', '')), shorts)
            jr = nl.jockey_rate_at(daily, base, jn, day) if jn else np.nan
            f = nl.features_for(prior, venue, distance, day, len(st), pd.to_numeric(e.get('馬番'), errors='coerce'), jr)
            feats.append({'馬ID': hid, **(f or {c: np.nan for c in BASE}), '戦績なし': f is None,
                          '馬体重増減': weight_change(e.get('馬体重')), '馬体重読めた': readable(e.get('馬体重')),
                          '着順': e['着順'], '人気': pd.to_numeric(e.get('人気'), errors='coerce')})
        f = pd.DataFrame(feats)
        if f['戦績なし'].all() or '新馬' in name:
            continue
        out.append({'レースID': rid, '日付': day, '競馬場': venue, 'レース名': name, '平場': not bool(SPECIAL.search(name)), '馬': f})
    return out


def training_rows_recent(h, n):
    """nar_local.training_rows と同じ作り。各走の特徴量を、その走より前の直近 n 走だけから作る。"""
    daily, base = nl.jockey_table(h)
    rate = daily.set_index(['騎手', '日付'])['率']
    rows = []
    for hid, g in h.groupby('馬ID'):
        g = g.reset_index(drop=True)
        for i in range(1, len(g)):
            r = g.iloc[i]
            if r['JRA'] in (True, 'True'):
                continue
            jr = rate.get((r['騎手'], r['日付']), base) if pd.notna(r.get('騎手')) else np.nan
            f = nl.features_for(g.iloc[max(0, i - n):i], r['競馬場'], r['距離'], r['日付'], r['頭数'],
                                pd.to_numeric(r.get('馬番'), errors='coerce'), jr, r['格'])
            if f:
                rows.append({'馬ID': hid, 'レースID': r['レースID'], '日付': r['日付'], '3着内': r['3着内'], **f})
    return pd.DataFrame(rows)


def score_metrics(f, s):
    f = f.assign(s=s).sort_values(['s'], ascending=False, na_position='last')
    top3, top5 = f.head(3), f.head(5)
    win = f.loc[f['着順'].eq(1), '馬ID']
    t3 = set(f.loc[f['着順'].le(3), '馬ID'])
    return {'上位3に勝ち馬': bool(set(win) & set(top3['馬ID'])), '1位の勝ち': bool(f.iloc[0]['着順'] == 1),
            '1位の3着内': bool(f.iloc[0]['着順'] <= 3), '5頭BOX': len(t3) == 3 and t3 <= set(top5['馬ID'])}


def day_boot(per, a, b, col='上位3に勝ち馬', n=2000, seed=0):
    x = per[[f'{a}_{col}', f'{b}_{col}', '日付']].copy()
    x['d'] = x[f'{a}_{col}'].astype(float) - x[f'{b}_{col}'].astype(float)
    g = x.groupby('日付')['d'].agg(['sum', 'count'])
    rng = np.random.default_rng(seed)
    idx = np.arange(len(g))
    vals = []
    for _ in range(n):
        s = g.iloc[rng.choice(idx, len(idx))]
        vals.append(s['sum'].sum() / s['count'].sum())
    return {'差': float(x['d'].mean()), '下限': float(np.percentile(vals, 2.5)), '上限': float(np.percentile(vals, 97.5)), 'レース': len(x), '開催日': len(g)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--dry', action='store_true')
    ap.add_argument('--recent', type=int, default=0, help='近5走版：学習・確認とも、各走・各レースより前の直近N走だけで特徴量を作る')
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    h, races = load(a.work)
    hist = h.loc[h['日付'].lt(CUT)]
    daily, base = nl.jockey_table(hist)
    shorts = set(daily['騎手'].dropna())
    rows = training_rows_recent(hist, a.recent) if a.recent else nl.training_rows(hist)
    w = hist[['馬ID', 'レースID', '馬体重_原文']]
    rows = rows.merge(w, on=['馬ID', 'レースID'], how='left')
    rows['馬体重増減'] = rows['馬体重_原文'].map(weight_change)
    table = race_table(h, races, daily, base, shorts, a.recent)
    shape = {'戦績': f'近{a.recent}走（馬柱）' if a.recent else '取得した戦績すべて', '学習の走': len(rows), '学習の走で馬体重が読めた割合': float(rows['馬体重_原文'].map(readable).mean()) if len(rows) else None,
             '確認のレース（除外後）': len(table), '確認の開催日': len({t['日付'] for t in table}),
             '確認の馬で馬体重が読めた割合': float(pd.concat([t['馬'] for t in table])['馬体重読めた'].mean()) if table else None,
             '競馬場別レース': pd.Series([t['競馬場'] for t in table]).value_counts().to_dict(), '平場のレース': sum(t['平場'] for t in table)}
    if a.dry:
        print(json.dumps(shape, ensure_ascii=False, indent=1, default=str))
        return
    wb = nl.fit(nl.standardize(rows, rows, BASE), rows['3着内'].to_numpy(float))
    ww = nl.fit(nl.standardize(rows, rows, W), rows['3着内'].to_numpy(float))
    per = []
    for t in table:
        f = t['馬']
        sb = np.c_[np.ones(len(f)), nl.standardize(rows, f, BASE)] @ wb
        sw = np.c_[np.ones(len(f)), nl.standardize(rows, f, W)] @ ww
        sb[f['戦績なし'].to_numpy()] = np.nan
        sw[f['戦績なし'].to_numpy()] = np.nan
        mk = -f['人気'].to_numpy(float)
        rec = {'レースID': t['レースID'], '日付': t['日付'], '競馬場': t['競馬場'], '平場': t['平場'], '頭数': len(f)}
        for nm, s in (('基準', sb), ('nar-w', sw), ('当日の人気', mk)):
            rec |= {f'{nm}_{k}': v for k, v in score_metrics(f, s).items()}
        per.append(rec)
    per = pd.DataFrame(per)
    per.to_csv(out / 'nar_w_check.csv', index=False, encoding='utf-8-sig')
    summ = {nm: {k: float(per[f'{nm}_{k}'].mean()) for k in ('上位3に勝ち馬', '1位の勝ち', '1位の3着内', '5頭BOX')} for nm in ('基準', 'nar-w', '当日の人気')}
    d = day_boot(per, 'nar-w', '基準')
    flat = per.loc[per['平場']]
    from keiba_registry import code_version
    log = {'段階': '確認（2025-10〜11 の南関東・1回だけ）', **shape, '成績': summ, 'nar-w − 基準（上位3に勝ち馬）': d,
           '判定': '合格（当日の馬体重を加える運用を検討する）' if d['下限'] > 0 else '不合格（加えない）',
           '記録だけ：平場の nar-w − 基準': day_boot(flat, 'nar-w', '基準') if len(flat) else None,
           '係数 基準': dict(zip(['切片'] + BASE, map(float, wb))), '係数 nar-w': dict(zip(['切片'] + W, map(float, ww))),
           'コード版': code_version()}
    (out / 'run_log_nar_w.json').write_text(json.dumps(log, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps(log, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
