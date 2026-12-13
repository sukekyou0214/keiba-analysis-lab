import sys, glob, os, re, json
from itertools import combinations
import pandas as pd
rep, pay_csv, out = sys.argv[1:4]
pay = pd.read_csv(pay_csv, dtype=str)
def top3(rid):
    t = pay.loc[pay['レースID'].eq(rid) & pay['券種'].eq('三連単')]
    if t.empty: return None
    return [int(x) for x in re.split(r'[→\-]', t['組番'].iloc[0])]
def pays(rid, kind):
    t = pay.loc[pay['レースID'].eq(rid) & pay['券種'].eq(kind)]
    return {tuple(sorted(int(x) for x in re.split(r'[→\-]', c))) if kind != '三連単' else tuple(int(x) for x in re.split(r'[→\-]', c)): float(p)
            for c, p in zip(t['組番'], t['払戻'])}
def metrics(rank):  # rank: list of 馬番 in order
    pass
models = {'全馬共通（主予測）': 'common-M@6339675', '旧方式': 'old-M@6339675', 'v1': 'shadow-v1-d3136b5a37',
          'v2': 'shadow-v2-f8db5b0de2', 'v3': 'shadow-v3-cfc98319e6', 'v5': 'shadow-v5-37e9151ede'}
rows = []
def evaluate(model, rid, order, debut=False):
    t3 = top3(rid)
    if t3 is None: return
    win = t3[0]
    r = {'方式': model, 'レースID': rid, '新馬戦': debut, '順位あり': len(order) > 0,
         '上位3に勝ち馬': win in order[:3], '予想1位の勝ち': bool(order) and order[0] == win,
         '予想1位の3着内': bool(order) and order[0] in t3}
    for n in (4, 5, 6):
        s = set(order[:n])
        r[f'三連複{n}頭'] = set(t3) <= s
        r[f'馬連{n}頭'] = set(t3[:2]) <= s
        r[f'ワイド{n}頭'] = len(set(t3) & s) >= 2
    tri = pays(rid, '三連複'); tan = pays(rid, '三連単')
    r['三連複5頭払戻'] = tri.get(tuple(sorted(t3)), 0.0) if set(t3) <= set(order[:5]) else 0.0
    r['三連単5頭払戻'] = tan.get(tuple(t3), 0.0) if set(t3) <= set(order[:5]) else 0.0
    r['払戻あり'] = bool(tri) and bool(tan)
    rows.append(r)
for model, folder in models.items():
    for f in sorted(glob.glob(f'{rep}/{folder}/*.csv')):
        rid = os.path.basename(f)[:-4]
        d = pd.read_csv(f, dtype=str)
        d['_r'] = pd.to_numeric(d['順位'], errors='coerce')
        d = d.dropna(subset=['_r', '馬番']).sort_values('_r')
        meta = f[:-4] + '.json'
        debut = rid in ('202606050405', '202609050405')
        evaluate(model, rid, [int(float(x)) for x in d['馬番']], debut)
dirt = pd.read_csv(f'{rep}/dirt_v1_順位_日曜.csv', dtype=str)
for rid, g in dirt.groupby('レースID'):
    g = g.assign(_r=pd.to_numeric(g['順位'], errors='coerce')).dropna(subset=['_r']).sort_values('_r')
    evaluate('dirt-v1（ダート）', rid, [int(float(x)) for x in g['馬番']])
df = pd.DataFrame(rows)
df.to_csv(out + '/per_race.csv', index=False, encoding='utf-8-sig')
def summ(g):
    p = g.loc[g['払戻あり']]
    return pd.Series({'レース': len(g), '上位3に勝ち馬': int(g['上位3に勝ち馬'].sum()), '予想1位の勝ち': int(g['予想1位の勝ち'].sum()),
                      '予想1位の3着内': int(g['予想1位の3着内'].sum()),
                      **{f'{k}{n}頭': int(g[f'{k}{n}頭'].sum()) for k in ('三連複', '馬連', 'ワイド') for n in (4, 5, 6)},
                      '三連複5頭BOX回収率': p['三連複5頭払戻'].sum() / (1000 * len(p)) if len(p) else None,
                      '三連単5頭BOX回収率': p['三連単5頭払戻'].sum() / (6000 * len(p)) if len(p) else None})
turf_nd = df.loc[~df['新馬戦']]
s = turf_nd.groupby('方式').apply(summ, include_groups=False)
print('新馬戦以外\n', s.to_string())
print('新馬戦を含む\n', df.groupby('方式').apply(summ, include_groups=False)[['レース', '上位3に勝ち馬', '予想1位の勝ち', '予想1位の3着内', '三連複5頭']].to_string())
s.to_csv(out + '/summary_non_debut.csv', encoding='utf-8-sig')
