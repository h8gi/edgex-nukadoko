#!/usr/bin/env python3
"""野菜の漬け始め時刻を記録し、eKuiper の積算温度ルールを 0 ℃・h にリセットする。

使い方:
    ./edgex/start-batch.sh "きゅうり・なす・にんじん"
    ./edgex/start-batch.sh "2回目: 大根・きゅうり" --since "2026-12-12T09:00:00+09:00"
"""

import argparse
import json
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "state" / "batch.json"


def post_json(url: str, payload: object | None = None) -> str:
    data = json.dumps(payload).encode() if payload is not None else b""
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.read().decode()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("note", nargs="?", default="野菜の漬け込み開始", help="漬けた野菜などのメモ")
    parser.add_argument("--since", help="開始時刻(ISO8601)。省略時は現在時刻")
    parser.add_argument("--kuiper-url", default="http://localhost:59720")
    parser.add_argument("--notifications-url", default="http://localhost:59860")
    args = parser.parse_args()

    if args.since:
        dt = datetime.fromisoformat(args.since)
        if dt.tzinfo is None:
            dt = dt.astimezone()
    else:
        dt = datetime.now().astimezone()

    origin_ns = int(dt.timestamp() * 1_000_000_000)
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    batch = {
        "started_at": dt.isoformat(timespec="seconds"),
        "started_origin_ns": origin_ns,
        "note": args.note,
        "updated_at_ms": int(time.time() * 1000),
    }
    STATE_FILE.write_text(json.dumps(batch, ensure_ascii=False, indent=2) + "\n")
    print(f"記録: {STATE_FILE} ({batch['started_at']} / {args.note})")

    for rule_id in ("nukadoko-metrics", "nukadoko-ready-soft", "nukadoko-ready-hard"):
        out = post_json(f"{args.kuiper_url}/rules/{rule_id}/restart")
        print(f"eKuiper restart {rule_id}: {out.strip()}")

    notification = [
        {
            "apiVersion": "v3",
            "notification": {
                "category": "nukadoko",
                "sender": "start-batch",
                "severity": "NORMAL",
                "contentType": "text/plain",
                "labels": ["batch-start"],
                "content": f"漬け始め: {args.note}（開始 {dt.strftime('%Y-%m-%d %H:%M')}）",
            },
        }
    ]
    out = post_json(f"{args.notifications_url}/api/v3/notification", notification)
    print(f"通知記録: {out.strip()}")


if __name__ == "__main__":
    main()
