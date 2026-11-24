# /// script
# requires-python = ">=3.11"
# dependencies = ["bleak"]
# ///
"""SwitchBot 防水温湿度計の BLE アドバタイズを読み、EdgeX の device-rest に送る。

使い方:
    uv run ble/bridge.py                 # 30 秒ごとに送る
    uv run ble/bridge.py --interval 10
    uv run ble/bridge.py --dry-run       # 解読結果を表示するだけで送らない

温湿度計は約 2 秒ごとに電波を出すので、機器ごとに --interval 秒に 1 回だけ最新値を送る。
"""

import argparse
import asyncio
import time
import tomllib
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from bleak import BleakScanner
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

SWITCHBOT_COMPANY_ID = 0x0969
SWITCHBOT_SERVICE_UUID = "0000fd3d-0000-1000-8000-00805f9b34fb"
# サービスデータ先頭バイトの機種コード。'w' が防水温湿度計
MODEL_OUTDOOR_METER = ord("w")


@dataclass
class Reading:
    mac: str
    temperature: float
    humidity: int
    battery: int | None
    rssi: int


def decode(adv: AdvertisementData) -> Reading | None:
    """防水温湿度計のアドバタイズを解読する。別の機器なら None を返す。

    メーカーデータ(企業 ID の後ろ、12 バイト):
        0〜5   MAC アドレス
        6      測定値が変わるたびに 1 増える番号
        7      不明(実測では常に 0x02)
        8      下位 4 ビットが温度の小数第 1 位
        9      下位 7 ビットが温度の整数部、最上位ビットが 1 なら正
        10     下位 7 ビットが湿度
        11     不明
    サービスデータ(3 バイト):
        0      機種コード
        2      下位 7 ビットが電池残量

    温度と湿度の位置は実機 2 台の値の変化で確かめた(2026-11-24)。
    氷点下の符号と電池残量の位置は未確認。
    """
    mfr = adv.manufacturer_data.get(SWITCHBOT_COMPANY_ID)
    if mfr is None or len(mfr) < 11:
        return None
    svc = adv.service_data.get(SWITCHBOT_SERVICE_UUID)
    # サービスデータは届かない回もある。届いた回は機種を確かめる
    if svc is not None and (len(svc) < 3 or svc[0] != MODEL_OUTDOOR_METER):
        return None

    magnitude = (mfr[9] & 0x7F) + (mfr[8] & 0x0F) / 10
    positive = bool(mfr[9] & 0x80)
    return Reading(
        mac=mfr[0:6].hex(":").upper(),
        temperature=magnitude if positive else -magnitude,
        humidity=mfr[10] & 0x7F,
        battery=(svc[2] & 0x7F) if svc is not None else None,
        rssi=adv.rssi,
    )


def post(base_url: str, device: str, resource: str, value: object) -> None:
    request = urllib.request.Request(
        f"{base_url}/api/v3/resource/{device}/{resource}",
        data=str(value).encode(),
        headers={"Content-Type": "text/plain"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5):
        pass


def send(base_url: str, device: str, reading: Reading) -> None:
    post(base_url, device, "temperature", reading.temperature)
    post(base_url, device, "humidity", reading.humidity)
    if reading.battery is not None:
        post(base_url, device, "battery", reading.battery)
    post(base_url, device, "rssi", reading.rssi)


async def run(args: argparse.Namespace, devices: dict[str, str]) -> None:
    latest: dict[str, Reading] = {}
    battery: dict[str, int] = {}

    def on_advertisement(_: BLEDevice, adv: AdvertisementData) -> None:
        reading = decode(adv)
        if reading is None:
            return
        # 電池残量は届かない回があるので、最後に届いた値を引き継ぐ
        if reading.battery is None:
            reading.battery = battery.get(reading.mac)
        else:
            battery[reading.mac] = reading.battery
        latest[reading.mac] = reading

    async with BleakScanner(on_advertisement):
        while True:
            await asyncio.sleep(args.interval)
            readings = list(latest.values())
            latest.clear()
            now = datetime.now().strftime("%H:%M:%S")
            if not readings:
                print(f"{now} 受信なし", flush=True)
            for reading in readings:
                device = devices.get(reading.mac)
                line = (
                    f"{now} {reading.mac} {reading.temperature:.1f}℃ "
                    f"{reading.humidity}% 電池 {reading.battery}% rssi {reading.rssi}"
                )
                if device is None:
                    print(f"{line} -> devices.toml に未登録", flush=True)
                elif args.dry_run:
                    print(f"{line} -> {device} (送信なし)", flush=True)
                else:
                    try:
                        await asyncio.to_thread(send, args.url, device, reading)
                        print(f"{line} -> {device}", flush=True)
                    except (urllib.error.URLError, TimeoutError) as error:
                        print(f"{line} -> 送信失敗: {error}", flush=True)
            if args.once and readings:
                return


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--interval", type=float, default=30, help="送信間隔(秒)")
    parser.add_argument("--url", default="http://localhost:59986", help="device-rest")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--once", action="store_true", help="1 回送ったら終了する")
    parser.add_argument(
        "--devices", type=Path, default=Path(__file__).with_name("devices.toml")
    )
    args = parser.parse_args()

    devices = tomllib.loads(args.devices.read_text())["devices"]
    try:
        asyncio.run(run(args, {mac.upper(): name for mac, name in devices.items()}))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
