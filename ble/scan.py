# /// script
# requires-python = ">=3.11"
# dependencies = ["bleak"]
# ///
"""周囲の BLE アドバタイズを受信し、SwitchBot らしい機器の生データを表示する。

使い方:
    uv run ble/scan.py           # SwitchBot らしい機器だけ表示
    uv run ble/scan.py --all     # 受信した全機器を表示
    uv run ble/scan.py --seconds 30
"""

import argparse
import asyncio
from datetime import datetime

from bleak import BleakScanner
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

# SwitchBot (Woan Technology) の Bluetooth SIG 企業 ID
SWITCHBOT_COMPANY_ID = 0x0969
# SwitchBot がサービスデータに使う 16 ビット UUID
SWITCHBOT_SERVICE_UUID = "0000fd3d-0000-1000-8000-00805f9b34fb"


def is_switchbot(adv: AdvertisementData) -> bool:
    return (
        SWITCHBOT_COMPANY_ID in adv.manufacturer_data
        or SWITCHBOT_SERVICE_UUID in adv.service_data
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=15)
    parser.add_argument("--all", action="store_true", help="全機器を表示する")
    args = parser.parse_args()

    seen: dict[tuple[str, str], int] = {}

    def on_advertisement(device: BLEDevice, adv: AdvertisementData) -> None:
        if not args.all and not is_switchbot(adv):
            return
        mfr = {f"0x{k:04x}": v.hex() for k, v in adv.manufacturer_data.items()}
        svc = {k[4:8]: v.hex() for k, v in adv.service_data.items()}
        # 同じ内容の繰り返しは数だけ数えて表示を省く
        key = (device.address, f"{mfr}{svc}")
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1:
            return
        now = datetime.now().strftime("%H:%M:%S")
        print(
            f"{now} id={device.address} name={adv.local_name} rssi={adv.rssi} "
            f"mfr={mfr} svc={svc}",
            flush=True,
        )

    async def run() -> None:
        async with BleakScanner(on_advertisement):
            await asyncio.sleep(args.seconds)

    asyncio.run(run())
    devices = {address for address, _ in seen}
    print(f"-- {args.seconds:.0f} 秒で {len(devices)} 台、{len(seen)} 種類のデータを受信")


if __name__ == "__main__":
    main()
