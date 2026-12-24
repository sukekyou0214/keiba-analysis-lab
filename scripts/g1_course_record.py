"""出走予定馬の 中山・距離別の成績（1着-2着-3着-着外）。取得済みの馬柱をつなげた範囲だけで数える。

netkeiba の馬ページ（全戦績）が取れないため、これまでに共通ゲートで取った馬柱（各回の近5走）を
レースID（海外は日付＋レース名）で重複なくつなげる。全戦績ではないので、拾えた走数と期間を必ず並べる。
使い方: python -I scripts/g1_course_record.py --entries entries/ID.csv --horses DIR [DIR ...] --title 有馬記念 --out 出力.html [--csv 表.csv]
"""
from __future__ import annotations

import argparse
import html
from pathlib import Path

import pandas as pd

STYLE = """:root{--bg:#f6f7f9;--card:#fff;--fg:#141a21;--mut:#5d6874;--line:#dfe3e8;--acc:#0a6c88;--warn:#b42318;--warnb:#fdecea}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#111417;--card:#1a1e22;--fg:#e8ecf0;--mut:#9aa5b1;--line:#2c3137;--acc:#6cc6e0;--warn:#ff8a80;--warnb:#3a1d1b}}
:root[data-theme=dark]{--bg:#111417;--card:#1a1e22;--fg:#e8ecf0;--mut:#9aa5b1;--line:#2c3137;--acc:#6cc6e0;--warn:#ff8a80;--warnb:#3a1d1b}
html,body{background:var(--bg);color:var(--fg)}body{font-family:-apple-system,"Hiragino Sans",sans-serif;margin:0 auto;max-width:820px;padding:12px 16px 32px;line-height:1.6;font-size:15px}
h1{font-size:21px;margin:6px 0}h2{font-size:18px;margin:20px 0 6px}.mut{color:var(--mut);font-size:13px}
.box{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin:10px 0}.warn{border:2px solid var(--warn);background:var(--warnb)}
.scroll{overflow-x:auto}table{border-collapse:collapse;font-size:14px;width:100%}th,td{border-bottom:1px solid var(--line);padding:6px 5px;text-align:center;white-space:nowrap}
th{color:var(--mut);font-size:12px}td{font-size:16px}td.n{text-align:left;font-weight:700;font-size:15px;white-space:nowrap;line-height:1.3}td.z{color:var(--mut)}"""


def col(t, name):
    for c in t.columns:
        if c.replace(' ', '') == name:
            return t[c]
    return pd.Series([pd.NA] * len(t), index=t.index)


def collect(horse_ids, dirs):
    """馬ID ごとに、各フォルダの horse_<ID>.csv をつなげて重複を除く。"""
    out = {}
    for hid in horse_ids:
        frames = []
        for d in dirs:
            f = Path(d) / f'horse_{hid}.csv'
            if f.exists():
                t = pd.read_csv(f, dtype=str)
                frames.append(pd.DataFrame({'日付': col(t, '日付'), '競馬場': col(t, '開催'), 'レース名': col(t, 'レース名'),
                                            '距離表記': col(t, '距離'), '着順': col(t, '着順'), 'レースID': col(t, 'レースID')}))
        if not frames:
            out[hid] = pd.DataFrame(columns=['日付', '競馬場', 'レース名', '距離表記', '着順', 'レースID'])
            continue
        r = pd.concat(frames, ignore_index=True)
        key = r['レースID'].where(r['レースID'].fillna('').str.fullmatch(r'\d{12}'), r['日付'].astype(str) + r['レース名'].astype(str))
        r = r.assign(_k=key).drop_duplicates('_k').drop(columns='_k')
        r['_d'] = pd.to_datetime(r['日付'], errors='coerce', format='%Y/%m/%d')
        out[hid] = r.sort_values('_d', ascending=False).drop(columns='_d').reset_index(drop=True)
    return out


def line(r):
    """1着-2着-3着-着外。取消・除外（着順が数字でない走）は数えない。中止は着外に入れる。"""
    f = pd.to_numeric(r['着順'], errors='coerce')
    stop = r['着順'].astype(str).str.contains('中')
    a, b, c = int((f == 1).sum()), int((f == 2).sum()), int((f == 3).sum())
    other = int((f > 3).sum()) + int((f.isna() & stop).sum())
    return f'{a}-{b}-{c}-{other}'


def table(runs):
    d = runs['距離表記'].astype(str)
    turf = d.str.startswith('芝')
    dist = pd.to_numeric(d.str.extract(r'(\d{3,4})', expand=False), errors='coerce')
    nak = runs['競馬場'].eq('中山')
    first = runs['日付'].dropna()
    return {
        '拾えた走': len(runs), '期間': f"{first.iloc[-1]}〜{first.iloc[0]}" if len(first) else '—',
        '中山・芝': line(runs.loc[nak & turf]), '中山・ダート': line(runs.loc[nak & d.str.startswith('ダ')]),
        '芝2000〜2200m 全場': line(runs.loc[turf & dist.between(2000, 2200)]),
        '芝2000〜2200m 中山以外': line(runs.loc[turf & dist.between(2000, 2200) & ~nak]),
        '芝2300〜2600m 全場': line(runs.loc[turf & dist.between(2300, 2600)]),
        '芝2300〜2600m 中山以外': line(runs.loc[turf & dist.between(2300, 2600) & ~nak]),
        '芝2700m以上 全場': line(runs.loc[turf & dist.ge(2700)]),
        '中山芝2500m': line(runs.loc[nak & d.eq('芝2500')]),
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--entries', required=True)
    ap.add_argument('--horses', nargs='+', required=True)
    ap.add_argument('--title', default='有馬記念')
    ap.add_argument('--note', default='')
    ap.add_argument('--out', required=True)
    ap.add_argument('--csv')
    a = ap.parse_args(argv)
    ent = pd.read_csv(a.entries, dtype=str)
    if '状態' in ent:
        ent = ent.loc[ent['状態'].eq('出走予定')]
    runs = collect(ent['馬ID'], a.horses)
    rows = [{'馬番': e.get('馬番'), '馬名': e['馬名'], **table(runs[e['馬ID']])} for e in ent.to_dict('records')]
    df = pd.DataFrame(rows)
    num = pd.to_numeric(df['馬番'], errors='coerce')
    df = df.assign(_n=num).sort_values('_n', na_position='last').drop(columns='_n')
    if a.csv:
        df.to_csv(a.csv, index=False, encoding='utf-8-sig')
    esc = lambda x: html.escape('' if pd.isna(x) else str(x))  # noqa: E731

    def name(r):
        n = pd.to_numeric(r['馬番'], errors='coerce')
        span = str(r['期間']).split('〜')[0][:7]
        return ('' if pd.isna(n) else f'{int(n)} ') + esc(r['馬名']) + f"<br><span class=mut>{r['拾えた走']}走・{esc(span)}〜</span>"

    def tab(cols, heads=None):
        head = '<tr><th>馬</th>' + ''.join(f'<th>{esc(c)}</th>' for c in (heads or cols)) + '</tr>'
        body = ''.join('<tr><td class=n>' + name(r) + '</td>' + ''.join(
            f"<td class={'z' if str(r[c]) == '0-0-0-0' else ''}>{esc(r[c])}</td>" for c in cols) + '</tr>' for r in df.to_dict('records'))
        return f'<div class="box scroll"><table>{head}{body}</table></div>'

    dirt = df['中山・ダート'].ne('0-0-0-0').any()
    page = f"""<!doctype html><html lang=ja><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{esc(a.title)} 中山・距離別成績</title><style>{STYLE}</style></head><body>
<h1>{esc(a.title)}　中山・距離別成績</h1><p class=mut>{esc(a.note)}</p>
<div class="box warn"><b>全戦績ではありません</b>。netkeiba の馬ページが取れないため、これまでに取った出走表の馬柱（各回の近5走）をつなげた範囲だけで数えています。
馬ごとに「拾えた走」と期間を見てください。抜けている走があるかもしれません。表記は 1着-2着-3着-着外（取消・除外は数えず、中止は着外）。</div>
<h2>中山</h2>{tab(['中山・芝', '中山芝2500m'] + (['中山・ダート'] if dirt else []), ['中山 芝', '中山 芝2500m'] + (['中山 ダート'] if dirt else []))}
<h2>芝2000〜2200m</h2>{tab(['芝2000〜2200m 全場', '芝2000〜2200m 中山以外'], ['全場', '中山以外'])}
<h2>芝2300〜2600m（有馬記念の距離の前後）</h2>{tab(['芝2300〜2600m 全場', '芝2300〜2600m 中山以外'], ['全場', '中山以外'])}
<h2>芝2700m以上</h2>{tab(['芝2700m以上 全場'], ['全場'])}
<p class=mut>海外のレースも距離どおりに数えています（中山以外に入る）。数が少ないので、成績の差を適性と言い切ることはできません。</p>
</body></html>"""
    Path(a.out).write_text(page, encoding='utf-8')
    print(df.to_string(index=False))


if __name__ == '__main__':
    main()
