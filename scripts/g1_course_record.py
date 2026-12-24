"""出走予定馬の 中山・距離別の成績（1着-2着-3着-着外）。

主な出典は JRA 公式の競走馬情報ページ（全戦績。海外・地方の出走も載る）。--jra に保存した HTML を渡す。
JRA にページがない馬（外国馬など）だけ、取得済みの馬柱をつなげた範囲で数え、その旨を表に出す。
以下は馬柱の扱い：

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


def parse_jra(path):
    """JRA 競走馬情報ページ（Shift_JIS）から 馬名・全戦績・通算（1着,2着,3着,4着以下,出走回数）を読む。"""
    from bs4 import BeautifulSoup
    raw = Path(path).read_bytes()
    s = BeautifulSoup(raw.decode('shift_jis', 'ignore'), 'html.parser')
    tabs = [t for t in s.select('table') if t.select('tr')]
    head = lambda t: t.select('tr')[0].get_text(' ', strip=True)  # noqa: E731
    car = [t for t in tabs if head(t).startswith('年月日')]
    if not car:
        return None
    rows = [[c.get_text(' ', strip=True) for c in r.select('th,td')] for r in car[0].select('tr')]
    df = pd.DataFrame(rows[1:], columns=rows[0])
    tot = [t for t in tabs if head(t).startswith('1着 2着')]
    total = [int(c.get_text(strip=True) or 0) for c in tot[0].select('tr')[1].select('td,th')[:5]] if tot else None
    name = s.select_one('span.inner > span.txt')
    date = pd.to_datetime(df['年月日'], format='%Y年%m月%d日', errors='coerce').dt.strftime('%Y/%m/%d')
    runs = pd.DataFrame({'日付': date, '競馬場': df['場'], 'レース名': df['レース名'], '距離表記': df['距離'], '着順': df['着順'], 'レースID': pd.NA})
    import re
    m = re.match(r'(?:競走馬情報)?([^A-Za-z（(]+)', name.get_text(strip=True)) if name else None
    return {'馬名': m.group(1).strip() if m else None, 'runs': runs, 'total': total}


def check_total(runs, total):
    """全戦績の行から数えた 1-2-3-着外 と出走回数が JRA の通算と合うか。"""
    a, b, c, o = map(int, line(runs).split('-'))
    return total is not None and [a, b, c, o, a + b + c + o] == list(total)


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
        '拾えた走': len(runs), '通算': line(runs), '期間': f"{first.iloc[-1]}〜{first.iloc[0]}" if len(first) else '—',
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
    ap.add_argument('--jra', nargs='*', default=[], help='JRA 競走馬情報ページの HTML（全戦績）')
    ap.add_argument('--title', default='有馬記念')
    ap.add_argument('--note', default='')
    ap.add_argument('--out', required=True)
    ap.add_argument('--csv')
    a = ap.parse_args(argv)
    ent = pd.read_csv(a.entries, dtype=str)
    if '状態' in ent:
        ent = ent.loc[ent['状態'].eq('出走予定')]
    runs = collect(ent['馬ID'], a.horses)
    jra = {}
    for f in a.jra:
        j = parse_jra(f)
        if j and j['馬名']:
            jra[j['馬名']] = j
    rows = []
    for e in ent.to_dict('records'):
        j = jra.get(e['馬名'])
        if j:
            src = 'JRA全戦績' + ('' if check_total(j['runs'], j['total']) else '（通算と不一致）')
            rows.append({'馬番': e.get('馬番'), '馬名': e['馬名'], '出典': src, **table(j['runs'])})
        else:
            rows.append({'馬番': e.get('馬番'), '馬名': e['馬名'], '出典': '馬柱のみ（全戦績なし）', **table(runs[e['馬ID']])})
    df = pd.DataFrame(rows)
    num = pd.to_numeric(df['馬番'], errors='coerce')
    df = df.assign(_n=num).sort_values('_n', na_position='last').drop(columns='_n')
    if a.csv:
        df.to_csv(a.csv, index=False, encoding='utf-8-sig')
    esc = lambda x: html.escape('' if pd.isna(x) else str(x))  # noqa: E731

    def name(r):
        n = pd.to_numeric(r['馬番'], errors='coerce')
        full = str(r['出典']).startswith('JRA全戦績') and '不一致' not in str(r['出典'])
        sub = f"全{sum(map(int, str(r['通算']).split('-')))}戦・{esc(str(r['期間']).split('〜')[0])}〜" if full else f"<b style='color:var(--warn)'>近走{r['拾えた走']}走のみ</b>"
        return ('' if pd.isna(n) else f'{int(n)} ') + esc(r['馬名']) + f"<br><span class=mut>{sub}</span>"

    def tab(cols, heads=None):
        head = '<tr><th>馬</th>' + ''.join(f'<th>{esc(c)}</th>' for c in (heads or cols)) + '</tr>'
        body = ''.join('<tr><td class=n>' + name(r) + '</td>' + ''.join(
            f"<td class={'z' if str(r[c]) == '0-0-0-0' else ''}>{esc(r[c])}</td>" for c in cols) + '</tr>' for r in df.to_dict('records'))
        return f'<div class="box scroll"><table>{head}{body}</table></div>'

    dirt = df['中山・ダート'].ne('0-0-0-0').any()
    part = df.loc[~df['出典'].eq('JRA全戦績'), '馬名'].tolist()
    warn = (f"<br><b style='color:var(--warn)'>{esc('、'.join(part))} は JRA に全戦績がないため、取得済みの近走だけで数えています（全戦績ではありません）。</b>") if part else ''
    df['期間'] = df['期間'].astype(str).str.replace(r'/\d\d(?=〜|$)', '', regex=True)
    page = f"""<!doctype html><html lang=ja><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{esc(a.title)} 中山・距離別成績</title><style>{STYLE}</style></head><body>
<h1>{esc(a.title)}　中山・距離別成績</h1><p class=mut>{esc(a.note)}</p>
<div class=box>出典：JRA 公式「競走馬情報」の全戦績（海外・地方の出走を含む）。馬ごとに、行から数えた成績が JRA の通算成績と一致することを確かめています。
表記は 1着-2着-3着-着外（取消・除外は数えず、競走中止は着外）。{warn}</div>
<h2>通算</h2>{tab(['通算'], ['通算（1着-2着-3着-着外）'])}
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
