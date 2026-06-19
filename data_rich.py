"""
data_rich.py — 「材料を拡張した」リッチな試合データの生成 / 読み込み。

現実のサッカーで精度に効く材料を持つデータを扱う:
  - home_xg / away_xg : 期待得点(xG)。実得点より「実力」をよく表す(運の少ない信号)。
  - home_rest / away_rest : 休養日数。過密日程は出力を下げる。
  - 日付            : 直近ほど現在の強さを表す(調子=time-decayで重み付け)。

【デモ生成の思想】
  実データが無くても “材料拡張の効果” を測れるよう、現実に近い合成世界を作る:
    1) 各チームの強さは試合ごとに少しずつ揺れる(ランダムウォーク=調子)。
       → 直近の試合ほど今の強さを表す → time-decay が効くはず。
    2) 各試合の「真の期待得点 λ」を xG とし、実得点はそこからのポアソン抽選(=運込み)。
       → xG を信号に使うほど真の λ に近づく → 精度が上がるはず。
    3) 休養が短いと λ を少し下げる。
  この3つは「効く材料を入れれば精度が上がる」ことを検定で示すための仕掛け。

実データを使う場合は load_rich_csv() で
  date,home,away,home_goals,away_goals[,home_xg,away_xg,home_rest,away_rest]
を読み込めばよい(xG/restが無ければ自動でその材料はスキップ)。
"""

from __future__ import annotations

import csv
from datetime import date, timedelta
from pathlib import Path

import numpy as np

_BASE_DATE = date(2023, 1, 1)

HERE = Path(__file__).parent

_TEAMS = ["Brazil", "France", "Argentina", "England", "Spain", "Germany",
          "Japan", "Croatia", "Portugal", "Netherlands", "Belgium", "Morocco",
          "Uruguay", "Mexico"]


def build_rich_demo(seed: int = 20240, n_rounds: int = 4) -> list[dict]:
    """調子(ランダムウォーク)+ xG + 休養 を持つ合成シーズンを生成。"""
    rng = np.random.default_rng(seed)
    teams = _TEAMS
    # 初期の真の強さ(攻撃力ログ)。強い順に高い。
    base = {t: 0.45 - 0.06 * i for i, t in enumerate(teams)}
    strength = dict(base)  # 現在の強さ(試合ごとに揺れる)
    home_adv = 0.28        # ホームの得点ログ加算

    last_played = {t: None for t in teams}  # 休養日数の計算用
    matches = []
    day = 0

    schedule = []
    for r in range(n_rounds):
        home_first = (r % 2 == 0)
        for i, h in enumerate(teams):
            for j, a in enumerate(teams):
                if h == a:
                    continue
                if home_first and i > j:
                    continue
                if not home_first and i < j:
                    continue
                schedule.append((h, a))
    rng.shuffle(schedule)

    for (h, a) in schedule:
        day += rng.integers(2, 6)  # 数日おきに試合
        # 強さは毎ステップわずかに揺れる(調子の波)
        for t in teams:
            strength[t] += rng.normal(0, 0.015)
            strength[t] = float(np.clip(strength[t], -0.6, 0.9))

        rest_h = 7 if last_played[h] is None else min(10, day - last_played[h])
        rest_a = 7 if last_played[a] is None else min(10, day - last_played[a])
        last_played[h] = day
        last_played[a] = day

        # 休養が短いと出力ダウン(<=3日で約-7%)
        fat_h = 0.93 if rest_h <= 3 else 1.0
        fat_a = 0.93 if rest_a <= 3 else 1.0

        # 真の期待得点 λ(=xG)。相手の守備力も反映。
        lam_h = np.exp(strength[h] + home_adv - 0.5 * strength[a]) * fat_h
        lam_a = np.exp(strength[a] - 0.5 * strength[h]) * fat_a
        lam_h = float(np.clip(lam_h, 0.15, 4.5))
        lam_a = float(np.clip(lam_a, 0.15, 4.5))

        hg = int(rng.poisson(lam_h))   # 実得点 = xG からの抽選(運込み)
        ag = int(rng.poisson(lam_a))

        matches.append({
            "date": (_BASE_DATE + timedelta(days=int(day))).isoformat(),
            "home": h, "away": a,
            "home_goals": hg, "away_goals": ag,
            "home_xg": round(lam_h, 3), "away_xg": round(lam_a, 3),
            "home_rest": rest_h, "away_rest": rest_a,
        })
    matches.sort(key=lambda x: x["date"])
    return matches


def write_rich_csv(path: str | None = None, **kw) -> str:
    matches = build_rich_demo(**kw)
    path = path or str(HERE / "sample_rich.csv")
    cols = ["date", "home", "away", "home_goals", "away_goals",
            "home_xg", "away_xg", "home_rest", "away_rest"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for m in matches:
            w.writerow(m)
    return path


def load_rich_csv(path: str) -> list[dict]:
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            def g(k, cast=float):
                v = r.get(k)
                return cast(v) if v not in (None, "") else None
            m = {"date": r["date"], "home": r["home"], "away": r["away"],
                 "home_goals": int(r["home_goals"]), "away_goals": int(r["away_goals"]),
                 "home_xg": g("home_xg"), "away_xg": g("away_xg"),
                 "home_rest": g("home_rest"), "away_rest": g("away_rest")}
            out.append(m)
    out.sort(key=lambda x: x["date"])
    return out


if __name__ == "__main__":
    p = write_rich_csv()
    ms = load_rich_csv(p)
    print(f"生成: {p}  ({len(ms)}試合, 列: xG/休養/日付つき)")
