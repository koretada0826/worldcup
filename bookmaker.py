"""
海外ブックメーカーのオッズ取得・正規化・乖離計算。

- The Odds API (https://the-odds-api.com) を ODDS_API_KEY で利用。
- まず 1X2(h2h) を自動取得（無料プランで取りやすい）。
- スコア的中(correct_score)市場も試行するが、無料/対象が限られるため取れなければ
  手入力/CSV にフォールバック（app側で対応）。
- de-vig: ブックメーカーは控除(マージン)込みなので、暗黙確率を和=1へ正規化して
  「公正確率」を推定する。
- 乖離: WINNER暗黙確率 と ブックメーカー公正確率 の差。WINNERが厚い(=オッズ高い)ほど妙味。
"""

from __future__ import annotations

import os

import requests

BASE = "https://api.the-odds-api.com/v4"

# WINNERのコンペ → The Odds API の sport_key（代表）
SPORT_KEYS = {
    "WC26": "soccer_fifa_world_cup",   # W杯2026専用モード
    "WCI": "soccer_fifa_world_cup",
    "WCR": "soccer_fifa_world_cup",
    "WC": "soccer_fifa_world_cup",
    "EC": "soccer_uefa_european_championship",
    "CL": "soccer_uefa_champs_league",
    "PL": "soccer_epl",
    "PD": "soccer_spain_la_liga",
    "SA": "soccer_italy_serie_a",
    "BL1": "soccer_germany_bundesliga",
    "FL1": "soccer_france_ligue_one",
}


def api_key() -> str | None:
    return os.environ.get("ODDS_API_KEY") or None


def de_vig(odds: dict):
    """{label: decimal_odds} → (公正確率{label:prob}, マージン)。不正なら (None, None)。"""
    inv = {k: (1.0 / v) for k, v in odds.items() if v and v > 0}
    s = sum(inv.values())
    if s <= 0:
        return None, None
    probs = {k: v / s for k, v in inv.items()}
    return probs, round(s - 1.0, 4)  # マージン = 控除率の目安


def fetch_h2h(code: str) -> dict:
    """1X2オッズを各試合について取得。戻り: {ok, events:[{home,away,odds{H,D,A},...}], note}"""
    key = api_key()
    if not key:
        return {"ok": False, "events": [], "note": "ODDS_API_KEY 未設定。海外オッズは手入力/CSVで。"}
    sport = SPORT_KEYS.get(code)
    if not sport:
        return {"ok": False, "events": [], "note": f"{code} は The Odds API 対象外。手入力/CSVで。"}
    try:
        r = requests.get(
            f"{BASE}/sports/{sport}/odds",
            params={"apiKey": key, "regions": "uk,eu", "markets": "h2h",
                    "oddsFormat": "decimal"},
            timeout=20,
        )
        if r.status_code != 200:
            return {"ok": False, "events": [],
                    "note": f"The Odds API 応答 {r.status_code}。手入力/CSVで。"}
        events = []
        for ev in r.json():
            home, away = ev.get("home_team"), ev.get("away_team")
            # 全ブックメーカーの平均オッズ（外れ値をならす）
            agg = {"H": [], "D": [], "A": []}
            for bk in ev.get("bookmakers", []):
                for mk in bk.get("markets", []):
                    if mk.get("key") != "h2h":
                        continue
                    for oc in mk.get("outcomes", []):
                        nm = oc.get("name")
                        price = oc.get("price")
                        if nm == home:
                            agg["H"].append(price)
                        elif nm == away:
                            agg["A"].append(price)
                        elif nm and nm.lower() == "draw":
                            agg["D"].append(price)
            odds = {k: round(sum(v) / len(v), 3) for k, v in agg.items() if v}
            if len(odds) == 3:
                events.append({"home": home, "away": away, "odds": odds,
                               "commence": ev.get("commence_time", "")})
        return {"ok": True, "events": events,
                "note": f"The Odds API から {len(events)} 試合の1X2を取得"}
    except requests.RequestException as e:
        return {"ok": False, "events": [], "note": f"接続失敗({e.__class__.__name__})。手入力/CSVで。"}


def fetch_wc_sharp() -> dict:
    """W杯の Pinnacle(最シャープ) 1X2+総得点+点差 を取得。

    戻り: {(home,away): {"h2h":{H,D,A}, "totals":{line,over,under},
                          "handicap":{line(home), home, away}}}
    """
    key = api_key()
    if not key:
        return {}
    try:
        r = requests.get(
            f"{BASE}/sports/soccer_fifa_world_cup/odds",
            params={"apiKey": key, "regions": "eu,uk", "markets": "h2h,totals,spreads",
                    "oddsFormat": "decimal",
                    "bookmakers": "betfair_ex_eu,betfair_ex_uk,pinnacle"}, timeout=20)
        if r.status_code != 200:
            return {}
        # 1X2は最もシャープな本(margin最小)を採用。取引所>Pinnacle。
        _pri = {"betfair_ex_eu": 0, "betfair_ex_uk": 0, "pinnacle": 1}
        out = {}
        for ev in r.json():
            home, away = ev.get("home_team"), ev.get("away_team")
            rec = {"h2h": {}, "totals": None, "handicap": None, "h2h_src": None}
            best_h2h_pri = 99
            for bk in ev.get("bookmakers", []):
                src = bk.get("key")
                for mk in bk.get("markets", []):
                    oc = mk.get("outcomes", [])
                    if mk["key"] == "h2h" and len(oc) == 3:
                        pri = _pri.get(src, 9)
                        if pri < best_h2h_pri:    # よりシャープな本で上書き
                            best_h2h_pri = pri
                            h2h = {}
                            for o in oc:
                                if o["name"] == home:
                                    h2h["H"] = o["price"]
                                elif o["name"] == away:
                                    h2h["A"] = o["price"]
                                elif str(o["name"]).lower() == "draw":
                                    h2h["D"] = o["price"]
                            if len(h2h) == 3:
                                rec["h2h"], rec["h2h_src"] = h2h, src
                    elif mk["key"] == "totals" and len(oc) >= 2 and not rec["totals"]:
                        ov = next((o for o in oc if o["name"] == "Over"), None)
                        un = next((o for o in oc if o["name"] == "Under"), None)
                        if ov and un:
                            rec["totals"] = {"line": ov.get("point"),
                                             "over": ov["price"], "under": un["price"]}
                    elif mk["key"] == "spreads" and len(oc) >= 2 and not rec["handicap"]:
                        ho = next((o for o in oc if o["name"] == home), None)
                        ao = next((o for o in oc if o["name"] == away), None)
                        if ho and ao:
                            rec["handicap"] = {"line": ho.get("point"),
                                               "home": ho["price"], "away": ao["price"]}
            if len(rec["h2h"]) == 3:
                out[(home, away)] = rec
        return out
    except requests.RequestException:
        return {}


def divergence(winner_odds: dict, book_probs: dict) -> dict:
    """各選択肢で WINNER暗黙確率 と ブックメーカー公正確率 の乖離を出す。

    winner_odds: {key: WINNERオッズ}, book_probs: {key: 公正確率}
    乖離 = winner_implied - book_fair （負＝WINNERの方が確率を高く見ている＝オッズ薄い、
           正は逆だが、ここでは "edge" = book_fair*winner_odds - 1 を妙味指標に。）
    """
    out = {}
    for k, wo in winner_odds.items():
        if not wo or wo <= 0:
            out[k] = None
            continue
        w_imp = 1.0 / wo
        bf = book_probs.get(k)
        if bf is None:
            out[k] = {"winner_implied": round(w_imp, 4), "book_fair": None,
                      "gap": None, "edge": None}
            continue
        edge = bf * wo - 1.0     # ブック公正確率を真値とみなしたWINNER期待値
        out[k] = {
            "winner_implied": round(w_imp, 4),
            "book_fair": round(bf, 4),
            "gap": round(w_imp - bf, 4),   # 正: WINNERが過小評価(=妙味なし側), 負: 妙味側
            "edge": round(edge, 4),        # 正: ブック基準で買い
        }
    return out
