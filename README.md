# ⚽ WINNER 期待値（EV）ツール — W杯2026対応

WINNER（**スコア的中**くじ）の各スコアについて、**海外ブックメーカー（Pinnacle/Betfair取引所）の
リアルタイムオッズから推定した「真の確率」** と **WINNERの配当** を突き合わせ、
**期待値プラス（＝買い場）** を自動抽出する Web アプリです。

> **EV = 真の確率 × WINNER配当 − 1**。プラスなら理論上のバリューあり。

🤖 ボタン1つで「WINNER発売中オッズ（公式スクレイプ）× 海外シャープオッズ（The Odds API）」を
リアルタイム取得し、全試合のEVと+EVスポットを表示します。

---

## ⚠️ 免責・注意（必読）

- **本ツールは学習・研究目的のソフトウェアです。** 賭けの勝利や利益を一切保証しません。
- **WINNERの控除率は約50%**。期待値プラスは稀で、長期でも勝てる保証はありません（むしろ難しい）。
- 表示されるEVは**理論値**であり、当たり外れの保証ではありません。**余剰資金の範囲で・自己責任で**。
- 公営くじは20歳未満購入不可。ギャンブル依存にご注意ください。
- スクレイピング/API利用は各サービスの利用規約の範囲で。過度なアクセスは避けてください。

---

## クイックスタート（ローカル）

```bash
pip install -r requirements.txt
cp .env.example .env          # → .env に The Odds API の無料キーを記入
bash start_wc.sh              # → http://127.0.0.1:8022/
```

The Odds API キー: https://the-odds-api.com で無料登録（500回/月）。キー無しでも
過去データ予想は動きますが、リアルタイムEV（🤖ボタン）にはキーが必要です。

## Web公開（デプロイ）

`gunicorn` + `Procfile` + `render.yaml` 同梱。**ボタン1つでデプロイ**できます。

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/USERNAME/REPO)

↑ GitHub にプッシュ後、URL の `USERNAME/REPO` を自分のものに書き換えると、
このボタンを押すだけで Render が自動構築します（環境変数 `ODDS_API_KEY` だけ入力）。

手動でやる場合:
1. このリポジトリを GitHub にプッシュ
2. [Render](https://render.com) で「New Web Service」→ リポジトリを選択（`render.yaml`を自動認識）
3. 環境変数 `ODDS_API_KEY` を設定（**.env はコミットしない**）

> 別の手も:「git URL を貼ると動く」系（Replit の Import from GitHub 等）でも起動できますが、
> いずれも WINNER スクレイプは海外IPだと不可。海外オッズEV・W杯予想は動きます。

> 注: WINNER発売中オッズのスクレイプ（🤖）は公式サイトが日本国内向けのため、
> 海外のクラウドからは取得できない場合があります。海外オッズEV・過去データ予想は動きます。

## できること

| 機能 | 内容 |
|---|---|
| スコア18通りの期待値 | Poisson + Dixon-Coles でスコア確率行列を作り、18通りへ集約 → 各オッズでEV算出 |
| 海外オッズ乖離 | The Odds API で1X2を自動取得 → de-vig（控除除去）して公正確率化 → WINNER暗黙確率との乖離・edgeを表示 |
| 環境補正 | 会場の標高・気温・湿度・開催大陸から各チームの期待得点λを補正（母国標高/気候/連盟で適応度を反映） |
| 気象自動取得 | 会場の緯度経度＋日付から Open-Meteo（無料・キー不要）で気温・湿度を取得 |
| CSV一括判定 | 複数試合＋オッズをCSVで流し込み、期待値順に一覧 |
| バックテスト | 過去データで的中率・log-loss・（オッズCSVあれば）ROIを検証 |

## セットアップ

```bash
pip install -r requirements.txt
python app.py            # → http://127.0.0.1:5000
```

APIキーが無くてもデモデータ（W杯風総当たり）で動きます。実データ/海外オッズを使うなら：

```bash
export FOOTBALL_DATA_API_KEY=...   # 過去結果（https://www.football-data.org 無料登録）
export ODDS_API_KEY=...            # 海外オッズ（https://the-odds-api.com 無料登録）
python app.py
```

> 海外の **スコア的中**市場は無料/対象が限られるため、自動取得は **1X2（勝敗）** が中心です。
> スコア18通りの海外オッズを使いたい場合は手入力/CSVで補ってください（勝敗乖離は自動で出ます）。

## 使い方（画面）

1. **① データ読み込み** — コンペ/シーズンを選んで学習。「海外オッズ取得」で1X2を取り込み。
2. **② 入力** — ホーム/アウェイ、環境（標高・気温・湿度・開催大陸／緯度経度＋日付で気象自動）、
   海外1X2、WINNERの勝敗オッズと**スコア18通りオッズ**を入力。
3. **③ 結果** — 18通りの推定確率・EV・買い場、環境補正の内訳、海外との乖離(edge)を表示。
4. **④ CSV一括** — 複数試合をまとめて判定（「サンプルCSV」で列の形を確認できます）。

## バックテスト

```bash
python backtest.py --competition WC --season 2022 --min-train 20
# WINNERオッズCSV（列: date,home,away,<18スコアid…>）があればROIも:
python backtest.py --competition WC --season 2022 --odds winner_odds.csv
```

各試合を「それ以前のデータだけ」で予測し、W/D/L的中率・スコア18通り的中率・多クラスlog-loss、
EV>0選択肢に均等賭けしたROIを出します。

## 18通りスコアの定義（要差し替え）

`winner.py` の `OUTCOMES` がデフォルトの18通り（実スコア15＋「その他ホーム勝/引分/アウェイ勝」3）。
**WINNER公式の正確な並びを受け取ったら `OUTCOMES` を差し替えてください**（id/label/score を直すだけ。
CSV列・UI・集計は自動追従します）。全スコア空間を漏れ・重複なく18通りへ写像しているため、
確率の総和は常に1になります。

## +EV 選別ベット CLI（1X2 / コマンドライン版）

Web画面とは別に、**「+EVスポットだけを抽出して Bet、他は全て No Bet」**に特化した
1X2(勝敗)用のコマンドライン一式を同梱しています。固定オッズで利益を狙う唯一の正攻法
（割安オッズの選別 + 資金管理）を、数式どおりに実装したものです。

```bash
# 1) デモCSVを生成して即判定（APIキー不要）
python value_cli.py --make-demo

# 2) 自前のフィクスチャCSVで判定
#    列: home,away,winner_H,winner_D,winner_A[,sharp_H,sharp_D,sharp_A]
python value_cli.py --csv fixtures.csv --competition WC --season 2022

# 3) バックテスト（OOS・Kelly運用・最大DD・破産確率・黒字化可否の正直判定）
python make_value_samples.py            # sample_*.csv を生成
python value_backtest.py --csv sample_backtest.csv
python value_backtest.py --csv sample_backtest.csv --ev-threshold 0.06
```

パイプライン: **Dixon-Coles(モデル確率)** ×(アンサンブル)× **シャープ市場 Shin de-vig**
→ `p_true` → `EV = p_true × WINNERオッズ − 1` → しきい値超えだけ Bet
→ **fractional Kelly + 1ベット上限** で推奨額。`sharp_*` 列が無ければモデル単独で `p_true`。

> 既定は「厳しめしきい値(+4%) / 1/4 Kelly / 1ベット上限2%」。控除約50%のWINNERでは
> **ほとんどの試合が No Bet になるのが正常**です(出力にもそう明示)。

### ⚠ 控除50%の壁（最重要・正直な前提）

- WINNERのマージン(控除率)は **約50%**。海外ブック(3〜7%)の10倍規模。
- 何もせず買う平均回収率は **約50%**。黒字化(回収率100%超)は **市場に対し+50%の優位**を要し、
  サッカー勝敗市場の効率性を考えると **事実上不可能**。
- このツールの目的は「黒字保証」ではなく **「50%の逆風下で、賭ける回数を絞って損失を最小化し、
  稀な+EVスポットだけを正しく拾う」**こと。`value_backtest.py` は回収率がマイナスなら
  **「このパラメータでは黒字化不可」**と明示します。
- 同梱サンプルは合成データで、デモのため**意図的に+EVスポットを注入**しています
  (`make_value_samples.py` 参照)。実データでROIプラスを確認するまで黒字化を信じないこと。

## どこで勝てるか（商品選びが最重要）

| 商品 | 方式 | 控除を覆せるか | データで狙う穴 |
|---|---|---|---|
| **WINNER** | **パリミュチュエル(山分け)**※ | 控除50%が壁、但し人気薄は高配当 | 公衆の偏り(人気薄・引分)を突く → `scrape_winner`/`backtest_winner` |
| **toto/mini/GOAL** | パリミュチュエル | **繰越金次第で可** | 繰越回 × **人気薄(contrarian)** → `carryover.py` |
| **BIG/MEGA BIG** | パリミュチュエル(自動選択) | 繰越回は平均+EV | 繰越/売上>控除率 の回だけ買う(選択は不可) |

> ※**訂正**: 当初このREADME/ツールは WINNER を「固定オッズ」と記述していたが、公式仕様を確認した結果
> **パリミュチュエル方式**(オッズは投票状況で変動・締切で確定・人気薄ほど高配当)だった。
> よって +EV の狙い目は「シャープ市場との値ズレ」ではなく**「公衆(他の購入者)の偏りを上回る予想精度」**。
> `value_*`(1X2)の de-vig 機構はそのまま「WINNER最終オッズ→公衆の暗黙確率」の推定に流用できる。

```bash
python carryover.py --sales 2000000000                 # 売上20億の回の繰越金スキャン
python carryover.py --sales 2000000000 --carryover 1200000000   # 単発判定
```

**本質**: 固定オッズのWINNERは数学的に勝てない。**構造的な+EVはパリミュチュエル商品の
繰越金回にしか生まれない**(繰越金/売上 > 控除率 で平均回収率>100%)。さらに pick系では
人気薄の買い目で山分け人数を減らせば取り分が伸びる。**勝ちにいくなら商品をWINNERから移す。**
ただし「平均+EV」と「個人が現実に勝つ」は別物 → 下の但し書き(分散・破産・売上膨張)必読。

## 期待値ツール決定版（講義の本質を全部織り込み） — winner_ev_pro.py

```bash
python winner_ev_pro.py --template ev_pro_template.csv      # 全18オッズ入力テンプレ
python winner_ev_pro.py --csv ev_input.csv --threshold 0.05 # EV+群衆バイアス+ケリー
python winner_ev_pro.py --clv clv_log.csv                   # CLV採点(運抜きで+EV判定)
python winner_ev_pro.py --csv ev_input.csv --devig power    # 本命大穴バイアス補正
```

織り込んだ本質(各講):
- **シャープ基準**(第2講): ブック1X2→λ逆算→各スコアの真確率 p_true
- **de-vig各種**(第3講): `--devig shin|power|normalize`(power=本命大穴バイアス補正)
- **群衆バイアス実測**(第4/5講): WINNER全オッズをde-vig→群衆確率を復元、p_trueとのズレと
  実効控除を表示。引分の過小評価・本命大穴バイアスをスレート単位で数値化
- **+EVの条件を数式表示**(第6講): 「真確率÷群衆確率 > Σ(1/odds)」を超えて初めて買い
- **CLV採点**(第7講): 買値vs締切値で、勝敗に依らず自分が+EVかを採点
- **ケリー+破産配慮**(第8講): +EVのみ1/4ケリー+上限で推奨額、総エクスポージャ表示
- **統計的安全マージン**(第9講): `--threshold`未満のEVは無視(モデル誤差を買わない)

> 実測の核心: WINNER控除≈50%だと「真確率が群衆確率の2倍以上」でないと+EVにならない。
> 引分は過小評価(倍率比~1.4)でも2.0に届かず**+EVゼロ**=730試合の実証と一致。

## WINNER × 海外ブックで期待値を見る（最有望・推奨アプローチ）

WINNER単体では基準が無く+EVを測れない。**シャープな海外ブックを“真の確率”の基準**に置くと、
「公衆(=WINNERのオッズ)が間違えている一点」のEVを直接測れる。

```bash
python winner_ev.py --template ev_template.csv   # 入力テンプレ
python winner_ev.py --csv ev_input.csv           # 各スコアのEV一覧(★BET=+EV)
```

仕組み: ブックの1X2を de-vig → それに一致する Dixon-Colesのλを逆算
→ 各スコアの真の確率 → `EV = 確率 × WINNER配当 − 1`。スコア直オッズがあればそちらが正確。

**前提(嘘EVを出さないため必読)**:
- ブックは必ず**シャープ(Pinnacle等)**。ソフトブックは基準がズレてEVが嘘になる。
- WINNER控除≈53%なので+EVは稀。出ない試合が多いのが正常(ツールは正直に「なし」と出す)。
- これは「自前モデルで公衆に勝つ」のではなく「効率的市場を借りて公衆の歪みを突く」方法。
  唯一現実味のある+EV源だが、控除の壁が高いことは変わらない。

## 精度を上げる（材料の拡張 + 検証）

「材料を増やす＝精度が上がる」ではない。**効く材料だけを足し、足すたびに数値で検証する**ための一式。

```bash
python data_rich.py                                  # xG/休養/日付つきリッチデータ生成
python calibrate.py --csv sample_rich.csv            # 材料ごとの精度を比較・検証
# 勝った材料(xG)を判定ツールに接続:
python value_cli.py --csv fixtures.csv --history-csv sample_rich.csv --xg-weight 0.7
```

### 拡張した材料と、効く理由

| 材料 | 何のデータ | なぜ効く（はず） | 検証結果(合成データ) |
|---|---|---|---|
| **xG(期待得点)** | 各試合の home_xg/away_xg | 実得点は運で揺れる。xGは決定機の質で実力を表す | **log-loss −3.2%(的中47.9→51.8%)** ◎ |
| **調子(time-decay)** | 試合の日付 | チームの調子は変わる。直近を重く | **−0.5%(悪化)** ✕ この世界では× |
| **休養(rest)** | home_rest/away_rest | 過密日程は出力が落ちる | +0.1%(誤差) △ |

→ 教訓: **xGは大きく効くが、調子の重み付けはこのデータでは逆効果**だった。
`calibrate.py`(log-loss/Brierをアウトオブサンプルで測定)で採否を判定し、効かない材料は捨てる。

### 施策を1つずつ試して自動で打ち止め（過学習ガード付き）

```bash
python experiment.py    # 貪欲法: 1施策ずつ足し、複数シーズン平均で測り、改善時だけ採用
```

施策を一度に1つだけ動かし、**5シーズン平均のOOS log-loss**で判定。改善が閾値未満なら棄却、
2施策連続で改善なしなら自動で打ち止め。実行例の結論:

| 施策 | 判定 | log-loss |
|---|---|---|
| ベースライン | — | 1.0269 |
| xG混合 | **採用(xg=1.0)** | 0.9936 |
| 調子(time-decay) | 棄却(改善<閾値) | — |
| 正則化 shrink=2 | **採用** | 0.9922 |
| rho / 休養 | 棄却→**打ち止め** | — |

→ 最終 1.0269→**0.9922(−3.4%)**。効いたのは xG と弱めの正則化だけ。残りは過学習を避けて捨てた。
> 注: 合成世界では xG=真のλ なので xg=1.0 が勝つ。**実データではxGも誤差を含む**ため、
> experiment.py を実データで回し直すと最適混合率は下がる(経験的に0.6〜0.7前後)はず。

### 実データの取り込み（ingest.py）

雑な実データCSV(列名のゆらぎ・rest欠落・xG一部欠け)を、検証して正規スキーマへ正規化する。

```bash
python ingest.py --template real_template.csv     # 手入力テンプレを出力
python ingest.py --validate real.csv              # 列名自動マッピング+休養を日付から自動算出
                                                  #   → real.clean.csv とカバレッジ報告
python ingest.py --understat EPL 2023             # Understatからbest-effort取得(xG込み/任意)
# 出力はそのまま calibrate / value_cli に流せる:
python calibrate.py --csv real.clean.csv
python value_cli.py --csv fixtures.csv --history-csv real.clean.csv --xg-weight 0.7
```

- `Date/HomeTeam/FTHG/xG/xGA` 等の別名を自動で正規名へ。**休養日数は日付から自動算出**(無料の材料拡張)。
- レポートで **xGカバレッジ** を表示。xGが埋まっているほど精度の伸びしろが大きい。

### さらに足せる材料（実データで要検証）
出場停止/負傷(主力欠場)、複数ブックの**クロージングライン**(最も鋭い)、ベッティング市場の値動き、
直接対決の相性、昇格組/移籍、`environment.py`の標高・気温・湿度。
**どれも `calibrate.py` で log-loss が下がって初めて採用**すること。

### ⚠ モデルと市場の乖離が生む“偽の+EV”
未検証のモデルが市場と大きくズレると、**外れた予想が逆に「お得」に見える**(False +EV)。
だから `p_true` はシャープ市場(効率的)を主軸(既定 w_sharp=0.6)にし、自前モデルは
**calibrateで市場に勝てると示せた分だけ**重みを上げるのが正しい順序。

## 構成

| ファイル | 役割 |
|---|---|
| `app.py` | Flask サーバ（API＋画面） |
| `data.py` | 過去結果の取得・キャッシュ・デモ生成（football-data.org） |
| `models.py` | Poisson / Elo の基礎モデル |
| `score_model.py` | Dixon-Coles スコア行列 → 18通り確率 |
| `winner.py` | 18通りスコアの定義と写像（**ここを公式準拠に差し替え**） |
| `environment.py` | 標高・気候・連盟メタ＋Open-Meteo気象＋λ補正 |
| `bookmaker.py` | The Odds API取得・de-vig・乖離 |
| `backtest.py` | バックテストCLI（スコア18通り版） |
| `valuebet.py` | **+EV数学コア**: Shin/正規化de-vig・アンサンブル・EV・fractional Kelly・破産確率 |
| `value_cli.py` | **+EV判定表CLI(1X2)**: Bet/No-Bet・推奨額。CSVフォールバック |
| `value_backtest.py` | **+EVバックテスト(1X2)**: OOS・Kelly・最大DD・破産確率・黒字化可否 |
| `make_value_samples.py` | デモCSV生成（合成・+EVスポット注入） |
| `data_rich.py` | **材料拡張データ**: xG・休養・日付つきの生成/読み込み |
| `models_plus.py` | **強化モデル WeightedPoisson**: time-decay + xG混合（PoissonModelの上位互換） |
| `calibrate.py` | **精度検証**: 材料ごとに log-loss/Brier をOOS比較し採否を判定 |
| `experiment.py` | **貪欲法+早期打切り**: 施策を1つずつ足し、複数シーズン平均で採否を自動判定 |
| `experiment2.py` | experiment.py の続き（過半数シーズン一致ガード付きで追加施策を検証） |
| `ingest.py` | **実データ取り込み口**: 列名ゆらぎ吸収・検証・休養自動算出・Understat取得 |
| `carryover.py` | **繰越金+EV判定(toto/BIG)**: 繰越/売上>控除率で平均+EV、人気薄の取り分上乗せ試算 |
| `scrape_winner.py` | **WINNER実データ収集**: cookieセッションで過去を遡及、全史700試合超を一括取得 |
| `backtest_winner.py` | **WINNER固定買い目バックテスト**: 実データ+ブートストラップ95%信頼区間で有意性判定 |
| `winner_conditional.py` | **条件付き戦略検証**: 引分になりやすい試合を選別→OOS検証(結論=改善せず) |
| `winner_ev.py` | **WINNER×ブック EVビュー**: ブック1X2をde-vig→λ逆算→各スコア真の確率→WINNER配当とEV比較 |
| `winner_ev_pro.py` | **EVツール決定版**: 上記+群衆バイアス実測/実効控除/必要倍率/ケリー/CLV採点/power de-vig |
| `templates/index.html` | UI |

## 注意

- 推定は過去データに基づく**目安**。サンプルが少ないチームは攻撃・守備力をリーグ平均へ縮小(shrinkage)し暴れを抑制。
- 環境補正は実証的傾向を穏当に反映した近似（概ね±12%以内）で、係数は `environment.py` の `EFFECT_*` で調整可。
- 期待値は長期試行の理論値。単発の的中を保証しません。投票は自己責任で。
