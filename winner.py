"""
WINNER のスコア選択肢（18通り）の定義と、スコア行列→18通り確率への写像。

【重要】ここはデフォルトの18通りです。WINNER公式の正確な並びを受け取ったら
OUTCOMES を差し替えてください（id/label/match のみ直せばOK、他は自動追従）。

設計:
  - 各 outcome は「特定スコア (h,a)」か「バケット（その他ホーム勝/引分/アウェイ勝）」。
  - 全スコア空間を漏れなく・重複なく18通りへ割り当てる（確率の和=1を保証）。
"""

from __future__ import annotations

# 明示スコア（15通り） + その他3バケット = 18通り
_EXACT = [
    (0, 0), (1, 0), (0, 1), (1, 1),
    (2, 0), (0, 2), (2, 1), (1, 2), (2, 2),
    (3, 0), (0, 3), (3, 1), (1, 3), (3, 2), (2, 3),
]
_EXACT_SET = set(_EXACT)


def _label(h, a):
    return f"{h}-{a}"


OUTCOMES = [
    {"id": f"{h}_{a}", "label": _label(h, a), "kind": "exact", "score": (h, a)}
    for (h, a) in _EXACT
] + [
    {"id": "other_home", "label": "その他(ホーム勝)", "kind": "bucket", "result": "H"},
    {"id": "other_draw", "label": "その他(引分)",     "kind": "bucket", "result": "D"},
    {"id": "other_away", "label": "その他(アウェイ勝)", "kind": "bucket", "result": "A"},
]

assert len(OUTCOMES) == 18, "OUTCOMES は18通りで定義してください"


def matrix_to_outcomes(matrix) -> dict:
    """scoreline 確率行列 matrix[h][a] を 18通りの確率へ集約。

    matrix は (N+1)x(N+1) の2次元配列（list or numpy）。和が1でなくても比率で扱う。
    戻り値: {outcome_id: prob}
    """
    n_h = len(matrix)
    n_a = len(matrix[0]) if n_h else 0
    total = sum(matrix[h][a] for h in range(n_h) for a in range(n_a)) or 1.0

    probs = {o["id"]: 0.0 for o in OUTCOMES}
    for h in range(n_h):
        for a in range(n_a):
            p = matrix[h][a]
            if (h, a) in _EXACT_SET:
                probs[f"{h}_{a}"] += p
            elif h > a:
                probs["other_home"] += p
            elif h < a:
                probs["other_away"] += p
            else:
                probs["other_draw"] += p
    return {k: v / total for k, v in probs.items()}


def outcome_result(o: dict) -> str:
    """その outcome が H/D/A どれに属するか（W/D/L 集計用）。"""
    if o["kind"] == "bucket":
        return o["result"]
    h, a = o["score"]
    return "H" if h > a else ("A" if a > h else "D")
