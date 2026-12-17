# /// script
# requires-python = ">=3.11"
# dependencies = ["paho-mqtt>=2.0"]
# ///
"""Mac を EdgeX の Device として動かす。device-mqtt と MQTT でやりとりする。

使い方:
    uv run mac/agent.py --tunnel h8gi@pi01.local   # SSH のポート転送を自分で張る
    uv run mac/agent.py --port 1883                # すでにブローカーに届く場合

やること:
- 命令を受ける: `command/<Device 名>/<リソース名>/<get|set>/<要求 ID>` を購読し、
  `command/response/<要求 ID>` に応答を返す。
    - message の set: 文面を通知センターに出す。
    - battery / charging の get: 今の値を返す。
- 値を送る: --interval 秒ごとに `incoming/data/<Device 名>/status` へ
  {"battery": 80, "charging": true} を送る。2 項目が 1 つのイベントになる。

ブローカー(edgex-mqtt-broker)はラズパイの 127.0.0.1:1883 に閉じているので、
--tunnel を付けると `ssh -N -L` で手元のポートに引き込む。
"""

import argparse
import json
import re
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime

import paho.mqtt.client as mqtt

NOTIFY_SCRIPT = (
    "on run argv",
    "display notification (item 1 of argv) with title (item 2 of argv)",
    "end run",
)


def log(text: str) -> None:
    print(f"{datetime.now():%H:%M:%S} {text}", flush=True)


def notify(message: str, title: str) -> None:
    # 文面は引数として渡す。AppleScript の文字列に埋め込まない
    command = ["osascript"]
    for line in NOTIFY_SCRIPT:
        command += ["-e", line]
    subprocess.run([*command, message, title], check=True, timeout=10)


def read_status() -> dict[str, object]:
    output = subprocess.run(
        ["pmset", "-g", "batt"], capture_output=True, text=True, timeout=10
    ).stdout
    percent = re.search(r"(\d+)%", output)
    return {
        "battery": int(percent.group(1)) if percent else 0,
        "charging": "AC Power" in output,
    }


def handle(client: mqtt.Client, device: str, title: str, message: mqtt.MQTTMessage) -> None:
    # command/<device>/<name>/<method>/<request id>
    parts = message.topic.split("/")
    if len(parts) != 5 or parts[1] != device:
        return
    _, _, name, method, request_id = parts
    response: dict[str, object]
    if method == "set" and name == "message":
        text = str(json.loads(message.payload)["message"])
        notify(text, title)
        log(f"通知を出した: {text}")
        response = {"message": "ok"}
    elif method == "get" and name in ("battery", "charging"):
        response = {name: read_status()[name]}
        log(f"{name} を返した: {response[name]}")
    else:
        log(f"知らない命令: {message.topic}")
        return
    client.publish(f"command/response/{request_id}", json.dumps(response))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", default="mac-01", help="EdgeX の Device 名")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=11883)
    parser.add_argument("--tunnel", metavar="USER@HOST", help="SSH のポート転送を張る相手")
    parser.add_argument("--interval", type=float, default=300, help="status を送る間隔(秒)")
    parser.add_argument("--title", default="糠床")
    args = parser.parse_args()

    # kill されたときも finally を通して、SSH のポート転送を残さない
    def on_sigterm(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, on_sigterm)

    tunnel = None
    if args.tunnel:
        tunnel = subprocess.Popen(
            ["ssh", "-4", "-N", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=30",
             "-L", f"{args.port}:127.0.0.1:1883", args.tunnel]
        )
        time.sleep(2)
        if tunnel.poll() is not None:
            sys.exit("SSH のポート転送を張れなかった")

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"agent-{args.device}")

    def on_connect(client, userdata, flags, reason_code, properties):
        log(f"ブローカーに接続: {reason_code}")
        client.subscribe(f"command/{args.device}/#")

    def on_message(client, userdata, message):
        try:
            handle(client, args.device, args.title, message)
        except Exception as error:  # 1 件の失敗で止めない
            log(f"命令の処理に失敗: {message.topic}: {error}")

    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(1, 30)

    def publish_status() -> None:
        while True:
            if not client.is_connected():
                time.sleep(1)
                continue
            status = read_status()
            client.publish(f"incoming/data/{args.device}/status", json.dumps(status))
            log(f"status を送った: {status}")
            time.sleep(args.interval)

    try:
        client.connect(args.host, args.port, keepalive=30)
        threading.Thread(target=publish_status, daemon=True).start()
        client.loop_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if tunnel:
            tunnel.terminate()


if __name__ == "__main__":
    main()
