"""年末G1などの比較表（表示だけ）。docs/accuracy/00 の 2026-12-20 追記どおり。

載せる馬：渡した順位（芝は全馬共通・v5・sim-jc の総合、ダート・地方は --rank で渡す dirt-v1・sim-dirt など）のどれかで
上位 TOP 位以内（規則で決める。AI は馬を選ばない）。
項目は近5走の馬柱（horses/horse_*.csv）だけから数える事実の集計で、点数にしない。順位は記録のまま。
使い方:
  python -I scripts/g1_compare.py --records DIR --race-id ID --entries entries/ID.csv --horses horses/ \
      --sim sim-jc.csv --title 有馬記念 [--note 文] --out page.html [--csv 表.csv]
  ダート・地方: --entries <work>/entries_ID.csv --info <work>/info_ID.json --horses <work>/horses --surface ダ \
      --rank nar_g1_race.csv dirt順位 dirt-v1 --rank nar_g1_race.csv 模擬順位 sim-dirt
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


def runs_of(path, before=None):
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
    if before is not None and pd.notna(before):
        out = out.loc[out['日付'].lt(before)]  # レース当日以降の走は使わない（過去のレースに当てはめるとき）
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


def turf_ranks(records, rid, sim_csv):
    """芝：全馬共通・v5（記録）と sim-jc（総合の平均順位の順）。{ラベル: {馬名: 順位}}"""
    ranks = {}
    if records:
        for key, prefix in [('共通', 'common-M@'), ('v5', 'shadow-v5-')]:
            r = ranking(records, prefix, rid)
            ranks[key] = dict(zip(r.get('馬名', []), r['順位']))
    if sim_csv and Path(sim_csv).exists():
        s = pd.read_csv(sim_csv)
        if '仮定' in s:
            s = s.loc[s['仮定'].astype(str).str.startswith('総合')]
        s = s.sort_values('平均順位').reset_index(drop=True)
        ranks['sim'] = {n: i + 1 for i, n in enumerate(s['馬名'])}
    return ranks


def csv_ranks(specs):
    """--rank CSV 列 ラベル（例：nar_g1_race.csv dirt順位 dirt-v1）。{ラベル: {馬名: 順位}}"""
    ranks = {}
    for path, column, label in specs or []:
        t = pd.read_csv(path)
        ranks[label] = dict(zip(t['馬名'], pd.to_numeric(t[column], errors='coerce')))
    return ranks


def jra_runs(horse_log, result_log=None):
    """JRA 公式の全戦績（scripts/jra_career.py）を馬名 → runs（runs_of と同じ列）にする。log は取得時の JSON。"""
    import jra_career
    base = Path(horse_log).parent.parent
    res = {}
    if result_log and Path(result_log).exists():
        rb = Path(result_log).parent.parent
        res = {k: str(rb / v['file']) for k, v in json.loads(Path(result_log).read_text(encoding='utf-8')).items() if v.get('status') == '200'}
    out = {}
    for h in json.loads(Path(horse_log).read_text(encoding='utf-8')):
        name, runs, total = jra_career.career(base / h['file'], res)
        if name and not runs.empty:
            out[name] = (runs, total)
    return out


def build(ranks, entries_csv, horses, info_path=None, venue=None, surface=None, jra=None):
    info_path = Path(info_path) if info_path else Path(entries_csv).with_suffix('.json')
    info = json.loads(info_path.read_text(encoding='utf-8')) if info_path.exists() else {}
    cond = str(info.get('条件欄2', '')).split()
    venue = venue or info.get('競馬場') or (cond[1] if len(cond) > 1 else '')
    surface = surface or str(info.get('コース') or '芝')[:1]
    distance = int(info.get('距離', 0) or 0)
    race_date = pd.Timestamp(info.get('開催日'))
    ent = pd.read_csv(entries_csv, dtype=str)
    if '状態' in ent:
        ent = ent.loc[ent['状態'].eq('出走予定')]
    labels = list(ranks)
    rows = []
    for e in ent.to_dict('records'):
        rk = {k: ranks[k].get(e['馬名']) for k in labels}
        f = Path(horses) / f"horse_{e['馬ID']}.csv"
        j = (jra or {}).get(e['馬名'])
        if j:
            full = j[0].loc[j[0]['日付'].lt(race_date)].sort_values('日付', ascending=False)
            runs = full.loc[~full['着順表記'].astype(str).isin(['取消', '除外'])]  # 出走していない走は数えない
            fin = runs['着順']
            src = f"全{len(runs)}戦（JRA）"
            extra = {'戦績': src, '通算': f"{int((fin == 1).sum())}-{int((fin == 2).sum())}-{int((fin == 3).sum())}-{int((fin > 3).sum() + runs['着順表記'].astype(str).str.contains('中').sum())}",
                     '上がり3位内': f"{int((runs['上がり順位'] <= 3).sum())}/{int(runs['上がり順位'].notna().sum())}"}
        else:
            runs = runs_of(f, before=race_date) if f.exists() else pd.DataFrame(columns=['日付'])
            extra = {'戦績': '近5走のみ', '通算': '—', '上がり3位内': '—'}
        rows.append({**extra, '馬番': e.get('馬番'), '馬名': e['馬名'], '性齢': e.get('性齢', ''), '斤量': e.get('斤量', ''),
                     '騎手': e.get('騎手', ''), **{f'{k}順位': v for k, v in rk.items()},
                     '比較に載せる': any(pd.notna(v) and v <= TOP for v in rk.values()),
                     **features(runs, venue, surface, distance, race_date)})
    df = pd.DataFrame(rows)
    df['_k'] = pd.to_numeric(df[f'{labels[0]}順位'], errors='coerce').fillna(99) if labels else 0
    df = df.sort_values('_k', kind='stable').drop(columns='_k')
    return df, dict(venue=venue, surface=surface, distance=distance, date=info.get('開催日', ''), labels=labels)


def rank_txt(v):
    v = pd.to_numeric(v, errors='coerce')
    return '—' if pd.isna(v) else str(int(v))


TURF_LEGEND = '共通・v5・sim：ラボの順位（主予測は全馬共通。v5 は影、sim は模擬レース sim-jc の平均順位の順）。'


def cond(r):
    """性齢・斤量・騎手のうち値のあるものだけを並べる（地方の出走表は性齢・斤量が空のことがある）。"""
    v = [str(r.get(k, '')) for k in ('性齢', '斤量', '騎手')]
    return '・'.join(x for x in v if x and x.lower() != 'nan')


def page(df, meta, title, note='', legend=TURF_LEGEND, past_items=None):
    top, rest = df.loc[df['比較に載せる']], df.loc[~df['比較に載せる']]
    labels = meta['labels']
    recs = top.to_dict('records')

    def name(r):
        return '<td class="n">' + (f"{num(r['馬番'])} " if num(r['馬番']) != '—' else '') + esc(r['馬名']) + '</td>'

    def table(head, cells):
        rows = ''.join('<tr>' + name(r) + ''.join(f'<td>{esc(x)}</td>' for x in cells(r)) + '</tr>' for r in recs)
        return f'<div class="box scroll"><table><tr><th>馬</th>{"".join(f"<th>{esc(h)}</th>" for h in head)}</tr>{rows}</table></div>'

    full = df['戦績'].astype(str).str.contains('JRA').any()
    tot = ['通算'] if full else []  # 近5走だけでは通算を数えられないので列を出さない
    t1 = table([*labels, *tot, 'G1最高', '重賞3着内'],
               lambda r: [*(rank_txt(r[f'{k}順位']) for k in labels), *(r[k] for k in tot), r['G1最高'], r['重賞3着内']])
    if full:
        t2 = (table([f"{meta['distance']}±200m", meta['venue']], lambda r: [r['距離'], r['コース']])
              + table(['着差中央値', '位置取り', '上がり3位内'], lambda r: [r['着差中央値'], r['位置取り'], r['上がり3位内']]))
    else:
        t2 = table([f"{meta['distance']}±200m", meta['venue'], '着差中央値', '位置取り'],
                   lambda r: [r['距離'], r['コース'], r['着差中央値'], r['位置取り']])
    rows3 = ''.join('<tr>' + name(r) + f"<td class=\"l\">{esc(cond(r))}<br><span class=mut>{esc(r['戦績'])}</span></td><td class=\"l\">{esc(r['前走'])}</td></tr>"
                    for r in recs)
    t3 = f'<div class="box scroll"><table><tr><th>馬</th><th>性齢・斤量・騎手</th><th>前走</th></tr>{rows3}</table></div>'
    others = '、'.join(esc(n) for n in rest['馬名'])
    who = '・'.join(labels)
    surf = '芝' if meta['surface'] == '芝' else 'ダート'
    caution = f'<div class="box caution">{esc(note)}</div>' if note else ''
    past = ''
    if past_items and Path(past_items).exists():
        pi = pd.read_csv(past_items)
        prow = ''.join(f"<tr><td class=n>{esc(r['項目'])}</td><td>{r['1〜3着の馬']:.0f}%</td><td>{r['全出走馬']:.0f}%</td></tr>" for r in pi.to_dict('records'))
        past = (f'<h2>参考：過去10年の{esc(title)}で</h2><div class="box scroll"><table><tr><th>項目</th><th>1〜3着の馬</th><th>全出走馬</th></tr>{prow}</table>'
                '<div class=mut>各年のレース前の近5走で数えた割合（docs/accuracy/29）。1年1レースで各30頭しかなく、項目は人気とも重なる。'
                '順位や点数には使っていない。当たる確率ではない。</div></div>')
    return f"""<!doctype html><html lang=ja><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{esc(title)} 比較表</title><style>{STYLE}</style></head><body>
<h1>{esc(title)}　比較表</h1>
<p class=mut>{esc(meta['date'])} {esc(meta['venue'])} {esc(meta['surface'])}{meta['distance']}m ・ 出走予定 {len(df)}頭 ・ {'表の項目は JRA 公式の全戦績（競走馬情報・レース結果）から数えた' if full else '戦績は馬柱の近5走（db.netkeiba が 403 のため）'}</p>
{caution}
<div class="box key"><b>この表の決まり</b><ul>
<li>載せた馬：{esc(who)} のどれかで上位{TOP}位以内の {len(top)}頭（規則で決めた。並びは {esc(labels[0])} の順位順）。</li>
<li>項目は{'全戦績' if full else '近5走'}から数えた事実だけ（ラボの順位そのものは近5走で計算したまま）。点数にしておらず、順位も変えていない。どの項目も検証していないので、当たる根拠ではない。</li></ul></div>
<h2>1. ラボの順位と格</h2>{t1}
<h2>2. 距離・コース・内容</h2>{t2}
<h2>3. 前走と条件</h2>{t3}
<div class=box><b>表の見方</b><ul>
<li>{esc(legend)}</li>
{'<li>戦績：「全N戦（JRA）」は JRA 公式の全戦績、「近5走のみ」は JRA にページがない馬（外国馬など）。通算は 1着-2着-3着-着外（取消・除外は数えない）。</li>' if full else ''}
<li>G1最高：{'全戦績' if full else '近5走'}の G1（交流 JpnI を含む）の最高着順（戦数）。重賞3着内：G1〜G3 の3着内/出走。</li>
<li>{meta['distance']}±200m：同じ{surf}で距離±200m の最高着順（戦数）。{esc(meta['venue'])}：同じ競馬場・{surf}の3着内/出走。</li>
<li>着差中央値：{'全戦績' if full else '近5走'}の勝ち馬との差（秒）の中央値。マイナスは勝ったときの2着との差。</li>
<li>位置取り：最初の通過順÷頭数の平均。0.33以下＝前、0.66超＝後。{'上がり3位内：推定上りの順位（JRA の結果ページから算出した値）が3位以内だった走/上りがある走。' if full else ''}</li></ul></div>
{past}
<div class=box><b>表に載せなかった馬</b>（どの順位でも{TOP}位より下）：{others or 'なし'}</div>
</body></html>"""


def main(argv=None):
    ap = argparse.ArgumentParser()
    for a in ('--entries', '--horses', '--title', '--out'):
        ap.add_argument(a, required=True)
    ap.add_argument('--records', help='芝：common-M@*/・shadow-v5-*/ を含むフォルダ')
    ap.add_argument('--race-id')
    ap.add_argument('--sim', help='芝：sim-jc の csv')
    ap.add_argument('--rank', nargs=3, action='append', metavar=('CSV', '列', 'ラベル'),
                    help='ダート・地方：順位の csv（例 nar_g1_race.csv dirt順位 dirt-v1）。複数可')
    ap.add_argument('--info', help='レースの情報 json（省略時は entries と同じ名前の .json）')
    ap.add_argument('--venue')
    ap.add_argument('--surface')
    ap.add_argument('--legend', default=TURF_LEGEND)
    ap.add_argument('--note', default='')
    ap.add_argument('--past-items', help='過去10年の項目の割合（docs/accuracy/29-比較表の過去10年/<レース>_項目.csv）')
    ap.add_argument('--csv')
    ap.add_argument('--jra-horses', help='JRA 競走馬情報ページの取得ログ（JSON: 馬名・file）。あれば全戦績で数える')
    ap.add_argument('--jra-results', help='JRA レース結果ページの取得ログ（JSON: 結果URL → file）。通過・着差・上がり用')
    a = ap.parse_args(argv)
    ranks = {**turf_ranks(a.records, a.race_id, a.sim), **csv_ranks(a.rank)}
    if not ranks:
        raise SystemExit('順位がない（--records/--sim か --rank が要る）')
    jra = jra_runs(a.jra_horses, a.jra_results) if a.jra_horses else None
    df, meta = build(ranks, a.entries, a.horses, a.info, a.venue, a.surface, jra)
    Path(a.out).write_text(page(df, meta, a.title, a.note, a.legend, a.past_items), encoding='utf-8')
    if a.csv:
        df.to_csv(a.csv, index=False, encoding='utf-8-sig')
    cols = ['馬名', *(f'{k}順位' for k in meta['labels']), '比較に載せる', 'G1最高', '距離', 'コース', '着差中央値', '位置取り']
    print(df[cols].to_string())


if __name__ == '__main__':
    main()
