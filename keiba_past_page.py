"""出走表の「馬柱」ページ（race.netkeiba.com/race/shutuba_past.html）から、各馬の近走（最大5走）を読む。

db.netkeiba.com の馬の成績ページが取得できないとき（2026-12-09 以降 CloudFront が 403）の代わり。
出力は db の成績表（keiba_core.get_results）と同じ列名にそろえ、convert_auto・prepare でそのまま使えるようにする。
読めない項目は空のまま残す（推測で埋めない）。近走は最大5走なので、直近10走を使う予想とは入力が違う。
"""
from __future__ import annotations

import re

import pandas as pd
from bs4 import BeautifulSoup

PAST_URL = 'https://race.netkeiba.com/race/shutuba_past.html?race_id='
NAR_PAST_URL = 'https://nar.netkeiba.com/race/shutuba_past.html?race_id='  # 地方（同じ作り）
COLUMNS = ['日付', '開催', 'レース名', '頭 数', '枠 番', '馬 番', '人 気', '着 順', '騎手', '斤 量', '距離', '馬 場', 'タイム',
           '着差', '通過', '上り', '馬体重', '勝ち馬(2着馬)', 'レースID', '馬名', '馬ID', '格付け根拠', 'レース格', '取得元']
GOING = {'良': '良', '稍': '稍', '稍重': '稍', '重': '重', '不': '不', '不良': '不'}  # db の成績表と同じ1文字の表記
STATUS = {'取': '取消', '除': '除外', '中': '中止', '失': '失格'}


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)) if node is not None else ''


def _finish(cell, text):
    """着順：td の Ranking_N、または Num 表示。取消・除外・中止などの文字はそのまま。"""
    for cls in cell.get('class') or []:
        hit = re.fullmatch(r'Ranking_(\d+)', cls)
        if hit:
            return hit[1]
    num = cell.select_one('.Num')
    if num is not None and _text(num):
        shown = _text(num)
        return STATUS.get(shown, shown)
    hit = re.search(r'(取消|除外|中止|失格|降着)', text)
    return hit[1] if hit else ''


def parse_cell(cell):
    """馬柱の1マス → 1走（dict）。日付が読めないマス（空欄・休養）は None。"""
    text = _text(cell)
    day = re.search(r'(20\d{2})\.(\d{1,2})\.(\d{1,2})\s*([^\s\d]+)?', text)
    if not day:
        return None
    link = cell.select_one('a[href*="race_id="], a[href*="/race/"]')
    rid = re.search(r'(?:race_id=|/race/)(\d{12})', link.get('href', '')) if link else None
    name = _text(link) if link is not None else ''
    grade = ' '.join(str(t.get(a, '')) for t in cell.select('[title], [alt]') for a in ('title', 'alt') if t.get(a))
    grade += ' ' + ' '.join('G' + m[1] for t in cell.find_all(True)
                            for m in [re.search(r'(?:gradetype|grade)[_-]?([123])\b', ' '.join(t.get('class', [])), re.I)] if m)
    course = re.search(r'(芝|ダ|障)\s*(\d{3,4})', text)
    going = re.search(r'(?<![\u4e00-\u9fff])(稍重|不良|良|稍|重|不)(?![\u4e00-\u9fff])', text[course.end():] if course else text)
    field = re.search(r'(\d{1,2})\s*頭', text)
    num = re.search(r'(\d{1,2})\s*番', text)
    pop = re.search(r'(\d{1,2})\s*人', text)
    time = re.search(r'(\d:\d{2}\.\d)', text)
    passing = re.search(r'(\d{1,2}(?:-\d{1,2}){0,3})\s*[\(（]\s*(\d{2}\.\d)\s*[\)）]', text)
    weight = re.search(r'(\d{3})\s*[\(（]\s*([+-]?\d+|前計不|計不)\s*[\)）]', text)
    carried = re.search(r'(?<![\d.])(\d{2}\.\d)(?![\d.])(?!\s*[\)）])', text[pop.end():] if pop else '')
    jockey = re.search(r'\d{1,2}\s*人\s*(\S+?)\s+\d{2}\.\d', text)
    winner = cell.select_one('.Data07')
    margin = re.search(r'[\(（]\s*(-?\d+\.\d)\s*[\)）]', _text(winner)) if winner is not None else None
    from keiba_core import classify_grade
    grade_text = (name + ' ' + grade).strip()
    return {'日付': f'{day[1]}/{int(day[2]):02d}/{int(day[3]):02d}', '開催': (day[4] or '').strip(), 'レース名': name,
            '頭 数': field[1] if field else '', '枠 番': '', '馬 番': num[1] if num else '', '人 気': pop[1] if pop else '',
            '着 順': _finish(cell, text), '騎手': jockey[1] if jockey else '', '斤 量': carried[1] if carried else '',
            '距離': f'{course[1]}{course[2]}' if course else '', '馬 場': GOING.get(going[1], '') if going else '',
            'タイム': time[1] if time else '', '着差': margin[1] if margin else '',
            '通過': passing[1] if passing else '', '上り': passing[2] if passing else '',
            '馬体重': f'{weight[1]}({weight[2]})' if weight else '', '勝ち馬(2着馬)': re.sub(r'[\(（].*$', '', _text(winner)).strip() if winner is not None else '',
            'レースID': rid[1] if rid else '', '格付け根拠': grade_text, 'レース格': classify_grade(grade_text), '取得元': '馬柱'}


def parse_past_page(html):
    """馬柱ページ全体 → (近走の表, 馬ID→馬名)。近走が0走の馬も馬ID→馬名には入る（新馬など）。"""
    from keiba_v22_collect import entry_rows
    soup = BeautifulSoup(html, 'html.parser')
    rows, horses = [], {}
    for tr in entry_rows(soup):
        link = tr.select_one('a[href*="/horse/"]')
        hit = re.search(r'/horse/(\d{10})', link.get('href', '')) if link else None
        if not hit:
            continue
        hid, name = hit[1], _text(link)
        horses[hid] = name
        for cell in tr.select('td.Past'):
            run = parse_cell(cell)
            if run:
                rows.append(run | {'馬名': name, '馬ID': hid})
    return pd.DataFrame(rows, columns=COLUMNS), horses
