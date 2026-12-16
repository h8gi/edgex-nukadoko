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
./edgex/register.sh          # Profile、Device、eKuiper の Stream・Rule を登録する
uv run ble/scan.py           # 周囲の SwitchBot 機器の生データを見る
uv run ble/bridge.py         # 30 秒ごとに EdgeX へ送る
```

- 機器を増やすときは、`ble/devices.toml` と `edgex/devices/switchbot-meters.json` の両方に足す。
- 2 台のどちらを「暖かい環境」「冷蔵庫」にするかは `ble/devices.toml` の `[labels]` で変えられる。
- macOS では、初回にターミナルへの Bluetooth 使用許可が必要になる。

## ルール判定と LAN 内の閲覧画面

```
device-rest ──▶ MessageBus ──┬─▶ core-data ──────────────────────────────┐
                             └─▶ app-rules-engine ──▶ eKuiper            │
                                                        │                ▼
                                                        └─▶ support-notifications ──▶ web/viewer.py (:8080)
```

- `edgex/rules/`: eKuiper のルール定義。
  - `00-metrics.json`: 温度イベントから機器ごとの積算温度(℃・h)を計算する。
  - `10-ready-soft.json`: 150 ℃・h 到達(やわらかい野菜の食べ頃目安)で 1 回通知する。
  - `11-ready-hard.json`: 250 ℃・h 到達(硬い野菜の食べ頃目安)で 1 回通知する。
  - `20-temp-high.json`: 26℃ 以上になったときに通知する。
  - `30-summary.json`: 6 時間ごとに平均・最小・最大温度と混ぜ頻度の目安を通知する。
- `./edgex/log.py start "きゅうり×2,ダイコン,にんじん,ししとう,ミョウガ"`: 漬け始め時刻・品目を記録し、積算温度ルールを `0 ℃・h` にリセットする(`out` で取り出し、`note` で味見メモ、`list` で一覧)。
- `./scripts/pull-data.sh`: ラズパイ上の測定値・通知・作業ログを Mac の `data/` 配下に一括回収する。
- 実験の通し手順は `docs/experiment-procedure.md` を参照。
- `python3 web/viewer.py --port 8080`: LAN 内の PC から温度推移・積算温度グラフ・通知履歴の閲覧と CSV ダウンロードができる。
- `./systemd/install.sh`: ラズパイ上で `bridge.py`(60 秒間隔)と `viewer.py` を `systemd` サービスとして常時稼働にする。

## 食品安全の方針

センサー本体は食品に直接触れさせない。糠に埋める場合は、食品用チャック袋に入れたうえで食品用のねじ蓋容器に密閉する。
