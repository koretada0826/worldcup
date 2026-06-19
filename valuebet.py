"""
バリューベッティングの数学コア（1X2 = ホーム勝/引分/アウェイ勝 用）。

このモジュールは「予想を当てる」ためのものではなく、
"提示オッズが真の勝率に対して割安(+EV)な一点だけを見抜く" ための計算を提供する。

含む処理:
  1) de-vig        : ブックメーカーのオッズから控除(マージン)を除いて公正確率を推定
                     - normalize_devig: 暗黙確率を和=1へ正規化（素朴）
                     - shin_devig     : Shin(1992) のインサイダーモデル（favourite-longshot を補正）
  2) ensemble_probs: シャープ市場 de-vig と 統計モデル(Dixon-Coles) を加重平均
  3) evaluate_match: EV = p_true × オッズ − 1。しきい値超えだけ Bet、他は No Bet
  4) kelly_stake   : fractional Kelly + 1ベット上限。賭けすぎを構造的に防ぐ

【設計思想】控除率約50%のWINNERでは「ほとんど賭けない」のが最適。
            よって既定しきい値は厳しめ、Kelly比率は小さめ、上限ありにしてある。
"""

from __future__ import annotations

import numpy as np
from scipy.optimize import brentq


# --------------------------------------------------------------------------
# 1) de-vig（控除除去 → 公正確率）
# --------------------------------------------------------------------------
def _inv(odds: dict) -> tuple[list, np.ndarray]:
    labels = [k for k, v in odds.items() if v and v > 0]
    pi = np.array([1.0 / odds[k] for k in labels], dtype=float)
    return labels, pi


def normalize_devig(odds: dict) -> tuple[dict, float]:
    """暗黙確率(1/オッズ)を和=1へ正規化。戻り: (公正確率{label:p}, マージン)。"""
    labels, pi = _inv(odds)
    if pi.size == 0 or pi.sum() <= 0:
        return {}, float("nan")
    p = pi / pi.sum()
    return dict(zip(labels, p)), float(pi.sum() - 1.0)


def shin_devig(odds: dict) -> tuple[dict, float]:
    """Shin(1992) モデルで公正確率を推定。

    ブックの暗黙確率には「情報を持つ賭け手(インサイダー)」由来の歪みが乗っており、
    単純正規化は人気薄(longshot)を過大評価しがち。Shinはその歪み z を推定して補正する。
        p_i = ( sqrt(z^2 + 4(1-z) * pi_i^2 / B) - z ) / (2(1-z)),   B = Σ pi_i
    z は Σ p_i = 1 となるよう数値解。戻り: (公正確率, マージン)。
    """
    labels, pi = _inv(odds)
    if pi.size == 0:
        return {}, float("nan")
    B = pi.sum()
    if B <= 1.0:  # マージンほぼ無し → 正規化で十分
        return dict(zip(labels, pi / B)), float(B - 1.0)

    def p_of_z(z):
        return (np.sqrt(z * z + 4.0 * (1.0 - z) * pi * pi / B) - z) / (2.0 * (1.0 - z))

    def f(z):
        return p_of_z(z).sum() - 1.0

    try:
        z = brentq(f, 1e-9, 0.999)  # f(0)=sqrt(B)-1>0, f(1-)<0 なので根が存在
        p = p_of_z(z)
        p = p / p.sum()
    except ValueError:
        p = pi / B  # 念のためのフォールバック
    return dict(zip(labels, p)), float(B - 1.0)


def power_devig(odds: dict) -> tuple[dict, float]:
    """power法: p_i = r_i^k(Σ=1 となる k を解く)。

    本命・大穴バイアス(longshot過大評価)を補正する。k>1 が大穴を強く圧縮する。
    """
    labels, pi = _inv(odds)
    if pi.size == 0:
        return {}, float("nan")
    B = pi.sum()
    if B <= 1.0:
        return dict(zip(labels, pi / B)), float(B - 1.0)
    try:
        k = brentq(lambda kk: (pi ** kk).sum() - 1.0, 1.0, 12.0)
        p = pi ** k
        p = p / p.sum()
    except ValueError:
        p = pi / B
    return dict(zip(labels, p)), float(B - 1.0)


def devig(odds: dict, method: str = "shin") -> tuple[dict, float]:
    if method == "power":
        return power_devig(odds)
    if method == "normalize":
        return normalize_devig(odds)
    return shin_devig(odds)


# --------------------------------------------------------------------------
# 2) アンサンブル（シャープ市場 × 統計モデル）
# --------------------------------------------------------------------------
def ensemble_probs(p_sharp: dict | None, p_model: dict | None,
                   w_sharp: float = 0.6) -> dict:
    """p_true を作る。両方あれば加重平均、片方しか無ければそれを使う。

    既定 w_sharp=0.6: 効率的なシャープ市場をやや重視しつつモデルで補完。
    """
    keys = set()
    if p_model:
        keys |= set(p_model)
    if p_sharp:
        keys |= set(p_sharp)
    out = {}
    for k in keys:
        a = p_sharp.get(k) if p_sharp else None
        b = p_model.get(k) if p_model else None
        if a is not None and b is not None:
            out[k] = w_sharp * a + (1.0 - w_sharp) * b
        elif a is not None:
            out[k] = a
        else:
            out[k] = b
    s = sum(out.values()) or 1.0
    return {k: v / s for k, v in out.items()}


# --------------------------------------------------------------------------
# 3) EV と Bet/No-Bet 判定
# --------------------------------------------------------------------------
def evaluate_match(p_true: dict, winner_odds: dict,
                   ev_threshold: float = 0.04) -> list[dict]:
    """各結果の行を返す。bet=True は EV がしきい値を超えたものだけ。

    しきい値はマージン推定誤差を吸収するための安全マージン。+0.04 = 「4%以上の妙味」のみ。
    """
    rows = []
    for k, o in winner_odds.items():
        if not o or o <= 0:
            rows.append({"outcome": k, "p_true": p_true.get(k, 0.0), "odds": o,
                         "implied": None, "ev": None, "bet": False})
            continue
        p = float(p_true.get(k, 0.0))
        ev = p * o - 1.0
        rows.append({"outcome": k, "p_true": p, "odds": o,
                     "implied": 1.0 / o, "ev": ev, "bet": ev > ev_threshold})
    return rows


# --------------------------------------------------------------------------
# 4) ステーク（fractional Kelly + 上限）
# --------------------------------------------------------------------------
def kelly_fraction(p: float, odds: float) -> float:
    """フルKelly比率 f* = (b·p − (1−p)) / b,  b = odds − 1。負なら0(賭けない)。"""
    b = odds - 1.0
    if b <= 0:
        return 0.0
    f = (b * p - (1.0 - p)) / b
    return max(0.0, f)


def kelly_stake(p: float, odds: float, bankroll: float,
                fraction: float = 0.25, cap: float = 0.02) -> tuple[float, float]:
    """fractional Kelly(既定1/4) に上限(既定バンクロールの2%)を掛けた賭け額。

    戻り: (賭け額, 採用したバンクロール比率)。
    """
    f = kelly_fraction(p, odds) * fraction
    f = min(f, cap)
    f = max(0.0, f)
    return f * bankroll, f


# --------------------------------------------------------------------------
# 補助: 破産確率（実現したベット系列のブートストラップ）
# --------------------------------------------------------------------------
def ruin_probability(bet_fracs: list[float], outcomes: list[bool], odds: list[float],
                     ruin_level: float = 0.5, n_sims: int = 3000,
                     seed: int = 42) -> float:
    """各ベットの (賭け比率, 勝敗, オッズ) を順序ランダムに再標本化し、
    バンクロールが ruin_level(初期比) を割る確率を推定する。

    bet_fracs[i]=そのベットのバンクロール比率, outcomes[i]=的中True, odds[i]=配当倍率。
    """
    if not bet_fracs:
        return 0.0
    rng = np.random.default_rng(seed)
    bf = np.array(bet_fracs)
    win = np.array(outcomes, dtype=bool)
    od = np.array(odds)
    # 各ベットのバンクロール倍率
    mult = np.where(win, 1.0 + bf * (od - 1.0), 1.0 - bf)
    n = len(mult)
    ruined = 0
    for _ in range(n_sims):
        order = rng.permutation(n)
        eq = np.cumprod(mult[order])
        if eq.min() <= ruin_level:
            ruined += 1
    return ruined / n_sims
