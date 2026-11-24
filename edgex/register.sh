#!/bin/sh
# Device Profile と Device を core-metadata に登録する。
# 登録済みの場合は 409 が返る(そのままでよい)。
set -eu

METADATA="${EDGEX_METADATA_URL:-http://localhost:59881}"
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
