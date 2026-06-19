"""
scrape_winner_live.py — WINNER「発売中」試合の全スコア配当(リアルタイム)を自動取得。

公式 sp.toto-dream.com の購入フローを cookie セッションで辿り、各試合ページから
  - 対戦カード(略称カタカナ)
  - 18通りの選択肢ごとの確定前オッズ(払戻倍率=ext-js-refundRate)
  - オッズ更新時刻
を抽出する。winner.py の18通りIDに正規化して返す。

戻り: [{home, away, update, odds:{outcome_id: 倍率}}]
"""

from __future__ import annotations

import http.cookiejar
import re
import urllib.request

import winner

BASE = "https://sp.toto-dream.com/dcs/subos/screen/si31/ssin049/"
TOP = "PGSSIN04901InitWinnerTop.form"
GAME = "PGSSIN04901LnkChooseSaleClosingGameSuccer.form"


def _session():
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    op.addheaders = [("User-Agent", "Mozilla/5.0 (personal EV tool)"),
                     ("Referer", BASE + TOP)]
    return op


def _get(op, path):
    return op.open(urllib.request.Request((BASE + path).replace(" ", "%20")),
                   timeout=30).read().decode("utf-8", errors="replace")


def _label_to_id(label, home, away):
    """ページのラベル → winner.py の outcome_id。"""
    m = re.match(r'\s*(\d)\s*-\s*(\d)\s*$', label)
    if m:
        return f"{m.group(1)}_{m.group(2)}"
    if "引" in label:                      # 引き分(その他)
        return "other_draw"
    if home and home in label:             # 「(ホーム)が4得点以上で勝利」
        return "other_home"
    if away and away in label:
        return "other_away"
    return None


def _parse_match(raw):
    hm = re.search(r'id="abbHmTeamNm">([^<]+)<', raw)
    aw = re.search(r'id="abbAwTeamNm">([^<]+)<', raw)
    if not (hm and aw):
        return None
    home, away = hm.group(1).strip(), aw.group(1).strip()
    upd = re.search(r'id="oddsUpdateTime">([^<]+)<', raw)

    # 各 refundRate(オッズ)に対し、その直前パネルのラベルを対応づける
    segs = raw.split('ext-js-refundRate">')
    odds = {}
    for k in range(1, len(segs)):
        mo = re.match(r'([\d.]+)', segs[k])
        if not mo:
            continue
        val = float(mo.group(1))
        before = re.sub(r'<[^>]+>', ' ', segs[k - 1])
        # 直近のスコア or バケツラベル
        sc = re.findall(r'(\d\s*-\s*\d)', before)
        if sc:
            label = sc[-1]
        else:
            b = re.findall(r'(その他[^ ]*|[ｦ-ﾟ一-鿿]+が\s*\d得点以上で勝利|引き?分)', before)
            label = b[-1] if b else ""
        oid = _label_to_id(label, home, away)
        if oid:
            odds[oid] = val
    return {"home": home, "away": away,
            "update": upd.group(1).strip() if upd else "", "odds": odds}


def fetch_live_winner() -> list[dict]:
    op = _session()
    top = _get(op, TOP)
    import html as _html
    matches = list(dict.fromkeys(
        re.findall(r'commodityId=([0-9A-Fa-f]+)&holdCntId=(\d+)', _html.unescape(top))))
    out = []
    for cid, hid in matches:
        try:
            raw = _get(op, f"{GAME}?commodityId={cid}&holdCntId={hid}")
            m = _parse_match(raw)
            if m and m["odds"]:
                out.append(m)
        except Exception:
            continue
    return out


if __name__ == "__main__":
    ms = fetch_live_winner()
    print(f"発売中 {len(ms)}試合 取得")
    for m in ms:
        print(f"\n{m['home']} vs {m['away']}  (更新: {m['update']})")
        print("  18通り:", len(m["odds"]),
              "/ 例:", {k: m["odds"][k] for k in list(m["odds"])[:5]})
