"""
calibrate.py — 「材料を足したら精度が本当に上がったか」を数値で検証する。

精度の測り方(当たった/外れたの感覚ではなく、確率予測の良さを測る):
  - log-loss : 正解結果に与えた確率の悪さ。小さいほど良い(確率がよく当たってる)。
  - Brier    : (予測確率 − 実際0/1)^2 の平均。小さいほど良い。較正の指標。
  - 的中率   : 最尤(いちばん高い確率)の結果が当たった割合。参考。

検証方法はアウトオブサンプル(ウォークフォワード):
  各試合を「それ以前のデータだけ」で学習して予測 → 将来情報を使わない。

複数の「材料セット」を同じ土俵で比較し、勝った構成を採用する。
材料は増やせば良いのではない。log-loss が下がって初めて“効いた”と認める。

使い方:
  python data_rich.py                 # リッチデータ生成(初回)
  python calibrate.py --csv sample_rich.csv --min-train 80
"""

from __future__ import annotations

import argparse
import math

import numpy as np

from data_rich import load_rich_csv
from models_plus import WeightedPoisson

KEYS = ["home", "draw", "away"]


# 比較する材料セット(構成)
CONFIGS = [
    {"name": "ベースライン(実得点・全試合同重み)", "half_life": None, "xg_weight": 0.0, "rest": False},
    {"name": "+ 調子(time-decay 半減期120日)",     "half_life": 120,  "xg_weight": 0.0, "rest": False},
    {"name": "+ xG(実力信号 70%)",                 "half_life": None, "xg_weight": 0.7, "rest": False},
    {"name": "+ 休養補正",                          "half_life": None, "xg_weight": 0.0, "rest": True},
    {"name": "★全部入り(調子+xG+休養)",            "half_life": 120,  "xg_weight": 0.7, "rest": True},
]


def _actual_key(m):
    if m["home_goals"] > m["away_goals"]:
        return "home"
    if m["home_goals"] < m["away_goals"]:
        return "away"
    return "draw"


def evaluate_config(matches, cfg, min_train):
    n = 0
    logloss = 0.0
    brier = 0.0
    hit = 0
    for i in range(min_train, len(matches)):
        train = matches[:i]
        test = matches[i]
        pm = WeightedPoisson(half_life_days=cfg["half_life"], xg_weight=cfg["xg_weight"])
        pm.fit(train, ref_date=test["date"])  # 基準日=試合日(直近重視を正しく評価)
        hr = test["home_rest"] if cfg["rest"] else None
        ar = test["away_rest"] if cfg["rest"] else None
        p = pm.predict(test["home"], test["away"], home_rest=hr, away_rest=ar)

        probs = np.array([p["home"], p["draw"], p["away"]])
        probs = np.clip(probs, 1e-9, None); probs /= probs.sum()
        actual = _actual_key(test)
        y = np.array([actual == k for k in KEYS], dtype=float)

        logloss += -math.log(probs[KEYS.index(actual)])
        brier += float(((probs - y) ** 2).sum())
        hit += (KEYS[int(np.argmax(probs))] == actual)
        n += 1
    return {"n": n, "logloss": logloss / n, "brier": brier / n, "acc": hit / n}


def run(path: str, min_train: int = 80):
    matches = load_rich_csv(path)
    print(f"[data] {len(matches)}試合 / 検証 {len(matches)-min_train}試合(ウォークフォワード)\n")

    rows = []
    for cfg in CONFIGS:
        r = evaluate_config(matches, cfg, min_train)
        rows.append((cfg["name"], r))

    base = rows[0][1]
    print(f"{'構成':<34}{'log-loss':>10}{'Brier':>9}{'的中率':>8}{'改善':>9}")
    print("-" * 72)
    for name, r in rows:
        imp = (base["logloss"] - r["logloss"]) / base["logloss"] * 100
        imp_s = "基準" if abs(imp) < 1e-9 else f"{imp:+.1f}%"
        print(f"{name:<34}{r['logloss']:>10.4f}{r['brier']:>9.4f}{r['acc']:>7.1%}{imp_s:>9}")
    print("-" * 72)
    best = min(rows, key=lambda x: x[1]["logloss"])
    print(f"\n最良構成: {best[0]}")
    print("※ log-loss が低い = 確率予測が正確。改善%は log-loss のベースライン比。")
    print("  実データでも同じ手順で材料の採否を必ず数値判定すること(効かない材料は捨てる)。")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="sample_rich.csv")
    ap.add_argument("--min-train", type=int, default=80)
    a = ap.parse_args()
    run(a.csv, a.min_train)
