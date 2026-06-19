"""
winner_ev_pro.py — WINNER 期待値ツール(講義の本質を全部織り込んだ決定版)。

織り込んだ「角度」(講義の各講):
  第2講 シャープ基準  : ブック1X2を de-vig → Dixon-Coles λ逆算 → 各スコアの真の確率 p_true
  第3講 de-vig各種    : --devig shin|power|normalize(power=本命大穴バイアス補正)
  第4/5講 群衆バイアス: WINNERの全オッズを de-vig → 群衆の暗黙確率を復元し、
                        p_true との「ズレ(=価値の源泉)」を可視化。実効控除も実測。
  第6講 +EVの条件     : EVだけでなく「必要倍率(=Σ1/odds)」を表示。
                        p_true/群衆確率 が控除倍率を超えて初めて買い、を数式で見せる。
  第7講 CLV           : --clv で「買値 vs 締切値」のクロージングラインバリューを採点。
  第8講 ケリー/破産   : +EVには 1/4ケリー+上限で推奨額、総エクスポージャと注意。
  第9講 統計的謙虚    : --threshold(安全マージン)未満のEVは無視。誤差を買わない。

入力CSV(1行=1試合)。WINNERは全選択肢の配当を入れるほど群衆復元が正確:
  home,away,book_H,book_D,book_A,winner_0_0,winner_1_0,...,winner_other_home,...

使い方:
  python winner_ev_pro.py --template ev_pro_template.csv
  python winner_ev_pro.py --csv ev_input.csv --bankroll 100000 --threshold 0.05
  python winner_ev_pro.py --clv clv_log.csv          # CLV採点モード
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
DRAW_IDS = {"0_0", "1_1", "2_2", "other_draw"}


# ---------- 第2講: ブック1X2(+総得点) → λ → スコア真の確率 ----------
def calibrate_lambda(pH, pA, rho=-0.05, line=None, p_over=None,
                     hcap=None, p_cover=None, fit_rho=False):
    """1X2に合うλを逆算。総得点(line/p_over)・点差(hcap/p_cover)も合わせる。
    fit_rho=True なら低スコア補正rhoも同時フィット(制約が多い時のみ・自由度UP)。
    戻り: (λ_home, λ_away, rho)。
    """
    _idx = np.arange(11)
    _tot = _idx[:, None] + _idx[None, :]
    _mar = _idx[:, None] - _idx[None, :]

    def loss(x):
        lh, la = np.exp(x[0]), np.exp(x[1])
        rr = float(np.clip(x[2], -0.2, 0.15)) if fit_rho else rho
        m = score_model.score_matrix(lh, la, rho=rr, max_goals=10)
        # 1X2(取引所=最も真実に近い)を最優先。総得点/点差は分布の形を補う副次制約。
        l = 3.0 * ((np.tril(m, -1).sum() - pH) ** 2 + (np.triu(m, 1).sum() - pA) ** 2)
        if line is not None and p_over is not None:
            l += 1.0 * (m[_tot > line].sum() - p_over) ** 2
        if hcap is not None and p_cover is not None:
            l += 1.0 * (m[_mar > -hcap].sum() - p_cover) ** 2
        return l
    x0 = [np.log(1.3), np.log(1.1), rho]
    r = minimize(loss, x0, method="Nelder-Mead",
                 options={"xatol": 1e-4, "fatol": 1e-11, "maxiter": 800})
    rr = float(np.clip(r.x[2], -0.2, 0.15)) if fit_rho else rho
    return float(np.exp(r.x[0])), float(np.exp(r.x[1])), rr


def sharp_scoreline_probs(book_1x2, devig, rho=-0.05, totals=None, handicap=None):
    """totals(総得点)/handicap(点差) を渡すとスコア分布の精度が上がる。

    totals={'line','over','under'} / handicap={'line'(home), 'home','away'}(各オッズ)
    """
    p, margin = vb.devig(book_1x2, method=devig)
    line = p_over = hcap = p_cover = None
    if totals and totals.get("over") and totals.get("under"):
        io, iu = 1.0 / totals["over"], 1.0 / totals["under"]
        p_over, line = io / (io + iu), totals["line"]
    if handicap and handicap.get("home") and handicap.get("away"):
        ih, ia = 1.0 / handicap["home"], 1.0 / handicap["away"]
        p_cover, hcap = ih / (ih + ia), handicap["line"]
    fit_rho = (line is not None) or (hcap is not None)   # 制約が多い時だけrhoも動かす
    lh, la, rr = calibrate_lambda(p["H"], p["A"], rho=rho, line=line, p_over=p_over,
                                  hcap=hcap, p_cover=p_cover, fit_rho=fit_rho)
    m = score_model.score_matrix(lh, la, rho=rr, max_goals=10)
    return winner.matrix_to_outcomes(m.tolist()), (lh, la), p, margin


# ---------- 第4/5講: WINNER全オッズ → 群衆確率 + 実効控除 ----------
def crowd_probs(winner_odds: dict):
    inv = {k: 1.0 / v for k, v in winner_odds.items() if v and v > 0}
    s = sum(inv.values())
    if s <= 0:
        return {}, None, None
    crowd = {k: v / s for k, v in inv.items()}
    takeout = 1.0 - 1.0 / s        # 実効控除 = 1 - 1/Σ(1/odds)
    need_ratio = s                 # +EVに必要な p_true/群衆確率 のしきい値
    return crowd, takeout, need_ratio


def analyze(row, devig, bankroll, threshold, kelly_frac=0.25, cap=0.02):
    book = {k: float(row[f"book_{k}"]) for k in KEYS if row.get(f"book_{k}")}
    if len(book) != 3:
        return {"error": "book_H/D/A が不足"}
    p_true_all, lams, p1x2, book_margin = sharp_scoreline_probs(book, devig)

    wodds = {o["id"]: float(row[f"winner_{o['id']}"])
             for o in winner.OUTCOMES if row.get(f"winner_{o['id']}")}
    crowd, takeout, need_ratio = crowd_probs(wodds)

    rows = []
    for o in winner.OUTCOMES:
        if o["id"] not in wodds:
            continue
        odds = wodds[o["id"]]
        p = p_true_all.get(o["id"], 0.0)
        cp = crowd.get(o["id"]) if crowd else None
        ev = p * odds - 1.0
        bet = ev > threshold
        stake, frac = (vb.kelly_stake(p, odds, bankroll, kelly_frac, cap)
                       if bet else (0.0, 0.0))
        rows.append({
            "label": o["label"], "is_draw": o["id"] in DRAW_IDS,
            "p_true": p, "crowd": cp, "odds": odds,
            "ratio": (p / cp) if cp else None,   # p_true/群衆確率
            "ev": ev, "bet": bet, "stake": stake,
        })
    rows.sort(key=lambda x: -x["ev"])
    return {"home": row["home"], "away": row["away"], "lams": lams, "p1x2": p1x2,
            "book_margin": book_margin, "takeout": takeout, "need_ratio": need_ratio,
            "rows": rows}


def print_match(res):
    if res.get("error"):
        print("  " + res["error"]); return
    lh, la = res["lams"]; p = res["p1x2"]
    to = res["takeout"]; nr = res["need_ratio"]
    print(f"\n■ {res['home']} vs {res['away']}")
    print(f"  ブック真確率 H{p['H']:.0%}/D{p['D']:.0%}/A{p['A']:.0%} (margin{res['book_margin']:.0%})"
          f" → λ{lh:.2f}-{la:.2f}")
    if to is not None:
        print(f"  WINNER実効控除 {to:.0%}  → +EVに必要な『真確率÷群衆確率』> {nr:.2f}倍")
    print(f"  {'スコア':<12}{'真確率':>7}{'群衆':>7}{'倍率比':>7}{'配当':>7}{'EV':>8}{'推奨額':>9}")
    print("  " + "-" * 60)
    for r in res["rows"]:
        cp = f"{r['crowd']:.0%}" if r["crowd"] is not None else "-"
        rt = f"{r['ratio']:.2f}" if r["ratio"] is not None else "-"
        mark = f"{r['stake']:,.0f}" if r["bet"] else ""
        star = "★" if r["bet"] else " "
        print(f" {star}{r['label']:<11}{r['p_true']:>7.0%}{cp:>7}{rt:>7}"
              f"{r['odds']:>7.1f}{r['ev']:>+8.0%}{mark:>9}")


def slate_bias_report(all_rows):
    """第5講: 群衆の系統バイアスを実測(引分バイアス / 本命大穴バイアス)。"""
    have = [r for r in all_rows if r["crowd"] is not None]
    if not have:
        print("\n(WINNER全オッズが無いため群衆バイアスは測れません)")
        return
    print("\n── 群衆バイアス実測(p_true − 群衆確率, 正=群衆が過小評価=妙味側) ──")
    dr = [r["p_true"] - r["crowd"] for r in have if r["is_draw"]]
    nd = [r["p_true"] - r["crowd"] for r in have if not r["is_draw"]]
    if dr:
        print(f"  引分系  : 平均ズレ {np.mean(dr):+.1%}  (n={len(dr)})  "
              f"{'→ 群衆は引分を過小評価' if np.mean(dr) > 0 else '→ 過大評価'}")
    if nd:
        print(f"  非引分  : 平均ズレ {np.mean(nd):+.1%}  (n={len(nd)})")
    # 本命・大穴: 真確率帯ごとのズレ
    print("  本命大穴: ", end="")
    bins = [(0, 0.05, "大穴<5%"), (0.05, 0.12, "中5-12%"), (0.12, 1.0, "本命>12%")]
    parts = []
    for lo, hi, name in bins:
        g = [r["p_true"] - r["crowd"] for r in have if lo <= r["p_true"] < hi]
        if g:
            parts.append(f"{name} {np.mean(g):+.1%}")
    print(" / ".join(parts))
    print("    (大穴がマイナス=群衆が大穴を買いすぎ=本命大穴バイアス。第3/5講)")


# ---------- 第7講: CLV採点 ----------
def clv_report(path):
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    print("=" * 60)
    print("CLV(クロージングラインバリュー)採点  ※運抜きで+EVかを測る")
    print("=" * 60)
    print(f"{'試合/買い目':<22}{'買値':>7}{'締切値':>8}{'CLV':>8}")
    print("-" * 45)
    clvs = []
    for r in rows:
        bet_o, close_o = float(r["bet_odds"]), float(r["close_odds"])
        clv = bet_o / close_o - 1.0    # 締切で価格が自分有利に動いたか
        clvs.append(clv)
        print(f"{r.get('label','')[:22]:<22}{bet_o:>7.2f}{close_o:>8.2f}{clv:>+7.1%}")
    print("-" * 45)
    m = float(np.mean(clvs))
    print(f"平均CLV {m:+.2%}  →  {'プラス=長期的に勝っている兆候' if m>0 else 'マイナス=負け筋。手法を見直し'}")
    print("(結果が外れてもCLVが+なら“正しい賭け”。勝敗ではなくこれで自分を採点)")
    print("=" * 60)


def write_template(path):
    ids = [f"winner_{o['id']}" for o in winner.OUTCOMES]
    header = ["home", "away", "book_H", "book_D", "book_A"] + ids
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=header); w.writeheader()
        ex = {"home": "広島", "away": "柏", "book_H": "2.6", "book_D": "3.1", "book_A": "2.7"}
        for i in ids:
            ex[i] = ""
        w.writerow(ex)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description="WINNER 期待値ツール(本質織り込み版)")
    ap.add_argument("--csv")
    ap.add_argument("--template")
    ap.add_argument("--clv")
    ap.add_argument("--devig", choices=["shin", "power", "normalize"], default="shin")
    ap.add_argument("--bankroll", type=float, default=100000)
    ap.add_argument("--threshold", type=float, default=0.05,
                    help="安全マージン: このEV超のみBET(モデル誤差を買わない・第9講)")
    a = ap.parse_args(argv)

    if a.template:
        print("テンプレ出力:", write_template(a.template)); return
    if a.clv:
        clv_report(a.clv); return
    if not a.csv:
        ap.error("--csv / --template / --clv のいずれかを指定")

    matches = list(csv.DictReader(open(a.csv, encoding="utf-8")))
    print("=" * 70)
    print(f"WINNER 期待値ツール(本質版)  {len(matches)}試合  de-vig={a.devig}  "
          f"安全マージン+{a.threshold:.0%}  bankroll={a.bankroll:,.0f}")
    print("=" * 70)
    all_rows, total_stake, n_bet = [], 0.0, 0
    for row in matches:
        res = analyze(row, a.devig, a.bankroll, a.threshold)
        print_match(res)
        for r in res.get("rows", []):
            all_rows.append(r)
            if r["bet"]:
                n_bet += 1; total_stake += r["stake"]
    slate_bias_report(all_rows)
    print("\n" + "=" * 70)
    print(f"+EVスポット {n_bet}件  推奨総額 {total_stake:,.0f}円 "
          f"(bankroll比 {total_stake/a.bankroll:.1%})")
    if n_bet == 0:
        print("→ +EVなし。控除53%のWINNERではこれが正常。無理に張らないのが最大の防御。")
    print("【第8講】+EVでも分散は大きい。1/4ケリー+上限を守り、総額を膨らませない。")
    print("【前提】ブックはシャープ(Pinnacle等)。基準が緩いとEVは全部嘘になる(第2/10講)。")
    print("=" * 70)


if __name__ == "__main__":
    main()
