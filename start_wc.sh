#!/bin/bash
# W杯2026 期待値ツール起動（リアルタイム海外オッズ込み）
# 使い方:  bash start_wc.sh    → http://127.0.0.1:8022/
#
# 海外オッズの自動取得には The Odds API の無料キーが必要です。
#   1) https://the-odds-api.com で無料登録してキーを取得
#   2) このフォルダに .env を作り  ODDS_API_KEY=あなたのキー  と記入
#      (.env は .gitignore 済み = 公開されません)
cd "$(dirname "$0")"
if [ -f .env ]; then set -a; . ./.env; set +a; fi
export PORT=8022
echo "起動中… http://127.0.0.1:8022/  (停止は Ctrl+C)"
python3 app.py
