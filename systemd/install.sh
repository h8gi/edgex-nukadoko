#!/bin/sh
# ラズパイ上で bridge.py と viewer.py を systemd サービスとして登録・起動する。
# 手動で起動していたバックグラウンドプロセスがあれば先に止めてから切り替える。
set -eu

cd "$(dirname "$0")"

pkill -f "python.*ble/bridge\.py" 2>/dev/null || true
pkill -f "python.*web/viewer\.py" 2>/dev/null || true

sudo cp nukadoko-bridge.service nukadoko-viewer.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now nukadoko-bridge.service nukadoko-viewer.service
systemctl status --no-pager nukadoko-bridge.service nukadoko-viewer.service
