"""
winner_ev.py — WINNER のスコア配当 × 海外ブックメーカーのオッズ → 期待値(EV)を表示。

【考え方(高精度の核)】
  WINNER はパリミュチュエル=公衆が作るオッズ。海外のシャープなブック(Pinnacle等)は
  効率的=真の確率に近い。よって:
    1) ブックの 1X2(ホーム勝/分/アウェイ勝)を de-vig(控除除去)→ 真の1X2確率
    2) その1X2に一致する Dixon-Coles の λ(期待得点)を逆算
       → 効率的市場を「各スコアの真の確率」に変換(ここが高精度の肝)
    3) WINNER の各スコア配当と突き合わせ:
         EV = スコアの真の確率 × WINNER配当 − 1
       EV>0 のスコアだけが「公衆が安く付けすぎ=買い」。

  ブックがスコア(correct score)オッズを直接持っているなら、それを de-vig して
  使う方が正確(--book-mode score)。無ければ 1X2 から導出(既定)。

入力CSV(1行=1試合)。WINNERのスコア配当列は winner_<id>(id は winner.py の18通り):
  home,away,book_H,book_D,book_A,winner_0_0,winner_1_0,winner_0_1,...,winner_other_home,...

使い方:
  python winner_ev.py --template ev_template.csv   # 入力テンプレ出力
  python winner_ev.py --csv ev_input.csv           # EV一覧を表示
  python winner_ev.py --csv ev_input.csv --threshold 0.05
"""

from __future__ import annotations

import argparse
import csv

import numpy as np
from scipy.optimize import minimize

import score_model
import valuebet as vb
import winner

KEYS = ["H", "D", "A"]


def calibrate_lambda(pH: float, pA: float, rho: float = -0.05):
    """真の1X2確率(pH,pA)を再現する Dixon-Coles の (λ_home, λ_away) を逆算。"""
    def loss(x):
        lh, la = np.exp(x)
        m = score_model.score_matrix(lh, la, rho=rho, max_goals=8)
        H = float(np.tril(m, -1).sum())
        A = float(np.triu(m, 1).sum())
        return (H - pH) ** 2 + (A - pA) ** 2
    r = minimize(loss, [np.log(1.3), np.log(1.1)], method="Nelder-Mead",
                 options={"xatol": 1e-4, "fatol": 1e-8})
    return float(np.exp(r.x[0])), float(np.exp(r.x[1]))


def scoreline_true_probs(book_1x2: dict, devig="shin", rho=-0.05) -> dict:
    """ブック1X2 → de-vig → λ逆算 → WINNER18通りの真の確率 {id: prob}。"""
    p, _ = vb.devig(book_1x2, method=devig)
    lh, la = calibrate_lambda(p["H"], p["A"], rho=rho)
    m = score_model.score_matrix(lh, la, rho=rho, max_goals=10)
    return winner.matrix_to_outcomes(m.tolist()), (lh, la), p


def analyze_match(row: dict, devig="shin", threshold=0.0) -> dict:
    book = {k: row.get(f"book_{k}") for k in KEYS}
    book = {k: float(v) for k, v in book.items() if v not in (None, "")}
    if len(book) != 3:
        return {"error": "book_H/D/A が揃っていません"}

    probs, lams, p1x2 = scoreline_true_probs(book, devig=devig)

    rows = []
    for o in winner.OUTCOMES:
        wo = row.get(f"winner_{o['id']}")
        if wo in (None, ""):
            continue
        wo = float(wo)
        p = probs.get(o["id"], 0.0)
        ev = p * wo - 1.0
        rows.append({"id": o["id"], "label": o["label"], "p": p, "odds": wo,
                     "implied": 1.0 / wo if wo else None, "ev": ev,
                     "bet": ev > threshold})
    rows.sort(key=lambda x: -x["ev"])
    return {"home": row["home"], "away": row["away"], "lams": lams,
            "p1x2": p1x2, "rows": rows}


def print_match(res: dict, threshold: float):
    if res.get("error"):
        print("  " + res["error"]); return
    lh, la = res["lams"]
    p = res["p1x2"]
    print(f"\n■ {res['home']} vs {res['away']}")
    print(f"  ブック真の確率 H{p['H']:.0%}/D{p['D']:.0%}/A{p['A']:.0%}  "
          f"→ 推定λ {lh:.2f} - {la:.2f}")
    print(f"  {'スコア':<14}{'真の確率':>9}{'WINNER配当':>11}{'暗黙':>8}{'EV':>9}{'判定':>7}")
    print("  " + "-" * 58)
    for r in res["rows"]:
        mark = "★BET" if r["bet"] else ""
        print(f"  {r['label']:<14}{r['p']:>9.1%}{r['odds']:>11.1f}"
              f"{r['implied']:>8.0%}{r['ev']:>+8.0%}{mark:>7}")


def write_template(path: str) -> str:
    ids = [f"winner_{o['id']}" for o in winner.OUTCOMES]
    header = ["home", "away", "book_H", "book_D", "book_A"] + ids
    # 例: ブック1X2 + WINNERスコア配当(数値は仮)
    ex = {"home": "広島", "away": "柏", "book_H": "1.95", "book_D": "3.40",
          "book_A": "3.90"}
    for i in ids:
        ex[i] = ""
    ex["winner_1_0"] = "6.5"; ex["winner_1_1"] = "8.0"; ex["winner_0_0"] = "12.0"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=header)
        w.writeheader(); w.writerow(ex)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description="WINNER×ブック EV ビューア")
    ap.add_argument("--csv")
    ap.add_argument("--template")
    ap.add_argument("--devig", choices=["shin", "normalize"], default="shin")
    ap.add_argument("--threshold", type=float, default=0.0, help="この値超のEVをBET表示")
    a = ap.parse_args(argv)

    if a.template:
        print("テンプレ出力:", write_template(a.template))
        print("book_H/D/A に海外ブックの1X2オッズ、winner_* に各スコアのWINNER配当を記入。")
        return
    if not a.csv:
        ap.error("--csv か --template を指定してください")

    with open(a.csv, newline="", encoding="utf-8") as f:
        matches = list(csv.DictReader(f))
    print("=" * 64)
    print(f"WINNER × ブックメーカー 期待値ビュー  ({len(matches)}試合, "
          f"EVしきい値 +{a.threshold:.0%})")
    print("=" * 64)
    n_bet = 0
    for row in matches:
        res = analyze_match(row, devig=a.devig, threshold=a.threshold)
        print_match(res, a.threshold)
        n_bet += sum(1 for r in res.get("rows", []) if r.get("bet"))
    print("\n" + "=" * 64)
    if n_bet:
        print(f"+EVスポット {n_bet}件 検出(★BET)。ただし下記の前提に注意。")
    else:
        print("+EVスポットなし。WINNER控除が厚いので大半はこうなるのが正常。")
    print("【高精度の前提】 ブックは“シャープ”(Pinnacle等)を使うこと。ソフトブックだと"
          "基準がズレてEVが嘘になる。スコア直オッズがあるなら --book は1X2より正確。")
    print("=" * 64)


if __name__ == "__main__":
    main()
