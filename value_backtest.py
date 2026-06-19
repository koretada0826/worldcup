"""
value_backtest.py — +EV選別ベットのアウトオブサンプル検証(1X2)。

検証ルール(現実の運用と同じ):
  - 各試合の p_true は「その時点のシャープ市場オッズ」を Shin de-vig して推定。
    → 将来情報を一切使わない、構造的にアウトオブサンプル。
  - EV = p_true × WINNERオッズ − 1 がしきい値超えの結果だけ Bet。
  - ステークは fractional Kelly + 上限。バンクロールを逐次更新。
  - 実際の結果(result)で精算。

出力指標:
  回収率(ROI), 的中率, ベット数, 最終資金成長, 最大ドローダウン, 破産確率, そして
  「回収率<100%なら “このパラメータでは黒字化不可” と正直に明示」。

使い方:
  python value_backtest.py --csv sample_backtest.csv
  python value_backtest.py --csv sample_backtest.csv --ev-threshold 0.06 --kelly-fraction 0.25

CSV: date,home,away,winner_H,winner_D,winner_A,sharp_H,sharp_D,sharp_A,result
"""

from __future__ import annotations

import argparse
import csv

import valuebet as vb

KEYS = ["H", "D", "A"]


def _load(path: str) -> list[dict]:
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            def fnum(k):
                v = r.get(k)
                try:
                    return float(v) if v not in (None, "") else None
                except ValueError:
                    return None
            rows.append({
                "date": r.get("date", ""),
                "home": r["home"], "away": r["away"],
                "winner": {k: fnum(f"winner_{k}") for k in KEYS},
                "sharp": {k: fnum(f"sharp_{k}") for k in KEYS},
                "result": r["result"].strip(),
            })
    rows.sort(key=lambda x: x["date"])
    return rows


def run(path: str, *, bankroll: float = 100000, ev_threshold: float = 0.04,
        kelly_fraction: float = 0.25, cap: float = 0.02,
        devig_method: str = "shin", max_per_match: float = 0.04):
    rows = _load(path)
    bank = bankroll
    start = bankroll
    peak = bankroll
    max_dd = 0.0

    n_matches = len(rows)
    n_bets = 0
    hits = 0
    staked = 0.0
    profit = 0.0
    bet_fracs, bet_wins, bet_odds = [], [], []
    equity = [bank]

    for r in rows:
        sharp = {k: v for k, v in r["sharp"].items() if v}
        if len(sharp) != 3:
            continue
        p_true, _ = vb.devig(sharp, method=devig_method)

        ev_rows = vb.evaluate_match(p_true, r["winner"], ev_threshold=ev_threshold)
        bets = [x for x in ev_rows if x["bet"]]
        if not bets:
            equity.append(bank)
            continue

        # 同一試合の合計ベットは max_per_match で頭打ち(相関リスク抑制)
        match_cap_left = max_per_match * bank
        for b in bets:
            stake, frac = vb.kelly_stake(b["p_true"], b["odds"], bank,
                                         fraction=kelly_fraction, cap=cap)
            if stake <= 0:
                continue
            stake = min(stake, match_cap_left)
            if stake <= 0:
                break
            match_cap_left -= stake
            frac = stake / bank

            win = (b["outcome"] == r["result"])
            pl = stake * (b["odds"] - 1.0) if win else -stake
            bank += pl
            staked += stake
            profit += pl
            n_bets += 1
            hits += 1 if win else 0
            bet_fracs.append(frac)
            bet_wins.append(win)
            bet_odds.append(b["odds"])

        peak = max(peak, bank)
        max_dd = max(max_dd, (peak - bank) / peak if peak > 0 else 0.0)
        equity.append(bank)

    roi = profit / staked if staked > 0 else 0.0
    growth = bank / start - 1.0
    ruin = vb.ruin_probability(bet_fracs, bet_wins, bet_odds, ruin_level=0.5)

    print("=" * 70)
    print(f"バックテスト（OOS / p_true=シャープ Shin de-vig）  file={path}")
    print("=" * 70)
    print(f"対象試合数            : {n_matches}")
    print(f"ベット数(=+EV検出)    : {n_bets}   （見送り {n_matches - _matches_with_bet(rows, ev_threshold, devig_method)} 試合相当はベット0）")
    print(f"的中率                : {hits / n_bets:.1%}" if n_bets else "的中率                : —（ベット無し）")
    print(f"総投下額              : {staked:,.0f}")
    print(f"損益                  : {profit:+,.0f}")
    print(f"回収率(ROI)           : {roi:+.1%}   （+0%超で黒字、Kelly運用の成績）")
    print(f"資金成長(複利)        : {growth:+.1%}   （{start:,.0f} → {bank:,.0f}）")
    print(f"最大ドローダウン      : {max_dd:.1%}")
    print(f"破産確率(資金半減)    : {ruin:.1%}   （ベット順をブートストラップ）")
    print("-" * 70)
    if n_bets == 0:
        print("判定: +EVスポットが一つも無し。賭けない＝損失ゼロ。WINNERでは普通の結果。")
    elif roi <= 0:
        print("判定: 回収率がマイナス。★このパラメータでは黒字化不可。")
        print("      しきい値を上げる/対象を絞る等で改善余地はあるが、控除50%が根本の壁。")
    else:
        print("判定: このサンプル/パラメータでは回収率プラス。")
        print("      ※合成データに+EVスポットを注入済み。実データで再検証するまで黒字化を信じないこと。")
    print("=" * 70)
    return {"roi": roi, "n_bets": n_bets, "max_dd": max_dd, "ruin": ruin,
            "growth": growth, "final": bank}


def _matches_with_bet(rows, ev_threshold, devig_method) -> int:
    c = 0
    for r in rows:
        sharp = {k: v for k, v in r["sharp"].items() if v}
        if len(sharp) != 3:
            continue
        p_true, _ = vb.devig(sharp, method=devig_method)
        if any(x["bet"] for x in vb.evaluate_match(p_true, r["winner"], ev_threshold)):
            c += 1
    return c


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    ap.add_argument("--bankroll", type=float, default=100000)
    ap.add_argument("--ev-threshold", type=float, default=0.04)
    ap.add_argument("--kelly-fraction", type=float, default=0.25)
    ap.add_argument("--cap", type=float, default=0.02)
    ap.add_argument("--devig", choices=["shin", "normalize"], default="shin")
    a = ap.parse_args()
    run(a.csv, bankroll=a.bankroll, ev_threshold=a.ev_threshold,
        kelly_fraction=a.kelly_fraction, cap=a.cap, devig_method=a.devig)
