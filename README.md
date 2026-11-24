# edgex-nukadoko

自宅の糠床を題材に、EdgeX Foundry でセンシングから作用までを一周させる個人プロジェクト。

## ねらい

- EdgeX Foundry の仕組み(Device Service、Device Profile、ルールエンジン)を手を動かして理解する。
- BLE 温湿度計(SwitchBot 防水温湿度計)のデータを EdgeX に取り込む。
- 温度に応じて「混ぜる」「そろそろ漬かる」などの通知を出す。

## 進め方

| 段階 | 内容 | 実機 |
|---|---|---|
| 1 | device-virtual でデータの流れと命令の流れを理解する | 不要 |
| 2 | device-mqtt + 偽センサースクリプトで Device Profile を自分で書く | 不要 |
| 3 | device-modbus + Modbus シミュレータ | 不要 |
| 4 | eKuiper のルールで閾値判定から命令までつなぐ | 不要 |
| 5 | SwitchBot 防水温湿度計を BLE で読み、MQTT 経由で EdgeX に流す | 必要 |
| 6 | BLE 用の Device Service を自作する | 必要 |

## EdgeX の起動

EdgeX 本体の構成は別フォルダ `../edgex-compose`(edgexfoundry/edgex-compose の `palau` ブランチ、v4.0.2)を使う。このリポジトリには自分で書いたものだけを置く。

```sh
cd ../edgex-compose
make run no-secty   # 起動
make down           # 停止(データは残る)
make clean          # 停止してデータも消す
```

- UI: http://localhost:4000
- core-data: http://localhost:59880
- core-metadata: http://localhost:59881
- core-command: http://localhost:59882

## 温湿度計を EdgeX につなぐ

```
SwitchBot 防水温湿度計 --(BLE アドバタイズ)--> ble/bridge.py --(REST)--> device-rest --> core-data
```

`ble/bridge.py` は Docker の外(Mac やラズパイの上)で直接動かす。ペアリングや SwitchBot アプリは不要。

```sh
./edgex/register.sh          # Device Profile と Device を登録する(初回だけ)
uv run ble/scan.py           # 周囲の SwitchBot 機器の生データを見る
uv run ble/bridge.py         # 30 秒ごとに EdgeX へ送る
```

- 機器を増やすときは、`ble/devices.toml` と `edgex/devices/switchbot-meters.json` の両方に足す。
- macOS では、初回にターミナルへの Bluetooth 使用許可が必要になる。

## 食品安全の方針

センサー本体は食品に直接触れさせない。糠に埋める場合は、食品用チャック袋に入れたうえで食品用のねじ蓋容器に密閉する。
