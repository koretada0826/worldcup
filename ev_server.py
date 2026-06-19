"""
ev_server.py — winner_ev_pro(本質織り込みEVツール)の Web UI。

ブラウザで:
  - ブック1X2 + WINNER全オッズのCSVを貼り付け → EV表 / 群衆バイアス / ケリー推奨を表示
  - CLVタブで 買値 vs 締切値 を採点

起動:
  PORT=8000 python3 ev_server.py   → http://127.0.0.1:8000/
"""

from __future__ import annotations

import os

import numpy as np
from flask import Flask, render_template, request

import winner
import winner_ev_pro as pro

app = Flask(__name__)

# デモ用のプリセットCSV(全18オッズ・控除50%・引分過小のサンプル)
DEMO_CSV = None


def _demo_csv() -> str:
    global DEMO_CSV
    if DEMO_CSV:
        return DEMO_CSV
    import csv
    import io
    import score_model
    ids = [o["id"] for o in winner.OUTCOMES]
    hdr = ["home", "away", "book_H", "book_D", "book_A"] + [f"winner_{i}" for i in ids]

    def make(h, a, bH, bD, bA, lh, la):
        m = score_model.score_matrix(lh, la, rho=-0.05, max_goals=10)
        pt = winner.matrix_to_outcomes(m.tolist())
        crowd = {}
        for o in winner.OUTCOMES:
            pv = pt[o["id"]]; f = 1.0
            if o["id"] in pro.DRAW_IDS:
                f = 0.7
            if pv > 0.12:
                f *= 1.25
            crowd[o["id"]] = pv * f
        s = sum(crowd.values())
        row = {"home": h, "away": a, "book_H": bH, "book_D": bD, "book_A": bA}
        for pid in ids:
            row[f"winner_{pid}"] = round(0.5 / max(crowd[pid] / s, 1e-4), 1)
        return row
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=hdr); w.writeheader()
    w.writerow(make("広島", "柏", "2.6", "3.1", "2.7", 1.2, 1.15))
    w.writerow(make("神戸", "湘南", "1.45", "4.2", "6.5", 2.0, 0.8))
    DEMO_CSV = buf.getvalue()
    return DEMO_CSV


def _parse_csv(text: str) -> list[dict]:
    import csv
    import io
    return list(csv.DictReader(io.StringIO(text.strip())))


def _bias(all_rows):
    have = [r for r in all_rows if r["crowd"] is not None]
    if not have:
        return None
    dr = [r["p_true"] - r["crowd"] for r in have if r["is_draw"]]
    nd = [r["p_true"] - r["crowd"] for r in have if not r["is_draw"]]
    bins = [(0, 0.05, "大穴<5%"), (0.05, 0.12, "中5-12%"), (0.12, 1.0, "本命>12%")]
    fl = []
    for lo, hi, name in bins:
        g = [r["p_true"] - r["crowd"] for r in have if lo <= r["p_true"] < hi]
        if g:
            fl.append({"name": name, "gap": float(np.mean(g))})
    return {"draw": float(np.mean(dr)) if dr else None,
            "nondraw": float(np.mean(nd)) if nd else None, "fl": fl}


@app.route("/", methods=["GET", "POST"])
def index():
    csv_text = request.form.get("csv") or _demo_csv()
    devig = request.form.get("devig", "shin")
    try:
        bankroll = float(request.form.get("bankroll", 100000))
        threshold = float(request.form.get("threshold", 0.05))
    except ValueError:
        bankroll, threshold = 100000, 0.05

    results, all_rows, n_bet, total_stake, err = [], [], 0, 0.0, None
    # GET(初回)でもデモCSVを即計算して結果を表示する(空フォームにしない)
    try:
        for row in _parse_csv(csv_text):
            res = pro.analyze(row, devig, bankroll, threshold)
            results.append(res)
            for r in res.get("rows", []):
                all_rows.append(r)
                if r["bet"]:
                    n_bet += 1; total_stake += r["stake"]
    except Exception as e:  # noqa: BLE001
        err = f"{e.__class__.__name__}: {e}"

    return render_template("ev.html", csv_text=csv_text, devig=devig,
                           bankroll=bankroll, threshold=threshold,
                           results=results, bias=_bias(all_rows),
                           n_bet=n_bet, total_stake=total_stake,
                           submitted=True, err=err)


@app.route("/clv", methods=["GET", "POST"])
def clv():
    text = request.form.get("clv") or "label,bet_odds,close_odds\n広島-柏 1-1,8.0,7.2\n神戸-湘南 2-0,9.0,9.8"
    rows, avg, err = [], None, None
    if request.method == "POST":
        try:
            data = _parse_csv(text)
            clvs = []
            for r in data:
                bo, co = float(r["bet_odds"]), float(r["close_odds"])
                v = bo / co - 1.0
                clvs.append(v)
                rows.append({"label": r.get("label", ""), "bet": bo, "close": co, "clv": v})
            avg = float(np.mean(clvs)) if clvs else None
        except Exception as e:  # noqa: BLE001
            err = f"{e.__class__.__name__}: {e}"
    return render_template("clv.html", clv_text=text, rows=rows, avg=avg,
                           submitted=(request.method == "POST"), err=err)


if __name__ == "__main__":
    app.run(debug=True, port=int(os.environ.get("PORT", "8000")))
