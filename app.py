"""
TOTO WINNER バリュー判定ツール — ローカルWebサーバ（スコア18通り対応版）。

機能:
  - 過去結果から Poisson(Dixon-Coles) で 18通りスコア確率を推定
  - 環境補正（標高・気温・湿度・大陸） / 気象は Open-Meteo 自動取得
  - 海外ブックメーカー(The Odds API)の1X2を自動取得し de-vig → WINNERとの乖離
  - WINNERオッズ×推定確率で各選択肢の期待値(EV)を算出、買い場を抽出
  - CSV一括入力 / バックテストは backtest.py

  pip install -r requirements.txt
  (任意) export FOOTBALL_DATA_API_KEY=...   # 過去結果の実データ
  (任意) export ODDS_API_KEY=...            # 海外オッズ自動取得
  python app.py  →  http://127.0.0.1:5000
"""

from __future__ import annotations

import csv
import io

import numpy as np
from flask import Flask, jsonify, render_template, request

import bookmaker
import data
import environment
import models
import score_model
import winner
import winner_ev_pro as pro

app = Flask(__name__)
STATE: dict = {"loaded": False}


@app.route("/")
def index():
    return render_template("index.html",
                           competitions=data.COMPETITIONS,
                           outcomes=winner.OUTCOMES)


@app.route("/api/outcomes")
def api_outcomes():
    return jsonify({"outcomes": winner.OUTCOMES})


@app.route("/api/load", methods=["POST"])
def api_load():
    body = request.get_json(force=True)
    code = body.get("competition", "WC")
    season = int(body.get("season") or data.COMPETITIONS.get(code, {}).get("default_season", 2022))

    fetched = data.fetch_matches(code, season)
    matches = fetched["matches"]
    if not matches:
        return jsonify({"ok": False, "error": "試合データを取得できませんでした"}), 400

    poisson = models.PoissonModel().fit(matches)
    # 【精度UP】代表系は Elo を国際試合の全史(20年)で確立 → 強弱を正しく分離
    if code in ("WC26", "WCI", "WCR"):
        try:
            elo_train, _ = data.load_international(min_date="2006-01-01")
            elo = models.EloModel().fit(elo_train)
        except Exception:
            elo = models.EloModel().fit(matches)
    else:
        elo = models.EloModel().fit(matches)
    STATE.update({"loaded": True, "code": code, "season": season,
                  "matches": matches, "poisson": poisson, "elo": elo})

    return jsonify({
        "ok": True, "source": fetched["source"], "note": fetched["note"],
        "competition": data.COMPETITIONS.get(code, {}).get("name", code),
        "season": season, "num_matches": len(matches),
        "teams": fetched.get("wc_teams") or poisson.teams,
        "names_jp": {t: data.jp(t) for t in (fetched.get("wc_teams") or poisson.teams)},
        "league_home_avg": round(poisson.league_home, 2),
        "league_away_avg": round(poisson.league_away, 2),
        "base_draw_rate": round(elo.base_draw, 3),
    })


@app.route("/api/auto_ev", methods=["POST"])
def api_auto_ev():
    """全自動EV: WINNER発売中の全スコア配当(スクレイプ) × 海外シャープ確率 → 各スコアのEV。"""
    import scrape_winner_live
    try:
        live = scrape_winner_live.fetch_live_winner()
    except Exception as e:  # noqa: BLE001
        return jsonify({"ok": False, "note": f"WINNER取得失敗: {e.__class__.__name__}"})
    # Pinnacle の 1X2+総得点+点差(高精度)。失敗時は平均1X2にフォールバック。
    sharp_map = bookmaker.fetch_wc_sharp()
    book = bookmaker.fetch_h2h("WC")
    book_map = {}
    for ev in book.get("events", []):
        book_map[(ev["home"], ev["away"])] = ev["odds"]
    results, spots = [], []
    for m in live:
        hen, aen = data.winner_abbr_to_en(m["home"]), data.winner_abbr_to_en(m["away"])
        rec = sharp_map.get((hen, aen))
        if rec:
            bo, totals, hcap = rec["h2h"], rec["totals"], rec["handicap"]
        else:
            bo = book_map.get((hen, aen))
            totals = hcap = None
        if not bo:
            results.append({"home": hen, "away": aen, "update": m["update"],
                            "rows": [], "note": "海外オッズ未提供(対戦不一致)"})
            continue
        sharp, lams, p1x2, _ = pro.sharp_scoreline_probs(
            bo, devig="shin", totals=totals, handicap=hcap)
        rows = []
        for o in winner.OUTCOMES:
            wo = m["odds"].get(o["id"])
            if not wo:
                continue
            p = sharp.get(o["id"], 0.0)
            ev = p * wo - 1.0
            rows.append({"id": o["id"], "label": o["label"], "p": round(p, 4),
                         "odds": wo, "ev": round(ev, 4), "be": round(1 / p, 1) if p > 0 else None})
            if ev > 0.05:
                b = wo - 1.0
                kf = max(0.0, (b * p - (1 - p)) / b) * 0.25 if b > 0 else 0.0
                kf = min(kf, 0.02)        # 1/4ケリー・上限2%
                spots.append({"match": f"{data.jp(hen)} vs {data.jp(aen)}",
                              "score": o["label"], "p": round(p, 4),
                              "odds": wo, "ev": round(ev, 4),
                              "kelly": round(kf, 4)})
        rows.sort(key=lambda x: -x["ev"])
        results.append({"home": data.jp(hen), "away": data.jp(aen),
                        "update": m["update"], "lams": [round(lams[0], 2), round(lams[1], 2)],
                        "rows": rows})
    spots.sort(key=lambda x: -x["ev"])
    return jsonify({"ok": True, "count": len(live), "results": results,
                    "spots": spots, "book_note": book.get("note", "")})


@app.route("/api/wc_schedule", methods=["POST"])
def api_wc_schedule():
    """FIFA World Cup 2026 の公式: 出場国・消化済み結果・これからの試合。キー不要。"""
    try:
        teams, played, upcoming = data.wc2026_info()
    except Exception as e:  # noqa: BLE001
        return jsonify({"ok": False, "note": f"取得失敗: {e.__class__.__name__}"})
    return jsonify({"ok": True, "teams": teams,
                    "played": played[-24:], "upcoming": upcoming[:48]})


@app.route("/api/intl_fixtures", methods=["POST"])
def api_intl_fixtures():
    """国際データ(全代表)から「今後のW杯/代表の試合」を返す。キー不要。"""
    try:
        _played, fixtures = data.load_international(min_date="2018-01-01")
    except Exception as e:  # noqa: BLE001
        return jsonify({"ok": False, "note": f"取得失敗: {e.__class__.__name__}"})
    # 未来の試合(主にW杯)を優先
    wc = [f for f in fixtures if "World Cup" in f.get("tournament", "")]
    upcoming = (wc or fixtures)[:60]
    return jsonify({"ok": True, "count": len(upcoming), "fixtures": upcoming})


@app.route("/api/wc_fixtures", methods=["POST"])
def api_wc_fixtures():
    """W杯の試合+海外シャープオッズを The Odds API から自動取得(高精度)。

    ODDS_API_KEY が必要。無ければ ok:false で案内(手入力にフォールバック)。"""
    res = bookmaker.fetch_h2h("WC")
    fixtures = [{"home": e["home"], "away": e["away"], "book_odds": e["odds"]}
                for e in res.get("events", [])]
    return jsonify({"ok": res["ok"], "note": res["note"],
                    "count": len(fixtures), "fixtures": fixtures})


@app.route("/api/weather", methods=["POST"])
def api_weather():
    b = request.get_json(force=True)
    w = environment.fetch_weather(float(b["lat"]), float(b["lon"]), b.get("date") or None)
    if not w:
        return jsonify({"ok": False, "error": "気象データを取得できませんでした"}), 400
    return jsonify({"ok": True, **w})


@app.route("/api/bookmaker", methods=["POST"])
def api_bookmaker():
    if not STATE.get("loaded"):
        return jsonify({"ok": False, "error": "先にデータをロードしてください"}), 400
    res = bookmaker.fetch_h2h(STATE["code"])
    return jsonify({"ok": res["ok"], "note": res["note"], "events": res["events"]})


def _score_predict_one(home, away, winner_odds, book_odds, env):
    adj = environment.make_adjuster(env) if env else None
    pred = score_model.predict_scores(STATE["poisson"], home, away, env_adjust=adj)
    outc = pred["outcomes"]            # {id: prob}（自前モデル）

    # 【本質】海外ブック1X2があれば、確率の基準を「シャープ市場」に差し替える。
    #   ブック1X2を de-vig → Dixon-Colesのλを逆算 → 各スコアの真の確率。
    prob_source = "model"
    book_fair_1x2 = None
    lambdas = None
    if book_odds and all(book_odds.get(k) for k in ("H", "D", "A")):
        try:
            sharp_probs, (lh, la), p1x2, _m = pro.sharp_scoreline_probs(
                {k: book_odds[k] for k in ("H", "D", "A")}, devig="shin")
            outc = sharp_probs                   # ← EVの基準をシャープに上書き
            prob_source = "sharp"
            book_fair_1x2 = {k: round(v, 4) for k, v in p1x2.items()}
            lambdas = [round(lh, 2), round(la, 2)]
            pred["wdl"] = {k: p1x2[k] for k in ("H", "D", "A")}   # 表示も真の確率に
            pred["xg"] = {"home": round(lh, 2), "away": round(la, 2)}
        except Exception:
            pass
    else:
        # ブック無し: Poisson と Elo を合議し、勝率の偏りだけ補正(弱小国の過大評価をEloが矯正)。
        # 総得点は Poisson 水準に正規化して高得点化を防ぐ。
        try:
            ep = STATE["elo"].predict(home, away)
            pois = pred["wdl"]
            # Elo(全史で確立した強さ)を主、Poisson(直近の得点傾向)を従に
            tH = 0.62 * ep["home"] + 0.38 * pois["H"]
            tA = 0.62 * ep["away"] + 0.38 * pois["A"]
            lh, la, _r = pro.calibrate_lambda(tH, tA)
            s = min(1.0, 4.5 / (lh + la)) if (lh + la) > 0 else 1.0
            lh, la = lh * s, la * s                       # 総得点が極端な時だけ抑える
            m = score_model.score_matrix(lh, la, rho=-0.05, max_goals=10)
            outc = winner.matrix_to_outcomes(m.tolist())
            pred["wdl"] = {"H": float(np.tril(m, -1).sum()), "D": float(np.trace(m)),
                           "A": float(np.triu(m, 1).sum())}   # 表示を整合
            pred["xg"] = {"home": round(lh, 2), "away": round(la, 2)}
            prob_source = "model+elo"
            lambdas = [round(lh, 2), round(la, 2)]
        except Exception:
            pass

    # 海外1X2の de-vig（W/D/L）→ 乖離（勝敗レベル）
    book_block = None
    if book_odds:
        bp, margin = bookmaker.de_vig({k: v for k, v in book_odds.items() if v})
        if bp:
            w_wdl = {}
            for k in ("H", "D", "A"):
                wo = (winner_odds or {}).get("_wdl_" + k)
                w_wdl[k] = wo
            book_block = {
                "fair": {k: round(v, 4) for k, v in bp.items()},
                "margin": margin,
                "model_wdl": {k: round(pred["wdl"][k], 4) for k in ("H", "D", "A")},
                "divergence": bookmaker.divergence(
                    {k: w_wdl.get(k) for k in ("H", "D", "A")}, bp),
            }

    # 18通りの EV（WINNERオッズ × モデル確率）
    rows = []
    best = None
    for o in winner.OUTCOMES:
        oid = o["id"]
        p = outc[oid]
        wo = (winner_odds or {}).get(oid)
        ev = (p * wo - 1.0) if (wo and wo > 0) else None
        implied = (1.0 / wo) if (wo and wo > 0) else None
        rows.append({"id": oid, "label": o["label"], "prob": round(p, 4),
                     "odds": wo, "implied": round(implied, 4) if implied else None,
                     "ev": round(ev, 4) if ev is not None else None,
                     "value": bool(ev is not None and ev > 0)})
        if ev is not None and ev > 0 and (best is None or ev > best["ev"]):
            best = {"id": oid, "label": o["label"], "ev": round(ev, 4),
                    "prob": round(p, 4), "odds": wo}

    return {
        "home": home, "away": away,
        "xg": pred["xg"], "top_score": pred["top_score"],
        "wdl": {k: round(pred["wdl"][k], 4) for k in ("H", "D", "A")},
        "env": pred["env"], "rows": rows, "best": best, "book": book_block,
        "prob_source": prob_source, "book_fair_1x2": book_fair_1x2,
        "lambdas": lambdas,
    }


@app.route("/api/score_predict", methods=["POST"])
def api_score_predict():
    if not STATE.get("loaded"):
        return jsonify({"ok": False, "error": "先にデータをロードしてください"}), 400
    body = request.get_json(force=True)
    results = []
    for f in body.get("fixtures", []):
        home, away = f.get("home"), f.get("away")
        if not home or not away or home == away:
            continue
        env = f.get("env") or None
        if env and not any(v is not None for v in env.values()):
            env = None
        results.append(_score_predict_one(home, away,
                                          f.get("winner_odds") or {},
                                          f.get("book_odds") or {}, env))
    # 期待値が高い順
    results.sort(key=lambda r: (r["best"]["ev"] if r["best"] else -999), reverse=True)
    return jsonify({"ok": True, "results": results})


@app.route("/api/import_csv", methods=["POST"])
def api_import_csv():
    """CSV → fixtures。列: home,away,[alt,temp,humidity,confed,]<outcome_id...>,
       海外1X2は book_H,book_D,book_A。WINNER勝敗オッズは wdl_H,wdl_D,wdl_A。"""
    text = request.get_data(as_text=True)
    fixtures = []
    reader = csv.DictReader(io.StringIO(text))
    oids = {o["id"] for o in winner.OUTCOMES}
    for row in reader:
        row = {(k or "").strip(): (v or "").strip() for k, v in row.items()}
        if not row.get("home") or not row.get("away"):
            continue
        fx = {"home": row["home"], "away": row["away"],
              "winner_odds": {}, "book_odds": {}, "env": {}}
        for oid in oids:
            if row.get(oid):
                fx["winner_odds"][oid] = _f(row[oid])
        for k in ("H", "D", "A"):
            if row.get("wdl_" + k):
                fx["winner_odds"]["_wdl_" + k] = _f(row["wdl_" + k])
            if row.get("book_" + k):
                fx["book_odds"][k] = _f(row["book_" + k])
        for k in ("alt", "temp", "humidity"):
            if row.get(k):
                fx["env"][k] = _f(row[k])
        if row.get("confed"):
            fx["env"]["confed"] = row["confed"]
        if not any(v is not None for v in fx["env"].values()):
            fx["env"] = None
        fixtures.append(fx)
    return jsonify({"ok": True, "count": len(fixtures), "fixtures": fixtures})


def _f(v):
    try:
        return float(v)
    except (ValueError, TypeError):
        return None


if __name__ == "__main__":
    import os
    # 本番(デプロイ)では 0.0.0.0、debugは環境変数で明示時のみ
    app.run(host=os.environ.get("HOST", "0.0.0.0"),
            port=int(os.environ.get("PORT", "8000")),
            debug=os.environ.get("FLASK_DEBUG") == "1")
