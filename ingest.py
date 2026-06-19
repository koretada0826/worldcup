"""
ingest.py — 実データの取り込み口(CSV手入力 / 列名ゆらぎ吸収 / 検証 / 休養自動算出)。

正規スキーマ(これに正規化して出力する):
  date, home, away, home_goals, away_goals, home_xg, away_xg, home_rest, away_rest
  - xG が無くても可(その材料はスキップされるだけ)。
  - 休養(rest)は無ければ日付から自動算出する(追加データ不要の材料拡張)。

列名のゆらぎは ALIASES で吸収(例: "xG"/"home_xG"/"xg_home" などを home_xg に寄せる)。

使い方:
  python ingest.py --template real_template.csv          # 手入力用テンプレを出力
  python ingest.py --validate real.csv                   # 検証＋正規化(real.clean.csv 出力)
  python ingest.py --understat EPL 2023                   # Understatからbest-effort取得(任意)

出力した *.clean.csv は そのまま:
  python calibrate.py --csv real.clean.csv               # 自分のデータで材料の効果を検証
  python value_cli.py --csv fixtures.csv --history-csv real.clean.csv --xg-weight 0.7
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import date
from pathlib import Path

CANON = ["date", "home", "away", "home_goals", "away_goals",
         "home_xg", "away_xg", "home_rest", "away_rest"]

# 入力列名のゆらぎ → 正規名。小文字・記号除去して照合する。
ALIASES = {
    "date": "date", "matchdate": "date", "kickoff": "date", "day": "date",
    "home": "home", "hometeam": "home", "teamhome": "home", "h": "home",
    "away": "away", "awayteam": "away", "teamaway": "away", "a": "away",
    "homegoals": "home_goals", "hg": "home_goals", "homescore": "home_goals",
    "fthg": "home_goals", "goalshome": "home_goals", "scoredhome": "home_goals",
    "awaygoals": "away_goals", "ag": "away_goals", "awayscore": "away_goals",
    "ftag": "away_goals", "goalsaway": "away_goals", "scoredaway": "away_goals",
    "homexg": "home_xg", "xghome": "home_xg", "hxg": "home_xg", "xgh": "home_xg",
    "xg": "home_xg",  # 単体xGはホーム側慣例として扱う(home/away対の典型)
    "awayxg": "away_xg", "xgaway": "away_xg", "axg": "away_xg", "xga": "away_xg",
    "homerest": "home_rest", "resthome": "home_rest",
    "awayrest": "away_rest", "restaway": "away_rest",
}


def _norm(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


def _parse_date(s: str) -> date:
    s = s.strip()[:10].replace("/", "-")
    y, m, d = s.split("-")
    return date(int(y), int(m), int(d))


def _to_float(v):
    if v in (None, ""):
        return None
    try:
        return float(v)
    except ValueError:
        return None


def load_real_csv(path: str) -> tuple[list[dict], dict]:
    """柔軟に読み込み → 正規化 → (matches, report)。rest が無ければ日付から自動算出。"""
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError("CSVにヘッダ行がありません")
        colmap = {}
        for col in reader.fieldnames:
            key = ALIASES.get(_norm(col))
            if key:
                colmap[col] = key
        raw = list(reader)

    mapped_targets = set(colmap.values())
    missing = [c for c in ("date", "home", "away", "home_goals", "away_goals")
               if c not in mapped_targets]
    if missing:
        raise ValueError(f"必須列が見つかりません: {missing}  "
                         f"(認識した列: {sorted(mapped_targets)})")

    matches, bad = [], 0
    for r in raw:
        rec = {}
        for src, tgt in colmap.items():
            rec[tgt] = r.get(src)
        try:
            m = {
                "date": _parse_date(rec["date"]).isoformat(),
                "home": rec["home"].strip(),
                "away": rec["away"].strip(),
                "home_goals": int(float(rec["home_goals"])),
                "away_goals": int(float(rec["away_goals"])),
                "home_xg": _to_float(rec.get("home_xg")),
                "away_xg": _to_float(rec.get("away_xg")),
                "home_rest": _to_float(rec.get("home_rest")),
                "away_rest": _to_float(rec.get("away_rest")),
            }
        except (ValueError, AttributeError, KeyError):
            bad += 1
            continue
        matches.append(m)

    matches.sort(key=lambda x: x["date"])
    derived_rest = _derive_rest(matches)

    n = len(matches)
    report = {
        "rows_in": len(raw), "rows_ok": n, "rows_bad": bad,
        "teams": len(_teams(matches)),
        "date_min": matches[0]["date"] if n else None,
        "date_max": matches[-1]["date"] if n else None,
        "xg_coverage": _coverage(matches, "home_xg", "away_xg"),
        "rest_derived": derived_rest,
    }
    return matches, report


def _teams(matches):
    s = set()
    for m in matches:
        s.add(m["home"]); s.add(m["away"])
    return s


def _coverage(matches, *keys) -> float:
    if not matches:
        return 0.0
    ok = sum(1 for m in matches if all(m.get(k) is not None for k in keys))
    return ok / len(matches)


def _derive_rest(matches) -> int:
    """rest が欠けている行を、各チームの前回試合日からの日数で埋める。戻り: 補完件数。"""
    last = {}
    filled = 0
    for m in matches:
        d = _parse_date(m["date"])
        for side in ("home", "away"):
            t = m[side]
            if m[f"{side}_rest"] is None:
                prev = last.get(t)
                m[f"{side}_rest"] = float(min(10, (d - prev).days)) if prev else 7.0
                filled += 1
            last[t] = d
    return filled


def write_clean(matches, path: str) -> str:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CANON)
        w.writeheader()
        for m in matches:
            w.writerow({k: m.get(k) for k in CANON})
    return path


def write_template(path: str) -> str:
    rows = [
        ["2024-08-17", "Arsenal", "Wolves", 2, 0, 1.84, 0.42, 7, 7],
        ["2024-08-18", "Man City", "Chelsea", 2, 0, 2.31, 0.77, 7, 6],
        ["2024-08-24", "Arsenal", "Aston Villa", 2, 0, 1.55, 0.61, 7, 7],
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(CANON)
        w.writerows(rows)
    return path


def fetch_understat(league: str, season: str) -> list[dict]:
    """Understat から best-effort で取得(xG込み)。失敗したら丁寧に諦める。

    Understat はページ内に JSON を埋め込んでいる。公開APIではないため、取得不可でも
    手入力CSVにフォールバックできるよう、例外は握りつぶしてメッセージで案内する。
    """
    import json
    import re
    try:
        import requests
    except ImportError:
        print("requests が無いため Understat 取得不可。手入力CSVを使ってください。")
        return []
    url = f"https://understat.com/league/{league}/{season}"
    try:
        html = requests.get(url, timeout=20,
                            headers={"User-Agent": "Mozilla/5.0"}).text
        m = re.search(r"datesData\s*=\s*JSON\.parse\('([^']+)'\)", html)
        if not m:
            print("Understatのデータ位置が見つかりません(仕様変更の可能性)。手入力CSVへ。")
            return []
        data = json.loads(m.group(1).encode().decode("unicode_escape"))
        out = []
        for g in data:
            if not g.get("isResult"):
                continue
            out.append({
                "date": g["datetime"][:10],
                "home": g["h"]["title"], "away": g["a"]["title"],
                "home_goals": int(g["goals"]["h"]), "away_goals": int(g["goals"]["a"]),
                "home_xg": float(g["xG"]["h"]), "away_xg": float(g["xG"]["a"]),
                "home_rest": None, "away_rest": None,
            })
        return out
    except Exception as e:  # noqa: BLE001 — 取得失敗は致命でなく案内に留める
        print(f"Understat取得に失敗({e.__class__.__name__})。手入力CSV(--template)を使ってください。")
        return []


def _print_report(rep: dict):
    print("---- 取り込みレポート ----")
    print(f"  読込行         : {rep['rows_in']}  (有効 {rep['rows_ok']} / 不正 {rep['rows_bad']})")
    print(f"  チーム数       : {rep['teams']}")
    print(f"  期間           : {rep['date_min']} 〜 {rep['date_max']}")
    print(f"  xGカバレッジ   : {rep['xg_coverage']:.0%}   ← xG材料が効くのは高いほど良い")
    print(f"  休養 自動補完  : {rep['rest_derived']} 箇所(日付から算出)")
    if rep["xg_coverage"] < 0.5:
        print("  ※ xGが半分未満。まず xG列を埋めるのが最優先(精度の最大の伸びしろ)。")


def main(argv=None):
    ap = argparse.ArgumentParser(description="実データ取り込み口")
    ap.add_argument("--template", metavar="PATH", help="手入力テンプレCSVを出力")
    ap.add_argument("--validate", metavar="PATH", help="CSVを検証・正規化(.clean.csv出力)")
    ap.add_argument("--understat", nargs=2, metavar=("LEAGUE", "SEASON"),
                    help="例: --understat EPL 2023 (best-effort)")
    a = ap.parse_args(argv)

    if a.template:
        print("テンプレを出力:", write_template(a.template))
        print("この列を埋めてから  python ingest.py --validate <file>  で検証してください。")
        return
    if a.understat:
        matches = fetch_understat(*a.understat)
        if not matches:
            sys.exit(1)
        _derive_rest(matches)
        out = f"understat_{a.understat[0]}_{a.understat[1]}.clean.csv"
        write_clean(matches, out)
        print(f"取得 {len(matches)}試合 → {out}")
        return
    if a.validate:
        matches, rep = load_real_csv(a.validate)
        _print_report(rep)
        if not matches:
            print("有効な試合が0件でした。列名と中身を確認してください。")
            sys.exit(1)
        out = str(Path(a.validate).with_suffix("")) + ".clean.csv"
        write_clean(matches, out)
        print(f"正規化して出力: {out}")
        print("次: python calibrate.py --csv " + out + "  で自分のデータの材料効果を検証")
        return
    ap.print_help()


if __name__ == "__main__":
    main()
