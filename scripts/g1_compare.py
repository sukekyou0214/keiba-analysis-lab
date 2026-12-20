"""年末G1などの比較表（表示だけ）。docs/accuracy/00 の 2026-12-20 追記どおり。

載せる馬：全馬共通・v5・sim-jc（総合）のどれかで上位 TOP 位以内（規則で決める。AI は馬を選ばない）。
項目は近5走の馬柱（horses/horse_*.csv）だけから数える事実の集計で、点数にしない。順位は記録のまま。
使い方:
  python -I scripts/g1_compare.py --records DIR --race-id ID --entries entries/ID.csv --horses horses/ \
      --sim sim-jc.csv --title 有馬記念 [--note 文] --out page.html [--csv 表.csv]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from g1_page import STYLE, esc, num, ranking  # noqa: E402

TOP = 6


def col(t, name):
    """馬柱の列名は「着 順」のように空白を含むことがある。"""
    for c in t.columns:
        if c.replace(' ', '') == name:
            return t[c]
    return pd.Series([pd.NA] * len(t), index=t.index)


def runs_of(path):
    t = pd.read_csv(path, dtype=str)
    out = pd.DataFrame({
        '日付': pd.to_datetime(col(t, '日付'), errors='coerce', format='%Y/%m/%d'),
        '開催': col(t, '開催'), 'レース名': col(t, 'レース名'),
        '頭数': pd.to_numeric(col(t, '頭数'), errors='coerce'),
        '着順': pd.to_numeric(col(t, '着順'), errors='coerce'),
        '距離表記': col(t, '距離').fillna(''), '着差': pd.to_numeric(col(t, '着差'), errors='coerce'),
        '通過': col(t, '通過').fillna(''), '格': col(t, 'レース格').fillna(''),
    })
    out['面'] = out['距離表記'].str.extract(r'^(芝|ダ)', expand=False)
    out['距離'] = pd.to_numeric(out['距離表記'].str.extract(r'(\d{3,4})', expand=False), errors='coerce')
    first = out['通過'].str.extract(r'^(\d+)', expand=False)
    out['位置'] = pd.to_numeric(first, errors='coerce') / out['頭数']
    return out.sort_values('日付', ascending=False).head(5)


def features(runs, venue, surface, distance, race_date):
    """近5走から表の項目を数える（事実の集計だけ）。"""
    if runs.empty:
        return {'G1最高': '—', '重賞3着内': '—', '距離': '—', 'コース': '—', '着差中央値': '—', '位置取り': '—', '前走': '戦績なし'}
    g1 = runs.loc[runs['格'].eq('G1'), '着順'].dropna()
    graded = runs.loc[runs['格'].isin(['G1', 'G2', 'G3'])]
    same = runs.loc[runs['面'].eq(surface)]
    near = same.loc[(same['距離'] - distance).abs() <= 200, '着順'].dropna()
    course = same.loc[same['開催'].fillna('').str.contains(venue), '着順'].dropna()
    margin = runs['着差'].dropna()
    pos = runs['位置'].dropna()
    last = runs.iloc[0]
    weeks = (race_date - last['日付']).days // 7 if pd.notna(last['日付']) else None
    if pos.empty:
        place = '—'
    else:
        m = pos.mean()
        place = f"{'前' if m <= 0.33 else '後' if m > 0.66 else '中'}（{m:.2f}）"
    name = re.sub(r'\s+', ' ', str(last['レース名'])).strip()
    return {
        'G1最高': f'{int(g1.min())}着（{len(g1)}戦）' if len(g1) else 'なし',
        '重賞3着内': f"{int((graded['着順'] <= 3).sum())}/{len(graded)}",
        '距離': f'{int(near.min())}着（{len(near)}戦）' if len(near) else '経験なし',
        'コース': f'{int((course <= 3).sum())}/{len(course)}',
        '着差中央値': f'{margin.median():+.1f}' if len(margin) else '—',
        '位置取り': place,
        '前走': f"{weeks}週・{name} {'' if pd.isna(last['着順']) else int(last['着順'])}着" if weeks is not None else name,
    }


def build(records, rid, entries_csv, horses, sim_csv, title, note=''):
    info_path = Path(entries_csv).with_suffix('.json')
    info = json.loads(info_path.read_text(encoding='utf-8')) if info_path.exists() else {}
    venue, surface = info.get('競馬場', ''), str(info.get('コース', '芝'))[:1]
    distance = int(info.get('距離', 0) or 0)
    race_date = pd.Timestamp(info.get('開催日'))
    ent = pd.read_csv(entries_csv, dtype=str)
    ent = ent.loc[ent['状態'].eq('出走予定')]
    ranks = {}
    for key, prefix in [('共通', 'common-M@'), ('v5', 'shadow-v5-')]:
        r = ranking(records, prefix, rid)
        ranks[key] = dict(zip(r.get('馬名', []), r['順位']))
    if sim_csv and Path(sim_csv).exists():
        s = pd.read_csv(sim_csv)
        if '仮定' in s:
            s = s.loc[s['仮定'].astype(str).str.startswith('総合')]
        s = s.sort_values('平均順位').reset_index(drop=True)
        ranks['sim'] = {n: i + 1 for i, n in enumerate(s['馬名'])}
    rows = []
    for e in ent.itertuples(index=False):
        rk = {k: ranks.get(k, {}).get(e.馬名) for k in ('共通', 'v5', 'sim')}
        f = Path(horses) / f'horse_{e.馬ID}.csv'
        runs = runs_of(f) if f.exists() else pd.DataFrame(columns=['日付'])
        rows.append({'馬番': e.馬番, '馬名': e.馬名, '性齢': e.性齢, '斤量': e.斤量, '騎手': e.騎手,
                     **{f'{k}順位': v for k, v in rk.items()},
                     '比較に載せる': any(pd.notna(v) and v <= TOP for v in rk.values()),
                     **features(runs, venue, surface, distance, race_date)})
    df = pd.DataFrame(rows)
    df['_k'] = pd.to_numeric(df['共通順位'], errors='coerce').fillna(99)
    df = df.sort_values('_k').drop(columns='_k')
    return df, dict(venue=venue, surface=surface, distance=distance, date=info.get('開催日', ''))


def rank_txt(v):
    v = pd.to_numeric(v, errors='coerce')
    return '—' if pd.isna(v) else str(int(v))


def page(df, meta, title, note=''):
    top, rest = df.loc[df['比較に載せる']], df.loc[~df['比較に載せる']]
    def name(r):
        return '<td class="n">' + (f"{num(r.馬番)} " if num(r.馬番) != '—' else '') + esc(r.馬名) + '</td>'

    def table(head, cells):
        rows = ''.join('<tr>' + name(r) + ''.join(f'<td>{esc(x)}</td>' for x in cells(r)) + '</tr>'
                       for r in top.itertuples(index=False))
        return f'<div class="box scroll"><table><tr><th>馬</th>{"".join(f"<th>{h}</th>" for h in head)}</tr>{rows}</table></div>'

    t1 = table(['共通', 'v5', 'sim', 'G1最高', '重賞3着内'],
               lambda r: [rank_txt(r.共通順位), rank_txt(r.v5順位), rank_txt(r.sim順位), r.G1最高, r.重賞3着内])
    t2 = table([f"{meta['distance']}±200m", meta['venue'], '着差中央値', '位置取り'],
               lambda r: [r.距離, r.コース, r.着差中央値, r.位置取り])
    rows3 = ''.join('<tr>' + name(r) + f'<td class="l">{esc(r.性齢)}・{esc(r.斤量)}・{esc(r.騎手)}</td><td class="l">{esc(r.前走)}</td></tr>'
                    for r in top.itertuples(index=False))
    t3 = f'<div class="box scroll"><table><tr><th>馬</th><th>性齢・斤量・騎手</th><th>前走</th></tr>{rows3}</table></div>'
    others = '、'.join(esc(n) for n in rest['馬名'])
    return f"""<!doctype html><html lang=ja><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{esc(title)} 比較表</title><style>{STYLE}</style></head><body>
<h1>{esc(title)}　比較表</h1>
<p class=mut>{esc(meta['date'])} {esc(meta['venue'])} {esc(meta['surface'])}{meta['distance']}m ・ 出走予定 {len(df)}頭 ・ 戦績は馬柱の近5走（db.netkeiba が 403 のため）</p>
{f'<div class="box caution">{esc(note)}</div>' if note else ''}
<div class="box key"><b>この表の決まり</b><ul>
<li>載せた馬：全馬共通・v5・sim-jc（総合）のどれかで上位{TOP}位以内の {len(top)}頭（規則で決めた。並びは全馬共通の順位順）。</li>
<li>項目は近5走から数えた事実だけ。点数にしておらず、順位も変えていない。どの項目も検証していないので、当たる根拠ではない。</li></ul></div>
<h2>1. ラボの順位と格</h2>{t1}
<h2>2. 距離・コース・内容</h2>{t2}
<h2>3. 前走と条件</h2>{t3}
<div class=box><b>表の見方</b><ul>
<li>共通・v5・sim：ラボの順位（主予測は全馬共通。v5 は影、sim は模擬レースの平均順位の順）。</li>
<li>G1最高：近5走の G1 の最高着順（戦数）。重賞3着内：G1〜G3 の3着内/出走。</li>
<li>{meta['distance']}±200m：同じ{esc(meta['surface'])}で距離±200m の最高着順（戦数）。{esc(meta['venue'])}：同じ競馬場・{esc(meta['surface'])}の3着内/出走。</li>
<li>着差中央値：近5走の勝ち馬との差（秒）の中央値。マイナスは勝ったときの2着との差。</li>
<li>位置取り：最初の通過順÷頭数の平均。0.33以下＝前、0.66超＝後。</li></ul></div>
<div class=box><b>表に載せなかった馬</b>（どの順位でも{TOP}位より下）：{others or 'なし'}</div>
</body></html>"""


def main(argv=None):
    ap = argparse.ArgumentParser()
    for a in ('--records', '--race-id', '--entries', '--horses', '--title', '--out'):
        ap.add_argument(a, required=True)
    ap.add_argument('--sim')
    ap.add_argument('--note', default='')
    ap.add_argument('--csv')
    a = ap.parse_args(argv)
    df, meta = build(a.records, a.race_id, a.entries, a.horses, a.sim, a.title)
    Path(a.out).write_text(page(df, meta, a.title, a.note), encoding='utf-8')
    if a.csv:
        df.to_csv(a.csv, index=False, encoding='utf-8-sig')
    print(df[['馬名', '共通順位', 'v5順位', 'sim順位', '比較に載せる', 'G1最高', '距離', 'コース', '着差中央値', '位置取り']].to_string())


if __name__ == '__main__':
    main()
