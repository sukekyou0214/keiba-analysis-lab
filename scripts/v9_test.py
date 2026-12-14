"""スピード指数 v9（docs/accuracy/00 の 2026-12-14 追記「v9」どおり。近5走版。1回だけ）。

v5r ＝ v5 の特徴量を h5s24（近5走）で学習し直したもの。
v9  ＝ v5r ＋ 指数最高・前走指数・上がり指数最高（馬柱の走破タイム・上りから作る）。
評価：2024-06-08〜09-01 の土日の JRA 芝・平地、新馬戦以外（作業名 sp24s）。
判定：上位3に勝ち馬、開催日単位ブートストラップ（2,000回・種0）。
  v9−全馬共通 の下限＞0 → 近5走の期間の主予測を v9 に。
  そうでなく v9−v5r の下限＞0 → v9 を影の予測に。
  どちらでもない → 加えない。
使い方: python -I scripts/v9_test.py --train-backtest DIR(h5s24) --test-backtest DIR(sp24s) --out DIR
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import keiba_eval  # noqa: E402
import keiba_model_v1 as v1  # noqa: E402
from h5_test import day_boot, last_runs  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SPEED = ('指数最高', '前走指数', '上がり指数最高')
POOL_END = pd.Timestamp('2024-06-08')  # 基準の集まりはこの日より前の走だけ
MIN_RUNS = 20


def seconds(text):
    """「1:48.3」→108.3、「58.9」→58.9。読めなければ NaN。"""
    t = str(text or '').strip()
    hit = re.fullmatch(r'(?:(\d+):)?(\d+(?:\.\d+)?)', t)
    if not hit:
        return np.nan
    return float(hit[1] or 0) * 60 + float(hit[2])


def runs_table(raw):
    """馬柱の走：馬ID・レースID・日付・場・コース・距離・馬場・タイム・上り（同じ馬・同じレースは1回）。障害・着順が数字でない走は除く。"""
    course = raw['距離'].astype(str).str.extract(r'^(芝|ダ)(\d{3,4})')
    t = pd.DataFrame({'馬ID': raw['馬ID'].astype(str), 'レースID': raw['レースID'].astype(str),
                      '日付': pd.to_datetime(raw['日付'], errors='coerce'),
                      '場': raw['開催'].astype(str).str.replace(r'\d', '', regex=True).str.strip(),
                      'コース': course[0], '距離': pd.to_numeric(course[1], errors='coerce'),
                      '馬場': raw['馬 場'].astype(str).str.strip().str[:1],
                      '着順': pd.to_numeric(raw['着 順'], errors='coerce'),
                      'タイム': raw['タイム'].map(seconds), '上り': pd.to_numeric(raw['上り'], errors='coerce')})
    t = t.loc[t['日付'].notna() & t['コース'].notna() & t['距離'].notna() & t['着順'].notna()]
    return t.drop_duplicates(['馬ID', 'レースID']).reset_index(drop=True)


class Index:
    """基準の集まり（固定）から作る、走破タイムと上りの指数。"""

    def __init__(self, pool):
        pool = pool.loc[pool['日付'] < POOL_END]
        self.n_pool = len(pool)
        self.base, self.going = {}, {}
        for col in ('タイム', '上り'):
            good = pool.loc[pool['馬場'].eq('良') & pool[col].notna()]
            g = good.groupby(['場', 'コース', '距離'])[col].agg(['median', 'size'])
            self.base[col] = g.loc[g['size'] >= MIN_RUNS, 'median'].to_dict()
            dev = self._dev(pool, col, going=False)
            self.going[col] = dev.groupby([pool['コース'], pool['馬場']]).median().dropna().to_dict()

    def _dev(self, t, col, going=True):
        b = pd.Series([self.base[col].get(k, np.nan) for k in zip(t['場'], t['コース'], t['距離'])], index=t.index)
        d = (t[col] - b) / t['距離'] * 1000
        if going:
            d = d - pd.Series([self.going[col].get(k, np.nan) for k in zip(t['コース'], t['馬場'])], index=t.index)
        return d

    def apply(self, t):
        return t.assign(指数=-self._dev(t, 'タイム'), 上がり指数=-self._dev(t, '上り'))


def speed_features(prior):
    """prior：そのレースの馬柱の近走（新しい順、最大5走）。芝の走だけで3つを作る。"""
    turf = prior.loc[prior['コース'].eq('芝')] if prior is not None else None
    if turf is None or turf.empty:
        return {c: np.nan for c in SPEED}
    return {'指数最高': turf['指数'].max(), '前走指数': turf['指数'].iloc[0], '上がり指数最高': turf['上がり指数'].max()}


def v9_season(path, index):
    import v2_candidates as vc
    from h5_test import PageView

    class V9Season(vc.Season):
        def __init__(self, p):
            super().__init__(p)
            self.view = PageView(self)
            self.runs = index.apply(runs_table(self.data.bt.raw))
            self.coverage = []

        def common(self, rid):
            if rid not in self.common_memo:
                self.view.use(rid)
            return super().common(rid)

        def features(self, rid, params):
            self.view.use(rid)
            f = super().features(rid, params)
            if SPEED[0] not in f:
                day = pd.Timestamp(self.data.races.loc[rid, '開催日'])
                prior = last_runs(self.runs, set(f['馬ID'].astype(str)), day)
                by = {k: g for k, g in prior.groupby('馬ID')}
                x = pd.DataFrame([speed_features(by.get(h)) for h in f['馬ID'].astype(str)], index=f.index)
                for c in SPEED:
                    f[c] = x[c]
                self.coverage += x['指数最高'].notna().tolist()
            return f
    return V9Season(path)


def main(argv=None):
    import market_test as mt
    import v2_candidates as vc
    import v4_test as v4
    import v5_test as v5
    from v7_test import graded
    ap = argparse.ArgumentParser()
    ap.add_argument('--train-backtest', required=True)
    ap.add_argument('--test-backtest', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    from keiba_eval import Backtest
    index = Index(runs_table(Backtest(args.train_backtest).raw))
    train = v9_season(args.train_backtest, index)
    test = v9_season(args.test_backtest, index)

    def usable(s):
        broken = [r for r in s.ids if pd.isna(pd.to_numeric(s.data.races.loc[r, '距離'], errors='coerce'))]
        return [r for r in s.ids if r not in broken and not s.data.debut(r)], broken

    train_ids, train_broken = usable(train)
    ids, broken = usable(test)
    base, _, _ = v1.load_artifact(ROOT / 'models' / 'v1.json')
    p5r = vc.spec(base, list(base.features) + ['近走人気'])
    p9 = vc.spec(base, list(base.features) + ['近走人気', *SPEED])
    b5r = vc.fit([(train, train_ids)], p5r)
    b9 = vc.fit([(train, train_ids)], p9)
    pf, bf, _ = v1.load_artifact(ROOT / 'models' / 'v5.json')
    test.coverage = []
    common = []
    for r in ids:
        test.view.use(r)
        common.append(test.common(r))
    preds = {'全馬共通': pd.concat(common, ignore_index=True),
             'v5r': v4.predict(test, ids, p5r, b5r), 'v9': v4.predict(test, ids, p9, b9),
             'v5（今の係数）': v4.predict(test, ids, pf, bf), '参考：当日の人気': v5.market(test, ids)}
    per = pd.concat([vc.evaluate(test, ids, p).assign(モデル=m) for m, p in preds.items()], ignore_index=True)
    per['開催日'] = per['レースID'].map(test.data.races['開催日'])
    per.to_csv(out / 'per_race_metrics.csv', index=False, encoding='utf-8-sig')
    summary = per.groupby('モデル').apply(keiba_eval.summarize, include_groups=False).reset_index()
    summary.to_csv(out / 'summary.csv', index=False, encoding='utf-8-sig')
    by = {m: per.loc[per['モデル'].eq(m) & per['勝ち馬あり']] for m in preds}
    log = {'学習レース（h5s24、新馬戦以外）': len(train_ids), '学習で除いたレース': train_broken,
           '評価レース（新馬戦以外）': len(ids), '取得が壊れて除いたレース': broken,
           '基準の集まりの走': index.n_pool,
           '基準タイムのある組': len(index.base['タイム']), '上りの基準のある組': len(index.base['上り']),
           '馬場の補正（タイム）': {f'{k[0]}{k[1]}': v for k, v in index.going['タイム'].items()},
           '指数が出せた馬の割合（評価）': float(np.mean(test.coverage)) if test.coverage else np.nan,
           '係数': {n: dict(zip(p.features, map(float, b))) for n, p, b in (('v5r', p5r, b5r), ('v9', p9, b9))}}
    log['v9−全馬共通（判定1）'] = day_boot(by['v9'], by['全馬共通'])
    log['v9−v5r（判定2）'] = day_boot(by['v9'], by['v5r'])
    if log['v9−全馬共通（判定1）']['下限'] > 0:
        log['判定'] = '近5走の期間の主予測を v9 にする'
    elif log['v9−v5r（判定2）']['下限'] > 0:
        log['判定'] = 'v9 を影の予測に加える（主予測は全馬共通のまま）'
    else:
        log['判定'] = '加えない（指数は使わない）'
    log['記録だけ：v9−当日の人気'] = day_boot(by['v9'], by['参考：当日の人気'])
    log['記録だけ：v5r−全馬共通'] = day_boot(by['v5r'], by['全馬共通'])
    g = graded(test, ids)
    log['記録だけ：重賞'] = {m: {'レース': int(d['レースID'].isin(g).sum()), '上位3勝ち馬': int(d.loc[d['レースID'].isin(g), '上位3勝ち馬'].sum())}
                       for m, d in by.items()}

    def tables(season, rids):
        rows = []
        for rid in rids:
            f = season.features(rid, p9)
            s = v1.design(f, p9) @ b9
            rows.append(mt.race_rows(rid, season.data.bt.field(rid), mt.rank_dict(f['馬ID'], s), {}))
        return pd.concat(rows, ignore_index=True)
    try:
        tr_r, _ = mt.m1_races(tables(train, train_ids))
        te_r, drop = mt.m1_races(tables(test, ids))
        c1, c2 = mt.fit_clogit(tr_r, False), mt.fit_clogit(tr_r, True)
        log['記録だけ：確定オッズ＋v9 − 確定オッズだけ（対数尤度）'] = mt.m1_eval(te_r, c1, c2) | {'係数': c2.tolist(), '除いたレース': drop}
    except Exception as e:  # 参考の計算が失敗しても判定は変えない
        log['記録だけ：確定オッズ＋v9 − 確定オッズだけ（対数尤度）'] = f'計算できなかった：{e}'
    from keiba_registry import code_version
    log['コード版'] = code_version()
    (out / 'run_log.json').write_text(json.dumps(log, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    cols = [c for c in ['モデル', 'レース数', '上位3勝ち馬', '上位3勝ち馬率', '首位勝率', '首位3着内率', '三連複5頭的中率'] if c in summary]
    print(summary[cols].to_string())
    print(json.dumps(log, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
