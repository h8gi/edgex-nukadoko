#!/usr/bin/env python3
"""EdgeX(core-data / support-notifications)の記録を LAN 内ブラウザで閲覧・CSV 出力する読み取り専用サーバー。

使い方:
    python3 web/viewer.py                          # http://0.0.0.0:8080 で待ち受け
    python3 web/viewer.py --port 8080
    python3 web/viewer.py --export-csv out.csv     # Web サーバーを起動せず CSV を書き出す

セキュリティ方針:
    - GET のみ受け付ける(書き込み・設定変更 API は一切公開しない)。
    - EdgeX の API(127.0.0.1 限定)へはラズパイ内部から読み取りリクエストだけを送る。
    - 外部 CDN や外部通信を一切使わず、HTML / SVG 描画を単一ファイルで完結させる。
"""

import argparse
import csv
import io
import json
import socket
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEVICES_TOML = ROOT / "ble" / "devices.toml"
BATCH_FILE = ROOT / "state" / "batch.json"

MAX_GAP_HOURS = 2.0
PAGE_LIMIT = 1000


def load_device_config() -> tuple[list[str], dict[str, str]]:
    if not DEVICES_TOML.exists():
        return [], {}
    data = tomllib.loads(DEVICES_TOML.read_text())
    devices = list(data.get("devices", {}).values())
    labels = dict(data.get("labels", {}))
    for dev in devices:
        labels.setdefault(dev, dev)
    return devices, labels


def load_batch() -> dict | None:
    if not BATCH_FILE.exists():
        return None
    try:
        return json.loads(BATCH_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode())


def fetch_latest_by_device(core_data_url: str, device: str) -> dict:
    url = f"{core_data_url}/api/v3/reading/device/name/{urllib.parse.quote(device)}?limit=20"
    try:
        readings = get_json(url).get("readings") or []
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        readings = []

    latest: dict[str, object] = {}
    latest_origin_ns: int | None = None
    for r in readings:
        name = r.get("resourceName")
        origin = int(r.get("origin", 0))
        if latest_origin_ns is None or origin > latest_origin_ns:
            latest_origin_ns = origin
        if name and name not in latest:
            try:
                latest[name] = float(r["value"]) if name == "temperature" else int(float(r["value"]))
            except (KeyError, ValueError):
                pass
    return {
        "temperature": latest.get("temperature"),
        "humidity": latest.get("humidity"),
        "battery": latest.get("battery"),
        "rssi": latest.get("rssi"),
        "origin_ns": latest_origin_ns,
    }


def fetch_readings_range(
    core_data_url: str,
    device: str,
    start_ns: int,
    end_ns: int,
    resource: str | None = None,
) -> list[dict]:
    dev_q = urllib.parse.quote(device)
    if resource:
        res_q = urllib.parse.quote(resource)
        base = f"{core_data_url}/api/v3/reading/device/name/{dev_q}/resourceName/{res_q}/start/{start_ns}/end/{end_ns}"
    else:
        base = f"{core_data_url}/api/v3/reading/device/name/{dev_q}/start/{start_ns}/end/{end_ns}"

    all_readings: list[dict] = []
    offset = 0
    while True:
        url = f"{base}?offset={offset}&limit={PAGE_LIMIT}"
        try:
            chunk = get_json(url).get("readings") or []
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            break
        all_readings.extend(chunk)
        if len(chunk) < PAGE_LIMIT:
            break
        offset += PAGE_LIMIT
        if offset >= 50000:
            break

    all_readings.sort(key=lambda r: int(r.get("origin", 0)))
    return all_readings


def build_temperature_series(readings: list[dict]) -> list[dict]:
    """温度の読み取り列(昇順)から、時刻と積算温度(℃・h)の系列を作る。"""
    series: list[dict] = []
    cum_deg_h = 0.0
    prev_ns: int | None = None
    for r in readings:
        try:
            origin_ns = int(r["origin"])
            temp = round(float(r["value"]), 2)
        except (KeyError, ValueError):
            continue
        if prev_ns is not None:
            dt_h = (origin_ns - prev_ns) / 3_600_000_000_000.0
            if 0 < dt_h <= MAX_GAP_HOURS and temp > 0:
                cum_deg_h += temp * dt_h
        prev_ns = origin_ns
        series.append(
            {
                "ms": origin_ns // 1_000_000,
                "origin_ns": origin_ns,
                "temp": temp,
                "deg_h": round(cum_deg_h, 2),
            }
        )
    return series


def fetch_notifications(notifications_url: str, labels: dict[str, str], limit: int = 200) -> list[dict]:
    url = f"{notifications_url}/api/v3/notification/category/nukadoko?limit={limit}"
    try:
        items = get_json(url).get("notifications") or []
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        items = []

    items.sort(key=lambda n: int(n.get("created", 0)), reverse=True)
    result = []
    for n in items:
        created_ms = int(n.get("created", 0))
        dt = datetime.fromtimestamp(created_ms / 1000).astimezone()
        content = str(n.get("content", ""))
        display_content = content
        for dev, label in labels.items():
            display_content = display_content.replace(f"[{dev}]", f"[{label}]")
        n_labels = n.get("labels") or []
        device = next((x for x in n_labels if x in labels), "")
        result.append(
            {
                "id": n.get("id", ""),
                "created_ms": created_ms,
                "iso_time": dt.isoformat(timespec="seconds"),
                "time_str": dt.strftime("%m/%d %H:%M:%S"),
                "severity": n.get("severity", "NORMAL"),
                "sender": n.get("sender", ""),
                "device": device,
                "label": labels.get(device, ""),
                "tags": [x for x in n_labels if x != device],
                "content": display_content,
            }
        )
    return result


def resolve_time_window(query: dict[str, list[str]], batch: dict | None) -> tuple[int, int, str]:
    now_ns = int(time.time() * 1_000_000_000) + 5_000_000_000
    mode = (query.get("range") or ["batch"])[0]
    since_arg = (query.get("since") or [""])[0]

    if since_arg:
        dt = datetime.fromisoformat(since_arg)
        if dt.tzinfo is None:
            dt = dt.astimezone()
        return int(dt.timestamp() * 1_000_000_000), now_ns, "custom"

    if mode == "batch" and batch and "started_origin_ns" in batch:
        return int(batch["started_origin_ns"]), now_ns, "batch"

    hours_map = {"6h": 6.0, "24h": 24.0, "72h": 72.0, "all": 168.0}
    hours = hours_map.get(mode, 24.0)
    effective_mode = mode if mode in hours_map else "24h"
    start_ns = int((time.time() - hours * 3600) * 1_000_000_000)
    return max(start_ns, 0), now_ns, effective_mode


def build_status_payload(core_data_url: str, notifications_url: str, query: dict[str, list[str]]) -> dict:
    devices, labels = load_device_config()
    batch = load_batch()
    start_ns, end_ns, active_range = resolve_time_window(query, batch)
    now_ms = int(time.time() * 1000)

    device_entries = []
    for idx, dev in enumerate(devices):
        latest = fetch_latest_by_device(core_data_url, dev)
        temp_readings = fetch_readings_range(core_data_url, dev, start_ns, end_ns, resource="temperature")
        series = build_temperature_series(temp_readings)

        temps = [p["temp"] for p in series]
        cum_deg_h = series[-1]["deg_h"] if series else 0.0
        cur_temp = latest["temperature"]
        last_ms = (latest["origin_ns"] // 1_000_000) if latest["origin_ns"] else None
        age_sec = round((now_ms - last_ms) / 1000) if last_ms else None

        rem_soft_h = (
            round(max(0.0, 150.0 - cum_deg_h) / cur_temp, 1)
            if isinstance(cur_temp, (int, float)) and cur_temp > 0
            else None
        )
        rem_hard_h = (
            round(max(0.0, 250.0 - cum_deg_h) / cur_temp, 1)
            if isinstance(cur_temp, (int, float)) and cur_temp > 0
            else None
        )

        # ブラウザ描画が重くならないよう、1系列あたり最大 1500 点に間引く
        step = max(1, len(series) // 1500)
        compact_series = [
            {"ms": p["ms"], "temp": p["temp"], "deg_h": p["deg_h"]}
            for i, p in enumerate(series)
            if i % step == 0 or i == len(series) - 1
        ]

        device_entries.append(
            {
                "device": dev,
                "label": labels.get(dev, dev),
                "color_index": idx,
                "latest": {
                    "temperature": cur_temp,
                    "humidity": latest["humidity"],
                    "battery": latest["battery"],
                    "rssi": latest["rssi"],
                    "last_ms": last_ms,
                    "age_sec": age_sec,
                    "last_str": (
                        datetime.fromtimestamp(last_ms / 1000).astimezone().strftime("%H:%M:%S")
                        if last_ms
                        else None
                    ),
                },
                "stats": {
                    "count": len(series),
                    "avg_temp": round(sum(temps) / len(temps), 2) if temps else None,
                    "min_temp": min(temps) if temps else None,
                    "max_temp": max(temps) if temps else None,
                    "deg_h": cum_deg_h,
                    "remaining_soft_h": rem_soft_h,
                    "remaining_hard_h": rem_hard_h,
                },
                "series": compact_series,
            }
        )

    notifications = fetch_notifications(notifications_url, labels)
    start_dt = datetime.fromtimestamp(start_ns / 1_000_000_000).astimezone()
    elapsed_h = round(max(0.0, (now_ms - start_ns / 1_000_000) / 3_600_000), 2)

    return {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "active_range": active_range,
        "window_start": start_dt.isoformat(timespec="seconds"),
        "window_start_str": start_dt.strftime("%Y-%m-%d %H:%M"),
        "elapsed_hours": elapsed_h,
        "batch": batch,
        "devices": device_entries,
        "notifications": notifications,
    }


def generate_readings_csv(core_data_url: str, query: dict[str, list[str]]) -> str:
    """device-rest で分割された 4 項目(温度・湿度・電池・RSSI)を 1 測定 1 行に束ねて CSV 化する。"""
    devices, labels = load_device_config()
    batch = load_batch()
    start_ns, end_ns, _ = resolve_time_window(query, batch)

    rows: list[tuple[int, dict]] = []
    for dev in devices:
        raw = fetch_readings_range(core_data_url, dev, start_ns, end_ns, resource=None)
        buckets: list[dict] = []
        for r in raw:
            origin_ns = int(r.get("origin", 0))
            name = r.get("resourceName")
            if not name:
                continue
            try:
                val: float | int = float(r["value"]) if name == "temperature" else int(float(r["value"]))
            except (KeyError, ValueError):
                continue
            # bridge.py が連続 POST した 2 秒以内の読み取りを同じ行にまとめる
            if buckets and (origin_ns - buckets[-1]["origin_ns"]) <= 2_000_000_000 and name not in buckets[-1]:
                buckets[-1][name] = val
            else:
                buckets.append({"origin_ns": origin_ns, name: val})

        cum_deg_h = 0.0
        prev_temp_ns: int | None = None
        for b in buckets:
            origin_ns = b["origin_ns"]
            temp = b.get("temperature")
            if isinstance(temp, (int, float)):
                if prev_temp_ns is not None:
                    dt_h = (origin_ns - prev_temp_ns) / 3_600_000_000_000.0
                    if 0 < dt_h <= MAX_GAP_HOURS and temp > 0:
                        cum_deg_h += temp * dt_h
                prev_temp_ns = origin_ns

            dt = datetime.fromtimestamp(origin_ns / 1_000_000_000).astimezone()
            rows.append(
                (
                    origin_ns,
                    {
                        "iso_time": dt.isoformat(timespec="seconds"),
                        "epoch_sec": round(origin_ns / 1_000_000_000, 3),
                        "device": dev,
                        "label": labels.get(dev, dev),
                        "temperature_c": f"{temp:.2f}" if isinstance(temp, (int, float)) else "",
                        "humidity_pct": b.get("humidity", ""),
                        "battery_pct": b.get("battery", ""),
                        "rssi_dbm": b.get("rssi", ""),
                        "cum_degree_hours": f"{cum_deg_h:.3f}" if prev_temp_ns is not None else "",
                    },
                )
            )

    rows.sort(key=lambda item: item[0])
    buf = io.StringIO()
    fieldnames = [
        "iso_time",
        "epoch_sec",
        "device",
        "label",
        "temperature_c",
        "humidity_pct",
        "battery_pct",
        "rssi_dbm",
        "cum_degree_hours",
    ]
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    for _, row in rows:
        writer.writerow(row)
    return buf.getvalue()


def generate_notifications_csv(notifications_url: str) -> str:
    _, labels = load_device_config()
    items = fetch_notifications(notifications_url, labels, limit=1000)
    items.reverse()
    buf = io.StringIO()
    fieldnames = ["iso_time", "severity", "sender", "device", "label", "tags", "content"]
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    for item in items:
        writer.writerow(
            {
                "iso_time": item["iso_time"],
                "severity": item["severity"],
                "sender": item["sender"],
                "device": item["device"],
                "label": item["label"],
                "tags": ";".join(item["tags"]),
                "content": item["content"],
            }
        )
    return buf.getvalue()


INDEX_HTML = r"""<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>糠床モニタリング — EdgeX Foundry</title>
<style>
  :root {
    --bg: #f8fafc;
    --card: #ffffff;
    --border: #e2e8f0;
    --text: #0f172a;
    --muted: #64748b;
    --warm: #d97706;
    --warm-bg: #fffbeb;
    --cold: #2563eb;
    --cold-bg: #eff6ff;
    --ok: #16a34a;
    --warn: #dc2626;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Hiragino Sans", "Noto Sans JP", sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.5;
  }
  .wrap { max-width: 1120px; margin: 0 auto; padding: 20px 16px 48px; }
  header {
    display: flex; flex-wrap: wrap; gap: 12px;
    align-items: center; justify-content: space-between;
    margin-bottom: 16px;
  }
  h1 { font-size: 1.35rem; margin: 0; }
  .sub { color: var(--muted); font-size: 0.88rem; }
  .toolbar { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  button, a.btn {
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--text);
    padding: 6px 11px;
    border-radius: 6px;
    font-size: 0.84rem;
    cursor: pointer;
    text-decoration: none;
  }
  button.active {
    background: #0f172a;
    color: #fff;
    border-color: #0f172a;
  }
  button:hover:not(.active), a.btn:hover { background: #f1f5f9; }
  .banner {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 14px;
    margin-bottom: 16px;
    font-size: 0.9rem;
    display: flex; flex-wrap: wrap; gap: 12px; justify-content: space-between;
  }
  .cards {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
    gap: 14px;
    margin-bottom: 18px;
  }
  .card {
    background: var(--card);
    border: 1px solid var(--border);
    border-top: 4px solid var(--muted);
    border-radius: 10px;
    padding: 16px;
  }
  .card.c0 { border-top-color: var(--warm); }
  .card.c1 { border-top-color: var(--cold); }
  .card-head { display: flex; justify-content: space-between; align-items: baseline; }
  .card-title { font-weight: 700; font-size: 1.05rem; }
  .age { font-size: 0.8rem; color: var(--muted); }
  .age.stale { color: var(--warn); font-weight: 600; }
  .big-row { display: flex; align-items: baseline; gap: 18px; margin: 10px 0 8px; }
  .big-temp { font-size: 2.2rem; font-weight: 700; letter-spacing: -0.02em; }
  .big-degh { font-size: 1.25rem; font-weight: 600; color: #334155; }
  .meta-grid {
    display: grid; grid-template-columns: repeat(2, 1fr);
    gap: 6px 12px; font-size: 0.84rem; color: #334155;
    margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--border);
  }
  .prog-wrap { margin-top: 10px; }
  .prog-label { display: flex; justify-content: space-between; font-size: 0.8rem; color: var(--muted); }
  .prog-bar {
    height: 8px; background: #e2e8f0; border-radius: 4px; overflow: hidden; margin-top: 3px;
  }
  .prog-fill { height: 100%; border-radius: 4px; transition: width 0.3s; }
  .c0 .prog-fill { background: var(--warm); }
  .c1 .prog-fill { background: var(--cold); }
  .panel {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 16px;
    margin-bottom: 18px;
  }
  .panel h2 { font-size: 1rem; margin: 0 0 10px; display: flex; justify-content: space-between; align-items: center; }
  .legend { display: flex; gap: 14px; font-size: 0.82rem; font-weight: 400; color: var(--muted); }
  .dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 4px; vertical-align: middle; }
  svg.chart { width: 100%; height: 240px; display: block; }
  table { width: 100%; border-collapse: collapse; font-size: 0.88rem; }
  th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border); vertical-align: top; }
  th { color: var(--muted); font-weight: 600; font-size: 0.8rem; }
  .badge {
    display: inline-block; padding: 1px 7px; border-radius: 999px;
    font-size: 0.74rem; font-weight: 600;
  }
  .sev-CRITICAL { background: #fee2e2; color: #b91c1c; }
  .sev-NORMAL { background: #fef3c7; color: #92400e; }
  .sev-MINOR { background: #e2e8f0; color: #334155; }
  .empty { color: var(--muted); font-size: 0.88rem; padding: 14px 0; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>糠床モニタリング（2環境比較）</h1>
      <div class="sub" id="subtitle">読み込み中...</div>
    </div>
    <div class="toolbar">
      <button data-range="batch" class="active">漬け始めから</button>
      <button data-range="6h">6時間</button>
      <button data-range="24h">24時間</button>
      <button data-range="72h">72時間</button>
      <button data-range="all">全期間</button>
      <button id="refreshBtn">更新</button>
      <a class="btn" id="csvReadings" href="/export/readings.csv?range=batch">温度CSV</a>
      <a class="btn" id="csvNotifs" href="/export/notifications.csv">通知CSV</a>
    </div>
  </header>

  <div class="banner" id="banner"></div>
  <div class="cards" id="cards"></div>

  <div class="panel">
    <h2>
      <span>温度推移 (℃)</span>
      <span class="legend" id="tempLegend"></span>
    </h2>
    <svg class="chart" id="tempChart" viewBox="0 0 920 240"></svg>
  </div>

  <div class="panel">
    <h2>
      <span>積算温度の推移 (℃・h) — 150: やわらかい野菜 / 250: 硬い野菜</span>
      <span class="legend" id="degLegend"></span>
    </h2>
    <svg class="chart" id="degChart" viewBox="0 0 920 240"></svg>
  </div>

  <div class="panel">
    <h2>
      <span>EdgeX 通知履歴 (eKuiper → support-notifications)</span>
      <span class="sub" id="notifCount"></span>
    </h2>
    <div id="notifArea"></div>
  </div>
</div>

<script>
const COLORS = ["#d97706", "#2563eb", "#16a34a", "#9333ea"];
let currentRange = "batch";

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]));
}

function fmtAge(sec) {
  if (sec == null) return "未受信";
  if (sec < 60) return `${sec}秒前`;
  if (sec < 3600) return `${Math.floor(sec / 60)}分前`;
  return `${(sec / 3600).toFixed(1)}時間前`;
}

function fmtTime(ms, spanMs) {
  const d = new Date(ms);
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  if (spanMs > 30 * 3600 * 1000) {
    return `${d.getMonth() + 1}/${d.getDate()} ${hh}:${mm}`;
  }
  return `${hh}:${mm}`;
}

function renderLegend(el, devices) {
  el.innerHTML = devices.map((d, i) =>
    `<span><span class="dot" style="background:${COLORS[i % COLORS.length]}"></span>${esc(d.label)}</span>`
  ).join("");
}

function renderChart(svgId, devices, field, unit, refLines) {
  const svg = document.getElementById(svgId);
  const W = 920, H = 240, padL = 52, padR = 20, padT = 16, padB = 30;
  const plotW = W - padL - padR, plotH = H - padT - padB;

  const allPts = [];
  devices.forEach(d => d.series.forEach(p => allPts.push(p)));
  if (allPts.length === 0) {
    svg.innerHTML = `<text x="${W/2}" y="${H/2}" text-anchor="middle" fill="#64748b" font-size="14">この期間のデータはまだありません</text>`;
    return;
  }

  let minT = Math.min(...allPts.map(p => p.ms));
  let maxT = Math.max(...allPts.map(p => p.ms));
  if (maxT <= minT) { minT -= 60000; maxT += 60000; }

  const vals = allPts.map(p => p[field]);
  refLines.forEach(r => { if (r.alwaysShow) vals.push(r.value); });
  let minV = Math.min(...vals);
  let maxV = Math.max(...vals);
  if (field === "deg_h") minV = 0;
  const padV = Math.max((maxV - minV) * 0.12, field === "temp" ? 2 : 15);
  if (field !== "deg_h") minV = Math.floor(minV - padV);
  maxV = Math.ceil(maxV + padV);
  if (maxV <= minV) maxV = minV + 10;

  const xOf = ms => padL + ((ms - minT) / (maxT - minT)) * plotW;
  const yOf = v => padT + (1 - (v - minV) / (maxV - minV)) * plotH;

  let out = "";
  const yTicks = 4;
  for (let i = 0; i <= yTicks; i++) {
    const v = minV + ((maxV - minV) * i) / yTicks;
    const y = yOf(v).toFixed(1);
    out += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#e2e8f0" stroke-width="1"/>`;
    out += `<text x="${padL - 8}" y="${Number(y) + 4}" text-anchor="end" fill="#64748b" font-size="11">${v.toFixed(field === "temp" ? 0 : 0)}${unit}</text>`;
  }

  refLines.forEach(r => {
    if (r.value >= minV && r.value <= maxV) {
      const y = yOf(r.value).toFixed(1);
      out += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="${r.color}" stroke-width="1.2" stroke-dasharray="5,4"/>`;
      out += `<text x="${W - padR - 4}" y="${Number(y) - 4}" text-anchor="end" fill="${r.color}" font-size="11">${esc(r.label)}</text>`;
    }
  });

  const xTicks = 5;
  const spanMs = maxT - minT;
  for (let i = 0; i <= xTicks; i++) {
    const ms = minT + (spanMs * i) / xTicks;
    const x = xOf(ms).toFixed(1);
    out += `<text x="${x}" y="${H - 8}" text-anchor="middle" fill="#64748b" font-size="11">${fmtTime(ms, spanMs)}</text>`;
  }

  devices.forEach((d, idx) => {
    const color = COLORS[idx % COLORS.length];
    if (d.series.length === 1) {
      const p = d.series[0];
      out += `<circle cx="${xOf(p.ms).toFixed(1)}" cy="${yOf(p[field]).toFixed(1)}" r="4" fill="${color}"/>`;
    } else if (d.series.length > 1) {
      const pts = d.series.map(p => `${xOf(p.ms).toFixed(1)},${yOf(p[field]).toFixed(1)}`).join(" ");
      out += `<polyline fill="none" stroke="${color}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round" points="${pts}"/>`;
      const last = d.series[d.series.length - 1];
      out += `<circle cx="${xOf(last.ms).toFixed(1)}" cy="${yOf(last[field]).toFixed(1)}" r="3.8" fill="${color}"/>`;
    }
  });

  svg.innerHTML = out;
}

function renderCards(devices) {
  const el = document.getElementById("cards");
  el.innerHTML = devices.map((d, idx) => {
    const lat = d.latest;
    const st = d.stats;
    const stale = lat.age_sec == null || lat.age_sec > 300;
    const tempStr = lat.temperature != null ? `${lat.temperature.toFixed(1)} ℃` : "—";
    const degStr = `${st.deg_h.toFixed(1)} ℃・h`;
    const pct250 = Math.min(100, (st.deg_h / 250) * 100).toFixed(1);
    const softRem = st.deg_h >= 150 ? "到達済み" : (st.remaining_soft_h != null ? `残り約 ${st.remaining_soft_h}h` : "—");
    const hardRem = st.deg_h >= 250 ? "到達済み" : (st.remaining_hard_h != null ? `残り約 ${st.remaining_hard_h}h` : "—");
    const rangeTemp = st.avg_temp != null ? `平均 ${st.avg_temp.toFixed(1)}℃ (${st.min_temp.toFixed(1)}〜${st.max_temp.toFixed(1)}℃)` : "記録なし";
    return `
      <div class="card c${idx}">
        <div class="card-head">
          <div class="card-title">${esc(d.label)}</div>
          <div class="age ${stale ? "stale" : ""}">最終受信: ${fmtAge(lat.age_sec)}${lat.rssi != null ? ` (RSSI ${lat.rssi} dBm)` : ""}</div>
        </div>
        <div class="big-row">
          <div class="big-temp">${tempStr}</div>
          <div class="big-degh">積算 ${degStr}</div>
        </div>
        <div class="sub">${esc(rangeTemp)} / 測定 ${st.count} 回</div>
        <div class="prog-wrap">
          <div class="prog-label">
            <span>150 ℃・h (やわらかめ): <b>${softRem}</b></span>
            <span>250 ℃・h (硬め): <b>${hardRem}</b></span>
          </div>
          <div class="prog-bar"><div class="prog-fill" style="width:${pct250}%"></div></div>
        </div>
        <div class="meta-grid">
          <div>湿度: <b>${lat.humidity != null ? lat.humidity + " %" : "—"}</b></div>
          <div>電池: <b>${lat.battery != null ? lat.battery + " %" : "—"}</b></div>
          <div>Device: <code>${esc(d.device)}</code></div>
          <div>時刻: ${esc(lat.last_str ?? "—")}</div>
        </div>
      </div>
    `;
  }).join("");
}

function renderNotifications(items) {
  document.getElementById("notifCount").textContent = `${items.length} 件`;
  const area = document.getElementById("notifArea");
  if (items.length === 0) {
    area.innerHTML = `<div class="empty">まだ通知はありません（積算温度の到達・26℃超過・6時間サマリー・漬け始めで記録されます）</div>`;
    return;
  }
  area.innerHTML = `
    <table>
      <thead><tr><th style="width:130px">日時</th><th style="width:90px">重要度</th><th>内容</th></tr></thead>
      <tbody>
        ${items.map(n => `
          <tr>
            <td>${esc(n.time_str)}</td>
            <td><span class="badge sev-${esc(n.severity)}">${esc(n.severity)}</span></td>
            <td>${esc(n.content)}</td>
          </tr>
        `).join("")}
      </tbody>
    </table>
  `;
}

async function load() {
  try {
    document.getElementById("csvReadings").href = `/export/readings.csv?range=${encodeURIComponent(currentRange)}`;
    const res = await fetch(`/api/status?range=${encodeURIComponent(currentRange)}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();

    document.getElementById("subtitle").textContent =
      `集計開始: ${data.window_start_str}（経過 ${data.elapsed_hours} 時間） / 最終更新: ${new Date().toLocaleTimeString()}`;

    const b = data.batch;
    document.getElementById("banner").innerHTML = b
      ? `<div><b>現在のバッチ:</b> ${esc(b.note)}（開始 ${esc(b.started_at)}）</div><div class="sub">リセット: ラズパイで <code>./edgex/start-batch.sh "メモ"</code></div>`
      : `<div><b>バッチ未設定:</b> 直近データを表示しています</div><div class="sub">漬け始めるときは <code>./edgex/start-batch.sh "きゅうり・なす"</code> を実行</div>`;

    renderCards(data.devices);
    renderLegend(document.getElementById("tempLegend"), data.devices);
    renderLegend(document.getElementById("degLegend"), data.devices);
    renderChart("tempChart", data.devices, "temp", "℃", [
      { value: 26, label: "26℃ 高温注意", color: "#dc2626", alwaysShow: false },
      { value: 20, label: "20℃ 適温目安", color: "#16a34a", alwaysShow: false }
    ]);
    renderChart("degChart", data.devices, "deg_h", "", [
      { value: 150, label: "150 ℃・h (やわらかい野菜)", color: "#64748b", alwaysShow: true },
      { value: 250, label: "250 ℃・h (硬い野菜)", color: "#475569", alwaysShow: true }
    ]);
    renderNotifications(data.notifications);
  } catch (err) {
    document.getElementById("subtitle").textContent = `読み込みエラー: ${err}`;
  }
}

document.querySelectorAll("button[data-range]").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("button[data-range]").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    currentRange = btn.dataset.range;
    load();
  });
});
document.getElementById("refreshBtn").addEventListener("click", load);

load();
setInterval(load, 60000);
</script>
</body>
</html>
"""


class ViewerHandler(BaseHTTPRequestHandler):
    core_data_url = "http://localhost:59880"
    notifications_url = "http://localhost:59860"

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)

        if parsed.path == "/":
            body = INDEX_HTML.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/api/status":
            payload = build_status_payload(self.core_data_url, self.notifications_url, query)
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/export/readings.csv":
            body = generate_readings_csv(self.core_data_url, query).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="nukadoko-readings.csv"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/export/notifications.csv":
            body = generate_notifications_csv(self.notifications_url).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="nukadoko-notifications.csv"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        self.send_error(HTTPStatus.NOT_FOUND)

    def log_message(self, fmt: str, *args: object) -> None:
        # アクセスログは簡潔に標準出力へ出す
        print(f"{datetime.now().strftime('%H:%M:%S')} {self.address_string()} {fmt % args}", flush=True)


class DualStackHTTPServer(ThreadingHTTPServer):
    address_family = socket.AF_INET6

    def server_bind(self) -> None:
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", default="::", help="待ち受けアドレス")
    parser.add_argument("--port", type=int, default=8080, help="待ち受けポート")
    parser.add_argument("--core-data-url", default="http://localhost:59880")
    parser.add_argument("--notifications-url", default="http://localhost:59860")
    parser.add_argument("--export-csv", type=Path, help="CSV をファイルに書き出して終了する")
    parser.add_argument("--range", default="all", help="--export-csv 時の期間(batch, 6h, 24h, 72h, all)")
    args = parser.parse_args()

    if args.export_csv:
        csv_text = generate_readings_csv(args.core_data_url, {"range": [args.range]})
        args.export_csv.write_text(csv_text, encoding="utf-8")
        print(f"書き出し完了: {args.export_csv} ({csv_text.count(chr(10)) - 1} 行)")
        return

    ViewerHandler.core_data_url = args.core_data_url
    ViewerHandler.notifications_url = args.notifications_url
    if args.bind == "::":
        try:
            server: ThreadingHTTPServer = DualStackHTTPServer(("::", args.port), ViewerHandler)
        except OSError:
            server = ThreadingHTTPServer(("0.0.0.0", args.port), ViewerHandler)
    else:
        server = ThreadingHTTPServer((args.bind, args.port), ViewerHandler)
    print(f"閲覧サーバー起動: http://{args.bind}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
