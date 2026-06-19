"""
experiment2.py — experiment.py の続き(同じ貪欲法 + 早期打ち止め)。

前回ロックした構成から再開し、まだ試していない施策を1つずつ追加していく。
過学習ガードを一段強化:
  採用条件 = 「全シーズン平均の log-loss が EPS 以上改善」
            かつ「過半数のシーズンで改善」(= 1データへのまぐれ当たりを弾く)。

新しい施策プール:
  - Elo合議        : ポアソンの確率と Elo の確率を混ぜる(別視点の平均=分散低減)
  - 直近N試合のみ  : time-decay とは別方式の“調子”。古い試合を window で切り捨て
  - shrink微調整   : 正則化の最適点を 2.0 付近でさらに探す

実行: python experiment2.py
"""

from __future__ import annotations

import math

import numpy as np

from data_rich import build_rich_demo
from models import EloModel
from models_plus import WeightedPoisson

KEYS = ["home", "draw", "away"]

N_SEEDS = 6
MIN_TRAIN = 90
EPS = 0.0010
PATIENCE = 2

_SEASONS = [build_rich_demo(seed=2000 + i) for i in range(N_SEEDS)]


def _actual(m):
    if m["home_goals"] > m["away_goals"]:
        return "home"
    if m["home_goals"] < m["away_goals"]:
        return "away"
    return "draw"


def per_season_logloss(cfg) -> np.ndarray:
    """シーズンごとの OOS log-loss を配列で返す(平均と一貫性の両方を見るため)。"""
    out = []
    for matches in _SEASONS:
        ll, n = 0.0, 0
        for i in range(MIN_TRAIN, len(matches)):
            train, test = matches[:i], matches[i]
            if cfg["window"]:
                train = train[-cfg["window"]:]
            pm = WeightedPoisson(half_life_days=cfg["half_life"],
                                 xg_weight=cfg["xg_weight"],
                                 shrink=cfg["shrink"], rho=cfg["rho"]).fit(
                                     train, ref_date=test["date"])
            hr = test["home_rest"] if cfg["rest"] else None
            ar = test["away_rest"] if cfg["rest"] else None
            p = pm.predict(test["home"], test["away"], home_rest=hr, away_rest=ar)
            probs = np.array([p["home"], p["draw"], p["away"]])
            if cfg["elo_blend"] > 0:
                pe = EloModel().fit(train).predict(test["home"], test["away"])
                probs = (1 - cfg["elo_blend"]) * probs + cfg["elo_blend"] * \
                        np.array([pe["home"], pe["draw"], pe["away"]])
            probs = np.clip(probs, 1e-9, None); probs /= probs.sum()
            ll += -math.log(probs[KEYS.index(_actual(test))])
            n += 1
        out.append(ll / n)
    return np.array(out)


STEPS = [
    ("Elo合議(混合率)",   "elo_blend", [0.15, 0.30, 0.50]),
    ("直近N試合のみ",     "window",    [60, 40]),
    ("正則化 shrink微調整", "shrink",   [1.0, 1.5, 3.0]),
]


def main():
    print("=" * 76)
    print(f"貪欲法(続き)  {N_SEEDS}シーズン  採用条件: 平均改善>{EPS} かつ 過半数シーズンで改善")
    print("=" * 76)

    # 前回ロックした構成から再開
    best = {"xg_weight": 1.0, "half_life": None, "shrink": 2.0,
            "rho": 0.0, "rest": False, "elo_blend": 0.0, "window": None}
    best_arr = per_season_logloss(best)
    best_ll = best_arr.mean()
    print(f"\n[再開] 前回ベスト(xg=1.0, shrink=2.0)  log-loss = {best_ll:.4f}")

    need = N_SEEDS // 2 + 1  # 過半数
    no_improve = 0
    for label, knob, candidates in STEPS:
        print(f"\n[施策] {label}  候補 {knob}={candidates}")
        cand_best = None
        for v in candidates:
            trial = dict(best); trial[knob] = v
            arr = per_season_logloss(trial)
            mean_gain = best_ll - arr.mean()
            wins = int((arr < best_arr - 1e-12).sum())  # 改善したシーズン数
            ok = (mean_gain > EPS) and (wins >= need)
            tag = "○候補" if arr.mean() < (cand_best[1] if cand_best else 1e9) else ""
            print(f"    {knob}={str(v):<5} → log-loss {arr.mean():.4f} "
                  f"(平均Δ {mean_gain:+.4f}, 改善 {wins}/{N_SEEDS}シーズン) "
                  f"{'[採用基準OK]' if ok else '[基準未達]'} {tag}")
            if ok and (cand_best is None or arr.mean() < cand_best[1]):
                cand_best = (v, arr.mean(), arr)

        if cand_best:
            best[knob] = cand_best[0]
            best_ll, best_arr = cand_best[1], cand_best[2]
            no_improve = 0
            print(f"  ✓ 採用: {knob}={cand_best[0]}  新ベスト log-loss = {best_ll:.4f}")
        else:
            no_improve += 1
            print(f"  ✗ 不採用: 採用基準を満たす候補なし → 棄却(過学習回避)"
                  f"  [連続改善なし {no_improve}/{PATIENCE}]")
            if no_improve >= PATIENCE:
                print(f"\n■ {PATIENCE}施策連続で改善なし → 打ち止め。これ以上は過学習リスク。")
                break

    print("\n" + "=" * 76)
    print("最終採用構成(数値で“効いた”材料のみ):")
    for k, v in best.items():
        print(f"    {k:<12} = {v}")
    print(f"最終 OOS log-loss = {best_ll:.4f}  (シーズン別: "
          f"{', '.join(f'{x:.3f}' for x in best_arr)})")
    print("=" * 76)


if __name__ == "__main__":
    main()
