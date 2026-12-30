"""JRA 公式のレース結果ページ（accessS の sde）から、ラボの収集フォルダ（keiba_backtest と同じ形）を作る。

netkeiba の馬ページが取れない間（2026-12-09〜）に、各馬の全戦績を JRA の結果ページから組み立てるためのもの
（docs/accuracy/00 の 2026-12-30 追記「jra-full」）。

- races/<レースID>.json・.csv：対象期間（--start〜--end）のレース。払戻も入れる。
- horses/horse_<馬ID>.csv：対象レースに出た馬の、取得したすべての結果ページに出てくる走（馬柱と同じ列）。
  海外・地方の走、取得範囲より前の走は入らない。
- 生データ（HTML）は GitHub に置かない。

使い方: python -I scripts/jra_archive.py --pages <sde の HTML フォルダ> --start 2025-12-06 --end 2026-02-28 --out <出力>
"""
import argparse
import json
import re
import sys
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
VENUES = {'01': '札幌', '02': '函館', '03': '福島', '04': '新潟', '05': '東京', '06': '中山', '07': '中京',
          '08': '京都', '09': '阪神', '10': '小倉'}
GRADE = {'GⅠ': 'G1', 'GⅡ': 'G2', 'GⅢ': 'G3', 'JpnⅠ': 'G1', 'JpnⅡ': 'G2', 'JpnⅢ': 'G3', 'L': 'L'}
ROMAN = {'G1': 'GI', 'G2': 'GII', 'G3': 'GIII'}
GOING = {'良': '良', '稍重': '稍', '重': '重', '不良': '不'}
PAY = {'3連複': '三連複', '3連単': '三連単'}


def read_text(path):
    b = Path(path).read_bytes()
    for enc in ('utf-8', 'shift_jis', 'cp932'):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode('utf-8', errors='replace')


def race_id(stem):
    """ファイル名（場2 年4 回2 日2 R2）→ netkeiba と同じ並びのレースID（年 場 回 日 R）。"""
    stem = stem[2:] if re.fullmatch(r'\d{22}', stem) else stem  # 「10」+場年回日R+日付（CNAME の並び）
    m = re.fullmatch(r'(\d{2})(\d{4})(\d{2})(\d{2})(\d{2})', stem[:12])
    return m.group(2) + m.group(1) + m.group(3) + m.group(4) + m.group(5) if m else None


def secs(t):
    m = re.fullmatch(r'(?:(\d+):)?(\d+(?:\.\d)?)', str(t).strip())
    return (int(m.group(1) or 0) * 60 + float(m.group(2))) if m else None


def parse(path):
    """1レース → (情報 dict, 出走馬 DataFrame)。読めなければ (None, None)。"""
    s = BeautifulSoup(read_text(path), 'html.parser')
    rid = race_id(Path(path).stem)
    t = s.select_one('table')
    if not rid or t is None or s.select_one('.race_title') is None:
        return None, None
    txt = lambda sel: s.select_one(sel).get_text(' ', strip=True) if s.select_one(sel) else ''  # noqa: E731
    name_el = s.select_one('.race_title .race_name')
    name = name_el.get_text(' ', strip=True) if name_el else ''
    g = s.select_one('.race_title .grade_icon img')
    grade = GRADE.get(g.get('alt'), '') if g else ''
    cls = txt('.race_title .cell.class')
    course = txt('.race_title .cell.course')
    surf = '障' if ('障害' in course or '障害' in name or '障害' in txt('.race_title .cell.category')) else ('ダ' if 'ダート' in course else ('芝' if '芝' in course else ''))
    dist = re.search(r'([\d,]{3,6})\s*メートル', course)
    dist = int(dist.group(1).replace(',', '')) if dist else None
    date = re.search(r'(\d{4})年(\d{1,2})月(\d{1,2})日', txt('.date_line'))
    date = f'{date.group(1)}-{int(date.group(2)):02d}-{int(date.group(3)):02d}' if date else None
    baba = txt('.cell.baba')
    going = next((GOING[k] for k in ('稍重', '不良', '重', '良') if re.search(rf'(芝|ダート)\s*{k}', baba)), None)
    rows = []
    for r in t.select('tbody tr'):
        c = lambda k: r.select_one(f'td.{k}').get_text(' ', strip=True) if r.select_one(f'td.{k}') else ''  # noqa: E731
        a = r.select_one('td.horse a')
        hid = re.search(r'pw01dud\d{2}(\d{10})', a.get('href', '')) if a else None
        w = r.select_one('td.waku img')
        waku = re.search(r'枠(\d)', w.get('alt', '')) if w else None
        rows.append({'レースID': rid, '馬ID': hid.group(1) if hid else '', '馬名': c('horse').replace(' ', ''),
                     '着順原文': c('place'), '枠': waku.group(1) if waku else '', '馬番': c('num'), '性齢': c('age'),
                     '斤量': c('weight'), '騎手': c('jockey').replace(' ', ''), 'タイム': c('time'), '着差': c('margin'),
                     '人気': c('pop'), '後3F': c('f_time'),
                     '通過': '-'.join(x.get_text(strip=True) for x in r.select('td.corner li') if x.get_text(strip=True)),
                     '馬体重': c('h_weight')})
    df = pd.DataFrame(rows)
    if df.empty:
        return None, None
    pay = []
    for li in s.select('.refund_area li'):
        dt = li.select_one('dt')
        if not dt:
            continue
        kind = PAY.get(dt.get_text(strip=True), dt.get_text(strip=True))
        for ln in li.select('.line'):
            n, y = ln.select_one('.num'), ln.select_one('.yen')
            if n and y:
                pay.append({'券種': kind, '組番': n.get_text(strip=True),
                            '払戻': int(re.sub(r'\D', '', y.get_text()) or 0), '原文': ln.get('aria-label', '')})
    # 収集フォルダ（keiba_eval.Backtest）が読む形。クラスは classify_class が読める表記で条件欄2 に入れる。
    label = {'オープン': 'オープン'}.get(cls, cls)
    info = {'レースID': rid, 'レース名': name + (' (L)' if grade == 'L' else ''), '条件欄2': f'{VENUES.get(rid[4:6], "")} {txt(".cell.category")} {label}',
            'グレード表示': {'G1': 'Icon_GradeType1 ', 'G2': 'Icon_GradeType2 ', 'G3': 'Icon_GradeType3 '}.get(grade, ''),
            'コース': surf, '距離': dist, '馬場': going, '開催日': date, '頭数': int(df['着順原文'].ne('').sum()),
            '払戻': pay, '取得元': 'JRA公式', '形式': 'keiba-backtest-v1', '格': grade, 'クラス表記': cls}
    return info, df


def history_rows(info, df):
    """1レースの出走馬 → 馬柱と同じ列の行（各馬の戦績の1行）。着差は秒（勝ち馬は2着との差をマイナスで）。"""
    t = df['タイム'].map(secs)
    fin = pd.to_numeric(df['着順原文'], errors='coerce')
    win, second = t[fin.eq(1)].min(), t[fin.eq(2)].min()
    gap = (t - win).round(1)
    gap[fin.eq(1)] = round(win - second, 1) if pd.notna(second) and pd.notna(win) else 0.0
    grade = info['格']
    cls = info['クラス表記']
    suffix = f' {ROMAN[grade]}' if grade in ROMAN else (' (L)' if grade == 'L' else (' (OP)' if cls == 'オープン' else f' {cls}'))
    name = (info['レース名'].replace(' (L)', '') or cls) + suffix
    out = pd.DataFrame({
        '日付': pd.to_datetime(info['開催日']).strftime('%Y/%m/%d'), '開催': VENUES.get(info['レースID'][4:6], ''),
        'レース名': name, '頭 数': info['頭数'], '枠 番': df['枠'], '馬 番': df['馬番'], '人 気': df['人気'],
        '着 順': df['着順原文'], '騎手': df['騎手'], '斤 量': df['斤量'],
        '距離': f"{info['コース']}{info['距離']}", '馬 場': info['馬場'] or '', 'タイム': df['タイム'],
        '着差': gap.where(fin.notna()), '通過': df['通過'], '上り': df['後3F'], '馬体重': df['馬体重'],
        'レースID': info['レースID'], '馬名': df['馬名'], '馬ID': df['馬ID'],
        '勝ち馬(2着馬)': '', '格付け根拠': name, 'レース格': grade if grade in ROMAN else 'その他', '取得元': 'JRA公式'})
    return out


def build(pages, start, end, out):
    out = Path(out)
    (out / 'races').mkdir(parents=True, exist_ok=True)
    (out / 'horses').mkdir(parents=True, exist_ok=True)
    hist, targets, bad = [], [], []
    for p in sorted(Path(pages).glob('*.html')):
        info, df = parse(p)
        if info is None or not info['開催日']:
            bad.append(p.name)
            continue
        hist.append(history_rows(info, df))
        if start <= info['開催日'] <= end and info['コース'] in ('芝', 'ダ'):
            targets.append(info['レースID'])
            (out / 'races' / f"{info['レースID']}.json").write_text(json.dumps(info, ensure_ascii=False), encoding='utf-8')
            df.to_csv(out / 'races' / f"{info['レースID']}.csv", index=False, encoding='utf-8-sig')
    h = pd.concat(hist, ignore_index=True) if hist else pd.DataFrame()
    wanted = set()
    for rid in targets:
        wanted |= set(pd.read_csv(out / 'races' / f'{rid}.csv', dtype=str)['馬ID'].dropna())
    h = h.loc[h['馬ID'].isin(wanted)]
    for hid, g in h.groupby('馬ID'):
        g.sort_values('日付', ascending=False).to_csv(out / 'horses' / f'horse_{hid}.csv', index=False, encoding='utf-8-sig')
    pd.DataFrame({'馬ID': sorted(wanted), '状態': '成功', '理由': 'JRA公式の結果ページから'}).to_csv(
        out / 'horses' / 'horse_log.csv', index=False, encoding='utf-8-sig')
    log = {'ページ': len(hist) + len(bad), '読めたレース': len(hist), '読めなかったページ': bad[:50], '対象レース': len(targets),
           '対象の馬': len(wanted), '期間': [start, end], '戦績の範囲': [h['日付'].min(), h['日付'].max()] if len(h) else None}
    (out / 'jra_archive_log.json').write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding='utf-8')
    return log


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--pages', required=True)
    ap.add_argument('--start', required=True)
    ap.add_argument('--end', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    print(json.dumps(build(a.pages, a.start, a.end, a.out), ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
