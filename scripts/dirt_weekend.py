"""週末の JRA ダートのレースに、ダート版 dirt-v1（参考）の順位を出す（docs/accuracy/00 の 2026-12-02 追記どおり）。

本番の週末一括分析を「ダートのレースも取得」で回すと、作業フォルダに dirt_races.json・entries/<レースID>.csv・horses/ が残る。
dirt-v1 の係数は、集めた JRA ダート（2026-09-12〜11-23）全体で学習し直したもの（浦和記念と同じ）。
使い方: python scripts/dirt_weekend.py --backtest <JRAダートの収集ZIPを展開> --work <週末のラボ取得データZIPを展開> --out <出力>
     または --coef <前回の run_log_dirt.json>（同じ275レースで学習した係数をそのまま使う。収集データが手元にないとき）
点は勝つ確率ではない。新馬戦（戦績なし）は順位を出さない。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd  # noqa: E402

import keiba_eval  # noqa: E402
import keiba_model_v1 as v1  # noqa: E402
from dirt_test import params  # noqa: E402


def fit_dirt(backtest):
    import accuracy_experiment as ax
    data = ax.Data(keiba_eval.Backtest(backtest))
    memo = {}

    def cache(rid, p):
        key = (rid, p.priors.get('top3'))
        if key not in memo:
            memo[key] = data.features(rid, p)
        return memo[key]
    ids = [r for r in data.races.index if r in data.complete and not data.debut(r)]
    p = params()
    return p, ax.fit_v1(data, ids, p, cache), len(ids)


def rank_races(work, p, beta):
    from keiba_model_data import normalize_history
    from keiba_shadow import _class_of
    work = Path(work)
    infos = json.loads((work / 'dirt_races.json').read_text(encoding='utf-8'))
    raws = [pd.read_csv(f, dtype=str) for f in (work / 'horses').glob('horse_*.csv')]
    hist = normalize_history(pd.concat(raws, ignore_index=True)) if raws else pd.DataFrame()
    tables, skipped = [], []
    for info in infos:
        rid = info['レースID']
        if '新馬' in str(info.get('レース名', '')):
            skipped.append({'レースID': rid, 'レース名': info.get('レース名'), '理由': '新馬戦（戦績なし）'})
            continue
        entries = pd.read_csv(work / 'entries' / f'{rid}.csv', dtype={'馬ID': str, 'レースID': str})
        active = entries.loc[entries['状態'].eq('出走予定')]
        race = {'レースID': rid, '開催日': info['開催日'], '競馬場': info.get('競馬場'), '距離': int(info['距離']),
                'クラス': _class_of(info), '馬場': None}
        feats = v1.build_features(active, hist, race, p)
        ranking = v1.rank_race(feats, beta, p)
        score = v1.design(feats, p) @ beta
        lo, hi = score.min(), score.max()
        ranking['dirt点'] = ((score - lo) / (hi - lo) * 100).round(1) if hi > lo else 100.0
        t = ranking.merge(active[['馬ID', '馬番', '馬名', '騎手']], on='馬ID').merge(feats[['馬ID', '芝有効走数']], on='馬ID')
        t = t.rename(columns={'芝有効走数': 'ダート有効走数（直近5走中）'})
        tables.append(t.assign(日付=info['開催日'], 競馬場=info.get('競馬場'), R=int(rid[-2:]), レース名=info.get('レース名'),
                               クラス=race['クラス'], 距離=race['距離'], 発走=info.get('発走', '')).sort_values('順位'))
    return (pd.concat(tables, ignore_index=True) if tables else pd.DataFrame()), skipped


def main(argv=None):
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--backtest')
    g.add_argument('--coef', help='前回の run_log_dirt.json（係数と学習レース数を読む）')
    ap.add_argument('--work', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.coef:
        import numpy as np
        saved = json.loads(Path(a.coef).read_text(encoding='utf-8'))
        p = params()
        if list(saved['係数']) != list(p.features):
            raise SystemExit(f"係数の項目が今の dirt-v1 と違う：{list(saved['係数'])} / {list(p.features)}")
        if not saved.get('priors', {}).get('mean'):
            # 係数は学習期間の中央値・平均・標準偏差で標準化した値に対して学習している。
            # それが保存されていない係数を使うと、項目の大きさがそろわず欠損も0で埋まり、順位が別物になる（2026-12-28 に判明）。
            raise SystemExit('保存した係数に標準化の値（priors）がないため使えません。収集データ（--backtest）で学習し直してください。')
        p.priors = saved['priors']
        beta, n = np.array([saved['係数'][f] for f in p.features], dtype=float), saved['学習レース']
    else:
        p, beta, n = fit_dirt(a.backtest)
    table, skipped = rank_races(a.work, p, beta)
    table.to_csv(out / 'dirt_v1_順位.csv', index=False, encoding='utf-8-sig')
    from keiba_registry import code_version
    log = {'方式': 'dirt-v1（参考：JRAダートで検証済み、近走人気だけとの差ははっきりしない、当日の人気には届かない）',
           '学習レース': n, '係数の出どころ': f'保存した係数 {a.coef}' if a.coef else '収集データで学習', '係数': dict(zip(p.features, map(float, beta))), 'priors': p.priors, 'レース': int(table['レースID'].nunique()) if len(table) else 0,
           '順位を出さなかったレース': skipped, 'コード版': code_version()}
    (out / 'run_log_dirt.json').write_text(json.dumps(log, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps({k: v for k, v in log.items() if k != '係数'}, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
