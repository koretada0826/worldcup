"""
勝率推定モデル。

PoissonModel : 各チームの攻撃力・守備力から得点をポアソン分布で推定し、
               スコア行列を畳んで 勝/分/敗 確率を出す（サッカー定番）。
EloModel     : 過去結果からレーティングを更新し、勝率期待値＋引分モデルで
               勝/分/敗 確率を出す。

どちらも predict(home, away) -> {"home","draw","away", ...} を返す。
"""

from __future__ import annotations

import math
from collections import defaultdict

import numpy as np


def _wdl_from_matrix(lam_h: float, lam_a: float, max_goals: int = 10) -> dict:
    ph = np.array([math.exp(-lam_h) * lam_h ** k / math.factorial(k)
                   for k in range(max_goals + 1)])
    pa = np.array([math.exp(-lam_a) * lam_a ** k / math.factorial(k)
                   for k in range(max_goals + 1)])
    m = np.outer(ph, pa)
    m /= m.sum()  # 切り捨て分を正規化
    home = float(np.tril(m, -1).sum())
    draw = float(np.trace(m))
    away = float(np.triu(m, 1).sum())
    return {"home": home, "draw": draw, "away": away}


class PoissonModel:
    """攻撃力・守備力 + ホームアドバンテージのポアソンモデル（簡易Dixon-Coles）。"""

    def __init__(self, max_goals: int = 10, shrink: float = 4.0):
        self.max_goals = max_goals
        self.shrink = shrink  # 試合数が少ないチームをリーグ平均へ縮小する強さ
        self.fitted = False

    def fit(self, matches: list[dict]):
        n = len(matches)
        if n == 0:
            raise ValueError("試合データが空です")

        th = sum(m["home_goals"] for m in matches)
        ta = sum(m["away_goals"] for m in matches)
        self.league_home = th / n  # ホーム側平均得点
        self.league_away = ta / n  # アウェイ側平均得点

        gh = defaultdict(int); sh = defaultdict(int); ch = defaultdict(int)  # home: games, scored, conceded
        ga = defaultdict(int); sa = defaultdict(int); ca = defaultdict(int)  # away
        for m in matches:
            h, a = m["home"], m["away"]
            gh[h] += 1; sh[h] += m["home_goals"]; ch[h] += m["away_goals"]
            ga[a] += 1; sa[a] += m["away_goals"]; ca[a] += m["home_goals"]

        teams = set(gh) | set(ga)
        s = self.shrink
        self.att_home, self.def_home = {}, {}
        self.att_away, self.def_away = {}, {}
        for t in teams:
            # 得点率 / 失点率をリーグ平均比へ（試合数が少ないと 1.0 へ縮小）
            self.att_home[t] = ((sh[t] + s * self.league_home) / (gh[t] + s)) / self.league_home
            self.def_home[t] = ((ch[t] + s * self.league_away) / (gh[t] + s)) / self.league_away
            self.att_away[t] = ((sa[t] + s * self.league_away) / (ga[t] + s)) / self.league_away
            self.def_away[t] = ((ca[t] + s * self.league_home) / (ga[t] + s)) / self.league_home
        self.teams = sorted(teams)
        self.fitted = True
        return self

    def _factors(self, t, kind):
        d = getattr(self, kind)
        return d.get(t, 1.0)  # 未知チームはリーグ平均

    def predict(self, home: str, away: str) -> dict:
        lam_h = self._factors(home, "att_home") * self._factors(away, "def_away") * self.league_home
        lam_a = self._factors(away, "att_away") * self._factors(home, "def_home") * self.league_away
        lam_h = max(0.05, lam_h); lam_a = max(0.05, lam_a)
        res = _wdl_from_matrix(lam_h, lam_a, self.max_goals)
        res["xg_home"] = round(lam_h, 2)
        res["xg_away"] = round(lam_a, 2)
        return res


class EloModel:
    """Eloレーティング + 接戦度に応じた引分モデル。"""

    def __init__(self, k: float = 24.0, home_adv: float = 65.0,
                 base: float = 1500.0, draw_scale: float = 220.0):
        self.k = k
        self.home_adv = home_adv
        self.base = base
        self.draw_scale = draw_scale
        self.fitted = False

    def fit(self, matches: list[dict]):
        if not matches:
            raise ValueError("試合データが空です")
        R = defaultdict(lambda: self.base)
        draws = 0
        for m in sorted(matches, key=lambda x: x["date"]):
            h, a = m["home"], m["away"]
            exp_h = 1.0 / (1.0 + 10 ** (-((R[h] + self.home_adv) - R[a]) / 400.0))
            hg, ag = m["home_goals"], m["away_goals"]
            if hg > ag:
                score = 1.0
            elif hg < ag:
                score = 0.0
            else:
                score = 0.5
                draws += 1
            # 得失点差で更新幅を強める（World Football Elo 風）
            gd = abs(hg - ag)
            mult = 1.0 if gd <= 1 else (1.5 if gd == 2 else (1.75 + (gd - 3) / 8.0))
            delta = self.k * mult * (score - exp_h)
            R[h] += delta
            R[a] -= delta
        self.R = dict(R)
        self.base_draw = draws / len(matches)
        self.teams = sorted(R)
        self.fitted = True
        return self

    def rating(self, t):
        return self.R.get(t, self.base)

    def predict(self, home: str, away: str) -> dict:
        diff = (self.rating(home) + self.home_adv) - self.rating(away)
        e = 1.0 / (1.0 + 10 ** (-diff / 400.0))  # ホームの勝利期待値(引分0.5込み)
        # 接戦ほど引分が増えるモデル
        draw = self.base_draw * math.exp(-(diff / self.draw_scale) ** 2)
        draw = min(draw, 2 * min(e, 1 - e))  # 確率が負にならない上限
        home_p = e - draw / 2
        away_p = (1 - e) - draw / 2
        ps = np.clip([home_p, draw, away_p], 0, None)
        ps = ps / ps.sum()
        return {"home": float(ps[0]), "draw": float(ps[1]), "away": float(ps[2]),
                "rating_home": round(self.rating(home)),
                "rating_away": round(self.rating(away))}


def evaluate(poisson_p: dict, elo_p: dict, odds: dict | None) -> dict:
    """2モデルを平均し、オッズと突き合わせて期待値・推奨を返す。

    odds は {"home","draw","away"} の払戻倍率（WINNERのオッズ）。EV = 確率×オッズ − 1。
    """
    keys = ["home", "draw", "away"]
    blend = {k: (poisson_p[k] + elo_p[k]) / 2 for k in keys}

    out = {"blend": {k: round(blend[k], 4) for k in keys}}
    if not odds:
        out["best"] = None
        return out

    rows = {}
    best = None
    for k in keys:
        o = odds.get(k)
        if not o or o <= 0:
            rows[k] = {"odds": o, "implied": None, "ev": None, "value": False}
            continue
        implied = 1.0 / o            # オッズが示す暗黙の勝率
        ev = blend[k] * o - 1.0      # 期待値（1単位賭けあたりの損益）
        value = ev > 0
        rows[k] = {"odds": o, "implied": round(implied, 4),
                   "ev": round(ev, 4), "value": value}
        if value and (best is None or ev > rows[best]["ev"]):
            best = k
    out["odds_eval"] = rows
    out["best"] = best  # 期待値プラスで最大の選択肢（無ければ None=見送り）
    return out
