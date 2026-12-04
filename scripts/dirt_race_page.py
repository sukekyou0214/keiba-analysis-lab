"""ダート重賞1レースのページ（dirt-v1 の順位・模擬レース sim-dirt・各馬の根拠）を作る。チャンピオンズC用。

  python scripts/dirt_race_page.py --work <週末のラボ取得データ> --race-id ID --sim <cc_sim.py race の出力> --out page.html
      [--notes notes.json]   馬IDごとの調べた文章（Web で確かめた数字だけ。順位は変えない）
      [--saved '12/4 03:00']  取得・保存の時刻
並びは dirt-v1 の順位のまま。点・割合は勝つ確率ではない。
"""
from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path

import pandas as pd

E = html.escape
JRA = re.compile(r'^\d+(札幌|函館|福島|新潟|東京|中山|中京|京都|阪神|小倉)\d+$')


def runs(work, hid, cutoff):
    f = Path(work) / 'horses' / f'horse_{hid}.csv'
    if not f.exists():
        return pd.DataFrame()
    h = pd.read_csv(f, dtype=str)
    h.columns = [c.replace(' ', '').replace('\n', '') for c in h.columns]
    h['d'] = pd.to_datetime(h['日付'], errors='coerce')
    h = h.loc[h['d'].lt(pd.Timestamp(cutoff))].sort_values('d', ascending=False)
    h['面'] = h['距離'].fillna('').str[:1]
    h['m'] = pd.to_numeric(h['距離'].fillna('').str[1:], errors='coerce')
    h['着'] = pd.to_numeric(h['着順'], errors='coerce')
    h['JRA'] = h['開催'].fillna('').str.match(JRA)
    return h


def thickness(h, dist):
    """根拠の厚さ（データのそろい方。当たりやすさではない）：直近10走のダートの走数と、近い距離（±200m）の走数。"""
    last = h.head(10)
    d = last.loc[last['面'].eq('ダ') & last['着'].notna()]
    near = d['m'].sub(dist).abs().le(200).sum()
    if len(d) >= 5 and near >= 3:
        return '厚い', len(d), int(near)
    if len(d) >= 3:
        return 'ふつう', len(d), int(near)
    return '薄い', len(d), int(near)


def facts(h, venue, dist, cutoff):
    d = h.loc[h['面'].eq('ダ')]
    course = d.loc[d['開催'].fillna('').str.contains(venue or '—') & d['m'].eq(dist)]
    c = course['着']
    rest = (pd.Timestamp(cutoff) - h['d'].iloc[0]).days if len(h) else None
    nar = int((~d.head(10)['JRA']).sum())  # 直近10走のダートのうち JRA 以外（地方・海外）
    recent = []
    for _, r in d.head(5).iterrows():
        recent.append(f"{r['d']:%y/%m/%d} {E(str(r['開催']))} {E(str(r['レース名']))} ダ{int(r['m']) if pd.notna(r['m']) else '?'}"
                      f"（{E(str(r.get('馬場', '')))}） {E(str(r['着順']))}着/{E(str(r.get('頭数', '')))}頭 {E(str(r.get('人気', '')))}人気 {E(str(r.get('タイム', '')))}")
    turf_last = h.head(1)['面'].eq('芝').any()
    return {'同コース': f"{len(c)}走 {int(c.eq(1).sum())}勝 3着内{int(c.le(3).sum())}" if len(c) else 'なし',
            '間隔': f"{rest // 7}週ぶり" if rest is not None else '—', '休み明け': rest is not None and rest >= 70,
            '地方': nar, '近走': recent, '前走芝': bool(turf_last)}


def page(work, rid, sim_dir, notes, saved):
    work, sim_dir = Path(work), Path(sim_dir)
    info = next(i for i in json.loads((work / 'dirt_races.json').read_text(encoding='utf-8')) if i['レースID'] == rid)
    venue, dist, date = info.get('競馬場'), int(info['距離']), info['開催日']
    t = pd.read_csv(sim_dir / 'cc_dirt_sim.csv', dtype={'馬ID': str}).sort_values(['dirt順位', '馬番'])
    ent = pd.read_csv(work / 'entries' / f'{rid}.csv', dtype={'馬ID': str})
    t = t.merge(ent[['馬ID', '性齢', '斤量']], on='馬ID', how='left')
    has_num = pd.to_numeric(t['馬番'], errors='coerce').notna().all()
    num = (lambda x: str(int(float(x)))) if has_num else (lambda x: '—')
    pct = lambda x: '0%' if x == 0 else ('&lt;1%' if x < .005 else f'{x * 100:.0f}%')
    rows, cards = [], []
    for _, r in t.iterrows():
        h = runs(work, r['馬ID'], date)
        tk, nd, nn = thickness(h, dist) if len(h) else ('薄い', 0, 0)
        f = facts(h, venue, dist, date) if len(h) else {'同コース': 'なし', '間隔': '—', '休み明け': False, '地方': 0, '近走': [], '前走芝': False}
        rows.append(f"<tr class=\"{'top' if r['dirt順位'] <= 5 else ''}\"><td>{int(r['dirt順位'])}</td><td>{num(r['馬番'])}</td><td class=n>{E(r['馬名'])}</td>"
                    f"<td class=pt><span style=\"--w:{r['dirt点']:.0f}%\"></span>{r['dirt点']:.1f}</td><td>{r['平均順位']:.1f}</td>"
                    f"<td>{int(r['順位10%'])}〜{int(r['順位90%'])}</td><td>{pct(r['1着'])}</td><td>{pct(r['3着以内'])}</td><td><span class='tag t{tk}'>{tk}</span></td></tr>")
        flags = [x for x in ('休み明け' if f['休み明け'] else '', f"地方・海外{f['地方']}走" if f['地方'] else '', '前走は芝' if f['前走芝'] else '') if x]
        note = notes.get(str(r['馬ID']), '')
        cards.append(f"<section><h3><span class=num>{num(r['馬番'])}</span>{E(r['馬名'])} <span class=jk>{E(str(r.get('性齢', '')))}・{E(str(r.get('斤量', '')))}kg・{E(str(r.get('騎手', '')))}</span></h3>"
                     f"<div class=meta>dirt-v1 {int(r['dirt順位'])}位（{r['dirt点']:.1f}点）・模擬 平均{r['平均順位']:.1f}位・3着以内 {pct(r['3着以内'])}　"
                     f"<span class='tag t{tk}'>根拠 {tk}</span>直近10走のダート{nd}走・距離±200m {nn}走</div>"
                     f"<div class=meta>{E(venue or '')}ダ{dist}：{f['同コース']}／{f['間隔']}{'／' + '・'.join(flags) if flags else ''}</div>"
                     + (f"<p>{note}</p>" if note else '')
                     + (f"<details><summary>近5走（ダート）</summary><ul>{''.join(f'<li>{x}</li>' for x in f['近走'])}</ul></details>" if f['近走'] else '<p class=mut>ダートの走なし</p>')
                     + '</section>')
    top5 = '・'.join(num(x) if has_num else E(n) for x, n in zip(t['馬番'].head(5), t['馬名'].head(5)))
    sim5 = t.sort_values(['3着以内', '平均順位'], ascending=[False, True]).head(5)
    simtop = '・'.join(num(x) if has_num else E(n) for x, n in zip(sim5['馬番'], sim5['馬名']))
    title = f"{info.get('レース名', '')}（{pd.Timestamp(date):%m/%d} {venue} ダ{dist}m {len(t)}頭）"
    return f"""<!doctype html><html lang=ja><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><meta name="claude:viewport-fit-sides" content="cover"><title>{E(info.get('レース名', 'ダート'))} 各馬の根拠</title>
<style>:root{{--bg:#f6f8fa;--card:#fff;--fg:#17202a;--mut:#5b6875;--line:#dde3e8;--hi:#13794a;--hib:#e3f5ea;--mid:#9a6200;--midb:#fdf1dc;--lo:#a8323a;--lob:#fbe7e8;--bar:#8a5a2b;--row:#f6efe6}}
@media (prefers-color-scheme:dark){{:root:not([data-theme=light]){{--bg:#121417;--card:#1b1e22;--fg:#e9edf1;--mut:#9aa6b2;--line:#2c3138;--hi:#5fd08a;--hib:#173323;--mid:#f0b44c;--midb:#3a2c12;--lo:#f08a90;--lob:#3a1a1d;--bar:#d9a066;--row:#2a231b}}}}
:root[data-theme=dark]{{--bg:#121417;--card:#1b1e22;--fg:#e9edf1;--mut:#9aa6b2;--line:#2c3138;--hi:#5fd08a;--hib:#173323;--mid:#f0b44c;--midb:#3a2c12;--lo:#f08a90;--lob:#3a1a1d;--bar:#d9a066;--row:#2a231b}}
html,body{{background:var(--bg);color:var(--fg)}}body{{font-family:-apple-system,sans-serif;margin:0 auto;max-width:780px;padding:16px max(16px,env(safe-area-inset-right,0px)) 32px max(16px,env(safe-area-inset-left,0px));line-height:1.65}}
h1{{font-size:20px;margin:4px 0}}h2{{font-size:17px;margin:22px 0 6px}}h3{{font-size:16px;margin:0 0 4px}}.mut{{color:var(--mut);font-size:13px}}
.box,section{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin:10px 0;font-size:15px}}.key{{border:2px solid var(--bar)}}section p{{margin:6px 0 0}}
.scroll{{overflow-x:auto}}table{{border-collapse:collapse;font-size:12px;width:100%}}th,td{{border-bottom:1px solid var(--line);padding:4px 2px;text-align:center;white-space:nowrap}}th{{font-size:11px;color:var(--mut)}}td.n{{text-align:left;font-weight:600;white-space:normal;min-width:5.5em}}tr.top{{background:var(--row)}}
td.pt{{position:relative;min-width:48px}}td.pt span{{position:absolute;left:0;top:25%;height:50%;width:var(--w);background:var(--bar);opacity:.25;border-radius:3px}}
.num{{display:inline-block;min-width:26px;text-align:center;font-weight:800;border:1px solid var(--line);border-radius:6px;margin-right:6px}}.jk{{font-size:12px;color:var(--mut);font-weight:400}}.meta{{font-size:12px;color:var(--mut)}}
.tag{{display:inline-block;font-weight:700;border-radius:6px;padding:0 6px;margin-right:4px}}.t厚い{{color:var(--hi);background:var(--hib)}}.tふつう{{color:var(--mid);background:var(--midb)}}.t薄い{{color:var(--lo);background:var(--lob)}}
ul{{padding-left:20px;margin:4px 0}}li{{margin:3px 0}}details{{margin-top:6px;font-size:13px}}summary{{color:var(--mut)}}</style></head><body>
<h1>{E(title)}</h1>
<div class=mut>保存：{E(saved or '—')}。並びはラボの dirt-v1 の順位のまま（AI が馬や順位を選び直していない）。{'' if has_num else '馬番は枠順の確定後に入れる。'}</div>
<div class="box key"><b>dirt-v1 上位5頭：{top5}</b><br>模擬レースで3着以内の割合 上位5頭：{simtop}<ul>
<li><b>dirt-v1 は参考。</b>JRA ダート103レースで検証し、近走人気だけとの差ははっきりせず、当日の人気には届かない。</li>
<li>模擬レース（6通り×各10,000回）は、JRA ダート103レースで1回だけ確かめて合格（較正の傾き 1.03、95%区間 0.77〜1.31）。ただし同じ確認で当日の人気上位5頭のほうが当たっていた（三連複5頭ボックス：人気 30%、模擬 17%）。</li>
<li>点・割合は勝つ確率ではない。調教・当日の馬場・馬体重・オッズは使っていない。</li></ul></div>
<h2>全頭</h2><div class=scroll><table><tr><th>dirt<br>順位</th><th>馬番</th><th>馬名</th><th>dirt点</th><th>模擬<br>平均</th><th>幅<br>10〜90%</th><th>1着</th><th>3着<br>以内</th><th>根拠</th></tr>{''.join(rows)}</table></div>
<div class=mut>dirt点：出走馬の中で一番高い馬を100、一番低い馬を0にした点。模擬：過去のダートの走（直近10走、距離±200m の仮定ほか6通り）から1走ずつ引いて並べた結果。1着・3着以内はその割合（当たる確率ではない）。幅は模擬60,000回のうち真ん中80%が入る順位。根拠：直近10走のダートの走数と近い距離の走数（データのそろい方で、当たりやすさではない）。</div>
<h2>各馬</h2>{''.join(cards)}
<div class=box><span class=mut>枠の有利不利は確かめていないので順位に入れていない。馬券は、なくなっても困らない金額の範囲で。</span></div>
</body></html>"""


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', required=True)
    ap.add_argument('--race-id', required=True)
    ap.add_argument('--sim', required=True)
    ap.add_argument('--notes')
    ap.add_argument('--saved')
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    notes = json.loads(Path(a.notes).read_text(encoding='utf-8')) if a.notes else {}
    Path(a.out).write_text(page(a.work, a.race_id, a.sim, notes, a.saved), encoding='utf-8')


if __name__ == '__main__':
    main()
