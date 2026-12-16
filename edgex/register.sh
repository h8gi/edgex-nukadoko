#!/bin/sh
# Device Profile、Device、eKuiper の Stream・Rule を登録する。
# 登録済みの Profile / Device / Stream はそのまま、Rule は上書き更新する。
set -eu

METADATA="${EDGEX_METADATA_URL:-http://localhost:59881}"
KUIPER="${EDGEX_KUIPER_URL:-http://localhost:59720}"
cd "$(dirname "$0")"

for profile in profiles/*.yaml; do
  echo "profile: $profile"
  curl -sS -X POST "$METADATA/api/v3/deviceprofile/uploadfile" -F "file=@$profile"
  echo
done

for devices in devices/*.json; do
  echo "devices: $devices"
  curl -sS -X POST "$METADATA/api/v3/device" \
    -H 'Content-Type: application/json' --data-binary "@$devices"
  echo
done

for stream in streams/*.json; do
  echo "stream: $stream"
  curl -sS -X POST "$KUIPER/streams" \
    -H 'Content-Type: application/json' --data-binary "@$stream"
  echo
done

for rule in rules/*.json; do
  rule_id=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["id"])' "$rule")
  echo "rule: $rule ($rule_id)"
  status=$(curl -sS -o /dev/null -w '%{http_code}' "$KUIPER/rules/$rule_id")
  if [ "$status" = "200" ]; then
    curl -sS -X PUT "$KUIPER/rules/$rule_id" \
      -H 'Content-Type: application/json' --data-binary "@$rule"
  else
    curl -sS -X POST "$KUIPER/rules" \
      -H 'Content-Type: application/json' --data-binary "@$rule"
  fi
  echo
done
