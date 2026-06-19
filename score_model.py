"""
スコア行列エンジン（Dixon-Coles 補正つきポアソン）。

PoissonModel が出す各チームの λ（期待得点）に、
  1) 環境補正（標高・気温・湿度・連盟）  ← environment.adjust
  2) Dixon-Coles の低スコア依存補正(rho)
を掛けて、最終スコア確率行列を作る。
"""

from __future__ import annotations

import math

import numpy as np

import winner


def _pois_pmf(lmbda: float, n: int):
    return np.array([math.exp(-lmbda) * lmbda ** k / math.factorial(k)
                     for k in range(n + 1)])


def dc_tau(h: int, a: int, lh: float, la: float, rho: float) -> float:
    """Dixon-Coles の低スコア補正係数（0-0,1-0,0-1,1-1 のみ）。"""
    if h == 0 and a == 0:
        return 1.0 - lh * la * rho
    if h == 0 and a == 1:
        return 1.0 + lh * rho
    if h == 1 and a == 0:
        return 1.0 + la * rho
    if h == 1 and a == 1:
        return 1.0 - rho
    return 1.0


def score_matrix(lh: float, la: float, rho: float = -0.08, max_goals: int = 10):
    lh = max(0.03, lh); la = max(0.03, la)
    ph = _pois_pmf(lh, max_goals)
    pa = _pois_pmf(la, max_goals)
    m = np.outer(ph, pa)
    # 低スコアセルにDC補正
    for h in (0, 1):
        for a in (0, 1):
            m[h, a] *= dc_tau(h, a, lh, la, rho)
    m = np.clip(m, 0, None)
    m /= m.sum()
    return m


def predict_scores(poisson_model, home: str, away: str,
                   env_adjust=None, rho: float = -0.08, max_goals: int = 10) -> dict:
    """18通り確率 + W/D/L + λ内訳 + 環境内訳 を返す。

    env_adjust: (lh, la, home, away) -> (lh', la', breakdown)  もしくは None。
    """
    lh = poisson_model._factors(home, "att_home") * poisson_model._factors(away, "def_away") * poisson_model.league_home
    la = poisson_model._factors(away, "att_away") * poisson_model._factors(home, "def_home") * poisson_model.league_away

    env_break = None
    if env_adjust is not None:
        lh, la, env_break = env_adjust(lh, la, home, away)

    m = score_matrix(lh, la, rho=rho, max_goals=max_goals)
    outcomes = winner.matrix_to_outcomes(m.tolist())

    # W/D/L へ集約
    wdl = {"H": 0.0, "D": 0.0, "A": 0.0}
    for o in winner.OUTCOMES:
        wdl[winner.outcome_result(o)] += outcomes[o["id"]]

    # 最頻スコア（参考）
    top_idx = int(np.argmax(m))
    th, ta = divmod(top_idx, m.shape[1])

    return {
        "outcomes": outcomes,                      # {id: prob} 18通り
        "wdl": wdl,                                # {H,D,A}
        "xg": {"home": round(lh, 2), "away": round(la, 2)},
        "top_score": f"{th}-{ta}",
        "env": env_break,                          # 環境補正の内訳（あれば）
    }
