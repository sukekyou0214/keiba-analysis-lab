import sys, pandas as pd
from types import SimpleNamespace
repo, S = sys.argv[1], sys.argv[2]
sys.path.insert(0, repo)
from keiba_core import convert_auto, prepare, apply_netkeiba_pace
import keiba_common_ranking as cr
from keiba_main_conditions import checked_context
W = S + '/wk1128d_x'
e = pd.read_csv(W + '/entries/202605050812.csv', dtype=str)
data = prepare(pd.concat([convert_auto(pd.read_csv(f"{W}/horses/horse_{h}.csv", dtype=str).assign(馬ID=h)) for h in e['馬ID']], ignore_index=True))
p = pd.read_csv(W + '/pace.csv', dtype=str); p = p[p['状態'].eq('成功')]
data = apply_netkeiba_pace(data, dict(zip(p['レースID'], p['netkeibaペース'])))
ctx = SimpleNamespace(**checked_context('202605050812', {'race_date': '2026-11-29', 'venue': '東京', 'surface': '芝', 'distance': 2400, 'name': 'ジャパンC', 'grade': 'G1', 'source': '出走表から取得'}))
ent = e[['馬ID', '馬名']].assign(想定人気=float('nan'), 予定騎手=pd.NA)
print(data.columns.tolist()[:40])
def rank(d, window=10):
    cr.WINDOW = window
    r = cr.common_rank(ent, d, ctx, pace='M')
    cr.WINDOW = 10
    return r.set_index('馬名')['参考順位']
sa = data['競馬場'].isin(['チリ', 'ペルー'])
scen = {}
scen['0 今のまま'] = rank(data)
d = data.copy(); d.loc[sa & d['レース格'].eq('G1'), 'レース格'] = 'G3'; scen['A 南米G1をG3扱い'] = rank(d)
scen['B 直近5走だけ'] = rank(data, 5)
scen['C 2000〜2800mの走だけ'] = rank(data[(data['距離_m'] - 2400).abs().le(400)])
scen['D 8頭立て以下の走を除く'] = rank(data[data['頭数'].gt(8)])
d = data.copy(); d.loc[sa & d['レース格'].eq('G1'), 'レース格'] = 'G3'; d = d[d['頭数'].gt(8) & (d['距離_m'] - 2400).abs().le(400)]
scen['E A+C+D'] = rank(d)
t = pd.DataFrame(scen)
t.to_csv(S + '/jc_scen.csv', encoding='utf-8-sig')
print(t.sort_values('0 今のまま').to_string())
