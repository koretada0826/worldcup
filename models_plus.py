"""
models_plus.py — 拡張材料を使う強化ポアソンモデル(WeightedPoisson)。

既存 models.PoissonModel の上位互換(drop-in)。同じ属性・メソッドを公開するので、
score_model.predict_scores / value_cli にそのまま差し込める。

足した「材料」と効く理由:
  1) time-decay(調子)   : 直近の試合を重く、古い試合を軽く重み付け(半減期 half_life_days)。
                           チームの調子は変化するので、古い結果を同じ重さで使うのは不正確。
  2) xG(期待得点)       : 実得点の代わりに xG を信号に使える(xg_weight で混合)。
                           実得点は運で揺れる。xG は「決定機の質」で実力をよく表す。
  3) 休養(rest)         : 予測時に休養日数を渡すと λ を小幅補正(過密=ダウン)。

いずれも「足したら精度が上がったか」を calibrate.py で必ず数値検証すること。
材料は増やせば良いのではなく、log-loss/Brier が下がって初めて採用。
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date

import numpy as np

from models import _wdl_from_matrix


def _parse(d: str) -> date:
    y, m, dd = d.split("-")
    return date(int(y), int(m), int(dd))


def _wdl_with_rho(lam_h: float, lam_a: float, rho: float, max_goals: int) -> dict:
    """Dixon-Coles の低スコア補正(rho)つきで W/D/L を出す。rho=0 なら無補正と同じ。"""
    import math
    ph = np.array([math.exp(-lam_h) * lam_h ** k / math.factorial(k)
                   for k in range(max_goals + 1)])
    pa = np.array([math.exp(-lam_a) * lam_a ** k / math.factorial(k)
                   for k in range(max_goals + 1)])
    m = np.outer(ph, pa)
    if rho:
        m[0, 0] *= 1.0 - lam_h * lam_a * rho
        m[0, 1] *= 1.0 + lam_h * rho
        m[1, 0] *= 1.0 + lam_a * rho
        m[1, 1] *= 1.0 - rho
    m = np.clip(m, 0, None)
    m /= m.sum()
    return {"home": float(np.tril(m, -1).sum()),
            "draw": float(np.trace(m)),
            "away": float(np.triu(m, 1).sum())}


class WeightedPoisson:
    """time-decay + xG 混合に対応した攻撃力/守備力ポアソン。"""

    def __init__(self, max_goals: int = 10, shrink: float = 4.0,
                 half_life_days: float | None = None, xg_weight: float = 0.0,
                 rest_penalty: float = 0.07, rho: float = 0.0):
        self.max_goals = max_goals
        self.shrink = shrink                 # 試合数が少ないチームをリーグ平均へ縮小
        self.half_life_days = half_life_days # None=全試合同じ重み(=従来), 値=半減期(日)
        self.xg_weight = float(np.clip(xg_weight, 0.0, 1.0))  # 0=実得点のみ,1=xGのみ
        self.rest_penalty = rest_penalty
        self.rho = rho                       # Dixon-Coles 低スコア補正(0=無効)
        self.fitted = False

    # --- 信号(得点 or xG 混合) ---
    def _signal(self, m, side: str):
        g = m[f"{side}_goals"]
        xg = m.get(f"{side}_xg")
        if xg is None or self.xg_weight == 0.0:
            return float(g)
        return (1.0 - self.xg_weight) * g + self.xg_weight * float(xg)

    def fit(self, matches: list[dict], ref_date: str | None = None):
        if not matches:
            raise ValueError("試合データが空です")
        # 重みの基準日(既定=最新試合日)
        rd = _parse(ref_date) if ref_date else max(_parse(m["date"]) for m in matches)

        def weight(m):
            if not self.half_life_days:
                return 1.0
            age = (rd - _parse(m["date"])).days
            return 0.5 ** (age / self.half_life_days)

        # リーグ平均(重み付き)
        wsum = sh = sa = 0.0
        for m in matches:
            w = weight(m)
            wsum += w
            sh += w * self._signal(m, "home")
            sa += w * self._signal(m, "away")
        self.league_home = sh / wsum
        self.league_away = sa / wsum

        # チーム別 重み付き 得点/失点(ホーム/アウェイ別)
        W = defaultdict(float)          # 出場の重み合計(ホーム)
        Wa = defaultdict(float)         # 〃(アウェイ)
        sc_h = defaultdict(float); cc_h = defaultdict(float)  # home: scored/conceded
        sc_a = defaultdict(float); cc_a = defaultdict(float)  # away
        for m in matches:
            w = weight(m)
            h, a = m["home"], m["away"]
            W[h] += w; Wa[a] += w
            sc_h[h] += w * self._signal(m, "home"); cc_h[h] += w * self._signal(m, "away")
            sc_a[a] += w * self._signal(m, "away"); cc_a[a] += w * self._signal(m, "home")

        teams = set(W) | set(Wa)
        s = self.shrink
        lh, la = self.league_home, self.league_away
        self.att_home, self.def_home = {}, {}
        self.att_away, self.def_away = {}, {}
        for t in teams:
            wh = W[t]; wa = Wa[t]
            self.att_home[t] = ((sc_h[t] + s * lh) / (wh + s)) / lh
            self.def_home[t] = ((cc_h[t] + s * la) / (wh + s)) / la
            self.att_away[t] = ((sc_a[t] + s * la) / (wa + s)) / la
            self.def_away[t] = ((cc_a[t] + s * lh) / (wa + s)) / lh
        self.teams = sorted(teams)
        self.fitted = True
        return self

    # 既存 PoissonModel と同じインターフェース
    def _factors(self, t, kind):
        return getattr(self, kind).get(t, 1.0)

    def _lambdas(self, home, away, home_rest=None, away_rest=None):
        lam_h = self._factors(home, "att_home") * self._factors(away, "def_away") * self.league_home
        lam_a = self._factors(away, "att_away") * self._factors(home, "def_home") * self.league_away
        # 休養補正(短い休養=ダウン)
        if home_rest is not None and home_rest <= 3:
            lam_h *= (1.0 - self.rest_penalty)
        if away_rest is not None and away_rest <= 3:
            lam_a *= (1.0 - self.rest_penalty)
        return max(0.05, lam_h), max(0.05, lam_a)

    def predict(self, home: str, away: str, home_rest=None, away_rest=None) -> dict:
        lam_h, lam_a = self._lambdas(home, away, home_rest, away_rest)
        if self.rho:
            res = _wdl_with_rho(lam_h, lam_a, self.rho, self.max_goals)
        else:
            res = _wdl_from_matrix(lam_h, lam_a, self.max_goals)
        res["xg_home"] = round(lam_h, 2)
        res["xg_away"] = round(lam_a, 2)
        return res
