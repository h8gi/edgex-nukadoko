#!/bin/sh
# ラズパイ上のセンサー測定値・EdgeX 通知履歴・実験作業ログを Mac の手元に一括保存する。
# 実験の途中や終了時にいつでも実行してよい(ラズパイ側のデータは消さない)。
set -eu

PI_HOST="${PI_HOST:-h8gi@pi01.local}"
PI_HTTP="${PI_HTTP:-http://192.168.10.142:8080}"

cd "$(dirname "$0")/.."
STAMP=$(date '+%Y%m%d-%H%M%S')
OUT_DIR="data/$STAMP"
mkdir -p "$OUT_DIR"

echo "保存先: $OUT_DIR"

curl -fsS "$PI_HTTP/export/readings.csv?range=all" -o "$OUT_DIR/readings-all.csv"
curl -fsS "$PI_HTTP/export/readings.csv?range=batch" -o "$OUT_DIR/readings-batch.csv"
curl -fsS "$PI_HTTP/export/notifications.csv" -o "$OUT_DIR/notifications.csv"

ssh -4 "$PI_HOST" 'cat ~/Projects/edgex-nukadoko/state/experiment.jsonl 2>/dev/null || true' > "$OUT_DIR/experiment.jsonl"
ssh -4 "$PI_HOST" '~/Projects/edgex-nukadoko/edgex/log.py csv' > "$OUT_DIR/experiment.csv"
ssh -4 "$PI_HOST" 'cat ~/Projects/edgex-nukadoko/state/batch.json 2>/dev/null || true' > "$OUT_DIR/batch.json"

wc -l "$OUT_DIR"/*.csv "$OUT_DIR/experiment.jsonl"
