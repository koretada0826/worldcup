"""
carryover.py — パリミュチュエル系(toto / BIG)の「繰越金で+EVになる回」を判定する。

固定オッズの WINNER と違い、toto/BIG は山分け方式。1回の払戻総額は:
    払戻総額 = 売上 × 払戻率 + 繰越金(キャリーオーバー)
よって 1口あたりの平均回収率は:
    回収率 = 払戻率 + 繰越金 / 売上
→ 繰越金/売上 が控除率(=1-払戻率)を超えた回は、平均回収率が 100% を超える(=構造的に+EV)。

これは宝くじのロールオーバーと同じ、本物の数学的優位。
ただし重要な但し書き(下の caveats 参照):繰越金は主に1等(ジャックポット)に乗るため、
"平均"は+EVでも分散が極端に大きく、当てるまでの破産リスクがある。

さらに pick系(toto/mini/GOAL=自分で予想を選べる)では「人気薄を選ぶ(contrarian)」と
当選時の山分け人数が減り、取り分が増える。これも data で狙える上乗せ。
"""

from __future__ import annotations

import argparse


def round_return(sales: float, carryover: float, payout_rate: float = 0.50) -> dict:
    """その回 全体の平均回収率(1口あたり期待回収率)。

    sales: その回の売上, carryover: 繰越金, payout_rate: 払戻率(控除率=1-これ)。
    """
    if sales <= 0:
        return {"return_rate": 0.0, "edge": -1.0, "co_ratio": 0.0}
    co_ratio = carryover / sales
    rr = payout_rate + co_ratio       # 平均回収率
    return {"return_rate": rr, "edge": rr - 1.0, "co_ratio": co_ratio,
            "plus_ev": rr > 1.0}


def breakeven_carryover(sales: float, payout_rate: float = 0.50) -> float:
    """平均回収率=100% になるのに必要な繰越金。"""
    return sales * (1.0 - payout_rate)


def pick_game_ev(p_win: float, sales: float, carryover: float,
                 first_prize_frac: float = 0.50, payout_rate: float = 0.50,
                 popularity: float = 1.0, unit: float = 100.0) -> dict:
    """pick系(自分で選べる)の1等狙いEV。contrarian(人気薄)で取り分を増やす効果込み。

    p_win        : あなたの予想が1等的中する確率(モデル推定)
    first_prize_frac: 払戻のうち1等に回る割合
    popularity   : あなたの買い目の人気度。1.0=平均的, <1=人気薄(取り分増), >1=人気
    """
    first_pool = sales * payout_rate * first_prize_frac + carryover
    # 当選口数の期待値 ≈ 全口数 × あなたの買い目を選ぶ人の割合
    total_tickets = sales / unit
    # 平均的中確率の母集団に対し、人気度 popularity を掛けた割合が同じ目を買う
    expected_cowinners = max(1.0, total_tickets * p_win * popularity)
    payout_if_win = first_pool / expected_cowinners
    ev = p_win * payout_if_win - unit          # 1口(unit円)あたり期待損益
    roi = (p_win * payout_if_win) / unit
    return {"payout_if_win": payout_if_win, "ev": ev, "roi": roi,
            "expected_cowinners": expected_cowinners, "first_pool": first_pool}


def scan(sales: float, payout_rate: float = 0.50):
    print("=" * 70)
    print(f"繰越金 +EV 判定   売上={sales:,.0f}円  払戻率={payout_rate:.0%}"
          f"(控除{1-payout_rate:.0%})")
    print("=" * 70)
    be = breakeven_carryover(sales, payout_rate)
    print(f"損益分岐の繰越金: {be:,.0f}円  (繰越金/売上 > {1-payout_rate:.0%} で平均+EV)\n")
    print(f"{'繰越金':>16}{'繰越/売上':>10}{'平均回収率':>10}{'判定':>8}")
    print("-" * 50)
    for co in [0, be * 0.5, be * 0.9, be, be * 1.2, be * 1.5]:
        r = round_return(sales, co, payout_rate)
        verdict = "★+EV" if r["plus_ev"] else "見送り"
        print(f"{co:>16,.0f}{r['co_ratio']:>10.0%}{r['return_rate']:>10.0%}{verdict:>8}")
    print("-" * 50)
    print("\n【但し書き / 必ず読む】")
    print(" 1) 繰越金は主に1等に乗る → 平均は+EVでも、当てるまでの分散・破産リスクが極端。")
    print(" 2) 繰越のある回は注目で売上自体も膨らみがち → 繰越/売上 が薄まる。実数値で判定を。")
    print(" 3) BIG はコンピュータが自動選択 → 人気薄を狙う contrarian が使えない(平均+EVのみ)。")
    print(" 4) toto/mini/GOAL は自分で選べる → 人気薄の買い目で取り分↑(pick_game_ev で試算)。")
    print(" 5) 払戻率・繰越上限・1等配分は公式の最新値で要確認(ここは概算パラメータ)。")
    print("=" * 70)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="繰越金+EV判定(パリミュチュエル系)")
    ap.add_argument("--sales", type=float, default=2_000_000_000,
                    help="その回の売上(円)。例: 20億")
    ap.add_argument("--payout-rate", type=float, default=0.50)
    ap.add_argument("--carryover", type=float, default=None,
                    help="繰越金を指定すると単発判定")
    a = ap.parse_args()
    if a.carryover is not None:
        r = round_return(a.sales, a.carryover, a.payout_rate)
        print(f"売上 {a.sales:,.0f} / 繰越 {a.carryover:,.0f}")
        print(f"繰越/売上 {r['co_ratio']:.1%}  平均回収率 {r['return_rate']:.1%}  "
              f"{'★+EV(平均)' if r['plus_ev'] else '見送り(平均マイナス)'}")
    else:
        scan(a.sales, a.payout_rate)
