"""
backtest_winner.py — scrape_winner.py が集めた実データで「固定買い目」の回収率を検証。

パリミュチュエルなので、当たった選択の配当(=当せん金/200)は実データから分かる。
固定買い目戦略 X は「X が当せん → その回の配当、外れ → 0」で回収率を厳密に計算できる
(外れ側のオッズは不要)。

評価:
  - 各固定スコア / バケツ戦略の 的中率 と 回収率(ROI)
  - 自分のモデルの買い目CSV(--picks: home,away,pick_h,pick_a)があればその戦略も評価

使い方:
  python scrape_winner.py            # 先に実データ収集
  python backtest_winner.py          # 固定買い目の回収率一覧
  python backtest_winner.py --picks mypicks.csv
"""

from __future__ import annotations

import argparse
import csv

import numpy as np


def load(path: str) -> list[dict]:
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append({
                "home": r["home"], "away": r["away"],
                "res_h": int(r["res_h"]), "res_a": int(r["res_a"]),
                "bucket": int(r["win_is_bucket"]),
                "odds": float(r["win_odds"]),
            })
    return rows


def _exact_win(row, ph, pa):
    return row["bucket"] == 0 and row["res_h"] == ph and row["res_a"] == pa


def roi_for(rows, hit_fn, n_boot=2000, seed=42):
    """hit_fn(row)->bool が当せん条件。return = odds if hit else 0。

    ブートストラップで回収率の95%信頼区間も出す(ノイズか本物かの判定用)。
    """
    n = len(rows)
    returns = np.array([row["odds"] if hit_fn(row) else 0.0 for row in rows])
    hits = int((returns > 0).sum())
    roi = returns.mean() - 1.0
    # 試合を復元抽出して回収率の分布を作る
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    boot = returns[idx].mean(axis=1) - 1.0
    lo, hi = np.percentile(boot, [2.5, 97.5])
    return {"n": n, "hits": hits, "roi": roi, "hit_rate": hits / n,
            "ci_lo": float(lo), "ci_hi": float(hi), "sig": lo > 0.0}


EXACT_GRID = [(0, 0), (1, 0), (0, 1), (1, 1), (2, 0), (0, 2),
              (2, 1), (1, 2), (2, 2), (3, 1), (1, 3)]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="winner_results.csv")
    ap.add_argument("--picks", default=None, help="自分の買い目CSV(home,away,pick_h,pick_a)")
    a = ap.parse_args(argv)

    rows = load(a.csv)
    avg_win = sum(r["odds"] for r in rows) / len(rows)
    print("=" * 72)
    print(f"WINNER 固定買い目バックテスト  実データ {len(rows)}試合")
    print(f"  当せんオッズ平均 {avg_win:.2f}倍 → 全18通りを毎回買うと回収率 ≈ "
          f"{avg_win/18-1:+.0%}(=実効控除の目安)")
    print("=" * 72)
    print(f"{'戦略':<16}{'的中':>6}{'的中率':>7}{'回収率':>8}{'  95%信頼区間':>18}{'判定':>8}")
    print("-" * 72)

    results = []
    for (ph, pa) in EXACT_GRID:
        r = roi_for(rows, lambda row, ph=ph, pa=pa: _exact_win(row, ph, pa))
        results.append((f"いつも {ph}-{pa}", r))
    results.append(("ホーム4点以上勝", roi_for(rows,
                    lambda row: row["bucket"] == 1 and row["res_h"] - row["res_a"] >= 4)))
    results.append(("アウェイ4点以上勝", roi_for(rows,
                    lambda row: row["bucket"] == 1 and row["res_a"] - row["res_h"] >= 4)))

    for name, r in sorted(results, key=lambda x: -x[1]["roi"]):
        verdict = "★有意+" if r["sig"] else ("+だが誤差内" if r["roi"] > 0 else "")
        ci = f"[{r['ci_lo']:+.0%},{r['ci_hi']:+.0%}]"
        print(f"{name:<16}{r['hits']:>6}{r['hit_rate']:>7.1%}{r['roi']:>+7.0%}"
              f"{ci:>18}{verdict:>9}")
    print("-" * 72)
    sig = [n for n, r in results if r["sig"]]
    print(f"統計的に有意に+EV(信頼区間が0超)の戦略: {sig if sig else 'なし'}")

    if a.picks:
        picks = {}
        with open(a.picks, newline="", encoding="utf-8") as f:
            for p in csv.DictReader(f):
                picks[(p["home"], p["away"])] = (int(p["pick_h"]), int(p["pick_a"]))
        def hit(row):
            pk = picks.get((row["home"], row["away"]))
            return pk is not None and _exact_win(row, pk[0], pk[1])
        r = roi_for([row for row in rows if (row["home"], row["away"]) in picks], hit)
        print(f"\n自分の買い目戦略: {r['hits']}/{r['n']}的中  回収率 {r['roi']:+.0%}")

    print("\n【読み方】")
    print(" - 信頼区間が丸ごと0未満 = その戦略は『統計的に負け確定』。0をまたぐ=判定不能。")
    print(" - 引分(1-1)が最もマシ=公衆は引分を過小評価(人気薄)。でも控除53%には全く届かない。")
    print(" - 単純な固定買い目では勝てないと数字で確定。残る望みは『予想精度で公衆を上回る』のみ。")
    print("=" * 72)


if __name__ == "__main__":
    main()
