"""地方（nar_local の出力）を、中央（jra_combined_page.py）と同じカード形式の1ページにする。

  python scripts/nar_card_page.py --run <nar_local の出力フォルダ>:<競馬場>:<YYYY-MM-DD> [--run ...] --out page.html [--saved '取得の時刻']
--run は複数渡せる（同じ日の2場、2日分など）。区分・順位は nar_local の出力のまま（手で直さない）。
点はレース内の相対点（0〜100）で、確率ではない。過去の的中は models/nar_tiers.json から書く。
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from nar_local_html import REF_LABEL, REF_NOTE, tier_note  # noqa: E402

E = lambda s: html.escape(str(s))  # noqa: E731
WD = '月火水木金土日'
TL = {'A': 'A 当たりやすい（各日上位3）', 'B': 'B 中（各日4〜6番目）', 'C': 'C 低め（各日7番目以下）'}
RACE = re.compile(r'^(\d+)R\s+(.*?)\s+(\d{1,2}:\d\d)\s+(\S+m)\s+(\d+)頭$')


def parse_race(s):
    m = RACE.match(str(s).strip())
    if not m:
        return {'R': '', '名': str(s), '発走': '', 'コース': '', '頭数': ''}
    return {'R': int(m.group(1)), '名': m.group(2), '発走': m.group(3), 'コース': m.group(4), '頭数': int(m.group(5))}


def top_list(g, col='順位', pt='地方点', n=5):
    g = g.dropna(subset=[col]).sort_values(col).head(n)
    if g.empty:
        return '<p class=mut>順位なし</p>'
    li = []
    for _, y in g.iterrows():
        num = '—' if pd.isna(y.get('馬番')) else str(y['馬番']).split('.')[0]
        p = f" <span class=mut>{float(y[pt]):.0f}点</span>" if pt in y and pd.notna(y.get(pt)) else ''
        li.append(f"<li><b>{num}</b> {E(y['馬名'])}{p}</li>")
    return '<ol>' + ''.join(li) + '</ol>'


def build(runs, saved, tiers):
    summary, body, notes, heads, methods = [], [], [], [], []
    cnt = {'A': 0, 'B': 0, 'C': 0}
    for out, venue, date in runs:
        out = Path(out)
        ranks = pd.read_csv(out / f'地方参考順位_{date}.csv', dtype={'レースID': str})
        tier = pd.read_csv(out / f'信頼度区分_{date}.csv', dtype={'レースID': str})
        log = json.loads((out / 'run_log.json').read_text(encoding='utf-8'))
        method = str(ranks['方式'].iloc[0]) if '方式' in ranks and len(ranks) else log.get('使う方式', 'nar-local-v1')
        methods.append(method)
        refs = [c[:-2] for c in ranks.columns if c.endswith('順位') and c != '順位']
        dt = pd.Timestamp(date)
        label = f"{dt.month}/{dt.day}（{WD[dt.weekday()]}）{venue}"
        heads.append(label)
        tier = tier.assign(**{k: tier['レース'].map(lambda s, k=k: parse_race(s)[k]) for k in ('R', '名', 'コース')})
        for t in tier['信頼度']:
            cnt[t] = cnt.get(t, 0) + 1
        chips = ''.join(f"<a class='chip t{x['信頼度']}' href='#r{x['レースID']}'>{x['信頼度']} {E(venue)}{x['R']}R</a>"
                        for _, x in tier.sort_values('ボックス向き順').iterrows())
        summary.append(f"<div class=day><b>{E(label)}</b> 当たりやすい順：<div class=chips>{chips}</div></div>")
        auc = log.get('AUC', {})
        d = log.get(f"AUC差（{log.get('使う方式', 'nar-local-v1')[-2:]}−近走人気）", log.get('AUC差（v1−近走人気）', {}))
        notes.append(f"<div class=box><b>{E(venue)}：使った方式と区分</b><br>"
                     f"主予測：{E(method)}（{E(log.get('判定', ''))}）。"
                     + (f"地方の走で3着以内を当てる力（AUC）は {auc.get(method, float('nan')):.3f}、近走人気だけとの差 {d.get('差', float('nan')):+.3f}（95%区間 {d.get('下限', float('nan')):+.3f}〜{d.get('上限', float('nan')):+.3f}）。" if d and method in auc else '')
                     + f"<br>{E(tier_note(venue, tiers))}"
                     + ''.join(f"<br><span class=mut>{E(REF_NOTE[n][0])}：{E(REF_NOTE[n][1])}</span>" for n in refs if n in REF_NOTE)
                     + "</div>")
        body.append(f"<h2 id=d{dt:%m%d}{E(venue)}>{E(label)} {len(tier)}レース</h2>")
        for _, r in tier.sort_values('発走').iterrows():
            rid, t = r['レースID'], r['信頼度']
            g = ranks[ranks['レースID'].eq(rid)]
            info = parse_race(r['レース'])
            g5 = g.dropna(subset=['順位']).sort_values('順位').head(5)
            few = int((pd.to_numeric(g5.get('地方走数'), errors='coerce') < 2).sum()) if '地方走数' in g5 else 0
            down = ' <span class=mut>（地方の戦績2走未満が2頭以上で1段下げ）</span>' if int(r.get('戦績少', 0) or 0) >= 2 else ''
            if refs:
                n = refs[0]
                right = (f"<div><div class=lab>{E(REF_NOTE.get(n, (REF_LABEL.get(n, n),))[0])} 上位5頭</div>"
                         + top_list(g, f'{n}順位', f'{n}点') + "</div>")
            else:
                right = (f"<div><div class=lab>根拠</div><p class=mut>上位5頭のうち地方の戦績が2走未満：{few}頭"
                         f"<br>上位5頭と6位以下の点差：{float(r['点差']):.0f}</p></div>")
            body.append(f"<section id=r{rid}><div class=hd><span class='tag t{t}'>{TL.get(t, t)}</span>{down}</div>"
                        f"<h3>{E(venue)}{info['R']}R {E(info['名'])} <span class=mut>{E(r['発走'])}・{E(info['コース'])}・{int(r['頭数'])}頭</span></h3>"
                        f"<div class=cols><div><div class=lab>主予測（{E(method)}）上位5頭</div>{top_list(g)}</div>{right}</div></section>")
    heading = '・'.join(heads)
    return f"""<!doctype html><html lang=ja><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><meta name="claude:viewport-fit-sides" content="cover"><title>地方 予想</title>
<style>:root{{--bg:#f6f8fa;--card:#fff;--fg:#17202a;--mut:#5b6875;--line:#dde3e8;--A:#13794a;--Ab:#e3f5ea;--B:#9a6200;--Bb:#fdf1dc;--C:#6b7480;--Cb:#eef0f2}}
@media (prefers-color-scheme:dark){{:root:not([data-theme=light]){{--bg:#121417;--card:#1b1e22;--fg:#e9edf1;--mut:#9aa6b2;--line:#2c3138;--A:#5fd08a;--Ab:#173323;--B:#f0b44c;--Bb:#3a2c12;--C:#a3acb6;--Cb:#262a30}}}}
:root[data-theme=dark]{{--bg:#121417;--card:#1b1e22;--fg:#e9edf1;--mut:#9aa6b2;--line:#2c3138;--A:#5fd08a;--Ab:#173323;--B:#f0b44c;--Bb:#3a2c12;--C:#a3acb6;--Cb:#262a30}}
html,body{{background:var(--bg);color:var(--fg)}}body{{font-family:-apple-system,sans-serif;margin:0;padding:16px max(16px,env(safe-area-inset-right,0px)) 16px max(16px,env(safe-area-inset-left,0px));line-height:1.5;max-width:820px;margin:auto}}
h1{{font-size:20px;margin:4px 0}}h2{{font-size:18px;margin:22px 0 6px;padding-top:6px;border-top:2px solid var(--line)}}h3{{font-size:15px;margin:4px 0 6px}}.mut{{color:var(--mut);font-size:12px;font-weight:400}}
.box,section{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin:10px 0;font-size:14px}}
.tag,.chip{{display:inline-block;font-size:12px;font-weight:700;border-radius:6px;padding:1px 7px}}.chip{{margin:3px 4px 0 0;text-decoration:none}}
.tA{{color:var(--A);background:var(--Ab)}}.tB{{color:var(--B);background:var(--Bb)}}.tC{{color:var(--C);background:var(--Cb)}}
.cols{{display:grid;grid-template-columns:1fr 1fr;gap:10px}}@media (max-width:480px){{.cols{{grid-template-columns:1fr}}}}.lab{{font-size:12px;color:var(--mut)}}ol{{margin:2px 0;padding-left:20px}}li{{margin:1px 0}}.day{{margin:6px 0}}</style></head><body>
<h1>{E(heading)} 予想</h1>
<div class=mut>レース前に保存した記録（{E(saved or '—')}）をそのまま並べています。順位は手で直していません。</div>
<div class=box><b>当たりやすさ（信頼度）A・B・C の決め方</b><br>
各日・各競馬場で、出走頭数の少ない順（同じなら上位5頭と6位以下の点差が大きい順）に並べ、A＝上位3レース、B＝4〜6番目、C＝7番目以下。地方の戦績が2走未満の馬が2頭以上いるレースは1段下げる。<br>
<span class=mut>過去の的中の割合は、このレースが当たる確率ではありません。回収率は判断に使っていません。区分の数：A {cnt.get('A', 0)}・B {cnt.get('B', 0)}・C {cnt.get('C', 0)}。</span></div>
{''.join(summary)}
{''.join(notes)}
<div class=box><span class=mut>点はレース内で一番高い馬を100、一番低い馬を0にしたもので、勝つ確率ではありません。当日の人気には届いていません（過去の検証）。馬場・オッズ・馬体重・当日の取消は入っていません。</span></div>
{''.join(body)}
</body></html>"""


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--run', action='append', required=True, help='出力フォルダ:競馬場:YYYY-MM-DD')
    ap.add_argument('--out', required=True)
    ap.add_argument('--saved')
    a = ap.parse_args(argv)
    runs = [tuple(x.rsplit(':', 2)) for x in a.run]
    tf = ROOT / 'models' / 'nar_tiers.json'
    tiers = json.loads(tf.read_text(encoding='utf-8')) if tf.exists() else {}
    Path(a.out).write_text(build(runs, a.saved, tiers), encoding='utf-8')
    print(a.out)


if __name__ == '__main__':
    main()
