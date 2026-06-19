"""
バックテスト: 過去データで「モデルの当て勘」を検証する CLI。

各試合について、その試合より前のデータだけで Poisson を学習し直し、
18通りスコア確率を予測 → 実際の結果と突き合わせる。

評価指標:
  - W/D/L 的中率（最尤の勝敗を選んだ場合）
  - スコア18通りの的中率（最尤の選択肢が当たった割合）/ ランダム(1/18=5.6%)比
  - 多クラス log-loss（小さいほど良い。較正の指標）
  - WINNERオッズCSVがあれば、EV>0の選択肢に均等賭けしたときのROI

使い方:
  python backtest.py --competition WC --season 2022 [--min-train 20] [--odds odds.csv]
"""

from __future__ import annotations

import argparse
import math

import data
import models
import score_model
import winner


def run(code: str, season: int, min_train: int = 20, odds_csv: str | None = None):
    fetched = data.fetch_matches(code, season)
    matches = fetched["matches"]
    print(f"[data] {fetched['source']} / {len(matches)}試合 : {fetched['note']}")
    if len(matches) <= min_train:
        print("試合数が少なすぎます")
        return

    ids = [o["id"] for o in winner.OUTCOMES]

    n = 0
    wdl_hit = 0
    score_hit = 0
    logloss = 0.0
    ev_bets = 0
    ev_profit = 0.0

    winner_odds = _load_odds_csv(odds_csv) if odds_csv else None

    for i in range(min_train, len(matches)):
        train = matches[:i]
        test = matches[i]
        try:
            pm = models.PoissonModel().fit(train)
        except ValueError:
            continue
        pred = score_model.predict_scores(pm, test["home"], test["away"])
        outc = pred["outcomes"]

        # 実際の結果 → outcome id
        actual_id = _actual_outcome_id(test["home_goals"], test["away_goals"])
        actual_res = "H" if test["home_goals"] > test["away_goals"] else (
                     "A" if test["home_goals"] < test["away_goals"] else "D")

        # W/D/L 的中
        pred_res = max(pred["wdl"], key=pred["wdl"].get)
        wdl_hit += (pred_res == actual_res)

        # スコア18通り 的中（最尤選択肢）
        pred_id = max(outc, key=outc.get)
        score_hit += (pred_id == actual_id)

        # log-loss
        p = max(1e-9, outc.get(actual_id, 1e-9))
        logloss += -math.log(p)
        n += 1

        # ROI（オッズCSVがあれば）
        if winner_odds:
            key = (test["date"], test["home"], test["away"])
            row = winner_odds.get(key)
            if row:
                for oid, o in row.items():
                    if not o or o <= 0:
                        continue
                    ev = outc.get(oid, 0.0) * o - 1.0
                    if ev > 0:
                        ev_bets += 1
                        ev_profit += (o - 1.0) if oid == actual_id else -1.0

    print(f"\n=== バックテスト結果 ({code} {season}) ===")
    print(f"検証試合数            : {n}")
    print(f"W/D/L 的中率          : {wdl_hit/n:.1%}")
    print(f"スコア18通り 的中率    : {score_hit/n:.1%}  (ランダム {1/18:.1%})")
    print(f"多クラス log-loss     : {logloss/n:.3f}  (一様分布 {math.log(18):.3f} より小なら良)")
    if winner_odds:
        if ev_bets:
            print(f"EV>0 賭け数           : {ev_bets}")
            print(f"ROI (均等賭け)         : {ev_profit/ev_bets:+.1%}  (損益合計 {ev_profit:+.2f}u)")
        else:
            print("EV>0 の賭けがありませんでした")
    else:
        print("(WINNERオッズCSV未指定のためROIはスキップ。--odds で算出)")


def _actual_outcome_id(hg: int, ag: int) -> str:
    for o in winner.OUTCOMES:
        if o["kind"] == "exact" and o["score"] == (hg, ag):
            return o["id"]
    return "other_home" if hg > ag else ("other_away" if ag > hg else "other_draw")


def _load_odds_csv(path: str) -> dict:
    """CSV: date,home,away,<outcome_id>,... の WINNERオッズ表。"""
    import csv
    out = {}
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            key = (row["date"], row["home"], row["away"])
            odds = {}
            for o in winner.OUTCOMES:
                v = row.get(o["id"])
                if v:
                    try:
                        odds[o["id"]] = float(v)
                    except ValueError:
                        pass
            out[key] = odds
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--competition", default="WC")
    ap.add_argument("--season", type=int, default=2022)
    ap.add_argument("--min-train", type=int, default=20)
    ap.add_argument("--odds", default=None, help="WINNERオッズCSV(任意)")
    a = ap.parse_args()
    run(a.competition, a.season, a.min_train, a.odds)
