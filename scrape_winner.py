"""
scrape_winner.py — WINNER(サッカー)の結果一覧ページから実データを収集する。

【判明した前提(重要)】
  WINNER は固定オッズではなく "パリミュチュエル(山分け)" 方式:
    - オッズ(払戻倍率)は投票状況で決まり、人気薄の選択ほど高い
    - 試合開始10分前の締切で最終オッズ確定、当せん金 = 200円 × 最終オッズ
  → よって「人気薄を突く(contrarian)」がそのまま+EVの狙い目になる。

【収集できるもの】
  対戦カード(略称カタカナ) / 的中スコア(h-a) / 当せん金(→ 当せった選択のオッズ) /
  おおよその時期(window_from)。cookieセッションで MonthSubtract を辿り過去へ遡及できる
  (WINNER全史 ≈ 2023-11〜 で 700試合超を一括収集可能)。
  外れた選択肢のオッズは一覧に無いが、固定買い目の回収率検証には不要
  (当たり=既知配当、外れ=常に-1)。

出力CSV列:
  window_from, home, away, res_h, res_a, win_is_bucket, win_label, payout_yen, win_odds

使い方:
  python scrape_winner.py --months 30          # 過去30ヶ月を遡及収集 → winner_results.csv
  python scrape_winner.py --months 0           # 直近回のみ
"""

from __future__ import annotations

import argparse
import csv
import html
import http.cookiejar
import re
import time
import urllib.request

BASE = "https://sp.toto-dream.com/dcs/subos/screen/si46/ssin064/"
INIT = "PGSSIN06401InitResultListSoccerMatch.form"
DEFAULT_URL = BASE + INIT

UNIT = 200.0  # 1口の金額(円)


def _session():
    """cookie 付きセッション(過去回ナビは session 必須)。"""
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    op.addheaders = [("User-Agent", "Mozilla/5.0 (personal backtest data collection)"),
                     ("Referer", DEFAULT_URL)]
    return op


def _get(op, path: str) -> str:
    url = (BASE + path) if not path.startswith("http") else path
    return op.open(urllib.request.Request(url.replace(" ", "%20")), timeout=30
                   ).read().decode("utf-8", errors="replace")


def fetch(url: str) -> str:
    op = _session()
    return _get(op, url)


def _window_label(htmltext: str) -> str:
    m = re.search(r'dateFrom=([\d]{4}-[\d]{2}-[\d]{2})', html.unescape(htmltext))
    return m.group(1) if m else ""


def _month_subtract_link(htmltext: str) -> str | None:
    m = re.search(r'href="(PGSSIN06401MonthSubtract\.form[^"]+)"', html.unescape(htmltext))
    return m.group(1) if m else None


def collect_history(months_back: int = 12, pause: float = 0.4) -> list[dict]:
    """セッションを張り、MonthSubtract を辿って過去 months_back ヶ月ぶんを収集。"""
    op = _session()
    page = _get(op, INIT)
    all_rows, seen = [], set()

    def absorb(p):
        win = _window_label(p)
        for r in parse(p):
            key = (win, r["home"], r["away"], r["res_h"], r["res_a"], r["payout_yen"])
            if key in seen:
                continue
            seen.add(key)
            r["window_from"] = win
            all_rows.append(r)

    absorb(page)
    empties = 0
    for i in range(months_back):
        link = _month_subtract_link(page)
        if not link:
            break
        time.sleep(pause)  # 礼儀(過負荷を避ける)
        page = _get(op, link)
        before = len(all_rows)
        absorb(page)
        win = _window_label(page)
        added = len(all_rows) - before
        print(f"  [{i+1}/{months_back}] {win} まで遡及 … 累計 {len(all_rows)}試合 (+{added})")
        empties = empties + 1 if added == 0 else 0
        if empties >= 3:  # 3窓連続で新規なし → 起点 or 取得上限
            print("  3窓連続で新規なし → 終了(WINNER史の起点 or 結果保持期間の上限)")
            break
    return all_rows


def parse(htmltext: str) -> list[dict]:
    text = html.unescape(htmltext)               # &#45; → -
    out = []
    for block in re.split(r'<li', text):
        if "当せん" not in block:
            continue
        plain = re.sub(r'<[^>]+>', ' ', block)
        plain = re.sub(r'\s+', ' ', plain).strip()

        mteam = re.search(r'(\S+)\s+vs\s+(\S+)', plain)
        mscore = re.search(r'(\d+)\s*-\s*(\d+)', plain)
        mpay = re.search(r'当せん金[：:]\s*([\d,]+)\s*円', plain)
        if not (mteam and mscore and mpay):
            continue
        home, away = mteam.group(1), mteam.group(2)
        res_h, res_a = int(mscore.group(1)), int(mscore.group(2))
        payout = float(mpay.group(1).replace(",", ""))

        # away と スコア の間に説明文があれば「バケツ(その他○○勝利)」当せん
        between = plain[mteam.end():mscore.start()].strip(" |").strip()
        is_bucket = bool(between) and ("得点" in between or "勝利" in between
                                       or "引" in between)
        out.append({
            "home": home, "away": away, "res_h": res_h, "res_a": res_a,
            "win_is_bucket": int(is_bucket), "win_label": between,
            "payout_yen": int(payout), "win_odds": round(payout / UNIT, 2),
        })
    return out


def write_csv(rows: list[dict], path: str) -> str:
    cols = ["window_from", "home", "away", "res_h", "res_a", "win_is_bucket",
            "win_label", "payout_yen", "win_odds"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            r.setdefault("window_from", "")
            w.writerow(r)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="winner_results.csv")
    ap.add_argument("--months", type=int, default=12,
                    help="過去何ヶ月ぶん遡って収集するか(0=直近回のみ)")
    a = ap.parse_args(argv)

    if a.months <= 0:
        rows = parse(fetch(DEFAULT_URL))
    else:
        print(f"セッション収集: 過去{a.months}ヶ月を遡及 …")
        rows = collect_history(a.months)
    if not rows:
        print("試合データを抽出できませんでした(ページ構造変更の可能性)。")
        return
    write_csv(rows, a.out)
    odds = [r["win_odds"] for r in rows]
    buckets = sum(r["win_is_bucket"] for r in rows)
    wins = sorted({r.get("window_from", "") for r in rows})
    print(f"\n収集 {len(rows)}試合 → {a.out}")
    print(f"  期間(window): {wins[0]} 〜 {wins[-1]}  ({len(wins)}window)")
    print(f"  当せんオッズ  平均 {sum(odds)/len(odds):.2f}倍 / "
          f"最小 {min(odds):.2f} / 最大 {max(odds):.2f}")
    print(f"  バケツ(その他)当せん: {buckets}件 / 完全スコア当せん: {len(rows)-buckets}件")


if __name__ == "__main__":
    main()
