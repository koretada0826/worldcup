"""
winner_conditional.py — 条件付き戦略の検証(WINNER実データ730試合)。

仮説: 公衆は引分を過小評価する(人気薄)。ならば「モデルが引分になりやすいと判断した
試合だけ 1-1 に張る」と、無条件で 1-1 を張るより回収率が上がるかもしれない。

方法(アウトオブサンプル):
  - 収集データを window(時期)順に並べ、各 test window は それより前の window だけで
    Poisson(得点モデル)を学習 → 将来情報を使わない。
  - 各試合で P(引分) と 最頻スコア を推定。
  - いくつかの条件付き戦略の 回収率 を ブートストラップ95%信頼区間つきで比較。

ROI は当たり=既知配当(当せん金/200)、外れ=-1 で厳密計算(外れ側オッズ不要)。

使い方:
  python scrape_winner.py --months 30     # 先に実データ収集
  python winner_conditional.py
"""

from __future__ import annotations

import argparse
import csv

import numpy as np

import score_model
from models_plus import WeightedPoisson


def load(path):
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append({
                "win": r.get("window_from", ""),
                "home": r["home"], "away": r["away"],
                "home_goals": int(r["res_h"]), "away_goals": int(r["res_a"]),
                "bucket": int(r["win_is_bucket"]), "odds": float(r["win_odds"]),
            })
    return rows


def walk_forward(rows, min_train=100):
    """window順に学習→予測。各testに p_draw / modal / p11 を付与して返す。"""
    windows = sorted({r["win"] for r in rows})
    by_win = {w: [r for r in rows if r["win"] == w] for w in windows}
    enriched = []
    for wi, w in enumerate(windows):
        train = [r for ww in windows[:wi] for r in by_win[ww]]
        if len(train) < min_train:
            continue
        # 得点モデル(xGは無いので実得点のみ)。日付は window を使用。
        for r in train:
            r["date"] = r["win"]
        pm = WeightedPoisson(xg_weight=0.0).fit(train, ref_date=w)
        for r in by_win[w]:
            lh, la = pm._lambdas(r["home"], r["away"])
            m = score_model.score_matrix(lh, la, rho=-0.05, max_goals=8)
            p_draw = float(np.trace(m))
            idx = int(np.argmax(m)); mh, ma = divmod(idx, m.shape[1])
            enriched.append({**r, "p_draw": p_draw, "modal": (mh, ma),
                             "p11": float(m[1, 1])})
    return enriched


def _exact_hit(r, ph, pa):
    return r["bucket"] == 0 and r["home_goals"] == ph and r["away_goals"] == pa


def roi_ci(returns, n_boot=2000, seed=42):
    a = np.asarray(returns, float)
    if a.size == 0:
        return {"n": 0, "roi": 0.0, "ci_lo": 0.0, "ci_hi": 0.0, "sig": False}
    rng = np.random.default_rng(seed)
    boot = a[rng.integers(0, a.size, size=(n_boot, a.size))].mean(axis=1) - 1.0
    lo, hi = np.percentile(boot, [2.5, 97.5])
    return {"n": a.size, "roi": a.mean() - 1.0, "ci_lo": float(lo),
            "ci_hi": float(hi), "sig": lo > 0.0}


def strat_returns(data, select_fn, pick_fn):
    """select_fn(r)->bool で試合を選び、pick_fn(r)->(h,a) を買う。return列を作る。"""
    out = []
    for r in data:
        if not select_fn(r):
            continue
        ph, pa = pick_fn(r)
        out.append(r["odds"] if _exact_hit(r, ph, pa) else 0.0)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="winner_results.csv")
    ap.add_argument("--min-train", type=int, default=100)
    a = ap.parse_args(argv)

    data = walk_forward(load(a.csv), a.min_train)
    pdraws = np.array([r["p_draw"] for r in data])
    q66, q75 = np.quantile(pdraws, [0.66, 0.75])

    print("=" * 76)
    print(f"WINNER 条件付き戦略 検証(OOS) 予測対象 {len(data)}試合")
    print("=" * 76)
    print(f"{'戦略':<34}{'賭数':>6}{'回収率':>8}{'  95%信頼区間':>18}{'判定':>8}")
    print("-" * 76)

    strategies = [
        ("無条件: いつも1-1", lambda r: True, lambda r: (1, 1)),
        ("P(引分)上位34%だけ 1-1", lambda r: r["p_draw"] >= q66, lambda r: (1, 1)),
        ("P(引分)上位25%だけ 1-1", lambda r: r["p_draw"] >= q75, lambda r: (1, 1)),
        ("最頻が引分の時だけ 1-1", lambda r: r["modal"][0] == r["modal"][1], lambda r: (1, 1)),
        ("無条件: 最頻スコアを買う", lambda r: True, lambda r: r["modal"]),
        ("最頻が引分の時 最頻を買う",
         lambda r: r["modal"][0] == r["modal"][1], lambda r: r["modal"]),
    ]
    rows_out = []
    for name, sel, pick in strategies:
        res = roi_ci(strat_returns(data, sel, pick))
        rows_out.append((name, res))
        verdict = "★有意+" if res["sig"] else ("+だが誤差内" if res["roi"] > 0 else "")
        ci = f"[{res['ci_lo']:+.0%},{res['ci_hi']:+.0%}]"
        print(f"{name:<34}{res['n']:>6}{res['roi']:>+7.0%}{ci:>18}{verdict:>9}")
    print("-" * 76)

    base = rows_out[0][1]["roi"]
    best = max(rows_out, key=lambda x: x[1]["roi"])
    print(f"無条件1-1: {base:+.0%}  →  最良条件付き: {best[0]} {best[1]['roi']:+.0%}")
    print("\n【読み方】")
    print(" - 条件付きが無条件1-1を上回れば『引分の選別に意味あり』。でも+EV(0超)とは限らない。")
    print(" - 信頼区間が0をまたぐうちは『改善も誤差の範囲』。控除53%を越えるのは至難。")
    print("=" * 76)


if __name__ == "__main__":
    main()
