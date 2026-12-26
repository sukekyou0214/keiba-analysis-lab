"""G1 出走予定馬の「レース映像研究資料」（戦績の整理・照合だけ。予想はしない）。

ユーザーが過去のレース映像を自分で確認するための資料を作る。数字はすべて取得済みのデータから写すか、
取得データだけから数える。推測・補完はしない。取れない項目は「未取得」と書く。

入力（新しい取得はしない）:
  --entries  出走表（週末一括分析の entries/<ID>.csv）
  --past     出走表の馬柱ページ（週末一括分析の past/<ID>.html）。血統・厩舎・映像リンクの有無を読む
  --horses   各馬の近走（週末一括分析の horses/horse_<馬ID>.csv、馬柱の近5走）
  --results  レースID指定で取った結果ページ（過去レースの検証データ収集の races/）。照合と上がり順位の算出に使う
  --order    JRA の出走馬決定順（PDF から写した csv）
出力: 統合HTML（iPhone）、馬別HTML、CSV（戦績・照合・共通レース・対戦・比較）。PDF は別に作る。
"""
from __future__ import annotations

import argparse
import html
import json
import re
import unicodedata
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup

RACE_URL = 'https://race.netkeiba.com/race/result.html?race_id='
MOVIE_URL = 'https://race.netkeiba.com/race/movie.html?race_id='
HORSE_URL = 'https://db.netkeiba.com/horse/'
NA = '未取得'


def esc(x):
    return html.escape('' if x is None or (isinstance(x, float) and pd.isna(x)) else str(x))


def col(t, name):
    for c in t.columns:
        if c.replace(' ', '') == name:
            return t[c]
    return pd.Series([pd.NA] * len(t), index=t.index)


def to_int(x):
    v = pd.to_numeric(pd.Series([x]).astype(str).str.extract(r'^(\d+)', expand=False), errors='coerce').iloc[0]
    return None if pd.isna(v) else int(v)


def to_float(x):
    v = pd.to_numeric(pd.Series([x]), errors='coerce').iloc[0]
    return None if pd.isna(v) else float(v)


# ---------- 読み込み ----------

def read_past_page(path):
    """馬柱ページから 馬ID → 父・母・母父・厩舎、と映像リンクが載っているレースIDの集合。"""
    soup = BeautifulSoup(Path(path).read_text(encoding='utf-8'), 'html.parser')
    info, movies = {}, set()
    for tr in soup.select('tr.HorseList'):
        cell = tr.select_one('td.Horse_Info')
        link = cell.select_one('.Horse02 a[href*="/horse/"]') if cell else None
        hit = re.search(r'/horse/(\d{10})', link.get('href', '')) if link else None
        if not hit:
            continue
        txt = lambda c: (cell.select_one(c).get_text(' ', strip=True) if cell.select_one(c) else '')  # noqa: E731
        info[hit[1]] = {'父': txt('.Horse01') or NA, '母': txt('.Horse03') or NA,
                        '母父': txt('.Horse04').strip('()（）') or NA, '厩舎': re.sub(r'\s+', '', txt('.Horse05')) or NA}
        for a in tr.select('a[class^="movie_"]'):
            m = re.search(r'race_id=(\d{12})', a.get('href', ''))
            if m:
                movies.add((hit[1], m[1]))
    return info, movies


def read_runs(path):
    """馬柱の近走（最新が上）。値は原文のまま持ち、数えるときだけ数値にする。"""
    t = pd.read_csv(path, dtype=str)
    out = pd.DataFrame({
        '日付': col(t, '日付'), '競馬場': col(t, '開催'), 'レース名': col(t, 'レース名'), '格': col(t, 'レース格'),
        '距離表記': col(t, '距離'), '馬場': col(t, '馬場'), '頭数': col(t, '頭数'), '馬番': col(t, '馬番'),
        '人気': col(t, '人気'), '着順': col(t, '着順'), '走破タイム': col(t, 'タイム'), '着差': col(t, '着差'),
        '上がり3F': col(t, '上り'), '通過': col(t, '通過'), '騎手': col(t, '騎手'), '斤量': col(t, '斤量'),
        '馬体重': col(t, '馬体重'), '勝ち馬(2着馬)': col(t, '勝ち馬(2着馬)'), 'レースID': col(t, 'レースID'),
    })
    out['_d'] = pd.to_datetime(out['日付'], errors='coerce', format='%Y/%m/%d')
    return out.sort_values('_d', ascending=False).drop(columns='_d').reset_index(drop=True)


def read_result(results, rid):
    if not results or not rid or not re.fullmatch(r'\d{12}', str(rid)):
        return None, None
    j, c = Path(results) / f'{rid}.json', Path(results) / f'{rid}.csv'
    if not (j.exists() and c.exists()):
        return None, None
    return json.loads(j.read_text(encoding='utf-8')), pd.read_csv(c, dtype=str)


# ---------- 照合と算出 ----------

def agari_rank(runners, horse_id):
    """全出走馬の上がり（後3F）が数値で読めたときだけ、その馬の上がり順位（同タイムは同順位）。"""
    fin = runners.loc[pd.to_numeric(runners['着順原文'], errors='coerce').notna()]
    a = pd.to_numeric(fin['後3F'], errors='coerce')
    if fin.empty or a.isna().any() or horse_id not in set(fin['馬ID']):
        return None
    ranks = a.rank(method='min')
    return int(ranks[fin['馬ID'].eq(horse_id)].iloc[0])


GOING = {'稍': '稍重', '不': '不良'}


def verify_run(run, horse_id, info, runners):
    """馬柱の値と結果ページの値を項目ごとに照合する。戻り値は {項目: (状態, 馬柱, 結果ページ)}。"""
    out = {}
    if info is None:
        reason = '海外（レースIDなし）' if not re.fullmatch(r'\d{12}', str(run['レースID'] or '')) else '結果ページ未取得'
        return {k: ('照合不可', run.get(k), reason) for k in ('着順', '走破タイム', '上がり3F')}
    me = runners.loc[runners['馬ID'].eq(horse_id)]
    if me.empty:
        return {'出走': ('不一致', '出走', '結果ページにこの馬IDなし')}
    r = me.iloc[0]

    def same(name, a, b, norm=lambda x: re.sub(r'\s+', '', str(x or ''))):
        out[name] = ('一致' if norm(a) == norm(b) else '不一致', a, b)

    same('着順', run['着順'], r['着順原文'])
    same('馬番', run['馬番'], r['馬番'])
    same('人気', run['人気'], r['人気'])
    same('走破タイム', run['走破タイム'], r['タイム'])
    same('上がり3F', run['上がり3F'], r['後3F'])
    same('通過', run['通過'], r['通過'])
    same('斤量', to_float(run['斤量']), to_float(r['斤量']), norm=lambda x: x)
    same('馬体重', run['馬体重'], r['馬体重'])
    same('頭数', to_int(run['頭数']), int(info.get('頭数') or 0), norm=lambda x: x)
    raw = info.get('馬場')
    if not raw or (isinstance(raw, float) and pd.isna(raw)):
        m = re.search(r'馬場\s*[:：]\s*(良|稍重|稍|重|不良|不)', str(info.get('条件欄1', ''))) or \
            re.search(r'/\s*(良|稍重|稍|重|不良|不)\s*(?:/|$)', str(info.get('条件欄1', '')))
        raw = m[1] if m else ''
    if raw:
        same('馬場', GOING.get(str(run['馬場']), str(run['馬場'])), GOING.get(str(raw), str(raw)))
    else:
        out['馬場'] = ('照合不可', run['馬場'], '結果ページの馬場を読めない')
    same('距離', re.sub(r'\D', '', str(run['距離表記'])), str(info.get('距離') or ''))
    if info.get('ページの開催日') or info.get('開催日'):
        same('日付', str(run['日付']).replace('/', '-'), info.get('ページの開催日') or info.get('開催日'))
    # 騎手は馬柱がフルネーム、結果ページが略称のことがある。略称（記号を除く）が馬柱の名前の先頭と一致すれば一致とみなす
    a, b = re.sub(r'[▲△☆★◇\s]', '', str(run['騎手'] or '')), re.sub(r'[▲△☆★◇\s]', '', str(r['騎手'] or ''))
    out['騎手'] = ('一致' if a == b else '一致（略称）' if b and a.startswith(b) else '不一致', run['騎手'], r['騎手'])
    return out


JRA_RACE = 'https://www.jra.go.jp'


def jra_rows(name, hid, jra, nk_runs, movies):
    """JRA 公式の全戦績（scripts/jra_career.py の career）を資料の行にし、netkeiba 馬柱の近5走と同じレースIDで項目ごとに突き合わせる。"""
    runs, rows, checks = jra, [], []
    nk = {str(r['レースID']): r for r in nk_runs.to_dict('records')} if len(nk_runs) else {}
    for r in runs.to_dict('records'):
        rid = r.get('レースID') or ''
        num = lambda v: '' if v is None or (isinstance(v, float) and pd.isna(v)) else (str(int(v)) if float(v).is_integer() else str(v))  # noqa: E731
        row = {'日付': r['日付'].strftime('%Y/%m/%d') if pd.notna(r['日付']) else '', '競馬場': r['開催'], 'レース名': r['レース名'], '格': r['格'],
               '距離表記': r['距離表記'], '馬場': r['馬場'], '頭数': num(r['頭数']), '馬番': r.get('馬番') or '', '人気': num(r['人気']),
               '着順': r['着順表記'], '走破タイム': r['タイム'], '着差': '' if r.get('着差') is None or pd.isna(r.get('着差')) else f"{r['着差']:+.1f}",
               '上がり3F': '' if r.get('推定上り') is None or pd.isna(r.get('推定上り')) else f"{r['推定上り']:.1f}", '通過': r.get('通過') or '', '騎手': r['騎手'], '斤量': r['斤量'], '馬体重': r['馬体重'],
               '勝ち馬(2着馬)': r.get('勝ち馬(2着馬)', ''), 'レースID': rid, 'ハロンタイム': r.get('ハロンタイム', ''), 'レース上り': r.get('レース上り', '')}
        m = nk.get(rid)
        v = {}
        if m:
            def same(k, a, b, norm=lambda x: re.sub(r'\s+', '', str(x or ''))):
                v[k] = ('一致' if norm(a) == norm(b) else '不一致', a, b)  # noqa: B023
            same('着順', row['着順'], m['着順'])
            if r.get('結果あり'):
                same('馬番', row['馬番'], m['馬番'])
                same('通過', row['通過'], m['通過'])
                same('上がり3F', row['上がり3F'], m['上がり3F'])
            else:
                for k in ('馬番', '通過', '上がり3F'):
                    v[k] = ('照合不可', '', 'JRA の結果ページ未取得')
            same('人気', row['人気'], m['人気'])
            same('走破タイム', row['走破タイム'], m['走破タイム'])
            same('斤量', to_float(row['斤量']), to_float(m['斤量']), norm=lambda x: x)
            same('馬体重', re.match(r'\d*', str(row['馬体重']))[0], re.match(r'\d*', str(m['馬体重'] or ''))[0])
            same('頭数', to_int(row['頭数']), to_int(m['頭数']), norm=lambda x: x)
            same('馬場', GOING.get(str(row['馬場']), str(row['馬場'])), GOING.get(str(m['馬場']), str(m['馬場'])))
            same('距離', re.sub(r'\D', '', str(row['距離表記'])), re.sub(r'\D', '', str(m['距離表記'])))
            a = unicodedata.normalize('NFKC', re.sub(r'[▲△☆★◇\s]', '', str(row['騎手'])))
            b = unicodedata.normalize('NFKC', re.sub(r'[▲△☆★◇\s]', '', str(m['騎手'] or '')))
            v['騎手'] = ('一致' if a == b else '一致（略称）' if b and b in a else '不一致', row['騎手'], m['騎手'])
            for k, (st, a_, b_) in v.items():
                checks.append({'馬名': name, '馬ID': hid, 'レースID': rid, '日付': row['日付'], 'レース名': row['レース名'],
                               '項目': k, '状態': st, '馬柱の値': b_, '結果ページの値': a_})
        rows.append({**row, '馬名': name, '馬ID': hid, '上がり順位（算出値）': r.get('上がり順位'),
                     '結果ページ': JRA_RACE + r['結果URL'] if r.get('結果URL') else '',
                     '映像ページ': MOVIE_URL + rid if (hid, rid) in movies else '',
                     '結果ページの取得日時': '', '出典': 'JRA',
                     '照合': ('netkeiba一致' if all(x[0].startswith('一致') or x[0] == '照合不可' for x in v.values()) else 'netkeiba不一致あり') if v else
                             ('結果ページなし' if not r.get('結果あり') else 'netkeiba馬柱になし')})
    return rows, checks


def verify_with_jra(run, name, path):
    """JRA にページがない馬（外国馬）の国内の走を、JRA のレース結果ページ（馬名で探す）と照合する。"""
    import jra_career
    df, info = jra_career.read_result(path)
    me = df.loc[df['馬名'].eq(name)]
    if me.empty:
        return {'出走': ('不一致', '出走', 'JRA 結果ページにこの馬名なし')}, None, info
    m = me.iloc[0]
    out = {}
    for k, a, b in (('着順', run['着順'], m['着順表記']), ('馬番', run['馬番'], m['馬番']), ('通過', run['通過'], m['通過']),
                    ('上がり3F', to_float(run['上がり3F']), m['推定上り']), ('走破タイム', jra_career.secs(run['走破タイム']), m['タイム秒'])):
        same = (str(a).strip() == str(b).strip()) if k in ('着順', '馬番', '通過') else (a is not None and pd.notna(b) and abs(float(a) - float(b)) < 0.05)
        out[k] = ('一致' if same else '不一致', a, b)
    return out, m['上がり順位'], info


def build(entries_csv, past_html, horses_dir, results_dir, order_csv, jra=None, jra_by_rid=None):
    ent = pd.read_csv(entries_csv, dtype=str)
    order = pd.read_csv(order_csv, dtype=str)
    blood, movies = read_past_page(past_html) if past_html and Path(past_html).exists() else ({}, set())
    horses, runs_all, checks = [], [], []
    for e in ent.to_dict('records'):
        hid, name = e['馬ID'], e['馬名']
        o = order.loc[order['馬名'].eq(name)]
        o = o.iloc[0].to_dict() if len(o) else {}
        f = Path(horses_dir) / f'horse_{hid}.csv'
        runs = read_runs(f) if f.exists() else pd.DataFrame()
        if jra and name in jra:
            rows, ch = jra_rows(name, hid, jra[name][0], runs, movies)
            runs_all += rows
            checks += ch
            runs = jra[name][0]
            total = jra[name][1]
        else:
            total = None
        for i, run in (runs.iterrows() if not (jra and name in jra) else iter(())):
            rid = str(run['レースID']) if pd.notna(run['レースID']) else ''
            info, runners = read_result(results_dir, rid)
            ar = agari_rank(runners, hid) if runners is not None else None
            v = verify_run(run, hid, info, runners)
            jra_url = ''
            if info is None and rid in (jra_by_rid or {}):
                v, ar, _ = verify_with_jra(run, name, jra_by_rid[rid][1])
                jra_url = 'https://www.jra.go.jp' + jra_by_rid[rid][0]
                info = {'取得日時': ''}
            for k, (state, a, b) in v.items():
                checks.append({'馬名': name, '馬ID': hid, 'レースID': rid or '（海外・IDなし）', '日付': run['日付'], 'レース名': run['レース名'],
                               '項目': k, '状態': state, '馬柱の値': a, '結果ページの値': b})
            runs_all.append({**run.to_dict(), '馬名': name, '馬ID': hid,
                             '上がり順位（算出値）': ar,
                             '結果ページ': jra_url or (RACE_URL + rid if re.fullmatch(r'\d{12}', rid) else ''),
                             '映像ページ': MOVIE_URL + rid if (hid, rid) in movies else '',
                             '結果ページの取得日時': (info or {}).get('取得日時', ''),
                             '出典': 'netkeiba馬柱',
                             '照合': '照合不可' if info is None else ('一致' if all(s.startswith('一致') for s, _, _ in v.values()) else '不一致あり')})
        horses.append({'馬名': name, '馬ID': hid, '馬番': '' if pd.isna(e.get('馬番')) else str(e.get('馬番')), '性齢': e.get('性齢'), '斤量': e.get('斤量'), '騎手（想定）': e.get('騎手'),
                       **blood.get(hid, {'父': NA, '母': NA, '母父': NA, '厩舎': NA}),
                       '調教師（JRA）': o.get('調教師', ''), '決定順': o.get('決定順', ''), '区分': o.get('区分', ''),
                       '優先出走権': o.get('優先出走権', ''), '近走の数': len(runs),
                       '戦績': f'全{len(runs)}走（JRA）' if jra and name in jra else f'近{len(runs)}走のみ（netkeiba 馬柱）',
                       '通算（JRA）': '-'.join(map(str, total[:4])) + f'（{total[4]}戦）' if total else ''})
    H = pd.DataFrame(horses)
    R = pd.DataFrame(runs_all)
    C = pd.DataFrame(checks)
    return H, R, C


def provisional(H, slots=16):
    """JRA の出走馬決定順で暫定の出走馬を決める：ファン投票の上位10頭、外国馬、残りを決定賞金の順。

    外国馬を優先するかは確定発表で確かめる（ここでは決定順表の別枠どおり優先として数え、境界の馬に印を付ける）。
    """
    h = H.copy()
    h['_n'] = pd.to_numeric(h['決定順'], errors='coerce')
    fan = h.loc[h['区分'].eq('ファン投票')].sort_values('_n')
    foreign = h.loc[h['区分'].eq('外国馬')]
    rest = h.loc[h['区分'].eq('賞金順')].sort_values('_n')
    take = list(fan['馬名']) + list(foreign['馬名'])
    take += list(rest['馬名'])[:max(0, slots - len(take))]
    without_foreign = list(fan['馬名']) + list(rest['馬名'])[:max(0, slots - len(fan))]
    border = (set(take) ^ set(without_foreign))
    h['暫定'] = h['馬名'].map(lambda n: '暫定16頭' if n in take else '控え')
    h['境界'] = h['馬名'].isin(border)
    return h.drop(columns='_n')


def common_races(R, H):
    """共通レース：同じレースID（海外は日付・競馬場・レース名が同じ）に対象馬が2頭以上。"""
    r = R.copy()
    r['_key'] = r['レースID'].where(r['レースID'].fillna('').str.fullmatch(r'\d{12}'),
                                    '海外:' + r['日付'].astype(str) + ':' + r['競馬場'].astype(str) + ':' + r['レース名'].astype(str))
    g = r.groupby('_key')['馬名'].nunique()
    keys = g[g >= 2].index
    c = r.loc[r['_key'].isin(keys)].copy()
    c['照合方法'] = c['_key'].str.startswith('海外:').map({True: '日付・競馬場・レース名（レースIDなし・参考）', False: 'レースID'})
    c['_rank'] = pd.to_numeric(c['着順'], errors='coerce')
    return c.sort_values(['日付', '_key', '_rank'], ascending=[False, True, True])


def matrix(C, names):
    """対戦回数と先着回数（着順だけの事実。優劣ではない）。"""
    rows = []
    for a in names:
        for b in names:
            if a == b:
                continue
            n = win = 0
            for _, g in C.groupby('_key'):
                ra, rb = g.loc[g['馬名'].eq(a), '_rank'], g.loc[g['馬名'].eq(b), '_rank']
                if len(ra) and len(rb):
                    n += 1
                    if pd.notna(ra.iloc[0]) and (pd.isna(rb.iloc[0]) or ra.iloc[0] < rb.iloc[0]):
                        win += 1
            if n:
                rows.append({'馬': a, '相手': b, '対戦': n, '先着': win, '後着': n - win})
    return pd.DataFrame(rows, columns=['馬', '相手', '対戦', '先着', '後着'])


# ---------- 傾向（数えた事実だけ） ----------

SCRATCH = ('取消', '除外')


def started(df):
    """取消・除外（出走していない）を除く。競走中止は出走に数える。"""
    return df.loc[~df['着順'].astype(str).str.strip().isin(SCRATCH)] if len(df) else df


def record(df):
    df = started(df)
    f = pd.to_numeric(df['着順'], errors='coerce')
    n = len(df)
    return f"{n}戦{int((f == 1).sum())}勝・2着{int((f == 2).sum())}・3着{int((f == 3).sum())}" if n else '0戦'


def tendencies(runs):
    """近走から数えた傾向。件数と限界を必ず付ける。"""
    n = len(runs)
    if n == 0:
        return ['近走が取得できていない。']
    out = []
    full = '出典' in runs and runs['出典'].eq('JRA').all()
    note = f'（全{n}走。数が少なければ断定できない）' if full else f'（近{n}走のみ。数が少なく断定できない）'
    pos = []
    for r in runs.itertuples(index=False):
        first = re.match(r'^(\d+)', str(r.通過 or ''))
        heads = to_int(r.頭数)
        if first and heads:
            pos.append(int(first[1]) / heads)
    if pos:
        lab = lambda x: '前方' if x <= 1 / 3 else '後方' if x > 2 / 3 else '中団'  # noqa: E731
        cnt = pd.Series([lab(x) for x in pos]).value_counts()
        out.append('A 位置取り：最初の通過順÷頭数で ' + '・'.join(f'{k}{v}回' for k, v in cnt.items()) + f'（{len(pos)}走で数えた）{note}')
    ar = runs['上がり順位（算出値）'].dropna() if '上がり順位（算出値）' in runs else pd.Series(dtype=float)
    a3 = pd.to_numeric(runs['上がり3F'], errors='coerce')
    if len(ar):
        top = runs.loc[runs['上がり順位（算出値）'].le(3)]
        out.append(f"B 上がり：上がり順位（算出値）3位以内 {int(ar.le(3).sum())}/{len(ar)}回、そのときの着順は {('・'.join(str(x) for x in top['着順']) or 'なし')}。"
                   f"上がり3Fは {a3.min():.1f}〜{a3.max():.1f}秒 {note}")
    elif a3.notna().any():
        out.append(f'B 上がり：上がり3Fは {a3.min():.1f}〜{a3.max():.1f}秒。上がり順位は結果ページ未取得のため出せない {note}')
    dist = runs['距離表記'].astype(str)
    by = runs.groupby(dist, sort=False).apply(record, include_groups=False)
    out.append('C 距離：' + '、'.join(f'{k} {v}' for k, v in by.items()) + f' {note}')
    by = runs.groupby(runs['馬場'].fillna('不明'), sort=False).apply(record, include_groups=False)
    out.append('D 馬場：' + '、'.join(f'{k} {v}' for k, v in by.items()) + f' {note}')
    by = runs.groupby(runs['競馬場'].fillna('不明'), sort=False).apply(record, include_groups=False)
    out.append('E 競馬場：' + '、'.join(f'{k} {v}' for k, v in by.items()) + f' {note}')
    if full:
        out.append('F 展開：各レースの上り（4F/3F）とハロンタイムは JRA の結果ページから各走に載せた。S/M/H の判定はしていない（判定の基準を決めていないため）。')
    else:
        out.append('F 展開：公表ペース（S/M/H）とラップは取得できていない（db.sp.netkeiba.com が 403）。通過順だけでは前傾・後傾を判断しない。')
    moves = []
    for r in runs.itertuples(index=False):
        last = re.search(r'(\d+)$', str(r.通過 or ''))
        fin = to_int(r.着順)
        if last and fin:
            moves.append(int(last[1]) - fin)
    if moves:
        out.append(f'G 4角→ゴール：順位を上げた {sum(m > 0 for m in moves)}回・同じ {sum(m == 0 for m in moves)}回・下げた {sum(m < 0 for m in moves)}回'
                   f'（最後の通過順と着順の差、{len(moves)}走）{note}')
    f = pd.to_numeric(runs['着順'], errors='coerce')
    good, bad = runs.loc[f.le(3)], runs.loc[f.gt(3)]
    if len(good) and len(bad):
        desc = lambda d: f"距離 {'・'.join(d['距離表記'].astype(str))}／馬場 {'・'.join(d['馬場'].fillna('?').astype(str))}"  # noqa: E731
        out.append(f'H 3着内（{len(good)}回）：{desc(good)}。4着以下（{len(bad)}回）：{desc(bad)}。'
                   f'「3着内／4着以下」で分けただけで、好走・凡走の判断はしていない {note}')
    else:
        out.append(f'H 3着内 {len(good)}回・4着以下 {len(bad)}回。片方しかないので比べられない {note}')
    return out


# ---------- HTML ----------

STYLE = """:root{--bg:#f6f7f9;--card:#fff;--fg:#141a21;--mut:#5d6874;--line:#dfe3e8;--acc:#0a6c88;--accb:#e6f3f7;--g1:#8a5a00;--g1b:#fff4dc;--warn:#b42318;--warnb:#fdecea;--ok:#1d7a3a}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#111417;--card:#1a1e22;--fg:#e8ecf0;--mut:#9aa5b1;--line:#2c3137;--acc:#6cc6e0;--accb:#15303a;--g1:#f1c46b;--g1b:#3a2e14;--warn:#ff8a80;--warnb:#3a1d1b;--ok:#6fd08c}}
:root[data-theme=dark]{--bg:#111417;--card:#1a1e22;--fg:#e8ecf0;--mut:#9aa5b1;--line:#2c3137;--acc:#6cc6e0;--accb:#15303a;--g1:#f1c46b;--g1b:#3a2e14;--warn:#ff8a80;--warnb:#3a1d1b;--ok:#6fd08c}
html,body{background:var(--bg);color:var(--fg)}body{font-family:-apple-system,"Hiragino Sans",sans-serif;margin:0 auto;max-width:820px;padding:12px 16px 40px;line-height:1.6;font-size:15px}
h1{font-size:22px;margin:6px 0}h2{font-size:24px;margin:28px 0 6px;scroll-margin-top:8px}h3{font-size:17px;margin:18px 0 6px}a{color:var(--acc)}
.mut{color:var(--mut);font-size:13px}.box{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin:10px 0}
.warn{border:2px solid var(--warn);background:var(--warnb)}.key{border:2px solid var(--acc)}
.toc{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:6px}.toc a{display:block;padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:var(--card);text-decoration:none;font-weight:600}
.toc a small{display:block;color:var(--mut);font-weight:400}
.run{border:1px solid var(--line);border-radius:10px;padding:8px 10px;margin:8px 0;background:var(--card)}.run.g1{border:2px solid var(--g1);background:var(--g1b)}
.run .t{font-weight:700;font-size:16px}.tags span{display:inline-block;border:1px solid var(--line);border-radius:6px;padding:0 6px;margin:2px 4px 2px 0;font-size:12px}
.big{display:grid;grid-template-columns:repeat(4,1fr);gap:4px;margin:6px 0}.big div{text-align:center;border-radius:6px;background:var(--bg);padding:4px 2px}.big b{display:block;font-size:18px}.big small{color:var(--mut);font-size:11px}
details summary{cursor:pointer;color:var(--acc);font-size:13px;margin-top:4px}
.scroll{overflow-x:auto}table{border-collapse:collapse;font-size:13px;width:100%}th,td{border-bottom:1px solid var(--line);padding:5px 4px;text-align:center;white-space:nowrap}th{color:var(--mut);font-size:12px}td.l{text-align:left;white-space:normal}
textarea{width:100%;box-sizing:border-box;min-height:64px;font-size:15px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--fg);padding:6px}
label.chk{display:inline-flex;align-items:center;gap:6px;font-size:15px;margin:4px 0}label.chk input{width:22px;height:22px}
.ng{color:var(--warn);font-weight:700}.okc{color:var(--ok)}
@media print{details{display:block}details>summary{display:none}.noprint{display:none}body{font-size:12px}.run{break-inside:avoid}}"""

MEMO_ITEMS = ['スタート', '道中の位置取り', 'ペースに対する反応', '3〜4コーナー', '直線', '追い出し', '不利や進路', '気になった特徴', '有馬記念への考察']


def run_card(r, common_keys, horse_id, memo=True):
    g1 = str(r.get('格')) == 'G1'
    nak = str(r.get('競馬場')) == '中山'
    d = to_int(re.sub(r'\D', '', str(r.get('距離表記'))))
    near = d is not None and 2300 <= d <= 2700 and str(r.get('距離表記', '')).startswith('芝')
    heavy = str(r.get('馬場')) in ('重', '不良', '不')
    ar = r.get('上がり順位（算出値）')
    ar_txt = '—' if ar is None or pd.isna(ar) else f'{int(ar)}位'
    key = r.get('_key')
    tags = []
    if g1:
        tags.append('★G1')
    if nak:
        tags.append('◆中山')
    if near:
        tags.append('◎2500m前後（芝2300〜2700）')
    if heavy:
        tags.append('▼道悪（' + esc(r.get('馬場')) + '）')
    if ar is not None and not pd.isna(ar) and ar <= 3:
        tags.append('↑上がり3位以内（算出）')
    if key in common_keys:
        tags.append(f'⚔共通レース（{common_keys[key]}頭）')
    rid = str(r.get('レースID') or '')
    uid = f"{horse_id}_{rid or re.sub(r'[^0-9]', '', str(r.get('日付')))}"
    links = []
    if r.get('結果ページ'):
        src = 'JRA 結果' if str(r['結果ページ']).startswith(JRA_RACE) else 'netkeiba 結果'
        links.append(f'<a href="{esc(r["結果ページ"])}" target="_blank" rel="noopener">{src}</a>')
    if r.get('映像ページ'):
        links.append(f'<a href="{esc(r["映像ページ"])}" target="_blank" rel="noopener">netkeiba 映像ページ</a><span class=mut>（馬柱にリンクあり・映像の有無は未確認）</span>')
    if not links:
        links.append('<span class=mut>結果ページなし（海外・地方など）。リンクは作っていない</span>')
    if key in common_keys:
        links.append(f'<a href="#c_{esc(re.sub(r"[^0-9A-Za-z]", "_", key))}">共通レース比較へ</a>')
    memo_html = ''
    if memo:
        memo_html = (f'<details class=noprint><summary>映像メモ（自分で記入）</summary>'
                     f'<label class=chk><input type=checkbox data-k="w_{uid}"> 映像視聴済み</label>'
                     + ''.join(f'<div class=mut>{m}</div><textarea data-k="m_{uid}_{i}"></textarea>' for i, m in enumerate(MEMO_ITEMS))
                     + '</details>')
    check = r.get('照合')
    check_txt = {'一致': '<span class=okc>結果ページと一致</span>', '不一致あり': '<span class=ng>結果ページと不一致あり（照合表を参照）</span>',
                 'netkeiba一致': '<span class=okc>JRA の値が netkeiba 馬柱（近5走）と一致</span>',
                 'netkeiba不一致あり': '<span class=ng>JRA と netkeiba 馬柱で違う値あり（照合表を参照）</span>',
                 'netkeiba馬柱になし': '<span class=mut>出典 JRA（近5走より前の走なので netkeiba 馬柱との照合対象なし）</span>',
                 '結果ページなし': '<span class=mut>出典 JRA 戦績表（結果ページなし：通過・上がり・着差は出せない）</span>'}.get(check, '<span class=mut>結果ページと照合できていない</span>')
    pace = f"上り {esc(r.get('レース上り'))}" if r.get('レース上り') else 'ペース 未取得'
    laps = f"<div class=mut>ハロンタイム {esc(r.get('ハロンタイム'))}</div>" if r.get('ハロンタイム') else ''
    return f"""<div class="run{' g1' if g1 else ''}" id="r_{esc(uid)}">
<div class=t>{esc(r.get('日付'))} {esc(r.get('競馬場'))}　{esc(r.get('レース名'))}</div>
<div class=mut>{esc(r.get('距離表記'))}・{esc(r.get('馬場'))}・{esc(r.get('頭数'))}頭・{esc(r.get('馬番'))}番・{esc(r.get('人気'))}番人気・{esc(r.get('騎手'))}・{esc(r.get('斤量'))}kg・{esc(r.get('馬体重'))}</div>
<div class=big><div><small>着順</small><b>{esc(r.get('着順'))}</b></div><div><small>走破タイム</small><b>{esc(r.get('走破タイム'))}</b></div>
<div><small>上がり3F</small><b>{esc(r.get('上がり3F'))}</b></div><div><small>上がり順位</small><b>{ar_txt}</b></div></div>
<div class=mut>着差 {esc(r.get('着差')) or '—'}（勝ち馬・2着馬：{esc(r.get('勝ち馬(2着馬)')) or '—'}）・通過 {esc(r.get('通過')) or '—'}・{pace}</div>{laps}
{'' if rid else ('<div class=mut>海外・地方：JRA 戦績表の表記のまま（結果ページがないので通過・上がり・着差は出していない）。</div>' if r.get('出典') == 'JRA' else '<div class=mut>海外レース：レース名・タイム・着差は netkeiba 馬柱の表記のまま（名前の省略あり。国内形式に換算していない。記録方式が違うことがある）。</div>')}
<div class=tags>{''.join(f'<span>{t}</span>' for t in tags)}</div>
<div>{' ・ '.join(links)}</div><div class=mut>{check_txt}</div>{memo_html}</div>"""


LONG = r'芝(2[2-9]|[3-9])\d\d'  # 芝2200m以上


def summary_cells(runs):
    d = runs['距離表記'].astype(str)
    parts = [runs, runs.loc[d.str.startswith('芝')], runs.loc[runs['競馬場'].eq('中山')], runs.loc[d.str.match(LONG)],
             runs.loc[runs['競馬場'].eq('中山') & d.eq('芝2500')]]
    return ''.join(f'<td>{record(p)}</td>' for p in parts) + '</tr>'


def horse_section(h, runs, tend, common_keys, opponents, memo=True):
    hid = h['馬ID']
    full = 'JRA' in str(h.get('戦績', ''))
    ns = len(started(runs))
    lab = (f'全{ns}戦' if full else f'近{ns}戦') + (f'（ほかに取消・除外{len(runs) - ns}）' if len(runs) > ns else '')
    cells = summary_cells(runs)
    head = f"""<h2 id="h_{hid}">{esc(h.get('馬番') or '')}{' ' if h.get('馬番') else ''}{esc(h['馬名'])}</h2>
<div class=box><div class=scroll><table>
<tr><th>性齢</th><td class=l>{esc(h['性齢'])}</td><th>斤量</th><td class=l>{esc(h['斤量'])}</td></tr>
<tr><th>父</th><td class=l>{esc(h['父'])}</td><th>母</th><td class=l>{esc(h['母'])}</td></tr>
<tr><th>母父</th><td class=l>{esc(h['母父'])}</td><th>厩舎</th><td class=l>{esc(h['厩舎'])}（JRA：{esc(h['調教師（JRA）']) or '記載なし'}）</td></tr>
<tr><th>騎手</th><td class=l colspan=3>{esc(h['騎手（想定）'])}（{'出走表の騎手' if '確定' in str(h.get('暫定')) else '出走表の想定。確定前'}）</td></tr>
<tr><th>決定順</th><td class=l colspan=3>{esc(h['決定順'])}（{esc(h['区分'])}）・{esc(h['暫定'])}{'・境界' if h['境界'] else ''}</td></tr>
<tr><th>馬ページ</th><td class=l colspan=3>{f'<a href="{esc(h.get("JRAページ"))}" target="_blank" rel="noopener">JRA 競走馬情報</a>・' if h.get('JRAページ') else ''}<a href="{HORSE_URL}{hid}/" target="_blank" rel="noopener">netkeiba（馬ID {hid}）</a></td></tr>
{f'<tr><th>通算（JRA）</th><td class=l colspan=3>{esc(h.get("通算（JRA）"))}（1着-2着-3着-4着以下。行から数えた成績と一致を確認）</td></tr>' if full else ''}
</table></div>
<div class=mut>{'下の数字は JRA 公式の<b>全戦績</b>（海外・地方を含む）から数えた。' if full else f'通算成績・芝・中山・芝2200m以上・中山芝2500mの全成績は<b>未取得</b>（JRA にページがなく、netkeiba の馬ページも取得できないため）。下の数字は<b>近{len(runs)}走だけ</b>です。'}</div>
<div class=scroll><table><tr><th>{lab}</th><th>芝</th><th>中山</th><th>芝2200m以上</th><th>中山芝2500m</th></tr>
<tr>{cells}</table></div></div>"""
    cards = ''.join(run_card(r, common_keys, hid, memo) for r in runs.to_dict('records'))
    opp = ''
    if len(opponents):
        opp = ('<h3>他の出走馬との対戦</h3><div class="box scroll"><table><tr><th>相手</th><th>対戦</th><th>先着</th><th>後着</th></tr>'
               + ''.join(f"<tr><td class=l><a href=\"#h_{esc(o['相手ID'])}\">{esc(o['相手'])}</a></td><td>{o['対戦']}</td><td>{o['先着']}</td><td>{o['後着']}</td></tr>" for o in opponents.to_dict('records'))
               + '</table><div class=mut>先着・後着は着順だけの事実で、優劣を示すものではない。</div></div>')
    return (head + f"<h3>戦績（最新が上・{lab}）</h3>" + cards
            + f"<h3>傾向（{'全戦績' if full else '近走'}から数えた事実）</h3>" + '<div class=box><ul>' + ''.join(f'<li>{esc(t)}</li>' for t in tend) + '</ul></div>' + opp)


STORAGE_JS = """<script>
(function(){function g(k){try{return localStorage.getItem(k)}catch(e){return null}}function s(k,v){try{localStorage.setItem(k,v)}catch(e){}}
document.querySelectorAll('[data-k]').forEach(function(el){var k='arima26_'+el.dataset.k,v=g(k);
if(el.type==='checkbox'){el.checked=v==='1';el.addEventListener('change',function(){s(k,el.checked?'1':'0')})}
else{if(v)el.value=v;el.addEventListener('input',function(){s(k,el.value)})}});
var b=document.getElementById('export');if(b)b.addEventListener('click',function(){var out=[];document.querySelectorAll('[data-k]').forEach(function(el){
var v=el.type==='checkbox'?(el.checked?'視聴済み':''):el.value;if(v){var c=el.closest('.run');out.push((c?c.querySelector('.t').innerText:'')+' / '+(el.previousElementSibling&&el.previousElementSibling.className==='mut'?el.previousElementSibling.innerText:'')+'：'+v)}});
var t=out.join('\\n')||'（メモなし）';if(navigator.clipboard)navigator.clipboard.writeText(t);document.getElementById('exported').value=t})})();
</script>"""


def page(title, body, js=True):
    return (f'<!doctype html><html lang=ja><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">'
            f'<title>{esc(title)}</title><style>{STYLE}</style></head><body>{body}{STORAGE_JS if js else ""}</body></html>')


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--entries', required=True)
    ap.add_argument('--past')
    ap.add_argument('--horses', required=True)
    ap.add_argument('--results')
    ap.add_argument('--order', required=True)
    ap.add_argument('--title', default='有馬記念')
    ap.add_argument('--note', default='')
    ap.add_argument('--out', required=True)
    ap.add_argument('--jra-horses', help='JRA 競走馬情報ページの取得ログ（JSON）。あれば全戦績を使う')
    ap.add_argument('--jra-results', help='JRA レース結果ページの取得ログ（JSON）')
    ap.add_argument('--final', action='store_true', help='出走馬確定後（entries の出走予定の馬だけを確定として扱う）')
    a = ap.parse_args(argv)
    out = Path(a.out)
    (out / '馬別').mkdir(parents=True, exist_ok=True)
    jra, jra_page = None, {}
    if a.jra_horses:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import jra_career
        base = Path(a.jra_horses).parent.parent
        res = {}
        if a.jra_results:
            rb = Path(a.jra_results).parent.parent
            res = {k: str(rb / v['file']) for k, v in json.loads(Path(a.jra_results).read_text(encoding='utf-8')).items() if v.get('status') == '200'}
        jra = {}
        for h in json.loads(Path(a.jra_horses).read_text(encoding='utf-8')):
            n, runs, total = jra_career.career(base / h['file'], res)
            if n and not runs.empty:
                jra[n] = (runs.assign(出典='JRA'), total)
                jra_page[n] = h['url']
    by_rid = {jra_career.race_id(k): (k, f) for k, f in res.items()} if a.jra_horses else None
    H, R, CH = build(a.entries, a.past, a.horses, a.results, a.order, jra, by_rid)
    H['JRAページ'] = H['馬名'].map(jra_page).fillna('')
    H = provisional(H)
    if a.final:
        H['暫定'] = '確定16頭'
        H['境界'] = False
    C = common_races(R, H)
    R = R.merge(C[['馬名', '日付', 'レース名', '_key']], on=['馬名', '日付', 'レース名'], how='left') if len(C) else R.assign(_key=None)
    common_keys = C.groupby('_key')['馬名'].nunique().to_dict()
    names = list(H['馬名'])
    M = matrix(C, names)
    ids = dict(zip(H['馬名'], H['馬ID']))
    M['相手ID'] = M['相手'].map(ids)
    if a.final and H['馬番'].astype(str).str.fullmatch(r'\d+').all():
        H = H.assign(_b=pd.to_numeric(H['馬番'])).sort_values('_b').drop(columns='_b')
    else:
        H = H.sort_values(['暫定', '決定順'], key=lambda s: s.map({'暫定16頭': 0, '確定16頭': 0, '控え': 1}) if s.name == '暫定' else
                      pd.to_numeric(s.str.replace('外', '10.5'), errors='coerce'))
    # 総合比較（近走の中だけ）
    comp = []
    for h in H.to_dict('records'):
        r = started(R.loc[R['馬名'].eq(h['馬名'])])
        f = pd.to_numeric(r['着順'], errors='coerce')
        n = len(r)
        pct = lambda x: f'{x / n * 100:.0f}%' if n else '—'  # noqa: E731
        ar = r['上がり順位（算出値）'].dropna()
        pos = []
        for x in r.itertuples(index=False):
            first, heads = re.match(r'^(\d+)', str(x.通過 or '')), to_int(x.頭数)
            if first and heads:
                pos.append(int(first[1]) / heads)
        posl = '—' if not pos else ('前方' if sum(pos) / len(pos) <= 1 / 3 else '後方' if sum(pos) / len(pos) > 2 / 3 else '中団') + f'（{len(pos)}走平均 {sum(pos) / len(pos):.2f}）'
        comp.append({'馬名': h['馬名'], '戦績': h['戦績'], '出走数': n, '勝率': pct((f == 1).sum()), '連対率': pct((f <= 2).sum()),
                     '複勝率': pct((f <= 3).sum()), '中山': record(r.loc[r['競馬場'].eq('中山')]),
                     '芝2200m以上': record(r.loc[r['距離表記'].astype(str).str.match(LONG)]),
                     '良馬場': record(r.loc[r['馬場'].eq('良')]), '道悪（稍重・重・不良）': record(r.loc[r['馬場'].isin(['稍', '稍重', '重', '不', '不良'])]),
                     '位置取り': posl, '上がり3位以内（算出値）': f'{int(ar.le(3).sum())}/{len(ar)}' if len(ar) else '—',
                     '登録馬との対戦': int(M.loc[M['馬'].eq(h['馬名']), '対戦'].sum()) if len(M) else 0,
                     '直近レース': f"{r.iloc[0]['日付']} {r.iloc[0]['レース名']}" if n else '—'})
    P = pd.DataFrame(comp)
    # CSV
    R.drop(columns=['_key'], errors='ignore').to_csv(out / ('戦績_全走.csv' if jra else '戦績_近走.csv'), index=False, encoding='utf-8-sig')
    CH.to_csv(out / '照合_項目別.csv', index=False, encoding='utf-8-sig')
    C.drop(columns=['_rank'], errors='ignore').to_csv(out / '共通レース.csv', index=False, encoding='utf-8-sig')
    M.to_csv(out / '対戦マトリクス.csv', index=False, encoding='utf-8-sig')
    P.to_csv(out / '総合比較.csv', index=False, encoding='utf-8-sig')
    H.to_csv(out / '対象馬.csv', index=False, encoding='utf-8-sig')
    # 統合HTML
    toc = ''.join(f"<a href=\"#h_{h['馬ID']}\">{esc(h.get('馬番') or '')} {esc(h['馬名'])}<small>{esc(h['決定順'])}・{esc(h['区分'])}{'・境界' if h['境界'] else ''}</small></a>"
                  for h in H.to_dict('records') if h['暫定'] in ('暫定16頭', '確定16頭'))
    toc2 = ''.join(f"<a href=\"#h_{h['馬ID']}\">{esc(h['馬名'])}<small>{esc(h['決定順'])}・{esc(h['区分'])}{'・境界' if h['境界'] else ''}</small></a>"
                   for h in H.to_dict('records') if h['暫定'] == '控え')
    sections = []
    for h in H.to_dict('records'):
        runs = R.loc[R['馬名'].eq(h['馬名'])]
        opp = M.loc[M['馬'].eq(h['馬名'])].sort_values('対戦', ascending=False) if len(M) else M
        sec = horse_section(h, runs, tendencies(runs), common_keys, opp)
        sections.append(sec + '<p class=noprint><a href="#top">↑目次へ</a></p>')
        fn = f"{str(h['馬番']).zfill(2)}" if a.final and str(h.get('馬番') or '').isdigit() else (h['決定順'].zfill(2) if str(h['決定順']).isdigit() else '外')
        (out / '馬別' / f"{fn}_{h['馬名']}.html").write_text(
            page(f"{h['馬名']}（{a.title} 研究資料）", f'<p class=mut>{esc(a.title)} 映像研究資料・{esc(a.note)}</p>' + horse_section(h, runs, tendencies(runs), common_keys, opp, memo=False), js=False),
            encoding='utf-8')
    common_html = []
    for key, g in C.groupby('_key', sort=False):
        f = g.iloc[0]
        anchor = re.sub(r'[^0-9A-Za-z]', '_', key)
        rows = ''.join(f"<tr><td>{esc(x['着順'])}</td><td class=l><a href=\"#h_{esc(x['馬ID'])}\">{esc(x['馬名'])}</a></td><td>{esc(x['走破タイム'])}</td><td>{esc(x['着差'])}</td>"
                       f"<td>{esc(x['上がり3F'])}</td><td>{'—' if pd.isna(x['上がり順位（算出値）']) else int(x['上がり順位（算出値）'])}</td><td>{esc(x['通過'])}</td><td>{esc(x['馬番'])}</td><td>{esc(x['斤量'])}</td></tr>"
                       for x in g.to_dict('records'))
        link = f"<a href=\"{RACE_URL}{esc(f['レースID'])}\" target=_blank rel=noopener>netkeiba 結果</a>" if f['照合方法'] == 'レースID' else '<span class=mut>レースIDなし（海外）</span>'
        common_html.append(f"""<div class=box id="c_{anchor}"><div class=t><b>{esc(f['日付'])} {esc(f['競馬場'])}　{esc(f['レース名'])}</b></div>
<div class=mut>{esc(f['距離表記'])}・{esc(f['馬場'])}・{esc(f['頭数'])}頭・ペース 未取得・照合：{esc(f['照合方法'])}・{link}</div>
<div class=scroll><table><tr><th>着順</th><th>馬名</th><th>走破タイム</th><th>着差</th><th>上がり3F</th><th>上がり順位<br>（算出値）</th><th>通過</th><th>馬番</th><th>斤量</th></tr>{rows}</table></div></div>""")
    mat_names = [n for n in names if n in set(M['馬'])] if len(M) else []
    mat = ''
    if mat_names:
        head = ''.join(f'<th>{esc(n[:4])}</th>' for n in mat_names)
        body = ''
        for a_ in mat_names:
            cells = ''
            for b_ in mat_names:
                m = M.loc[M['馬'].eq(a_) & M['相手'].eq(b_)]
                cells += '<td>·</td>' if a_ == b_ or m.empty else f"<td>{int(m['先着'].iloc[0])}-{int(m['後着'].iloc[0])}</td>"
            body += f'<tr><th>{esc(a_)}</th>{cells}</tr>'
        mat = f'<div class="box scroll"><table><tr><th>行の馬の 先着-後着</th>{head}</tr>{body}</table><div class=mut>近走の中で同じレースに出た回数だけ。「·」は対戦なし。先着は着順だけの事実で、優劣ではない。</div></div>'
    comp_html = '<div class="box scroll"><table><tr>' + ''.join(f'<th>{esc(c)}</th>' for c in P.columns) + '</tr>' + ''.join(
        '<tr>' + ''.join(f'<td class=l>{esc(v)}</td>' if k in ('馬名', '直近レース') else f'<td>{esc(v)}</td>' for k, v in row.items()) + '</tr>' for row in P.to_dict('records')) + '</table>'
    comp_html += ('<div class=mut>JRA 公式の全戦績（海外・地方を含む）で数えた（JRA にページがない馬は近走のみ。「戦績」列を参照）。率は出走数が少ないとぶれる。上がり順位は JRA の結果ページの推定上りから算出した値。独自の指数や予想順位は入れていない。</div></div>' if jra else '') + ('' if jra else '<div class=mut>すべて各馬の近走（馬柱の最大5走）だけで数えた。出走数が少ないので率は大きくぶれる。上がり順位は結果ページの全出走馬の上がりから算出した値（取れたレースだけ）。独自の指数や予想順位は入れていない。</div></div>')
    ver = CH.groupby(['項目', '状態']).size().unstack(fill_value=0)
    ver_html = '<div class="box scroll"><table><tr><th>項目</th>' + ''.join(f'<th>{esc(c)}</th>' for c in ver.columns) + '</tr>' + ''.join(
        f'<tr><td class=l>{esc(i)}</td>' + ''.join(f'<td>{v}</td>' for v in row) + '</tr>' for i, row in ver.iterrows()) + '</table></div>'
    bad = CH.loc[CH['状態'].eq('不一致')]
    bad_html = ('<div class="box scroll"><table><tr><th>馬名</th><th>日付</th><th>レース</th><th>項目</th><th>馬柱</th><th>結果ページ</th></tr>' + ''.join(
        f"<tr><td class=l>{esc(x['馬名'])}</td><td>{esc(x['日付'])}</td><td class=l>{esc(x['レース名'])}</td><td>{esc(x['項目'])}</td><td>{esc(x['馬柱の値'])}</td><td>{esc(x['結果ページの値'])}</td></tr>"
        for x in bad.to_dict('records')) + '</table></div>') if len(bad) else '<div class=box>不一致はなかった。</div>'
    nores = R.loc[R['照合'].eq('照合不可'), ['馬名', '日付', '競馬場', 'レース名']]
    nores_html = (f'<div class="box"><details><summary>{len(nores)}走（開く）</summary><ul>' + ''.join(f"<li>{esc(x['馬名'])}：{esc(x['日付'])} {esc(x['競馬場'])} {esc(x['レース名'])}</li>" for x in nores.to_dict('records'))
                  + '</ul></details></div>') if len(nores) else ''
    n_common = C['_key'].nunique()
    if jra:
        part = H.loc[~H['戦績'].astype(str).str.contains('JRA'), '馬名'].tolist()
        warn = ('<div class="box key"><b>出典</b>：戦績は JRA 公式「競走馬情報」の<b>全戦績</b>（海外・地方を含む）と、各レースの JRA「レース結果」（通過順・推定上り・タイム・ハロンタイム・上り）。'
                '各馬の通算は、戦績の行から数えた成績が JRA の通算成績と一致することを確かめた。netkeiba 馬柱（近5走）とも同じレースで項目ごとに突き合わせた（データ検証）。</div>'
                '<div class="box warn"><b>取れていないもの</b><ul>'
                + (f"<li>{esc('、'.join(part))}：JRA にページがない（外国馬）。netkeiba 馬柱の<b>近5走だけ</b>。</li>" if part else '')
                + '<li>海外・地方の走：JRA に結果ページがないので、通過・上がり・着差は出していない。</li>'
                '<li>上がり順位：JRA が出している値ではなく、結果ページの推定上りから<b>算出</b>した値。</li>'
                '<li>ペース判定（S/M/H）：していない。上りとハロンタイムだけ載せた。</li>'
                '<li>映像リンク：netkeiba 馬柱に載っていた近5走のリンクだけ。映像があるかは確かめていない。JRA の映像は探していない。</li></ul></div>')
    else:
        warn = '''<div class="box warn"><b>この資料で取れていないもの</b><ul>
<li>各馬の<b>デビューからの全戦績・通算成績</b>：netkeiba の馬ページ（db.netkeiba.com）が 2026-12-09 から取得できないため未取得。戦績は出走表の馬柱に載る<b>近5走まで</b>。</li>
<li>ペース・ラップ：db.sp.netkeiba.com が 403 のため未取得。</li>
<li>上がり順位：netkeiba の結果ページの全出走馬の上がりから<b>算出</b>（取れたレースだけ。海外は出していない）。</li>
<li>映像リンク：馬柱に載っている netkeiba の映像ページへのリンクだけ。映像があるかは確かめていない。</li></ul></div>'''
    status = ('<div class="box key"><b>出走馬</b>：12/24 に出走16頭が確定（出走表で確認）。馬番は土曜に決まる。</div>' if a.final else
              '<div class="box key"><b>出走馬について</b>：まだ確定していない（<b>暫定版</b>）。JRA の出走馬決定順一覧（特別登録、2026-12-13 付）から、ファン投票上位10頭・外国馬・決定賞金順で16頭を暫定とした。外国馬（ゴリアット）を優先として数えたので、境界の馬に「境界」と付けた。確定後は対象を入れ替えて作り直す。</div>')
    warn += status
    body = f"""<div id=top></div><h1>{esc(a.title)}　レース映像研究資料</h1>
<p class=mut>{esc(a.note)}</p>
{warn}
<h2 style="font-size:18px">{'出走16頭（確定）' if a.final else '暫定16頭'}</h2><div class=toc>{toc}</div>
{'' if a.final else f'<h2 style="font-size:18px">控え（登録のみ）</h2><div class=toc>{toc2}</div>'}
<p><a href="#common">⚔ 共通レース比較（{n_common}レース）</a>・<a href="#matrix">対戦マトリクス</a>・<a href="#compare">総合比較</a>・<a href="#verify">データ検証</a>・<a href="#memo">メモの書き出し</a></p>
<div class=box><b>記号</b>：★G1　◆中山　◎芝2300〜2700m　▼道悪（重・不良）　↑上がり3位以内（算出値）　⚔共通レース。色だけでなく記号でも示している。「好走・凡走」の判断はしていない。</div>
{''.join(sections)}
<h2 id=common>共通レース比較</h2><p class=mut>対象の{'全戦績' if jra else '近走'}で、同じレースID（海外は日付・競馬場・レース名）に2頭以上が出たレース。着順の順。</p>{''.join(common_html)}
<h2 id=matrix>対戦マトリクス</h2>{mat}
<h2 id=compare>総合比較（{'全戦績・JRA' if jra else '近走だけ'}）</h2>{comp_html}
<h2 id=verify>データ検証</h2><p class=mut>{'JRA 公式の値（戦績表・結果ページ）を、netkeiba の馬柱（出走表の近5走）の値と、同じレースIDの走で項目ごとに突き合わせた件数。2つの別の出典が一致するかを見ている。表の「馬柱の値」＝netkeiba、「結果ページの値」＝JRA。' if jra else '馬柱（出走表の近5走）の値を、netkeiba の結果ページ（レースID指定で取得）の値と項目ごとに照合した件数。'}</p>{ver_html}
<h3>不一致</h3>{bad_html}
<h3>結果ページと照合できなかった走</h3>{nores_html}
<h2 id=memo>メモの書き出し</h2><div class="box noprint">チェックとメモはこの端末のブラウザにだけ保存されます（消えることがあります）。下のボタンで全メモをテキストにしてコピーできます。<br>
<button id=export style="font-size:16px;padding:8px 14px;margin:6px 0">メモをまとめてコピー</button><textarea id=exported readonly></textarea></div>
"""
    (out / f'{a.title}_研究資料.html').write_text(page(f'{a.title} 研究資料', body), encoding='utf-8')
    print(H[['決定順', '馬名', '暫定', '境界', '近走の数']].to_string(index=False))
    print('共通レース', n_common, '照合', CH['状態'].value_counts().to_dict())


if __name__ == '__main__':
    main()
