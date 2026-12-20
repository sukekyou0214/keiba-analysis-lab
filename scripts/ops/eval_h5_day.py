"""近5走版の1日分の結果照合（参考。累積には入れない）。sun_eval_h5.py（12/13 専用）を毎週使える形にしたもの。

使い方: python -I scripts/ops/eval_h5_day.py --rep records/predictions/<日付>_馬柱近5走_参考 --pay 払戻.csv [払戻.csv ...] --out <出力>
- 1〜3着は払戻の三連単の組番から読む。
- 方式ごとの記録は、同じ方式の版が複数あるときは馬番が最も埋まっている版を使う（g1_page と同じ）。
- 新馬戦（v5 の判定が「騎手点」、または全馬共通の順位がない）は芝の集計から除く。
- 区分（A・B・C）は box-v1（models/box.json）を v5 の記録に当てはめる（jra_combined_page と同じ）。ダートは models/box_dirt.json が採用のときだけ。
"""
import argparse
import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import keiba_box as kb  # noqa: E402

MODELS = (('全馬共通（主予測）', 'common-M@'), ('v5（影）', 'shadow-v5-'), ('v3（影）', 'shadow-v3-'), ('旧方式', 'old-M@'))


def split(c):
    return [int(x) for x in re.split(r'[→\-]', str(c))]


class Pay:
    def __init__(self, paths):
        self.t = pd.concat([pd.read_csv(p, dtype=str) for p in paths], ignore_index=True).drop_duplicates(['レースID', '券種', '組番'])

    def top3(self, rid):
        t = self.t.loc[self.t['レースID'].eq(rid) & self.t['券種'].eq('三連単')]
        return split(t['組番'].iloc[0]) if len(t) else None

    def amount(self, rid, kind, combo):
        t = self.t.loc[self.t['レースID'].eq(rid) & self.t['券種'].eq(kind)]
        for c, p in zip(t['組番'], t['払戻']):
            x = split(c)
            if (x == list(combo)) if kind == '三連単' else (sorted(x) == sorted(combo)):
                return float(str(p).replace(',', ''))
        return 0.0

    def has(self, rid):
        k = set(self.t.loc[self.t['レースID'].eq(rid), '券種'])
        return {'三連複', '三連単'} <= k


NUMBERS = {}  # (レースID, 馬ID) -> 馬番。--numbers の出走表（レース前に取ったもの）から


def load_numbers(folder):
    """レース前に取った出走表（entries/*.csv）から馬番を読む。保存時に馬番が空だった記録を馬IDで埋めるため。"""
    out = {}
    for f in sorted(Path(folder).glob('*.csv')):
        t = pd.read_csv(f, dtype=str)
        if {'レースID', '馬ID', '馬番'} <= set(t.columns):
            for rid, hid, num in t[['レースID', '馬ID', '馬番']].dropna().itertuples(index=False):
                out[(rid, hid)] = num
    return out


def fill_numbers(r):
    if NUMBERS and {'レースID', '馬ID', '馬番'} <= set(r.columns):
        r = r.copy()
        miss = r['馬番'].isna()
        r.loc[miss, '馬番'] = [NUMBERS.get((a, b)) for a, b in zip(r.loc[miss, 'レースID'], r.loc[miss, '馬ID'])]
    return r


def best_version(rep, prefix, rid):
    best = None
    for d in sorted(Path(rep).glob(prefix + '*')):
        f = d / f'{rid}.csv'
        if f.exists():
            r = fill_numbers(pd.read_csv(f, dtype=str))
            n = int(r['馬番'].notna().sum())
            if best is None or n > best[0]:
                best = (n, r)
    return None if best is None else best[1]


def order_of(r):
    r = r.assign(_r=pd.to_numeric(r['順位'], errors='coerce')).dropna(subset=['_r', '馬番']).sort_values('_r')
    return [int(float(x)) for x in r['馬番']]


def row(model, rid, order, pay, debut=False, surface='芝'):
    t3 = pay.top3(rid)
    if t3 is None:
        return None
    win = t3[0]
    r = {'方式': model, 'レースID': rid, 'コース': surface, '新馬戦': debut, '順位あり': bool(order),
         '上位3に勝ち馬': win in order[:3], '予想1位の勝ち': bool(order) and order[0] == win,
         '予想1位の3着内': bool(order) and order[0] in t3}
    for n in (4, 5, 6):
        s = set(order[:n])
        r[f'三連複{n}頭'] = set(t3) <= s
        r[f'馬連{n}頭'] = set(t3[:2]) <= s
        r[f'ワイド{n}頭'] = len(set(t3) & s) >= 2
    hit = set(t3) <= set(order[:5])
    r['三連複5頭払戻'] = pay.amount(rid, '三連複', t3) if hit else 0.0
    r['三連単5頭払戻'] = pay.amount(rid, '三連単', t3) if hit else 0.0
    r['払戻あり'] = pay.has(rid)
    return r


def summ(g):
    p = g.loc[g['払戻あり']]
    return pd.Series({'レース': len(g), '上位3に勝ち馬': int(g['上位3に勝ち馬'].sum()), '予想1位の勝ち': int(g['予想1位の勝ち'].sum()),
                      '予想1位の3着内': int(g['予想1位の3着内'].sum()),
                      **{f'{k}{n}頭': int(g[f'{k}{n}頭'].sum()) for k in ('三連複', '馬連', 'ワイド') for n in (4, 5, 6)},
                      '三連複5頭BOX回収率': p['三連複5頭払戻'].sum() / (1000 * len(p)) if len(p) else None,
                      '三連単5頭BOX回収率': p['三連単5頭払戻'].sum() / (6000 * len(p)) if len(p) else None})


def tiers(frames, spec_path):
    """frames: {レースID: 順位の表（馬番・順位・点数）}。rep は1日分のフォルダなので、全レースを同じ日として区分 A/B/C。"""
    spec = json.loads(Path(spec_path).read_text(encoding='utf-8'))
    rows = []
    for rid, t in frames.items():
        t = t.assign(順位=pd.to_numeric(t['順位'], errors='coerce'), 点数=pd.to_numeric(t['点数'], errors='coerce'))
        if len(t.dropna(subset=['順位'])) >= 5:
            rows.append({'日付': '同じ日', 'レースID': rid, **kb.race_values(t.sort_values('順位'))})
    if not rows:
        return {}, spec
    o = kb.order(pd.DataFrame(rows), spec['選択'])
    return {x['レースID']: 'A' if x['ボックス向き順'] <= 3 else 'B' if x['ボックス向き順'] <= 6 else 'C' for _, x in o.iterrows()}, spec


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--rep', required=True)
    ap.add_argument('--pay', nargs='+', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--numbers', help='馬番が空の記録を埋める出走表フォルダ（レース前に取った entries/）')
    a = ap.parse_args(argv)
    NUMBERS.clear()
    if a.numbers:
        NUMBERS.update(load_numbers(a.numbers))
    rep, out = Path(a.rep), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    pay = Pay(a.pay)
    rids = sorted({f.stem for d in rep.glob('common-M@*') for f in d.glob('*.csv')})
    rows, v5frames = [], {}
    for rid in rids:
        v5 = best_version(rep, 'shadow-v5-', rid)
        common = best_version(rep, 'common-M@', rid)
        debut = (v5 is not None and str(v5['判定'].iloc[0]).startswith('騎手点')) or \
                (common is not None and pd.to_numeric(common['順位'], errors='coerce').isna().all())
        if v5 is not None and not debut:
            v5frames[rid] = v5
        for model, prefix in MODELS:
            r = best_version(rep, prefix, rid)
            if r is not None:
                x = row(model, rid, order_of(r), pay, debut)
                if x:
                    rows.append(x)
    tier, _ = tiers(v5frames, ROOT / 'models' / 'box.json')
    dirt_path = rep / 'dirt_v1_順位.csv'
    dtier = {}
    if dirt_path.exists():
        dirt = fill_numbers(pd.read_csv(dirt_path, dtype=str))
        spec_path = ROOT / 'models' / 'box_dirt.json'
        if spec_path.exists() and json.loads(spec_path.read_text(encoding='utf-8')).get('判定') == '採用':
            dtier, _ = tiers({rid: g for rid, g in dirt.groupby('レースID')}, spec_path)
        for rid, g in dirt.groupby('レースID'):
            x = row('dirt-v1（ダート）', rid, order_of(g), pay, surface='ダ')
            if x:
                rows.append(x)
    df = pd.DataFrame(rows)
    if df.empty:
        print('照合できるレースがない（払戻が読めない）')
        return
    df['区分'] = [dtier.get(r, '') if c == 'ダ' else tier.get(r, '') for r, c in zip(df['レースID'], df['コース'])]
    df.to_csv(out / 'レース別.csv', index=False, encoding='utf-8-sig')
    s = df.loc[~df['新馬戦']].groupby('方式').apply(summ, include_groups=False)
    s.to_csv(out / '方式別_新馬戦以外.csv', encoding='utf-8-sig')
    box = df.loc[df['方式'].isin(['v5（影）', 'dirt-v1（ダート）']) & df['区分'].ne('')]
    by_tier = box.groupby(['方式', '区分']).agg(レース=('レースID', 'size'), 三連複5頭=('三連複5頭', 'sum')).reset_index()
    by_tier.to_csv(out / '区分別.csv', index=False, encoding='utf-8-sig')
    print(s.to_string())
    print(by_tier.to_string())
    print('払戻が読めず除いたレース:', sorted(set(rids) - set(df['レースID'])))


if __name__ == '__main__':
    main()
