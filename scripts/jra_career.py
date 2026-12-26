"""JRA 公式ページ（競走馬情報・レース結果）を読んで、馬ごとの全戦績を表にする。

- 競走馬情報（accessU）：全戦績（年月日・場・レース名・格・距離・馬場・頭数・人気・着順・騎手・斤量・馬体重・タイム）。
- レース結果（accessS）：その走の馬番・通過順（コーナーごと）・推定上り・着差。勝ち馬・2着馬のタイムから着差（秒）を出す。
  上がり順位は推定上りの小さい順の順位（完走馬のみ、同タイムは同順位）。JRA が出している値ではなく算出値。
読むだけで取得はしない（取得は別に、間隔をあけて行う）。ページは Shift_JIS。
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup

GRADE = {'GⅠ': 'G1', 'GⅡ': 'G2', 'GⅢ': 'G3', 'JpnⅠ': 'G1', 'JpnⅡ': 'G2', 'JpnⅢ': 'G3', 'L': 'L'}


def soup(path):
    return BeautifulSoup(Path(path).read_bytes().decode('shift_jis', 'ignore'), 'html.parser')


def secs(t):
    m = re.fullmatch(r'(?:(\d+):)?(\d+(?:\.\d)?)', str(t).strip())
    return None if not m else int(m.group(1) or 0) * 60 + float(m.group(2))


def horse_name(s):
    el = s.select_one('span.inner > span.txt')
    m = re.match(r'(?:競走馬情報)?([^A-Za-z（(]+)', el.get_text(strip=True)) if el else None
    return m.group(1).strip() if m else None


def read_horse(path):
    """競走馬情報ページ → (馬名, 全戦績 DataFrame, 通算 [1着,2着,3着,4着以下,出走回数])。"""
    s = soup(path)
    tabs = [t for t in s.select('table') if t.select('tr')]
    head = lambda t: t.select('tr')[0].get_text(' ', strip=True)  # noqa: E731
    car = [t for t in tabs if head(t).startswith('年月日')]
    if not car:
        return horse_name(s), pd.DataFrame(), None
    rows = []
    for r in car[0].select('tr')[1:]:
        td = r.select('td')
        if len(td) < 12:
            continue
        a = td[2].select_one('a')
        g = td[2].select_one('.grade_icon img')
        rows.append({
            '日付': pd.to_datetime(td[0].get_text(strip=True), format='%Y年%m月%d日', errors='coerce'),
            '開催': td[1].get_text(strip=True), 'レース名': a.get_text(strip=True) if a else td[2].get_text(strip=True),
            '格': GRADE.get(g.get('alt'), g.get('alt')) if g else '', '距離表記': td[3].get_text(strip=True),
            '馬場': td[4].get_text(strip=True), '頭数': pd.to_numeric(td[5].get_text(strip=True), errors='coerce'),
            '人気': pd.to_numeric(td[6].get_text(strip=True), errors='coerce'), '着順表記': td[7].get_text(strip=True),
            '騎手': td[8].get_text(' ', strip=True), '斤量': td[9].get_text(strip=True), '馬体重': td[10].get_text(strip=True),
            'タイム': td[11].get_text(strip=True), '結果URL': a.get('href') if a and 'accessS' in (a.get('href') or '') else '',
            '勝ち馬(2着馬)': td[13].get_text(strip=True) if len(td) > 13 else '',
        })
    df = pd.DataFrame(rows)
    df['着順'] = pd.to_numeric(df['着順表記'], errors='coerce')
    df['レースID'] = df['結果URL'].map(race_id)
    df['面'] = df['距離表記'].str.extract(r'^(芝|ダ)', expand=False)
    df['距離'] = pd.to_numeric(df['距離表記'].str.extract(r'(\d{3,4})', expand=False), errors='coerce')
    tot = [t for t in tabs if head(t).startswith('1着 2着')]
    total = [int(c.get_text(strip=True) or 0) for c in tot[0].select('tr')[1].select('td,th')[:5]] if tot else None
    return horse_name(s), df, total


def race_id(url):
    """JRA の結果 URL（CNAME=pw01sde10 + 場2 + 年4 + 回2 + 日2 + R2 + 日付8）→ 年+場+回+日+R の12桁（netkeiba のレースIDと同じ並び）。"""
    m = re.search(r'pw01sde\d{2}(\d{2})(\d{4})(\d{2})(\d{2})(\d{2})\d{8}', str(url or ''))
    return f'{m[2]}{m[1]}{m[3]}{m[4]}{m[5]}' if m else ''


def read_result(path):
    """レース結果ページ → 馬ごとの行（着順・馬番・馬名・タイム秒・通過・推定上り・着差秒・上がり順位）と、ハロンタイム・上り。"""
    s = soup(path)
    t = s.select_one('table')
    rows = []
    for r in t.select('tr')[1:] if t else []:
        g = lambda c: (r.select_one(f'td.{c}').get_text(' ', strip=True) if r.select_one(f'td.{c}') else '')  # noqa: E731
        corner = [li.get_text(strip=True) for li in r.select('td.corner li')]
        rows.append({'着順': pd.to_numeric(g('place'), errors='coerce'), '着順表記': g('place'), '馬番': g('num'),
                     '馬名': g('horse').replace(' ', ''), 'タイム秒': secs(g('time')), '着差表記': g('margin'),
                     '通過': '-'.join(c for c in corner if c), '推定上り': pd.to_numeric(g('f_time'), errors='coerce')})
    df = pd.DataFrame(rows)
    if df.empty:
        return df, {}
    fin = df['着順'].notna()
    win = df.loc[df['着順'].eq(1), 'タイム秒'].min()
    second = df.loc[df['着順'].eq(2), 'タイム秒'].min()
    df['着差秒'] = (df['タイム秒'] - win).round(1)
    df.loc[df['着順'].eq(1), '着差秒'] = (win - second).round(1) if pd.notna(second) else 0.0
    df['上がり順位'] = df.loc[fin, '推定上り'].rank(method='min')
    info = {}
    for tb in s.select('table'):
        for tr in tb.select('tr'):
            c = [x.get_text(' ', strip=True) for x in tr.select('th,td')]
            if len(c) == 2 and c[0] in ('ハロンタイム', '上り'):
                info[c[0]] = c[1]
    return df, info


def career(horse_html, results_by_url=None):
    """全戦績にレース結果の通過・着差・上がりを結合。results_by_url: 結果URL → 保存した結果 HTML のパス。"""
    name, runs, total = read_horse(horse_html)
    if runs.empty:
        return name, runs, total
    extra = []
    for r in runs.to_dict('records'):
        p = (results_by_url or {}).get(r['結果URL'])
        e = {'馬番': None, '通過': '', '推定上り': None, '着差': None, '上がり順位': None, '結果あり': False, 'ハロンタイム': '', 'レース上り': ''}
        if p and Path(p).exists():
            df, info = read_result(p)
            me = df.loc[df['馬名'].eq(name)]
            if len(me):
                m = me.iloc[0]
                e = {'馬番': m['馬番'], '通過': m['通過'], '推定上り': m['推定上り'], '着差': m['着差秒'],
                     '上がり順位': m['上がり順位'], '結果あり': True, 'ハロンタイム': info.get('ハロンタイム', ''), 'レース上り': info.get('上り', '')}
        extra.append(e)
    runs = pd.concat([runs.reset_index(drop=True), pd.DataFrame(extra)], axis=1)
    first = runs['通過'].fillna('').str.extract(r'^(\d+)', expand=False)
    runs['位置'] = pd.to_numeric(first, errors='coerce') / runs['頭数']
    return name, runs, total
