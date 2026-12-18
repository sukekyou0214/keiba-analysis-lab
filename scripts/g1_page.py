"""1レース（年末G1など）の近5走版ページ。保存済みの予想（全馬共通・v5）と模擬レース（sim-jc）、過去10年の表を並べるだけ。

順位は保存した記録のまま並べる（手で直さない）。新しい取得はしない。
使い方:
  python -I scripts/g1_page.py --records DIR --race-id ID --title 有馬記念 --sim jc_simulation.csv \
      [--past jc_past_summary.csv] [--note 文] --out page.html
  --records：common-M@*/ と shadow-v5-*/ を含むフォルダ（例 records/predictions/<日付>_馬柱近5走_参考）
"""
from __future__ import annotations

import argparse
import html
from pathlib import Path

import pandas as pd

STYLE = """:root{--bg:#f6f8fa;--card:#fff;--fg:#17202a;--mut:#5b6875;--line:#dde3e8;--acc:#0b6e8a;--accb:#e8f4f8;--warn:#9a6200;--red:#b42318;--redb:#fdecea}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#121417;--card:#1b1e22;--fg:#e9edf1;--mut:#9aa6b2;--line:#2c3138;--acc:#6cc6e0;--accb:#16303a;--warn:#f0b44c;--red:#ff8a80;--redb:#3a1d1b}}
:root[data-theme=dark]{--bg:#121417;--card:#1b1e22;--fg:#e9edf1;--mut:#9aa6b2;--line:#2c3138;--acc:#6cc6e0;--accb:#16303a;--warn:#f0b44c;--red:#ff8a80;--redb:#3a1d1b}
html,body{background:var(--bg);color:var(--fg)}body{font-family:-apple-system,sans-serif;margin:0 auto;max-width:780px;padding:16px 16px 32px;line-height:1.65}
h1{font-size:21px;margin:4px 0}h2{font-size:18px;margin:22px 0 6px}.mut{color:var(--mut);font-size:13px}
.box{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin:10px 0;font-size:15px}.key{border:2px solid var(--acc)}
.caution{border:2px solid var(--red);background:var(--redb)}
.scroll{overflow-x:auto}table{border-collapse:collapse;font-size:12px;width:100%}th,td{border-bottom:1px solid var(--line);padding:4px 3px;text-align:center;white-space:nowrap}
th{font-size:12px;color:var(--mut)}td.n{text-align:left;font-weight:600;white-space:normal;min-width:5.5em}td.l{text-align:left;white-space:normal;font-size:11px}
ul{padding-left:20px;margin:4px 0}li{margin:3px 0}"""


def ranking(folder, prefix, rid):
    """prefix で始まる版のうち、rid の記録があり馬番が最も埋まっているものを使う。"""
    best = None
    for d in sorted(Path(folder).glob(prefix + '*')):
        f = d / f'{rid}.csv'
        if not f.exists():
            continue
        r = pd.read_csv(f, dtype=str)
        filled = int(r['馬番'].notna().sum()) if '馬番' in r else 0
        if best is None or filled > best[0]:
            best = (filled, r)
    if best is None:
        return pd.DataFrame(columns=['馬番', '馬名', '順位'])
    r = best[1]
    r['順位'] = pd.to_numeric(r['順位'], errors='coerce')
    return r


def esc(x):
    return html.escape(str(x))


def num(x):
    """馬番（枠順の発表前は空）。空なら「—」。"""
    v = pd.to_numeric(x, errors='coerce')
    return '—' if pd.isna(v) else str(int(v))


def label(a, b):
    return esc(b) if num(a) == '—' else f"{num(a)} {esc(b)}"


def top_list(r, n=5):
    r = r.dropna(subset=['順位']).sort_values('順位').head(n)
    return '、'.join(label(a, b) for a, b in zip(r['馬番'], r['馬名'])) or '順位なし'


def build(records, rid, title, sim_csv, past_csv=None, note=''):
    common, v5 = ranking(records, 'common-M@', rid), ranking(records, 'shadow-v5-', rid)
    sim = pd.read_csv(sim_csv, dtype={'馬番': str}) if sim_csv else pd.DataFrame()
    if len(sim) and '仮定' in sim:  # jc_simulation.csv は仮定ごとの行を持つ。総合（6通りの平均）だけ使う
        sim = sim.loc[sim['仮定'].astype(str).str.startswith('総合')]
    if '判定' not in common:
        common['判定'] = ''
    base = common[['馬番', '馬名', '順位', '判定']].rename(columns={'順位': '全馬共通'})
    # 馬名でつなぐ（枠順の発表前は馬番が空のため。馬名は1レースの中で重ならない）
    t = base.merge(v5[['馬名', '順位']].rename(columns={'順位': 'v5'}), on='馬名', how='outer')
    if len(sim):
        t = t.merge(sim[['馬名', '平均順位', '3着以内']].rename(columns={'平均順位': '模擬平均順位', '3着以内': '模擬3着内'}), on='馬名', how='left')
    t['_n'] = pd.to_numeric(t['馬番'], errors='coerce')
    t = t.sort_values(['全馬共通', 'v5', '_n'], na_position='last')
    rows = []
    for _, x in t.iterrows():
        f = lambda v: '—' if pd.isna(v) else f'{int(v)}'
        avg, top3 = x.get('模擬平均順位'), x.get('模擬3着内')
        avg_text = '—' if pd.isna(avg) else format(avg, '.1f')
        top3_text = '—' if pd.isna(top3) else format(top3 * 100, '.0f') + '%'
        sim_cells = f"<td>{avg_text}</td><td>{top3_text}</td>" if len(sim) else ''
        rows.append(f"<tr><td>{num(x['馬番'])}</td><td class=n>{esc(x['馬名'])}</td><td>{f(x['全馬共通'])}</td><td>{f(x['v5'])}</td>{sim_cells}<td class=l>{esc(x['判定']) if pd.notna(x['判定']) else ''}</td></tr>")
    sim_head = '<th>模擬<br>平均順位</th><th>模擬で<br>3着以内</th>' if len(sim) else ''
    sim_top = ''
    if len(sim):
        s = sim.sort_values('平均順位').head(5)
        sim_top = '<li>模擬レース（参考）の平均順位の上位5頭：' + '、'.join(label(a, b) for a, b in zip(s['馬番'], s['馬名'])) + '</li>'
    past = ''
    if past_csv and Path(past_csv).exists():
        p = pd.read_csv(past_csv)
        p = p.loc[p['状態'].eq('計算した')]
        n = len(p)
        cnt = lambda c: int(p[c].astype(str).eq('True').sum()) if c in p else 0
        win3 = lambda c: int(pd.to_numeric(p[c], errors='coerce').le(3).sum()) if c in p else 0
        past = (f"<h2>過去{n}年（同じ作り方、参考）</h2><div class=box><div class=scroll><table>"
                "<tr><th>方式</th><th>上位5頭のボックスが<br>当たった年</th><th>上位5頭に入った<br>1〜3着</th><th>勝ち馬が<br>3位以内</th></tr>"
                f"<tr><td class=n>全馬共通</td><td>{cnt('全馬共通上位5のボックス')}</td><td>{int(p.get('全馬共通上位5が含む1〜3着', pd.Series(dtype=int)).sum())}/{3 * n}</td><td>{win3('全馬共通の勝ち馬の順位')}</td></tr>"
                f"<tr><td class=n>v5</td><td>{cnt('v5上位5のボックス')}</td><td>{int(p.get('v5上位5が含む1〜3着', pd.Series(dtype=int)).sum())}/{3 * n}</td><td>{win3('v5の勝ち馬の順位')}</td></tr>"
                f"<tr><td class=n>模擬レース</td><td>{cnt('模擬上位5のボックス')}</td><td>{int(p['模擬上位5が含む1〜3着'].sum())}/{3 * n}</td><td>—</td></tr>"
                f"<tr><td class=n>参考：当日の人気</td><td>{cnt('人気上位5のボックス')}</td><td>{int(p['人気上位5が含む1〜3着'].sum())}/{3 * n}</td><td>—</td></tr>"
                "</table></div><div class=mut>1年1レースで数が少なく、方式の良し悪しは言えない（docs/accuracy/26）。</div></div>")
    return f"""<!doctype html><html lang=ja><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{esc(title)} 近5走版</title><style>{STYLE}</style></head><body>
<h1>{esc(title)}（近5走版・参考）</h1>
<div class=mut>レース前に保存した記録をそのまま並べています。順位は手で直していません。{esc(note)}</div>
<div class="box caution"><b>今回はいつもと入力が違います</b><ul>
<li>netkeiba の馬の成績ページが 12/9 から取得できないため、各馬の戦績は出走表の馬柱に載る<b>近5走まで</b>です。</li>
<li>近5走で確かめたところ（2024年春 226レース、docs/accuracy/25）、v5 は全馬共通を上回らなかったので、<b>主予測は全馬共通</b>、v5 は影の予測です。</li>
<li>模擬レースは10走で較正を確かめた方式です。近5走では確かめていません。割合は模擬レース上の割合で、<b>当たる確率ではありません</b>。</li>
<li>どの方式も、過去の検証では当日の人気上位に届いていません。</li></ul></div>
<div class="box key"><b>結論</b><ul>
<li>主予測（全馬共通）の上位5頭：{top_list(common)}</li>
<li>影の予測（v5）の上位5頭：{top_list(v5)}</li>{sim_top}</ul></div>
<h2>出走馬（主予測の順）</h2><div class=box><div class=scroll><table>
<tr><th>馬番</th><th>馬名</th><th>全馬共通<br>（主）</th><th>v5<br>（影）</th>{sim_head}<th>根拠の厚さ<br>（全馬共通の判定）</th></tr>
{''.join(rows)}</table></div></div>
{past}
</body></html>"""


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--records', required=True)
    ap.add_argument('--race-id', required=True)
    ap.add_argument('--title', required=True)
    ap.add_argument('--sim')
    ap.add_argument('--past')
    ap.add_argument('--note', default='')
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    Path(a.out).write_text(build(a.records, a.race_id, a.title, a.sim, a.past, a.note), encoding='utf-8')
    print(a.out)


if __name__ == '__main__':
    main()
