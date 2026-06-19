"""
auto_ev.py — 全自動EVの計算コア(Web版と静的サイト版で共通利用)。

WINNER発売中オッズ(スクレイプ) × 海外シャープオッズ(Pinnacle/Betfair取引所) を
突き合わせ、各スコアのEVと +EVスポット を返す。
"""

from __future__ import annotations

import bookmaker
import data
import scrape_winner_live
import winner
import winner_ev_pro as pro


def compute() -> dict:
    live = scrape_winner_live.fetch_live_winner()
    sharp_map = bookmaker.fetch_wc_sharp()           # Pinnacle/Betfair 1X2+総得点+点差
    book = bookmaker.fetch_h2h("WC")                 # フォールバック用 平均1X2
    book_map = {(e["home"], e["away"]): e["odds"] for e in book.get("events", [])}

    results, spots = [], []
    for m in live:
        hen, aen = data.winner_abbr_to_en(m["home"]), data.winner_abbr_to_en(m["away"])
        rec = sharp_map.get((hen, aen))
        if rec:
            bo, totals, hcap = rec["h2h"], rec["totals"], rec["handicap"]
        else:
            bo, totals, hcap = book_map.get((hen, aen)), None, None
        if not bo:
            results.append({"home": data.jp(hen), "away": data.jp(aen),
                            "update": m["update"], "rows": [],
                            "note": "海外オッズ未提供(対戦不一致)"})
            continue
        sharp, lams, _p1x2, _ = pro.sharp_scoreline_probs(
            bo, devig="shin", totals=totals, handicap=hcap)
        rows = []
        for o in winner.OUTCOMES:
            wo = m["odds"].get(o["id"])
            if not wo:
                continue
            p = sharp.get(o["id"], 0.0)
            ev = p * wo - 1.0
            rows.append({"id": o["id"], "label": o["label"], "p": round(p, 4),
                         "odds": wo, "ev": round(ev, 4),
                         "be": round(1 / p, 1) if p > 0 else None})
            if ev > 0.05:
                b = wo - 1.0
                kf = max(0.0, (b * p - (1 - p)) / b) * 0.25 if b > 0 else 0.0
                spots.append({"match": f"{data.jp(hen)} vs {data.jp(aen)}",
                              "score": o["label"], "p": round(p, 4), "odds": wo,
                              "ev": round(ev, 4), "kelly": round(min(kf, 0.02), 4)})
        rows.sort(key=lambda x: -x["ev"])
        results.append({"home": data.jp(hen), "away": data.jp(aen),
                        "update": m["update"],
                        "lams": [round(lams[0], 2), round(lams[1], 2)], "rows": rows})
    spots.sort(key=lambda x: -x["ev"])
    return {"ok": True, "count": len(live), "results": results,
            "spots": spots, "book_note": book.get("note", "")}
