"""週末（＋月曜）の JRA 芝とダートを1ファイルに。
使い方: python scripts/jra_combined_page.py <repo> <出力.html> <週末出力フォルダ...> [--saved 文] [--dirt dirt_v1_順位.csv] [--cc レースID=cc_dirt_sim.csv]
ダートは dirt-v1（参考）の上位5頭を芝と同じ形で並べる（区分は芝でしか確かめていないので付けない）。--cc を渡したレースは模擬レースの上位5頭も出す。区分は models/box.json（box-v1）をそのまま使う。順位は保存済みの記録のまま。"""
import sys, json, html
from pathlib import Path
import pandas as pd
repo, out = Path(sys.argv[1]), sys.argv[2]
args = sys.argv[3:]
OPTS = ('--saved', '--dirt', '--cc')
opt = {k: args[args.index(k) + 1] for k in OPTS if k in args}
saved = opt.get('--saved', '')
dirs = [x for i, x in enumerate(args) if x not in OPTS and (i == 0 or args[i - 1] not in OPTS)]
dirt = pd.read_csv(opt['--dirt'], dtype={'レースID': str, '発走': str}) if '--dirt' in opt else pd.DataFrame(columns=['レースID'])
sys.path.insert(0, str(repo))
import keiba_box as kb  # noqa: E402
box_dirt = repo / 'models/box_dirt.json'
dspec = json.loads(box_dirt.read_text(encoding='utf-8')) if box_dirt.exists() else {}
dtier = {}
if len(dirt) and dspec.get('判定') == '採用':  # ダートの区分（box-dirt）は確かめて合格したときだけ
    _dv = pd.DataFrame([{'日付': d, 'レースID': rid, **kb.race_values(x)} for (d, rid), x in dirt.groupby(['日付', 'レースID'])])
    dtier = {x['レースID']: ('A' if x['ボックス向き順'] <= 3 else 'B' if x['ボックス向き順'] <= 6 else 'C', int(x['ボックス向き順']))
             for _, x in kb.order(_dv, dspec['選択']).iterrows()}
cc = {}
if '--cc' in opt:
    _rid, _path = opt['--cc'].split('=', 1)
    cc[_rid] = pd.read_csv(_path)
sys.path.insert(0, str(repo))
import keiba_box as kb
spec = json.loads((repo / 'models/box.json').read_text(encoding='utf-8'))
races = pd.concat([pd.read_csv(next(Path(d).glob('*_全芝レース一覧.csv'))) for d in dirs])
horses = pd.concat([pd.read_csv(next(Path(d).glob('*_全頭展開別順位.csv'))) for d in dirs])
# 保留のレース（出走表を読めず）は競馬場が空。レースIDの場コード（5〜6桁目）で補う
PLACE = {'01': '札幌', '02': '函館', '03': '福島', '04': '新潟', '05': '東京', '06': '中山', '07': '中京', '08': '京都', '09': '阪神', '10': '小倉'}
races['競馬場'] = races['競馬場'].where(races['競馬場'].notna(), races['レースID'].astype(str).str[4:6].map(PLACE))
v5dir = repo / 'records/predictions/shadow-v5-37e9151ede'
e = lambda s: html.escape(str(s))
rows = []
for _, r in races.iterrows():
    rid = r['レースID']; f = v5dir / f'{rid}.csv'
    t = pd.read_csv(f).sort_values('順位') if f.exists() else None
    ok = t is not None and len(t.dropna(subset=['順位'])) >= 5 and not str(t['判定'].iloc[0]).startswith('騎手点')
    rows.append({'日付': r['日付'], 'レースID': rid, **(kb.race_values(t) if ok else {'頭数': r['頭数'], 'B2': None, 'B3': None}), '_ok': ok})
d = pd.DataFrame(rows)
o = kb.order(d[d['_ok']].drop(columns='_ok'), spec['選択'])
tier = {x['レースID']: ('A' if x['ボックス向き順'] <= 3 else 'B' if x['ボックス向き順'] <= 6 else 'C', int(x['ボックス向き順'])) for _, x in o.iterrows()}
def top5_common(rid):
    h = horses[horses['レースID'].eq(rid)].dropna(subset=['全馬共通M順位']).sort_values(['全馬共通M順位', '馬番'])
    return [(int(x['馬番']) if pd.notna(x['馬番']) else None, x['馬名']) for _, x in h.head(5).iterrows()]
def top5_v5(rid):
    f = v5dir / f'{rid}.csv'
    if not f.exists(): return []
    t = pd.read_csv(f).dropna(subset=['順位']).sort_values('順位')
    nums = horses[horses['レースID'].eq(rid)].drop_duplicates('馬名').set_index('馬名')['馬番']
    return [(int(nums[x['馬名']]) if pd.notna(nums.get(x['馬名'])) else None, x['馬名']) for _, x in t.head(5).iterrows()]
def fmt(lst):
    return '<ol>' + ''.join(f"<li><b>{n if n else '—'}</b> {e(m)}</li>" for n, m in lst) + '</ol>' if lst else '<p class=mut>順位なし（全頭保留）</p>'
WD = '月火水木金土日'
def _txt(v, conv=str):
    """空（保留のレースなど）は「—」。"""
    return '—' if pd.isna(v) else conv(v)
body = []
summary = []
def dirt_cards(day):
    if dirt.empty:
        return []
    out = []
    for rid, x in dirt[dirt['日付'].eq(day)].groupby('レースID'):
        x = x.sort_values('順位'); i = x.iloc[0]
        top = [(int(y['馬番']) if pd.notna(y['馬番']) else None, y['馬名']) for _, y in x.head(5).iterrows()]
        thin = int((pd.to_numeric(x.head(5)['ダート有効走数（直近5走中）'], errors='coerce') < 3).sum())
        right = ''
        if rid in cc:
            c = cc[rid].sort_values(['3着以内', '平均順位'], ascending=[False, True]).head(5)
            right = (f"<div><div class=lab>模擬レース（6通り×1万回）3着以内の割合 上位5頭</div><ol>"
                     + ''.join(f"<li><b>{int(y['馬番'])}</b> {e(y['馬名'])} <span class=mut>{y['3着以内']*100:.0f}%</span></li>" for _, y in c.iterrows())
                     + "</ol><div class=mut>割合は当たる確率ではない。</div></div>")
        else:
            right = f"<div><div class=lab>根拠</div><p class=mut>上位5頭のうち直近5走でダートが3走未満：{thin}頭</p></div>"
        cls = '' if pd.isna(i.get('クラス')) else f"・{e(i['クラス'])}"
        dt_, _o = dtier.get(rid, (None, None))
        dlab = {'A': 'A 当たりやすい（各日上位3）', 'B': 'B 中（各日4〜6番目）', 'C': 'C 低め（各日7番目以下）'}.get(dt_, '')
        tagd = f"<span class='tag t{dt_}'>{dlab}</span> <span class='tag tD'>ダート（dirt-v1 参考）</span>" if dt_ else "<span class='tag tD'>ダート（参考・区分なし）</span>"
        out.append((str(i.get('発走', '') or ''), f"<section id=r{rid} class=dirt><div class=hd>{tagd}</div>"
                    f"<h3>{e(i['競馬場'])}{int(i['R'])}R {e(i['レース名'])} <span class=mut>{e(str(i.get('発走', '') or ''))}・ダ{int(i['距離'])}m{cls}・{len(x)}頭</span></h3>"
                    f"<div class=cols><div><div class=lab>dirt-v1（参考）上位5頭</div>{fmt(top)}</div>{right}</div></section>"))
    return out
days = sorted(set(races['日付']) | set(dirt.get('日付', pd.Series(dtype=str))))
for day in days:
    g = races[races['日付'].eq(day)]
    dt = pd.Timestamp(day); label = f"{dt.month}/{dt.day}（{WD[dt.weekday()]}）"
    g = g.assign(_t=g['レースID'].map(lambda x: tier.get(x, ('外', 99))[0]), _o=g['レースID'].map(lambda x: tier.get(x, ('外', 99))[1]))
    chips = ''.join(f"<a class='chip t{x['_t']}' href='#r{x['レースID']}'>{x['_t']} {e(x['競馬場'])}{int(x['R'])}R</a>" for _, x in g.sort_values('_o').iterrows())
    few = (g['_t'] != '外').sum() <= 3
    note = "<div class=mut>この日は対象が3レース以下なので全部 A になります。過去の確認（各日11〜12レースから上位3つを選んだ場合）と同じ意味ではありません。</div>" if few else ''
    dc = dirt_cards(day)
    _dd = dirt[dirt['日付'].eq(day)].drop_duplicates('レースID').assign(_h=lambda x: x['発走'].astype(str)).sort_values('_h') if len(dirt) else dirt
    if dtier:
        _dd = _dd.assign(_o=_dd['レースID'].map(lambda r: dtier.get(r, ('外', 99))[1])).sort_values('_o')
    dchips = ''.join(f"<a class='chip t{dtier[x['レースID']][0] if x['レースID'] in dtier else 'D'}' href='#r{x['レースID']}'>{(dtier[x['レースID']][0] + ' ') if x['レースID'] in dtier else ''}{e(x['競馬場'])}{int(x['R'])}R</a>" for _, x in _dd.iterrows())
    summary.append(f"<div class=day><b>{label}</b> 芝 当たりやすい順：<div class=chips>{chips}</div>{note}"
                   + (f"<div>ダート {len(dc)}レース（{'当たりやすい順' if dtier else '区分なし、発走順'}）：<div class=chips>{dchips}</div></div>" if dc else '') + "</div>")
    body.append(f"<h2 id=d{dt.day}>{label} 芝{len(g)}・ダート{len(dc)}レース</h2>")
    cards = []
    for _, r in g.sort_values('発走').iterrows():
        rid = r['レースID']; t, o_ = tier.get(rid, ('外', None))
        tl = {'A': 'A 当たりやすい（各日上位3）', 'B': 'B 中（各日4〜6番目）', 'C': 'C 低め（各日7番目以下）', '外': '対象外（新馬戦など）'}[t]
        warn = ' <span class=mut>馬番未確定あり</span>' if '馬番未確定' in str(r.get('注意点', '')) else ''
        if str(r.get('注意点', '')).startswith('出走表を読めず保留'):  # 出走表が一部だけ公開などで読めなかったレース（頭数・発走が空）
            warn = ' <span class=mut>出走表を読めず保留（確定後に取り直し）</span>'
        cards.append((str(r['発走']), f"<section id=r{rid} class=turf><div class=hd><span class='tag t{t}'>{tl}</span></div>"
                    f"<h3>{e(_txt(r['競馬場']))}{int(r['R'])}R {e(r['レース名'])} <span class=mut>{e(_txt(r['発走']))}・{e(r['コース'])}・{_txt(r['頭数'], int)}頭</span>{warn}</h3>"
                    f"<div class=cols><div><div class=lab>v5（区分の基準）上位5頭</div>{fmt(top5_v5(rid))}</div>"
                    f"<div><div class=lab>主予測（全馬共通M）上位5頭</div>{fmt(top5_common(rid))}</div></div></section>"))
    body.extend(c for _, c in sorted(cards + dc, key=lambda z: z[0]))
cnt = pd.Series([v[0] for v in tier.values()]).value_counts()
_ds = sorted(pd.to_datetime(pd.Series(days)).unique())
heading = '・'.join((f'{d.month}/{d.day}' if i == 0 or d.month != _ds[i - 1].month else f'{d.day}') + f'（{WD[d.weekday()]}）' for i, d in enumerate(map(pd.Timestamp, _ds)))
dirt_note = ('<div class=box><b>ダート（dirt-v1）は参考</b><br><span class=mut>JRA ダート103レースで検証し、でたらめよりは上だが、近走人気だけとの差ははっきりせず、当日の人気には届かない。' + (f"当たりやすさの区分（A・B・C）は芝と同じ決め方（点は dirt-v1）で、{e(dspec.get('説明確認', ''))}" if dtier else '当たりやすさの区分（A・B・C）は芝でしか確かめていないので、ダートには付けていない。') + '新馬戦は戦績がないので出していない。</span></div>' if len(dirt) else '')
page = f"""<!doctype html><html lang=ja><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><meta name="claude:viewport-fit-sides" content="cover"><title>週末 JRA 予想</title>
<style>:root{{--bg:#f6f8fa;--card:#fff;--fg:#17202a;--mut:#5b6875;--line:#dde3e8;--A:#13794a;--Ab:#e3f5ea;--B:#9a6200;--Bb:#fdf1dc;--C:#6b7480;--Cb:#eef0f2;--D:#8a5a2b;--Db:#f6efe6}}
@media (prefers-color-scheme:dark){{:root:not([data-theme=light]){{--bg:#121417;--card:#1b1e22;--fg:#e9edf1;--mut:#9aa6b2;--line:#2c3138;--A:#5fd08a;--Ab:#173323;--B:#f0b44c;--Bb:#3a2c12;--C:#a3acb6;--Cb:#262a30;--D:#d9a066;--Db:#2a231b}}}}
html,body{{background:var(--bg);color:var(--fg)}}body{{font-family:-apple-system,sans-serif;margin:0;padding:16px max(16px,env(safe-area-inset-right,0px)) 16px max(16px,env(safe-area-inset-left,0px));line-height:1.5;max-width:820px;margin:auto}}
h1{{font-size:20px;margin:4px 0}}h2{{font-size:18px;margin:22px 0 6px;padding-top:6px;border-top:2px solid var(--line)}}h3{{font-size:15px;margin:4px 0 6px}}.mut{{color:var(--mut);font-size:12px;font-weight:400}}
.box,section{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin:10px 0;font-size:14px}}
.tag,.chip{{display:inline-block;font-size:12px;font-weight:700;border-radius:6px;padding:1px 7px}}.chip{{margin:3px 4px 0 0;text-decoration:none}}
.tA{{color:var(--A);background:var(--Ab)}}.tB{{color:var(--B);background:var(--Bb)}}.tC,.t外{{color:var(--C);background:var(--Cb)}}.tD{{color:var(--D);background:var(--Db)}}.flt button{{font:inherit;font-size:13px;border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:16px;padding:3px 12px;margin:6px 4px 0 0}}.flt button.on{{border-color:var(--fg);font-weight:700}}body.f-turf section.dirt,body.f-dirt section.turf{{display:none}}
.cols{{display:grid;grid-template-columns:1fr 1fr;gap:10px}}@media (max-width:480px){{.cols{{grid-template-columns:1fr}}}}.lab{{font-size:12px;color:var(--mut)}}ol{{margin:2px 0;padding-left:20px}}li{{margin:1px 0}}.day{{margin:6px 0}}:root[data-theme=dark]{{--bg:#121417;--card:#1b1e22;--fg:#e9edf1;--mut:#9aa6b2;--line:#2c3138;--A:#5fd08a;--Ab:#173323;--B:#f0b44c;--Bb:#3a2c12;--C:#a3acb6;--Cb:#262a30;--D:#d9a066;--Db:#2a231b}}</style></head><body>
<h1>{e(heading)} JRA {'芝・ダート' if len(dirt) else '芝'} 予想</h1>
<div class=flt>{'<button data-f=all class=on>全部</button><button data-f=turf>芝だけ</button><button data-f=dirt>ダートだけ</button>' if len(dirt) else ''}</div>
<div class=mut>レース前に保存した記録（{e(saved)}）をそのまま並べています。順位は手で直していません。</div>
<div class=box><b>当たりやすさ（信頼度）A・B・C の決め方</b><br>
各日、出走頭数の少ない順（同じなら v5 の上位5頭の点が6位以下より抜けている順）に並べ、A＝上位3レース、B＝4〜6番目、C＝7番目以下。<br>
過去の確認（2026年春・1回だけ）：A のレースで v5 上位5頭の三連複ボックスが当たったのは <b>50%</b>（全レースでは 27%、差の95%区間 +12〜+37pt）。<br>
<span class=mut>これは過去の的中の割合で、このレースが当たる確率ではありません。B と C の差は未確認です。回収率は未検証です。新馬戦は v5 が騎手だけで順位をつけるため対象外。区分の数：A {cnt.get('A',0)}・B {cnt.get('B',0)}・C {cnt.get('C',0)}。</span></div>
{''.join(summary)}
<div class=box><span class=mut>v5＝影の予測（近走の人気も使う、検証で全馬共通より上位3に勝ち馬 +1.8pt・区間は0をまたぐ）。主予測＝全馬共通（重みは仮、前向きの評価中）。どちらも人気に情報を足しているとは言えない（18 の検証）。日曜・月曜の一部は馬番未確定（土曜に確定）。</span></div>
{dirt_note}
{''.join(body)}
<script>document.querySelectorAll('.flt button').forEach(b=>b.onclick=()=>{{document.querySelectorAll('.flt button').forEach(x=>x.classList.toggle('on',x===b));document.body.className=b.dataset.f==='all'?'':'f-'+b.dataset.f;}});</script>
</body></html>"""
Path(out).write_text(page, encoding='utf-8')
print(cnt.to_dict(), len(page))
tiers = pd.DataFrame([{'レースID': k, '区分': v[0], '各日の順': v[1]} for k, v in tier.items()])
tiers.merge(races[['日付', '発走', '競馬場', 'R', 'レース名', 'レースID']], on='レースID').sort_values(['日付', '各日の順']).to_csv(Path(out).with_suffix('.区分.csv'), index=False, encoding='utf-8-sig')
