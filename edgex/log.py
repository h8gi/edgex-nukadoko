#!/usr/bin/env python3
"""実験の作業記録(何をいつ漬け始めたか・取り出したか・味見メモ)を残すスクリプト。

保存先(二重化して取りこぼしを防ぐ):
  1. state/experiment.jsonl (追記専用のローカルファイル。当時の温度・積算温度スナップショットつき)
  2. EdgeX support-notifications (PostgreSQL 内の通知テーブル category="nukadoko")

使い方:
  # 漬け始め(積算温度も 0 ℃・h にリセットする)
  ./edgex/log.py start "きゅうり×2,ダイコン,にんじん,ししとう,ミョウガ" --note "同サイズに切って両方へ投入"

  # 取り出し(積算温度はリセットせず継続する)
  ./edgex/log.py out warm "ししとう,ミョウガ" --note "150℃・h到達"
  ./edgex/log.py out cold "きゅうり(1切れ目)" --note "12時間の同時間比較用"

  # 味見や観察メモ
  ./edgex/log.py note both "12h比較: 暖はしっかり漬かり、冷はまだ浅漬け手前"

  # これまでの記録一覧を表示 / CSV 出力
  ./edgex/log.py list
  ./edgex/log.py csv
"""

import argparse
import csv
import json
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEVICES_TOML = ROOT / "ble" / "devices.toml"
STATE_DIR = ROOT / "state"
BATCH_FILE = STATE_DIR / "batch.json"
LOG_FILE = STATE_DIR / "experiment.jsonl"
MAX_GAP_HOURS = 2.0

ENV_NAMES = {
    "both": "両方",
    "warm": "暖かい環境",
    "cold": "冷蔵庫",
}


def load_devices() -> tuple[list[str], dict[str, str]]:
    if not DEVICES_TOML.exists():
        return [], {}
    data = tomllib.loads(DEVICES_TOML.read_text())
    devices = list(data.get("devices", {}).values())
    labels = dict(data.get("labels", {}))
    for d in devices:
        labels.setdefault(d, d)
    return devices, labels


def get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode())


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


def calc_degree_hours(core_data_url: str, device: str, start_ns: int, end_ns: int) -> float:
    dev_q = urllib.parse.quote(device)
    base = f"{core_data_url}/api/v3/reading/device/name/{dev_q}/resourceName/temperature/start/{start_ns}/end/{end_ns}"
    readings: list[dict] = []
    offset = 0
    while True:
        try:
            chunk = get_json(f"{base}?offset={offset}&limit=1000").get("readings") or []
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            break
        readings.extend(chunk)
        if len(chunk) < 1000:
            break
        offset += 1000
    readings.sort(key=lambda r: int(r.get("origin", 0)))
    deg_h = 0.0
    prev_ns: int | None = None
    for r in readings:
        origin_ns = int(r["origin"])
        temp = float(r["value"])
        if prev_ns is not None:
            dt_h = (origin_ns - prev_ns) / 3_600_000_000_000.0
            if 0 < dt_h <= MAX_GAP_HOURS and temp > 0:
                deg_h += temp * dt_h
        prev_ns = origin_ns
    return round(deg_h, 2)


def snapshot_sensors(core_data_url: str, start_ns: int | None, now_ns: int) -> dict[str, dict]:
    devices, labels = load_devices()
    snap: dict[str, dict] = {}
    for dev in devices:
        url = f"{core_data_url}/api/v3/reading/device/name/{urllib.parse.quote(dev)}?limit=12"
        try:
            readings = get_json(url).get("readings") or []
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            readings = []
        latest: dict[str, object] = {}
        latest_ns: int | None = None
        for r in readings:
            name = r.get("resourceName")
            o = int(r.get("origin", 0))
            if latest_ns is None or o > latest_ns:
                latest_ns = o
            if name and name not in latest:
                latest[name] = round(float(r["value"]), 2) if name == "temperature" else int(float(r["value"]))
        age_sec = round((now_ns - latest_ns) / 1_000_000_000) if latest_ns else None
        deg_h = (
            calc_degree_hours(core_data_url, dev, start_ns, now_ns + 5_000_000_000)
            if start_ns is not None
            else 0.0
        )
        snap[dev] = {
            "label": labels.get(dev, dev),
            "temperature_c": latest.get("temperature"),
            "humidity_pct": latest.get("humidity"),
            "rssi_dbm": latest.get("rssi"),
            "age_sec": age_sec,
            "deg_h": deg_h,
        }
    return snap


def load_batch() -> dict | None:
    if not BATCH_FILE.exists():
        return None
    try:
        return json.loads(BATCH_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def record_event(
    action: str,
    env: str,
    items_raw: str,
    note: str,
    since: str | None,
    no_reset: bool,
    core_data_url: str,
    kuiper_url: str,
    notifications_url: str,
) -> None:
    if since:
        dt = datetime.fromisoformat(since)
        if dt.tzinfo is None:
            dt = dt.astimezone()
    else:
        dt = datetime.now().astimezone()

    origin_ns = int(dt.timestamp() * 1_000_000_000)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    batch = load_batch()

    if action == "start" and not no_reset:
        batch = {
            "started_at": dt.isoformat(timespec="seconds"),
            "started_origin_ns": origin_ns,
            "note": f"{items_raw}" + (f" ({note})" if note else ""),
            "updated_at_ms": int(time.time() * 1000),
        }
        BATCH_FILE.write_text(json.dumps(batch, ensure_ascii=False, indent=2) + "\n")
        for rule_id in ("nukadoko-metrics", "nukadoko-ready-soft", "nukadoko-ready-hard"):
            try:
                out = post_json(f"{kuiper_url}/rules/{rule_id}/restart")
                print(f"eKuiper ルール初期化 {rule_id}: {out.strip()}")
            except urllib.error.URLError as err:
                print(f"警告: eKuiper ルール初期化失敗 ({rule_id}): {err}", file=sys.stderr)

    batch_start_ns = int(batch["started_origin_ns"]) if batch and "started_origin_ns" in batch else None
    elapsed_h = (
        round((origin_ns - batch_start_ns) / 3_600_000_000_000.0, 2)
        if batch_start_ns is not None
        else 0.0
    )
    sensors = snapshot_sensors(core_data_url, None if (action == "start" and not no_reset) else batch_start_ns, origin_ns)

    items = [x.strip() for x in items_raw.split(",") if x.strip()] if items_raw else []
    entry = {
        "iso_time": dt.isoformat(timespec="seconds"),
        "origin_ns": origin_ns,
        "action": action,
        "env": env,
        "env_label": ENV_NAMES.get(env, env),
        "items": items,
        "note": note,
        "elapsed_hours": elapsed_h,
        "sensors": sensors,
    }
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    action_ja = {"start": "漬け始め", "out": "取り出し", "stir": "かき混ぜ", "note": "メモ"}[action]
    sensor_summary = " / ".join(
        f"{s['label']}: {s['temperature_c']}℃・積算{s['deg_h']}℃・h"
        for s in sensors.values()
    )
    parts = [f"{action_ja}[{ENV_NAMES.get(env, env)}]"]
    if items:
        parts.append("・".join(items))
    if note:
        parts.append(f"({note})")
    parts.append(f"[経過 {elapsed_h}h | {sensor_summary}]")
    content = " ".join(parts)

    notification = [
        {
            "apiVersion": "v3",
            "notification": {
                "category": "nukadoko",
                "sender": "experiment-log",
                "severity": "NORMAL",
                "contentType": "text/plain",
                "labels": ["experiment-log", f"action:{action}", f"env:{env}"],
                "content": content,
            },
        }
    ]
    try:
        post_json(f"{notifications_url}/api/v3/notification", notification)
    except urllib.error.URLError as err:
        print(f"警告: support-notifications への送信失敗(ローカル記録は保存済み): {err}", file=sys.stderr)

    print(f"\n記録完了: {entry['iso_time']}")
    print(f"  内容: {content}")
    for dev, s in sensors.items():
        age = s["age_sec"]
        warn = "  <-- 要確認: 3分以上受信がありません(電池・電波距離を確認)" if (age is None or age > 180) else ""
        print(
            f"  センサー {s['label']} ({dev}): {s['temperature_c']}℃ / 湿度 {s['humidity_pct']}% / "
            f"RSSI {s['rssi_dbm']} dBm / 最終受信 {age}秒前 / 積算 {s['deg_h']} ℃・h{warn}"
        )


def read_entries() -> list[dict]:
    if not LOG_FILE.exists():
        return []
    entries = []
    for line in LOG_FILE.read_text(encoding="utf-8").splitlines():
        if line.strip():
            entries.append(json.loads(line))
    return entries


def cmd_list() -> None:
    entries = read_entries()
    if not entries:
        print("まだ実験ログはありません。")
        return
    for i, e in enumerate(entries, 1):
        items_str = "・".join(e.get("items") or [])
        sensor_str = ", ".join(
            f"{s['label']}={s['temperature_c']}℃/{s['deg_h']}℃・h"
            for s in (e.get("sensors") or {}).values()
        )
        print(
            f"{i:2d}. {e['iso_time']} [{e['action']}/{e.get('env_label', e['env'])}] "
            f"(経過 {e.get('elapsed_hours', 0)}h) {items_str} {e.get('note', '')} | {sensor_str}"
        )


def cmd_csv() -> None:
    entries = read_entries()
    devices, labels = load_devices()
    fieldnames = ["iso_time", "action", "env", "env_label", "elapsed_hours", "items", "note"]
    for dev in devices:
        fieldnames.extend([f"{dev}_temp_c", f"{dev}_deg_h", f"{dev}_rssi_dbm"])
    writer = csv.DictWriter(sys.stdout, fieldnames=fieldnames)
    writer.writeheader()
    for e in entries:
        row: dict[str, object] = {
            "iso_time": e.get("iso_time", ""),
            "action": e.get("action", ""),
            "env": e.get("env", ""),
            "env_label": e.get("env_label", ""),
            "elapsed_hours": e.get("elapsed_hours", ""),
            "items": "・".join(e.get("items") or []),
            "note": e.get("note", ""),
        }
        sensors = e.get("sensors") or {}
        for dev in devices:
            s = sensors.get(dev) or {}
            row[f"{dev}_temp_c"] = s.get("temperature_c", "")
            row[f"{dev}_deg_h"] = s.get("deg_h", "")
            row[f"{dev}_rssi_dbm"] = s.get("rssi_dbm", "")
        writer.writerow(row)


def main() -> None:
    parser = argparse.ArgumentParser(description="糠床実験の作業記録スクリプト")
    parser.add_argument("--core-data-url", default="http://localhost:59880")
    parser.add_argument("--kuiper-url", default="http://localhost:59720")
    parser.add_argument("--notifications-url", default="http://localhost:59860")

    sub = parser.add_subparsers(dest="cmd", required=True)

    p_start = sub.add_parser("start", help="漬け始めを記録する(既定で積算温度もリセット)")
    p_start.add_argument("items", help="漬けた野菜(カンマ区切り。例: きゅうり×2,ダイコン,にんじん,ししとう,ミョウガ)")
    p_start.add_argument("--env", choices=["both", "warm", "cold"], default="both")
    p_start.add_argument("--note", default="", help="補足メモ")
    p_start.add_argument("--since", help="開始時刻(ISO8601。省略時は現在時刻)")
    p_start.add_argument("--no-reset", action="store_true", help="eKuiper の積算温度をリセットせず追加投入だけ記録する")

    p_out = sub.add_parser("out", help="野菜の取り出しを記録する(積算温度は継続)")
    p_out.add_argument("env", choices=["warm", "cold", "both"], help="取り出した環境")
    p_out.add_argument("items", help="取り出した野菜(カンマ区切り)")
    p_out.add_argument("--note", default="", help="見た目・漬かり具合などのメモ")
    p_out.add_argument("--since", help="時刻(ISO8601。省略時は現在時刻)")

    p_note = sub.add_parser("note", help="味見・かき混ぜ・観察メモを記録する")
    p_note.add_argument("env", choices=["warm", "cold", "both"], help="対象の環境")
    p_note.add_argument("note", help="メモ内容")
    p_note.add_argument("--since", help="時刻(ISO8601。省略時は現在時刻)")

    sub.add_parser("list", help="記録した実験ログを一覧表示する")
    sub.add_parser("csv", help="記録した実験ログを CSV で標準出力へ出す")

    args = parser.parse_args()
    if args.cmd == "list":
        cmd_list()
    elif args.cmd == "csv":
        cmd_csv()
    elif args.cmd == "start":
        record_event(
            "start",
            args.env,
            args.items,
            args.note,
            args.since,
            args.no_reset,
            args.core_data_url,
            args.kuiper_url,
            args.notifications_url,
        )
    elif args.cmd == "out":
        record_event(
            "out",
            args.env,
            args.items,
            args.note,
            args.since,
            True,
            args.core_data_url,
            args.kuiper_url,
            args.notifications_url,
        )
    elif args.cmd == "note":
        record_event(
            "note",
            args.env,
            "",
            args.note,
            args.since,
            True,
            args.core_data_url,
            args.kuiper_url,
            args.notifications_url,
        )


if __name__ == "__main__":
    main()
