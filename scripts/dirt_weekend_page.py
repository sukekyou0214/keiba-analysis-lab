"""週末の JRA ダートの dirt-v1（参考）順位を1ページにまとめる。

  python scripts/dirt_weekend_page.py --rank <dirt_weekend.py の dirt_v1_順位.csv> --out page.html [--saved '取得の時刻']
順位は計算のまま並べる。点は勝つ確率ではない。
"""
from __future__ import annotations

import argparse
import html
from pathlib import Path

import pandas as pd

E = html.escape
WD = '月火水木金土日'


def build(rank, saved):
    t = pd.read_csv(rank, dtype={'レースID': str, '馬ID': str})
    days = sorted(t['日付'].unique())
    head = '・'.join(f"{pd.Timestamp(d).month}/{pd.Timestamp(d).day}（{WD[pd.Timestamp(d).weekday()]}）" for d in days)
    num = lambda x: '—' if pd.isna(x) else str(int(x))
    body, nav = [], []
    for day in days:
        g = t[t['日付'].eq(day)]
        dt = pd.Timestamp(day)
        body.append(f"<h2 id=d{dt:%m%d}>{dt.month}/{dt.day}（{WD[dt.weekday()]}）</h2>")
        nav.append(f"<a class=chip href=#d{dt:%m%d}>{dt.month}/{dt.day}</a>")
        for (venue, r), x in g.groupby(['競馬場', 'R'], sort=True):
            x = x.sort_values('順位')
            i = x.iloc[0]
            rows = ''.join(f"<tr><td>{num(y['順位'])}</td><td>{num(y['馬番'])}</td><td class=n>{E(str(y['馬名']))}</td>"
                           f"<td class=pt><span style=\"--w:{y['dirt点']:.0f}%\"></span>{y['dirt点']:.0f}</td>"
                           f"<td>{num(y['ダート有効走数（直近5走中）'])}</td><td class=jk>{E(str(y['騎手']))}</td></tr>" for _, y in x.head(5).iterrows())
            body.append(f"<section><h3>{E(venue)}{int(r)}R {E(str(i['レース名']))} <span class=mut>ダ{int(i['距離'])}m・{E(str(i['クラス']))}・{len(x)}頭・{E(str(i.get('発走', '') or ''))}</span></h3>"
                        f"<table><tr><th>順位</th><th>馬番</th><th>馬名</th><th>点</th><th>ダ走</th><th>騎手</th></tr>{rows}</table></section>")
    return f"""<!doctype html><html lang=ja><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><meta name="claude:viewport-fit-sides" content="cover"><title>週末 JRA ダート 順位</title>
<style>:root{{--bg:#f6f8fa;--card:#fff;--fg:#17202a;--mut:#5b6875;--line:#dde3e8;--bar:#8a5a2b}}
@media (prefers-color-scheme:dark){{:root:not([data-theme=light]){{--bg:#121417;--card:#1b1e22;--fg:#e9edf1;--mut:#9aa6b2;--line:#2c3138;--bar:#d9a066}}}}
:root[data-theme=dark]{{--bg:#121417;--card:#1b1e22;--fg:#e9edf1;--mut:#9aa6b2;--line:#2c3138;--bar:#d9a066}}
html,body{{background:var(--bg);color:var(--fg)}}body{{font-family:-apple-system,sans-serif;margin:0 auto;max-width:760px;padding:16px max(16px,env(safe-area-inset-right,0px)) 32px max(16px,env(safe-area-inset-left,0px));line-height:1.6}}
h1{{font-size:20px;margin:4px 0}}h2{{font-size:18px;margin:22px 0 6px}}h3{{font-size:15px;margin:0 0 6px}}.mut{{color:var(--mut);font-size:12px;font-weight:400}}
.box,section{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin:10px 0;font-size:14px}}
table{{border-collapse:collapse;font-size:13px;width:100%}}th,td{{border-bottom:1px solid var(--line);padding:4px 3px;text-align:center}}th{{font-size:11px;color:var(--mut)}}td.n{{text-align:left;font-weight:600}}td.jk{{font-size:12px;color:var(--mut)}}
td.pt{{position:relative;min-width:40px}}td.pt span{{position:absolute;left:0;top:25%;height:50%;width:var(--w);background:var(--bar);opacity:.25;border-radius:3px}}
.chip{{display:inline-block;border:1px solid var(--line);border-radius:14px;padding:2px 10px;margin:2px;color:var(--fg);text-decoration:none;font-size:13px}}ul{{padding-left:20px;margin:4px 0}}</style></head><body>
<h1>{E(head)} JRA ダート 順位（参考）</h1>
<div class=mut>保存：{E(saved or '—')}。ラボの dirt-v1 の計算のまま、各レースの上位5頭を並べています（手で直していない）。新馬戦は戦績がないので出していません。</div>
<div class=box><ul><li><b>dirt-v1 は参考。</b>JRA ダート103レースで検証し、でたらめよりは上だが、近走人気だけとの差ははっきりせず、当日の人気には届かない。</li>
<li>点はレース内で一番高い馬を100、一番低い馬を0にしたもので、勝つ確率ではない。ダ走＝直近5走のうちダートの有効な走数（少ないほど根拠が薄い）。</li>
<li>馬番が「—」のレースは、枠順の確定後に入る。</li></ul></div>
<div>{''.join(nav)}</div>{''.join(body)}
<div class=box><span class=mut>調教・当日の馬場・馬体重・オッズは使っていません。馬券は、なくなっても困らない金額の範囲で。</span></div></body></html>"""


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--rank', required=True)
    ap.add_argument('--saved')
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    Path(a.out).write_text(build(a.rank, a.saved), encoding='utf-8')


if __name__ == '__main__':
    main()
