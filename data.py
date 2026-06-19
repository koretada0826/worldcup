"""
過去試合結果の取得層。

優先順位:
  1) 環境変数 FOOTBALL_DATA_API_KEY があれば football-data.org の無料APIから取得
  2) ローカルキャッシュ (.cache/*.json)
  3) どちらも無ければ決定論的なデモデータを生成（キー無しでもツールが動く）

football-data.org 無料プラン:
  - 登録: https://www.football-data.org/client/register でAPIキー取得（無料）
  - 制限: 10 req/min・一部コンペのみ。取得結果はキャッシュして無駄打ちを避ける。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import requests

BASE = "https://api.football-data.org/v4"
CACHE_DIR = Path(__file__).parent / ".cache"
CACHE_DIR.mkdir(exist_ok=True)

# 画面で選べる主なコンペ（無料プランで取れるもの中心）
COMPETITIONS = {
    "WC26": {"name": "🏆 FIFA World Cup 2026（公式48カ国・日程・結果）", "default_season": 2026},
    "WCI": {"name": "W杯/国際(全278カ国)", "default_season": 2026},
    "WR":  {"name": "WINNER実データ(全試合・J含む)", "default_season": 2025},
    "WC":  {"name": "FIFA World Cup (デモ/APIキー要)", "default_season": 2022},
    "EC":  {"name": "UEFA European Champ.",  "default_season": 2024},
    "CL":  {"name": "UEFA Champions League", "default_season": 2024},
    "PL":  {"name": "Premier League (英)",   "default_season": 2024},
    "PD":  {"name": "La Liga (西)",          "default_season": 2024},
    "SA":  {"name": "Serie A (伊)",          "default_season": 2024},
    "BL1": {"name": "Bundesliga (独)",       "default_season": 2024},
    "FL1": {"name": "Ligue 1 (仏)",          "default_season": 2024},
}


def api_key() -> str | None:
    return os.environ.get("FOOTBALL_DATA_API_KEY") or None


INTL_URL = ("https://raw.githubusercontent.com/martj42/international_results/"
            "master/results.csv")


def _intl_raw() -> str:
    """全代表戦の公開データ(martj42/international_results)を取得・キャッシュ。"""
    p = CACHE_DIR / "international_results.csv"
    if p.exists():
        return p.read_text(encoding="utf-8")
    raw = requests.get(INTL_URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=60).text
    p.write_text(raw, encoding="utf-8")
    return raw


def load_international(min_date: str = "2018-01-01"):
    """戻り: (played[結果あり=学習用], fixtures[結果NA=今後の試合])。全代表・高精度。"""
    import csv as _csv
    import io as _io
    played, fixtures = [], []
    for r in _csv.DictReader(_io.StringIO(_intl_raw())):
        d = r.get("date", "")
        if d < min_date:
            continue
        hs, as_ = r.get("home_score"), r.get("away_score")
        neutral = (r.get("neutral", "").lower() == "true")
        if hs in (None, "", "NA") or as_ in (None, "", "NA"):
            fixtures.append({"date": d, "home": r["home_team"], "away": r["away_team"],
                             "tournament": r.get("tournament", ""), "neutral": neutral})
            continue
        try:
            played.append({"date": d, "home": r["home_team"], "away": r["away_team"],
                           "home_goals": int(hs), "away_goals": int(as_),
                           "neutral": neutral})
        except ValueError:
            continue
    played.sort(key=lambda x: x["date"])
    fixtures.sort(key=lambda x: x["date"])
    return played, fixtures


# 代表チーム名 → 日本語(W杯2026の48カ国 + 主要国)
JP_NAMES = {
    "Algeria": "アルジェリア", "Argentina": "アルゼンチン", "Australia": "オーストラリア",
    "Austria": "オーストリア", "Belgium": "ベルギー",
    "Bosnia and Herzegovina": "ボスニア・ヘルツェゴビナ", "Brazil": "ブラジル",
    "Canada": "カナダ", "Cape Verde": "カーボベルデ", "Colombia": "コロンビア",
    "Croatia": "クロアチア", "Curaçao": "キュラソー", "Czech Republic": "チェコ",
    "DR Congo": "コンゴ民主共和国", "Ecuador": "エクアドル", "Egypt": "エジプト",
    "England": "イングランド", "France": "フランス", "Germany": "ドイツ",
    "Ghana": "ガーナ", "Haiti": "ハイチ", "Iran": "イラン", "Iraq": "イラク",
    "Ivory Coast": "コートジボワール", "Japan": "日本", "Jordan": "ヨルダン",
    "Mexico": "メキシコ", "Morocco": "モロッコ", "Netherlands": "オランダ",
    "New Zealand": "ニュージーランド", "Norway": "ノルウェー", "Panama": "パナマ",
    "Paraguay": "パラグアイ", "Portugal": "ポルトガル", "Qatar": "カタール",
    "Saudi Arabia": "サウジアラビア", "Scotland": "スコットランド", "Senegal": "セネガル",
    "South Africa": "南アフリカ", "South Korea": "韓国", "Spain": "スペイン",
    "Sweden": "スウェーデン", "Switzerland": "スイス", "Tunisia": "チュニジア",
    "Turkey": "トルコ", "United States": "アメリカ", "Uruguay": "ウルグアイ",
    "Uzbekistan": "ウズベキスタン", "Italy": "イタリア", "Wales": "ウェールズ",
    "Nigeria": "ナイジェリア", "Cameroon": "カメルーン", "Chile": "チリ",
    "Peru": "ペルー", "Denmark": "デンマーク", "Poland": "ポーランド",
    "Serbia": "セルビア", "China PR": "中国", "North Korea": "北朝鮮",
}


def jp(name: str) -> str:
    return JP_NAMES.get(name, name)


# WINNER公式の略称カタカナ → The Odds API/データの英語名(W杯48カ国)
WINNER_ABBR_EN = {
    "ｱﾙｼﾞｪﾘ": "Algeria", "ｱﾙｾﾞﾝﾁ": "Argentina", "ｵｰｽﾄﾗﾘ": "Australia",
    "ｵｰｽﾄﾘｱ": "Austria", "ﾍﾞﾙｷﾞｰ": "Belgium", "ﾎﾞｽﾆｱ": "Bosnia and Herzegovina",
    "ﾌﾞﾗｼﾞﾙ": "Brazil", "ｶﾅﾀﾞ": "Canada", "ｶｰﾎﾞﾍﾞ": "Cape Verde",
    "ｺﾛﾝﾋﾞｱ": "Colombia", "ｸﾛｱﾁｱ": "Croatia", "ｷｭﾗｿｰ": "Curaçao",
    "ﾁｪｺ": "Czech Republic", "ｺﾝｺﾞ": "DR Congo", "ｴｸｱﾄﾞﾙ": "Ecuador",
    "ｴｼﾞﾌﾟﾄ": "Egypt", "ｲﾝｸﾞﾗﾝ": "England", "ﾌﾗﾝｽ": "France", "ﾄﾞｲﾂ": "Germany",
    "ｶﾞｰﾅ": "Ghana", "ﾊｲﾁ": "Haiti", "ｲﾗﾝ": "Iran", "ｲﾗｸ": "Iraq",
    "ｺｰﾄｼﾞﾎ": "Ivory Coast", "日本": "Japan", "ﾖﾙﾀﾞﾝ": "Jordan", "ﾒｷｼｺ": "Mexico",
    "ﾓﾛｯｺ": "Morocco", "ｵﾗﾝﾀﾞ": "Netherlands", "ﾆｭｰｼﾞｰ": "New Zealand",
    "ﾉﾙｳｪｰ": "Norway", "ﾊﾟﾅﾏ": "Panama", "ﾊﾟﾗｸﾞｱ": "Paraguay", "ﾎﾟﾙﾄｶﾞ": "Portugal",
    "ｶﾀｰﾙ": "Qatar", "ｻｳｼﾞ": "Saudi Arabia", "ｽｺｯﾄﾗﾝ": "Scotland", "ｾﾈｶﾞﾙ": "Senegal",
    "南ｱﾌﾘｶ": "South Africa", "韓国": "South Korea", "ｽﾍﾟｲﾝ": "Spain",
    "ｽｳｪﾃﾞﾝ": "Sweden", "ｽｲｽ": "Switzerland", "ﾁｭﾆｼﾞｱ": "Tunisia", "ﾄﾙｺ": "Turkey",
    "ｱﾒﾘｶ": "United States", "ｳﾙｸﾞｱｲ": "Uruguay", "ｳｽﾞﾍﾞｷ": "Uzbekistan",
}


def winner_abbr_to_en(abbr: str) -> str:
    return WINNER_ABBR_EN.get(abbr.strip(), abbr.strip())


def _wc2026_rows():
    import csv as _csv
    import io as _io
    return [r for r in _csv.DictReader(_io.StringIO(_intl_raw()))
            if r.get("tournament") == "FIFA World Cup" and r.get("date", "") >= "2026-01-01"]


def wc2026_info():
    """FIFA World Cup 2026 の 公式: (出場48カ国, 消化済み結果, これからの試合)。"""
    rows = _wc2026_rows()
    teams = sorted({r["home_team"] for r in rows} | {r["away_team"] for r in rows})
    played, upcoming = [], []
    for r in rows:
        if r.get("home_score") not in (None, "", "NA"):
            played.append({"date": r["date"], "home": r["home_team"], "away": r["away_team"],
                           "home_goals": int(r["home_score"]), "away_goals": int(r["away_score"])})
        else:
            upcoming.append({"date": r["date"], "home": r["home_team"], "away": r["away_team"]})
    return teams, played, upcoming


_KATA = __import__("re").compile(r'[ｦ-ﾟァ-ヴ]')
_NAT_KANJI = {"日本", "韓国", "中国", "北朝鮮", "南ｱﾌﾘｶ"}


def _is_national(team: str) -> bool:
    """代表(国)らしいか: カタカナ国名 or 既知の漢字国名。Jクラブ(漢字地名)を除外。"""
    return bool(_KATA.search(team)) or team in _NAT_KANJI


def load_winner_real(national_only: bool = False) -> list[dict]:
    """scrape_winner.py が収集した実データ(winner_results.csv)を学習用に変換。

    national_only=True なら 代表 vs 代表 の試合だけ(=W杯/代表向け)。
    これは“本物の試合結果(実在チーム・実スコア)”。デモ(架空乱数)とは違う。"""
    import csv as _csv
    p = Path(__file__).parent / "winner_results.csv"
    if not p.exists():
        return []
    out = []
    for r in _csv.DictReader(open(p, encoding="utf-8")):
        try:
            h, a = r["home"], r["away"]
            if national_only and not (_is_national(h) and _is_national(a)):
                continue
            out.append({"date": r.get("window_from") or "2024-01-01",
                        "home": h, "away": a,
                        "home_goals": int(r["res_h"]), "away_goals": int(r["res_a"])})
        except (KeyError, ValueError):
            continue
    out.sort(key=lambda x: x["date"])
    return out


def _cache_path(code: str, season: int) -> Path:
    return CACHE_DIR / f"{code}_{season}.json"


def _parse_matches(raw: dict) -> list[dict]:
    out = []
    for m in raw.get("matches", []):
        if m.get("status") != "FINISHED":
            continue
        ft = (m.get("score") or {}).get("fullTime") or {}
        hg, ag = ft.get("home"), ft.get("away")
        if hg is None or ag is None:
            continue
        out.append({
            "date": m.get("utcDate", "")[:10],
            "home": (m.get("homeTeam") or {}).get("name", "?"),
            "away": (m.get("awayTeam") or {}).get("name", "?"),
            "home_goals": int(hg),
            "away_goals": int(ag),
        })
    out.sort(key=lambda x: x["date"])
    return out


def fetch_matches(code: str, season: int) -> dict:
    """戻り値: {matches, source, note}"""
    if code == "WC26":
        wc_teams, wc_played, wc_upcoming = wc2026_info()
        wcset = set(wc_teams)
        played, _fx = load_international(min_date="2018-01-01")
        # 強さ推定: W杯出場国が絡む直近の実試合で学習(公式日程に連動)
        train = [m for m in played if m["home"] in wcset or m["away"] in wcset]
        return {"matches": train, "source": "wc2026",
                "note": f"FIFA World Cup 2026 公式 — 出場{len(wc_teams)}カ国"
                        f"（消化{len(wc_played)}・未消化{len(wc_upcoming)}試合）"
                        f"／直近{len(train)}試合で学習",
                "wc_teams": wc_teams}

    if code == "WCI":
        played, _fx = load_international(min_date="2018-01-01")
        if played:
            teams = {m["home"] for m in played} | {m["away"] for m in played}
            return {"matches": played, "source": "international",
                    "note": f"国際試合 実データ {len(played)}試合 / 全代表{len(teams)}カ国"
                            "（2018年以降・キー不要の高精度）"}
        return {"matches": [], "source": "international",
                "note": "国際データ取得に失敗（ネット接続を確認）"}

    if code in ("WR", "WCR"):
        national = (code == "WCR")
        ms = load_winner_real(national_only=national)
        kind = "代表戦(W杯向け)" if national else "全試合(J含む)"
        if ms:
            teams = {m["home"] for m in ms} | {m["away"] for m in ms}
            warn = "（※代表戦は試合数が少なく精度は低め。高精度はThe Odds APIのW杯オッズ推奨）" if national else ""
            return {"matches": ms, "source": "winner_real",
                    "note": f"WINNER実データ {kind} {len(ms)}試合 / 実在チーム{len(teams)}本物{warn}"}
        return {"matches": [], "source": "winner_real",
                "note": "該当データ無し。先に scrape_winner.py で収集を。"}

    cache = _cache_path(code, season)
    if cache.exists():
        data = json.loads(cache.read_text())
        return {"matches": data, "source": "cache",
                "note": f"キャッシュから {len(data)} 試合"}

    key = api_key()
    if key:
        try:
            r = requests.get(
                f"{BASE}/competitions/{code}/matches",
                params={"season": season},
                headers={"X-Auth-Token": key},
                timeout=20,
            )
            if r.status_code == 200:
                matches = _parse_matches(r.json())
                if matches:
                    cache.write_text(json.dumps(matches, ensure_ascii=False))
                    return {"matches": matches, "source": "api",
                            "note": f"APIから {len(matches)} 試合取得"}
                note = "APIは応答したが完了試合が0件。デモデータに切替。"
            elif r.status_code == 429:
                note = "APIレート制限(429)。少し待つかデモデータを使用。"
            elif r.status_code in (403, 404):
                note = f"このコンペ/シーズンは無料プランで取得不可({r.status_code})。デモデータに切替。"
            else:
                note = f"API応答 {r.status_code}。デモデータに切替。"
        except requests.RequestException as e:
            note = f"API接続失敗({e.__class__.__name__})。デモデータに切替。"
    else:
        note = "APIキー未設定（FOOTBALL_DATA_API_KEY）。デモデータで起動。"

    return {"matches": build_demo_matches(code), "source": "demo", "note": note}


# ---------------------------------------------------------------------------
# デモデータ: 固定シードのポアソン乱数で総当たりリーグを生成（キー無しでも動かす用）
# ---------------------------------------------------------------------------
_DEMO_TEAMS = {
    "WC":  ["Brazil", "France", "Argentina", "England",
            "Spain", "Germany", "Japan", "Croatia"],
    "_default": ["Team A", "Team B", "Team C", "Team D",
                 "Team E", "Team F", "Team G", "Team H"],
}


def build_demo_matches(code: str = "WC") -> list[dict]:
    import numpy as np

    teams = _DEMO_TEAMS.get(code, _DEMO_TEAMS["_default"])
    # 各チームに「攻撃力・守備力」の真値を割り当て（強いほど att 高 / def 低）
    rng = np.random.default_rng(42)
    strength = {t: 1.3 - 0.12 * i for i, t in enumerate(teams)}  # 1.3 .. 0.46
    home_adv = 1.25
    matches = []
    day = 0
    # 2回総当たり（ホーム＆アウェイ）
    for first in (True, False):
        for i, h in enumerate(teams):
            for j, a in enumerate(teams):
                if h == a:
                    continue
                if first and i > j:
                    continue
                if not first and i < j:
                    continue
                lam_h = max(0.2, strength[h] * home_adv / strength[a])
                lam_a = max(0.2, strength[a] / (strength[h] * home_adv))
                hg = int(rng.poisson(lam_h))
                ag = int(rng.poisson(lam_a))
                day += 1
                matches.append({
                    "date": f"2022-{1 + day // 28:02d}-{1 + day % 28:02d}",
                    "home": h, "away": a,
                    "home_goals": hg, "away_goals": ag,
                })
    matches.sort(key=lambda x: x["date"])
    return matches
