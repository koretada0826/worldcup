"""
make_value_samples.py — デモ用のフィクスチャ/バックテストCSVを決定論的に生成。

【正直な注意】
  生成データは合成です。実物のWINNERのマージンを模した上で、ツールの動作を見せるために
  「ごく一部の試合に、シャープ市場より気前の良い(=+EV)WINNERオッズ」を意図的に注入しています。
  現実のWINNERにこうした穴が常時あるとは限りません(むしろ稀)。あくまで配管の検証用です。

  - シャープ市場: booksum ≈ 1.04 (控除約4%)
  - WINNER通常 : booksum ≈ 2.00 (控除約50%) → 平均EVは -50% 付近
  - 注入スポット: 一部試合の最有力結果だけ booksum 寄与を ~0.95 にして +EV を作る

出力:
  sample_fixtures.csv  : home,away,winner_H,winner_D,winner_A,sharp_H,sharp_D,sharp_A
  sample_backtest.csv  : date,home,away,winner_*,sharp_*,result
"""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

import data
import models
import score_model

HERE = Path(__file__).parent
KEYS = ["H", "D", "A"]


def _wdl(pm, home, away):
    pred = score_model.predict_scores(pm, home, away)
    return np.array([pred["wdl"][k] for k in KEYS])


def _odds_from_probs(p, booksum, generous_idx=None, generous_share=0.95):
    """公正確率 p からオッズを作る。booksum=Σ(1/odds)。generous_idx の結果だけ気前よく。"""
    p = np.clip(np.asarray(p, float), 1e-4, None)
    p = p / p.sum()
    implied = p * booksum  # 各結果の暗黙確率(=マージン込み)
    if generous_idx is not None:
        implied[generous_idx] = p[generous_idx] * generous_share  # 気前よく(=オッズ高)
    return 1.0 / implied


def _build(code: str, season: int, seed: int = 7):
    fetched = data.fetch_matches(code, season)
    matches = fetched["matches"]
    if len(matches) < 20:
        raise SystemExit(f"デモ生成には試合が足りません({len(matches)})")
    pm = models.PoissonModel().fit(matches)
    rng = np.random.default_rng(seed)

    # ユニークな対戦カードを集める（強度はpmが学習済み）
    seen, fixtures = set(), []
    for m in matches:
        key = (m["home"], m["away"])
        if key in seen:
            continue
        seen.add(key)
        fixtures.append({"date": m["date"], "home": m["home"], "away": m["away"]})

    rows = []
    for i, fx in enumerate(fixtures):
        p = _wdl(pm, fx["home"], fx["away"])
        # 約25%の試合で最有力結果に+EVスポットを注入
        gen = int(np.argmax(p)) if rng.random() < 0.25 else None
        winner = _odds_from_probs(p, booksum=2.00, generous_idx=gen)
        sharp = _odds_from_probs(p, booksum=1.04)
        result = KEYS[int(rng.choice(3, p=p))]  # 真の確率で結果をサンプル
        rows.append({"date": fx["date"], "home": fx["home"], "away": fx["away"],
                     "winner": winner, "sharp": sharp, "result": result})
    return rows


def write_fixtures(code: str = "WC", season: int = 2022, n: int = 16) -> str:
    rows = _build(code, season)[:n]
    path = HERE / "sample_fixtures.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["home", "away", "winner_H", "winner_D", "winner_A",
                    "sharp_H", "sharp_D", "sharp_A"])
        for r in rows:
            w.writerow([r["home"], r["away"],
                        *[f"{x:.2f}" for x in r["winner"]],
                        *[f"{x:.2f}" for x in r["sharp"]]])
    return str(path)


def write_backtest(code: str = "WC", season: int = 2022) -> str:
    rows = _build(code, season)
    path = HERE / "sample_backtest.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "home", "away", "winner_H", "winner_D", "winner_A",
                    "sharp_H", "sharp_D", "sharp_A", "result"])
        for r in rows:
            w.writerow([r["date"], r["home"], r["away"],
                        *[f"{x:.2f}" for x in r["winner"]],
                        *[f"{x:.2f}" for x in r["sharp"]], r["result"]])
    return str(path)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--competition", default="WC")
    ap.add_argument("--season", type=int, default=2022)
    a = ap.parse_args()
    fp = write_fixtures(a.competition, a.season)
    bp = write_backtest(a.competition, a.season)
    print("生成:", fp)
    print("生成:", bp)
