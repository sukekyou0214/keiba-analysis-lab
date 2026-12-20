"""比較表（g1_compare）の項目を過去10年の G1 に当てはめる（参考・判定なし）。docs/accuracy/00 の 2026-12-20 追記2。

各年のレースより前の近5走だけで項目を数える。載せる馬は 26 で保存した過去の順位で決める
（芝：sim-jc の平均順位、東京大賞典：dirt-v1 と sim-dirt の平均順位）。新しい取得はしない。
使い方:
  python -I scripts/g1_compare_past.py --name 有馬記念 --per-horse jc_past_per_horse.csv --work <races/・horses/ の親> [--work ...] \
      --summary docs/accuracy/26-年末G1過去10年/<名前>_summary.csv --out DIR
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import g1_compare as gc  # noqa: E402


def find(works, sub, name):
    for w in works:
        p = Path(w) / sub / name
        if p.exists():
            return p
    return None


def flags(t):
    """項目を「あり/なし」に直す（記述用。点数にはしない）。"""
    pos = t['位置取り'].astype(str).str[0]
    marg = pd.to_numeric(t['着差中央値'], errors='coerce')
    return pd.DataFrame({
        '重賞3着内あり': t['重賞3着内'].astype(str).str.match(r'^[1-9]'),
        'G1出走あり': ~t['G1最高'].isin(['なし', '—']),
        '距離経験あり': ~t['距離'].isin(['経験なし', '—']),
        '同場3着内あり': t['コース'].astype(str).str.match(r'^[1-9]'),
        '着差中央値0.5秒以内': marg.le(0.5),
        '位置取り前': pos.eq('前'), '位置取り中': pos.eq('中'), '位置取り後': pos.eq('後'),
    })


def run(name, per_horse, works, out, summary=None):
    ph = pd.read_csv(per_horse, dtype={'馬ID': str, 'レースID': str})
    if summary:  # 26 の年ごとの表にあるレースだけ（2020年の東京大賞典は同じ日の1Rを除いている）
        ph = ph.loc[ph['レースID'].isin(pd.read_csv(summary, dtype={'レースID': str})['レースID'])]
    allrows = []
    for rid, g in ph.groupby('レースID'):
        res = find(works, 'races', f'{rid}.csv')
        info = find(works, 'races', f'{rid}.json')
        if res is None or info is None:
            print('レースの取得データがない:', rid)
            continue
        ent = pd.read_csv(res, dtype=str)
        horses = next((Path(w) / 'horses' for w in works if (Path(w) / 'horses' / f"horse_{ent['馬ID'].iloc[0]}.csv").exists()), Path(works[0]) / 'horses')
        ranks = {}
        if 'dirt順位' in g:
            ranks['dirt-v1'] = dict(zip(g['馬名'], pd.to_numeric(g['dirt順位'], errors='coerce')))
            ranks['sim-dirt'] = dict(zip(g['馬名'], g['平均順位'].rank(method='min')))
        else:
            ranks['sim'] = dict(zip(g['馬名'], g['平均順位'].rank(method='min')))
        with tempfile.TemporaryDirectory() as d:
            e = Path(d) / f'{rid}.csv'
            ent.to_csv(e, index=False, encoding='utf-8-sig')
            t, meta = gc.build(ranks, e, horses, info_path=info)
        t = t.merge(ent[['馬名', '着順原文', '人気']], on='馬名', how='left')
        t['着順'] = pd.to_numeric(t['着順原文'], errors='coerce')
        t['人気'] = pd.to_numeric(t['人気'], errors='coerce')
        t.insert(0, 'レースID', rid)
        t.insert(1, '開催日', meta['date'])
        allrows.append(t)
    df = pd.concat(allrows, ignore_index=True)
    top3 = df['着順'].le(3)
    f = flags(df)
    by_year = df.loc[top3].groupby('開催日').agg(一から三着=('馬名', 'size'), 表に載った=('比較に載せる', 'sum'),
                                               人気6位以内=('人気', lambda s: int(s.le(6).sum()))).reset_index()
    items = pd.DataFrame({'1〜3着の馬': f.loc[top3].mean(), '全出走馬': f.mean()}).mul(100).round(0)
    items.index.name = '項目'
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / f'{name}_馬ごと.csv', index=False, encoding='utf-8-sig')
    by_year.to_csv(out / f'{name}_年ごと.csv', index=False, encoding='utf-8-sig')
    items.to_csv(out / f'{name}_項目.csv', encoding='utf-8-sig')
    summary = {'レース': name, '年': len(by_year), '1〜3着': int(top3.sum()), '表に載った1〜3着': int(df.loc[top3, '比較に載せる'].sum()),
               '人気6位以内の1〜3着': int(df.loc[top3, '人気'].le(6).sum()), '表に載った頭数（平均）': round(df.groupby('レースID')['比較に載せる'].sum().mean(), 1),
               '出走頭数（平均）': round(df.groupby('レースID').size().mean(), 1)}
    return summary, by_year, items


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--name', required=True)
    ap.add_argument('--per-horse', required=True)
    ap.add_argument('--work', action='append', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--summary', help='26 の年ごとの表（このレースIDだけ使う）')
    a = ap.parse_args(argv)
    s, y, i = run(a.name, a.per_horse, a.work, a.out, a.summary)
    print(s)
    print(y.to_string(index=False))
    print(i.to_string())


if __name__ == '__main__':
    main()
