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
SwitchBot 防水温湿度計 --(BLE アドバタイズ)--> device-switchbot --(MessageBus)--> core-data
```

`device-switchbot/` は、BLE アドバタイズを読む自作の Device Service(Go、`device-sdk-go` v4.0.2)。電波を聞き続けて機器ごとの最新値を覚え、Device の `autoEvents`(60 秒ごと)で値を出す。ペアリングや SwitchBot アプリは不要。

Bluetooth を使うので、コンテナではなくラズパイ上で直接動かす。ビルドは Mac で行う(ラズパイに Go は要らない)。

```sh
# Mac でラズパイ向けにビルドして送る
cd device-switchbot
GOOS=linux GOARCH=arm64 CGO_ENABLED=0 go build -o /tmp/device-switchbot .
scp -4 /tmp/device-switchbot h8gi@pi01.local:Projects/edgex-nukadoko/device-switchbot/
scp -4 res/configuration.yaml h8gi@pi01.local:Projects/edgex-nukadoko/device-switchbot/res/

# ラズパイで起動する(res/ のある場所で)
cd ~/Projects/edgex-nukadoko/device-switchbot
EDGEX_SECURITY_SECRET_STORE=false ./device-switchbot -cp=keeper.http://localhost:59890

./edgex/register.sh          # Profile、Device、eKuiper の Stream・Rule を登録する
uv run ble/scan.py           # 周囲の SwitchBot 機器の生データを見る
```

- 機器を増やすときは、`edgex/devices/switchbot-meters.json` に MAC アドレスつきで足す(`protocols.ble.MAC`)。サービスの再起動は要らない。
- 閲覧画面などに出す表示名(「暖かい環境」「冷蔵庫」)は `ble/devices.toml` の `[labels]` で変えられる。
- `core-command` からのその場の読み取り(`GET /api/v3/device/name/<名前>/temperature`)は 503 になる。コンテナからホスト上のこのサービスに HTTP が届かないため(未解決)。定期的な値の送信は MessageBus 経由なので動く。
- `ble/bridge.py` は 2026-12-17 まで使っていた旧方式(BLE を読んで `device-rest` に POST するスクリプト)。今の Device の定義では `device-rest` が受け付けないので、そのままでは使えない。

## ルール判定と LAN 内の閲覧画面

```
device-switchbot ▶ MessageBus ─┬─▶ core-data ──────────────────────────────┐
                             └─▶ app-rules-engine ──▶ eKuiper            │
                                                        │                ▼
                                                        └─▶ support-notifications ──▶ web/viewer.py (:8080)
```

- `edgex/rules/`: eKuiper のルール定義。
  - `00-metrics.json`: 温度イベントから機器ごとの積算温度(℃・h)を計算する。
  - `10-ready-soft.json`: 150 ℃・h 到達(やわらかい野菜の食べ頃目安)で 1 回通知する。
  - `11-ready-hard.json`: 250 ℃・h 到達(硬い野菜の食べ頃目安)で 1 回通知する。
  - `20-temp-high.json`: 26℃ 以上になったときに通知する。Mac にも命令を送る(下の「Mac に通知を出す」)。
  - `30-summary.json`: 6 時間ごとに平均・最小・最大温度と混ぜ頻度の目安を通知する。
- `./edgex/log.py start "きゅうり×2,ダイコン,にんじん,ししとう,ミョウガ"`: 漬け始め時刻・品目を記録し、積算温度ルールを `0 ℃・h` にリセットする(`out` で取り出し、`note` で味見メモ、`list` で一覧)。
- `./scripts/pull-data.sh`: ラズパイ上の測定値・通知・作業ログを Mac の `data/` 配下に一括回収する。
- 実験の通し手順は `docs/experiment-procedure.md` を参照。
- `python3 web/viewer.py --port 8080`: LAN 内の PC から温度推移・積算温度グラフ・通知履歴の閲覧と CSV ダウンロードができる。
- `./systemd/install.sh`: ラズパイ上で `device-switchbot` と `viewer.py` を `systemd` サービスとして常時稼働にする(`sudo` が要る。2026-12-17 時点では未実行で、どちらも `nohup` で動かしている)。

## Mac に通知を出す

高温ルールが発火したとき、Mac の通知センターに文面を出す。Mac を EdgeX の Device として登録し、eKuiper から `core-command` 経由で命令を送る。

```
eKuiper ──PUT──▶ core-command ──▶ device-mqtt ──MQTT──▶ mac/agent.py ──▶ 通知センター
                                              ◀─応答──
```

- `edgex/compose/device-mqtt.yml`: 動いている EdgeX に `device-mqtt` を 1 コンテナだけ足す追加定義。起動コマンドはファイルの冒頭にある。
- `edgex/profiles/mac-notifier.yaml`、`edgex/devices/mac.json`: Mac の Profile と Device(`mac-01`)。`./edgex/register.sh` で登録される。`device-mqtt` が動いていないと Device の登録は失敗する。
- `uv run mac/agent.py --tunnel h8gi@pi01.local`: Mac 側で動かす。SSH のポート転送でラズパイのブローカーにつなぎ、命令を待つ。5 分ごとに電池残量と電源の状態を 1 つのイベントとして送る。
- 手で試すとき(ラズパイ上): `curl -X PUT http://localhost:59882/api/v3/device/name/mac-01/message -H 'Content-Type: application/json' -d '{"message":"テスト"}'`
- `agent.py` が動いていないあいだの通知は Mac には届かない(再送しない)。`support-notifications` には残るので、閲覧画面で見られる。
- 初回は macOS が通知の許可を求めることがある。通知は「スクリプトエディタ」の名前で出る。

## 食品安全の方針

センサー本体は食品に直接触れさせない。糠に埋める場合は、食品用チャック袋に入れたうえで食品用のねじ蓋容器に密閉する。
