"""地方の1レース（東京大賞典など）の dirt-v1 順位と sim-dirt の平均順位（近5走版・参考）。

「地方の1レース取得」（keiba_nar）の取得データ（info_<ID>.json・entries_<ID>.csv・horses/）を使う。新しい取得はしない。
sim-dirt は南関東での較正が不合格だった（docs/accuracy/27）ので、割合は出さず平均順位と幅だけ出す。
使い方: python -I scripts/nar_g1_race.py --work <取得データを展開> --race-id ID --coef <run_log_dirt.json> --out DIR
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

import cc_sim  # noqa: E402
import jc_simulation as js  # noqa: E402
import keiba_model_v1 as v1  # noqa: E402

RECENT = 5


def load(work, rid):
    work = Path(work)
    info = json.loads((work / f'info_{rid}.json').read_text(encoding='utf-8'))
    ent = pd.read_csv(work / f'entries_{rid}.csv', dtype={'馬ID': str, 'レースID': str})
    ent = ent.loc[ent['状態'].eq('出走予定')]
    frames = []
    for hid in ent['馬ID']:
        f = work / 'horses' / f'horse_{hid}.csv'
        if f.exists():
            frames.append(pd.read_csv(f, dtype=str).assign(馬ID=hid))
    raw = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    return info, ent, raw


def recent_only(raw, day, n=RECENT):
    if raw.empty:
        return raw
    d = pd.to_datetime(raw['日付'], errors='coerce')
    r = raw.assign(_d=d).loc[d.lt(day)].sort_values('_d', ascending=False)
    return r.groupby('馬ID', sort=False).head(n).drop(columns='_d')


def coefficients(path):
    from dirt_test import params
    saved = json.loads(Path(path).read_text(encoding='utf-8'))
    p = params()
    if list(saved['係数']) != list(p.features):
        raise SystemExit(f"係数の項目が今の dirt-v1 と違う：{list(saved['係数'])} / {list(p.features)}")
    if not saved.get('priors', {}).get('mean'):
        # 標準化の値がない係数は使わない（dirt_weekend.py と同じ。2026-12-28 に判明）。
        raise SystemExit('保存した係数に標準化の値（priors）がないため dirt-v1 の順位は出せません。')
    p.priors = saved['priors']
    return p, np.array([saved['係数'][f] for f in p.features], dtype=float), saved['学習レース']


def run(work, rid, coef):
    from keiba_model_data import normalize_history
    info, ent, raw = load(work, rid)
    day = pd.Timestamp(info['開催日'])
    raw = recent_only(raw, day)
    cond = str(info.get('条件欄2', '')).split()
    venue = info.get('競馬場') or (cond[1] if len(cond) > 1 else '')  # 「14回 大井 4日目 …」
    dist = int(info['距離'])
    p, beta, n = coefficients(coef)
    race = {'レースID': rid, '開催日': info['開催日'], '競馬場': venue, '距離': dist, 'クラス': 'G1' if 'G' in str(info.get('一覧表記', '')) else None,
            '馬場': None}
    feats = v1.build_features(ent, normalize_history(raw), race, p)
    h = js.histories(raw) if not raw.empty else pd.DataFrame()
    hist = {k: g for k, g in h.groupby(h['馬ID'].astype(str))} if not h.empty else {}
    _, tot, _ = cc_sim.sim(hist, ent['馬ID'].tolist(), info['開催日'], venue, dist)
    t = (tot[['馬ID', '平均順位', '順位10%', '順位90%']]
         .merge(cc_sim.dirt_rank(feats, p, beta), on='馬ID', how='left')
         .merge(ent[['馬ID', '馬番', '馬名', '騎手']], on='馬ID'))
    runs = raw.groupby('馬ID').size() if not raw.empty else pd.Series(dtype=int)
    t['近走の数'] = t['馬ID'].map(runs).fillna(0).astype(int)
    t['模擬順位'] = t['平均順位'].rank(method='min').astype(int)
    log = {'レース': {**race, '一覧表記': info.get('一覧表記')}, '頭数': len(t), 'dirt-v1 学習レース': n,
           'sim-dirt': f'D{cc_sim.BAND}・6仮定×各{js.N_SIM}回（割合は出さない：南関東の較正が不合格、docs/accuracy/27）',
           '戦績': f'各馬の直近{RECENT}走（馬柱）'}
    return t.sort_values(['dirt順位', '模擬順位']), log


def page(t, log, title, past_csv=None):
    """近5走版の1レースのページ。順位は計算のまま並べる。"""
    import html
    from g1_page import STYLE
    esc = lambda x: html.escape(str(x))
    top = lambda col: '、'.join(f"{esc(a)} {esc(b)}" for a, b in t.sort_values(col).head(5)[['馬番', '馬名']].itertuples(index=False))
    rows = ''.join(f"<tr><td>{esc(x.馬番)}</td><td class=n>{esc(x.馬名)}</td><td>{'—' if pd.isna(x.dirt順位) else int(x.dirt順位)}</td>"
                   f"<td>{x.模擬順位}</td><td>{x.平均順位:.1f}</td><td>{int(x.幅下)}〜{int(x.幅上)}</td><td>{x.近走の数}</td></tr>"
                   for x in t.rename(columns={'順位10%': '幅下', '順位90%': '幅上'}).itertuples(index=False))
    past = ''
    if past_csv and Path(past_csv).exists():
        s = pd.read_csv(past_csv)
        n = len(s)
        c = lambda k: int(s[k].astype(str).eq('True').sum())
        past = (f"<h2>過去{n}年（同じ作り方、参考）</h2><div class=box><div class=scroll><table><tr><th>方式</th><th>上位5頭のボックスが<br>当たった年</th><th>上位5頭に入った<br>1〜3着</th></tr>"
                f"<tr><td class=n>dirt-v1</td><td>{c('dirt-v1ボックス')}</td><td>{int(s['dirt-v1上位5が含む'].sum())}/{3 * n}</td></tr>"
                f"<tr><td class=n>模擬レース</td><td>{c('模擬ボックス')}</td><td>{int(s['模擬上位5が含む'].sum())}/{3 * n}</td></tr>"
                f"<tr><td class=n>参考：当日の人気</td><td>{c('人気ボックス')}</td><td>{int(s['人気上位5が含む'].sum())}/{3 * n}</td></tr>"
                "</table></div><div class=mut>1年1レースで数が少なく、方式の良し悪しは言えない（docs/accuracy/26）。</div></div>")
    race = log['レース']
    return f"""<!doctype html><html lang=ja><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{esc(title)} 近5走版</title><style>{STYLE}</style></head><body>
<h1>{esc(title)}（近5走版・参考）</h1>
<div class=mut>{esc(race.get('開催日'))} {esc(race.get('競馬場'))} ダ{esc(race.get('距離'))}m・{len(t)}頭。順位は計算のまま並べています（手で直していません）。</div>
<div class="box caution"><b>今回はいつもと入力が違います</b><ul>
<li>netkeiba の馬の成績ページが 12/9 から取得できないため、各馬の戦績は出走表の馬柱に載る<b>近5走まで</b>です。</li>
<li>dirt-v1 は JRA ダートで検証した参考の順位です（近走人気だけとの差ははっきりせず、当日の人気には届かない）。大井では確かめていません。</li>
<li>模擬レース（sim-dirt）は南関東での較正が<b>不合格</b>だったので（docs/accuracy/27）、割合は出さず、平均順位と幅だけ出します。</li>
<li>どちらも、過去の検証では当日の人気上位に届いていません。当たる確率ではありません。</li></ul></div>
<div class="box key"><b>結論</b><ul><li>dirt-v1（参考）の上位5頭：{top('dirt順位')}</li><li>模擬レース（参考）の平均順位の上位5頭：{top('模擬順位')}</li></ul></div>
<h2>出走馬（dirt-v1 の順）</h2><div class=box><div class=scroll><table>
<tr><th>馬番</th><th>馬名</th><th>dirt-v1</th><th>模擬<br>順位</th><th>模擬<br>平均順位</th><th>模擬の幅<br>10〜90%</th><th>近走<br>の数</th></tr>{rows}</table></div></div>
{past}</body></html>"""


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', required=True)
    ap.add_argument('--race-id', required=True)
    ap.add_argument('--coef', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--title', help='ページを作るときのレース名')
    ap.add_argument('--past', help='過去10年の表（cc_sim past の summary）')
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    t, log = run(a.work, a.race_id, a.coef)
    from keiba_registry import code_version
    log['コード版'] = code_version()
    t.to_csv(out / 'nar_g1_race.csv', index=False, encoding='utf-8-sig')
    (out / 'run_log_nar_g1.json').write_text(json.dumps(log, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    if a.title:
        (out / f'{a.title}_近5走版.html').write_text(page(t, log, a.title, a.past), encoding='utf-8')
    print(t[['馬番', '馬名', 'dirt順位', '模擬順位', '平均順位', '順位10%', '順位90%', '近走の数']].to_string(index=False))


if __name__ == '__main__':
    main()
