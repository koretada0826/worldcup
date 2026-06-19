"""
value_cli.py — 1試合ごとの Bet / No-Bet 判定表（1X2）。

パイプライン:
  1) Dixon-Coles(Poisson) を過去結果で学習 → 各試合の ホーム勝/分/敗 確率
  2) シャープ市場オッズ(任意) を Shin de-vig → 公正確率
  3) 1) と 2) をアンサンブル → p_true
  4) EV = p_true × WINNERオッズ − 1。しきい値超えだけ Bet、他は No Bet
  5) Bet には fractional Kelly + 上限 で推奨ステークを算出

入力(フィクスチャCSV)。sharp_* は無くてもよい(その場合はモデルのみで p_true):
  home,away,winner_H,winner_D,winner_A[,sharp_H,sharp_D,sharp_A]

使い方:
  python value_cli.py --csv sample_fixtures.csv            # CSVの試合を判定
  python value_cli.py --csv fixtures.csv --competition PL --season 2024
  python value_cli.py --make-demo                          # デモCSVを生成して即判定

チーム強度の学習元(過去結果)は data.fetch_matches(競技, シーズン) を使う。
APIキーが無ければ決定論的デモデータで動く(CSVフォールバック)。
"""

from __future__ import annotations

import argparse
import csv
import sys

import data
import models
import score_model
import valuebet as vb
from models_plus import WeightedPoisson

KEYS = ["H", "D", "A"]
_JP = {"H": "ホーム勝", "D": "引分", "A": "アウェイ勝"}


def _read_fixtures(path: str) -> list[dict]:
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            def fnum(k):
                v = r.get(k)
                try:
                    return float(v) if v not in (None, "") else None
                except ValueError:
                    return None
            rows.append({
                "home": r["home"].strip(),
                "away": r["away"].strip(),
                "winner": {k: fnum(f"winner_{k}") for k in KEYS},
                "sharp": {k: fnum(f"sharp_{k}") for k in KEYS},
            })
    return rows


def _model_wdl(pm, home: str, away: str) -> dict:
    """Dixon-Coles スコア行列 → H/D/A 確率。"""
    pred = score_model.predict_scores(pm, home, away)
    return {k: pred["wdl"][k] for k in KEYS}


def analyze(fixtures: list[dict], pm, *, bankroll: float, ev_threshold: float,
            w_sharp: float, kelly_fraction: float, cap: float,
            devig_method: str) -> list[dict]:
    out = []
    for fx in fixtures:
        p_model = _model_wdl(pm, fx["home"], fx["away"])

        sharp_odds = {k: v for k, v in fx["sharp"].items() if v}
        if len(sharp_odds) == len(KEYS):
            p_sharp, sharp_margin = vb.devig(sharp_odds, method=devig_method)
        else:
            p_sharp, sharp_margin = None, None

        p_true = vb.ensemble_probs(p_sharp, p_model, w_sharp=w_sharp)

        winner_odds = {k: v for k, v in fx["winner"].items() if v}
        winner_margin = None
        if len(winner_odds) == len(KEYS):
            _, winner_margin = vb.normalize_devig(winner_odds)

        rows = vb.evaluate_match(p_true, fx["winner"], ev_threshold=ev_threshold)
        for r in rows:
            if r["bet"]:
                stake, frac = vb.kelly_stake(r["p_true"], r["odds"], bankroll,
                                             fraction=kelly_fraction, cap=cap)
            else:
                stake, frac = 0.0, 0.0
            r["stake"] = stake
            r["stake_frac"] = frac
        out.append({"home": fx["home"], "away": fx["away"],
                    "sharp_margin": sharp_margin, "winner_margin": winner_margin,
                    "rows": rows})
    return out


def print_report(results: list[dict], bankroll: float, ev_threshold: float):
    n_bets = 0
    print("=" * 78)
    print(f"WINNER バリュー判定（1X2）  bankroll={bankroll:,.0f}  "
          f"EVしきい値=+{ev_threshold:.0%}")
    print("=" * 78)
    hdr = f"{'試合 / 選択':<26}{'WINNERオッズ':>11}{'p_true':>9}{'EV':>9}{'判定':>7}{'推奨額':>10}"
    for res in results:
        wm = res["winner_margin"]
        sm = res["sharp_margin"]
        tag = f"  [WINNERマージン {wm:+.0%}" if wm is not None else "  ["
        tag += f" / シャープ {sm:+.1%}]" if sm is not None else " / シャープ無]"
        print("\n" + f"{res['home']} vs {res['away']}" + tag)
        print("-" * 78)
        print(hdr)
        for r in res["rows"]:
            ev = r["ev"]
            bet = r["bet"]
            n_bets += 1 if bet else 0
            ev_s = f"{ev:+.1%}" if ev is not None else "  -"
            mark = "★BET" if bet else "見送り"
            stake_s = f"{r['stake']:,.0f}" if bet else "-"
            print(f"  {_JP[r['outcome']]:<24}{r['odds'] if r['odds'] else '-':>11}"
                  f"{r['p_true']:>9.1%}{ev_s:>9}{mark:>7}{stake_s:>10}")
    print("\n" + "=" * 78)
    if n_bets == 0:
        print("結論: +EV スポットなし → 全試合 No Bet。これがWINNERでは正常です。")
        print("      控除約50%の壁を越える妙味は稀。無理に賭けないことが最大の防御。")
    else:
        print(f"結論: {n_bets} 件の +EV スポットを検出。上記の推奨額のみ・選別して賭ける。")
        print("      ※ +EV はあくまで推定。しきい値とKelly上限で過大ベットを避けること。")
    print("=" * 78)


def main(argv=None):
    ap = argparse.ArgumentParser(description="WINNER +EV 判定表(1X2)")
    ap.add_argument("--csv", help="フィクスチャCSV(home,away,winner_*,[sharp_*])")
    ap.add_argument("--make-demo", action="store_true",
                    help="デモCSV(sample_fixtures.csv)を生成して判定")
    ap.add_argument("--competition", default="WC", help="強度学習元の競技コード")
    ap.add_argument("--season", type=int, default=2022)
    ap.add_argument("--bankroll", type=float, default=100000)
    ap.add_argument("--ev-threshold", type=float, default=0.04)
    ap.add_argument("--w-sharp", type=float, default=0.6, help="アンサンブルのシャープ重み")
    ap.add_argument("--kelly-fraction", type=float, default=0.25)
    ap.add_argument("--cap", type=float, default=0.02, help="1ベット上限(バンクロール比)")
    ap.add_argument("--devig", choices=["shin", "normalize"], default="shin")
    ap.add_argument("--history-csv", help="xG付きリッチ履歴CSV(指定で強化モデルを使用)")
    ap.add_argument("--xg-weight", type=float, default=0.7, help="xGの混合率(0-1)")
    ap.add_argument("--half-life", type=float, default=None, help="調子の半減期(日)。未指定で無効")
    a = ap.parse_args(argv)

    if a.make_demo and not a.csv:
        import make_value_samples
        a.csv = make_value_samples.write_fixtures(a.competition, a.season)
        print(f"[demo] フィクスチャCSVを生成: {a.csv}\n")

    if not a.csv:
        ap.error("--csv を指定するか --make-demo を使ってください")

    if a.history_csv:
        from data_rich import load_rich_csv
        matches = load_rich_csv(a.history_csv)
        print(f"[data] リッチ履歴 {len(matches)}試合 (xG={a.xg_weight}, "
              f"半減期={a.half_life or '無効'}) → 強化モデル WeightedPoisson")
        pm = WeightedPoisson(half_life_days=a.half_life, xg_weight=a.xg_weight).fit(matches)
    else:
        fetched = data.fetch_matches(a.competition, a.season)
        matches = fetched["matches"]
        print(f"[data] {fetched['source']} / {len(matches)}試合 : {fetched['note']}")
        pm = models.PoissonModel().fit(matches)
    if len(matches) < 10:
        print("過去試合が少なすぎます。--competition/--season か履歴CSVを見直してください")
        sys.exit(1)

    fixtures = _read_fixtures(a.csv)
    results = analyze(fixtures, pm, bankroll=a.bankroll, ev_threshold=a.ev_threshold,
                      w_sharp=a.w_sharp, kelly_fraction=a.kelly_fraction, cap=a.cap,
                      devig_method=a.devig)
    print_report(results, a.bankroll, a.ev_threshold)


if __name__ == "__main__":
    main()
