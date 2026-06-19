"""
experiment.py — 施策を1つずつ足して測る「貪欲法 + 早期打ち止め」。

方針(過学習を防ぐための規律):
  - 施策(つまみ)を一度に1つだけ動かす。各候補を測り、現状ベストを上回ったら採用。
  - 評価は「1シーズン」ではなく 複数シーズン(複数seed)の平均log-loss。
    1つのデータに合わせ込むのが最も危険なので、別世界でも効くものだけ残す。
  - 改善が eps 未満なら不採用。2施策連続で改善なしなら「打ち止め」(これ以上は過学習リスク)。

評価指標: アウトオブサンプル(ウォークフォワード)の log-loss。小さいほど良い。

実行: python experiment.py
"""

from __future__ import annotations

import math

import numpy as np

from data_rich import build_rich_demo
from models import EloModel
from models_plus import WeightedPoisson

KEYS = ["home", "draw", "away"]

N_SEEDS = 5          # 評価に使う独立シーズン数(平均で判断 → 1データへの過適合を防ぐ)
MIN_TRAIN = 90       # これだけ学習してから予測を始める
EPS = 0.0010         # この幅以上 log-loss が下がって初めて「採用」
PATIENCE = 2         # 連続でこの回数 改善なしなら打ち止め


def _actual(m):
    if m["home_goals"] > m["away_goals"]:
        return "home"
    if m["home_goals"] < m["away_goals"]:
        return "away"
    return "draw"


def _season(seed):
    return build_rich_demo(seed=seed)


_SEASONS = None
def seasons():
    global _SEASONS
    if _SEASONS is None:
        _SEASONS = [_season(1000 + i) for i in range(N_SEEDS)]
    return _SEASONS


def logloss_for_config(cfg) -> float:
    """全シーズン平均の OOS log-loss。cfg はつまみの辞書。"""
    total_ll, total_n = 0.0, 0
    for matches in seasons():
        for i in range(MIN_TRAIN, len(matches)):
            train, test = matches[:i], matches[i]
            pm = WeightedPoisson(half_life_days=cfg["half_life"],
                                 xg_weight=cfg["xg_weight"],
                                 shrink=cfg["shrink"], rho=cfg["rho"]).fit(
                                     train, ref_date=test["date"])
            hr = test["home_rest"] if cfg["rest"] else None
            ar = test["away_rest"] if cfg["rest"] else None
            p = pm.predict(test["home"], test["away"], home_rest=hr, away_rest=ar)
            probs = np.array([p["home"], p["draw"], p["away"]])

            if cfg["elo_blend"] > 0:
                em = EloModel().fit(train)
                pe = em.predict(test["home"], test["away"])
                probs = (1 - cfg["elo_blend"]) * probs + cfg["elo_blend"] * \
                        np.array([pe["home"], pe["draw"], pe["away"]])

            probs = np.clip(probs, 1e-9, None); probs /= probs.sum()
            total_ll += -math.log(probs[KEYS.index(_actual(test))])
            total_n += 1
    return total_ll / total_n


# 施策の順番(効きそう・単純な順)。各ステップで1つのつまみだけ候補を振る。
STEPS = [
    ("xG混合率",     "xg_weight", [0.5, 0.7, 1.0]),
    ("調子(半減期日)", "half_life", [400, 250, 150]),
    ("正則化(shrink)", "shrink",   [2.0, 6.0, 8.0]),
    ("DC低スコア補正(rho)", "rho",  [-0.05, -0.10]),
    ("休養補正",      "rest",      [True]),
    ("Elo合議(混合率)", "elo_blend", [0.25, 0.5]),
]


def main():
    print("=" * 74)
    print(f"貪欲法による施策選択  ({N_SEEDS}シーズン平均 / OOS log-loss / "
          f"採用閾値 {EPS}, 早期打切り {PATIENCE})")
    print("=" * 74)

    best = {"xg_weight": 0.0, "half_life": None, "shrink": 4.0,
            "rho": 0.0, "rest": False, "elo_blend": 0.0}
    best_ll = logloss_for_config(best)
    print(f"\n[STEP 0] ベースライン(実得点・全試合同重み)  log-loss = {best_ll:.4f}")

    no_improve = 0
    for label, knob, candidates in STEPS:
        print(f"\n[施策] {label}  候補 {knob}={candidates}")
        step_best_val, step_best_ll = best[knob], best_ll
        for v in candidates:
            trial = dict(best); trial[knob] = v
            ll = logloss_for_config(trial)
            delta = best_ll - ll
            mark = "改善" if ll < step_best_ll - 1e-12 else ""
            print(f"    {knob}={str(v):<6} → log-loss {ll:.4f}  (Δ {delta:+.4f}) {mark}")
            if ll < step_best_ll:
                step_best_ll, step_best_val = ll, v

        gain = best_ll - step_best_ll
        if gain > EPS:
            best[knob] = step_best_val
            best_ll = step_best_ll
            no_improve = 0
            print(f"  ✓ 採用: {knob}={step_best_val}  新ベスト log-loss = {best_ll:.4f} "
                  f"(改善 {gain:+.4f})")
        else:
            no_improve += 1
            print(f"  ✗ 不採用: 最大改善 {gain:+.4f} < 閾値 {EPS}  → 棄却(過学習回避)"
                  f"  [連続改善なし {no_improve}/{PATIENCE}]")
            if no_improve >= PATIENCE:
                print(f"\n■ {PATIENCE}施策連続で改善なし → ここで打ち止め。"
                      "これ以上の追加は過学習リスク。")
                break

    print("\n" + "=" * 74)
    print("最終採用された構成(これだけが数値で“効いた”材料):")
    for k, v in best.items():
        print(f"    {k:<12} = {v}")
    print(f"最終 OOS log-loss = {best_ll:.4f}")
    print("=" * 74)


if __name__ == "__main__":
    main()
