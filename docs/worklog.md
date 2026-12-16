# 作業記録

あとで記事にまとめるための記録。日付順に、やったこと、実行したコマンド、結果、つまずいた点を残す。

書き方の決まり:

- 実行したコマンドと、その出力の要点をそのまま残す。
- うまくいかなかったことと、その原因・直し方を省かない。
- 確かめたことと、推測のままのことを分けて書く。
- 記事で使えそうな気づきは「気づき」として書く。

2026-11-25 までの分は、作業のあとで振り返って書いた。細かい時刻は残っていない。

## 2026-11-23 EdgeX を Mac で動かす、題材を決める

### 題材と構成を決めた

- 題材は自宅の糠床(常温、容器込みで 1kg ほど)。
- 工作なしの最小構成にした。SwitchBot 防水温湿度計(W3400010)の BLE アドバタイズを中継スクリプトで読み、EdgeX に流す。
- 食品安全の方針: センサー本体を食品に直接触れさせない。IP65 は水没に対応せず、食品に触れる用途の製品でもないため。糠に埋めるなら、食品用チャック袋に入れたうえで食品用のねじ蓋容器に密閉する。

買ったもの:

| 品 | 備考 |
|---|---|
| SwitchBot 防水温湿度計 × 2 | 単 4 電池 2 本、約 2 年もつとされる |
| Raspberry Pi 5 4GB のキット(Vemico) | 27W 電源、アクティブクーラー、ケースつき。microSD は別 |
| microSD 64GB | |
| 食品用のねじ蓋容器、チャック袋など | 埋めるとき用 |

つまずき:

- メモリの値上がりで、Pi 5 の 8GB は 36,300 円になっていた。4GB に変えた。
- 公式ケースはファン内蔵なので、アクティブクーラーと両方は要らない。

### EdgeX を Mac の Docker で起動した

```sh
git clone -b palau https://github.com/edgexfoundry/edgex-compose.git
cd edgex-compose
make run no-secty
```

- `palau` ブランチは EdgeX 4.0 系(v4.0.2)。
- 14 コンテナが立ち上がる: core-data、core-metadata、core-command、core-keeper、core-common-config-bootstrapper、support-scheduler、support-notifications、app-rules-engine、kuiper、device-virtual、device-rest、postgres、mqtt-broker、ui。

つまずき:

- `make run no-secty arm64` は失敗した。リリースブランチのイメージは複数アーキテクチャ対応なので、`arm64` の指定は不要。

メモリの実測(`docker stats`):

- EdgeX 一式で約 186MiB。最大は postgres の 53MB、Go 製の各サービスは 10〜15MB。
- 事前の見積もり(1GB 弱)よりずっと小さかった。4GB のラズパイで十分足りる。

### device-virtual で流れを理解した

```sh
# 保存された値を読む
curl -s "http://localhost:59880/api/v3/reading/device/name/Random-Integer-Device?limit=3"
# 機器から値を読む(命令)
curl -s http://localhost:59882/api/v3/device/name/Random-Integer-Device/Int8
# 機器に値を書く(命令)
curl -X PUT http://localhost:59882/api/v3/device/name/Random-Integer-Device/WriteInt8Value \
  -H 'Content-Type: application/json' \
  -d '{"Int8":"42","EnableRandomization_Int8":"false"}'
```

気づき(core-command の書き込みの挙動、実験で確かめた):

- 知らないパラメータは、エラーにならず黙って無視される。
- 省略したパラメータには、Device Profile の defaultValue が入る。
- 型や範囲の違反は 400 になる。
- つまり、パラメータ名を打ち間違えると、エラーなしで初期値が機器に書かれうる。デバイスプロトコルを設計するときの注意点になる。

### 糠床の知識を調べた

`nukadoko-knowledge.md` にまとめた。要点:

- 最重要なのは塩分(4〜5%)と pH(3.6〜4.2)で、温度センサーではどちらも見えない。
- 「温度が何度なら何回混ぜる」を定量化した研究は見つからなかった。通知ルールは仮説から始める。
- 乳酸菌は 10℃ でも増えるが、酵母は増えず、糠床らしい香りは 20℃ でないと出ない(今井 1995)。

塩分と pH の Bluetooth センサーも調べた(`ph-salinity-sensor-survey.md`)。結論は「今は買わない」。

## 2026-11-24 温湿度計を Mac から EdgeX につないだ

ラズパイの microSD が届く前に、Mac だけで「温湿度計 → EdgeX」を通した。

### 構成

```
SwitchBot 温湿度計 --(BLE アドバタイズ)--> ble/bridge.py --(REST)--> device-rest --> core-data
```

- Mac の Docker はコンテナに Bluetooth を渡せないので、中継スクリプトは Docker の外で動かす。
- 温湿度計は数秒おきに温度・湿度・電池を電波で流している。受信するだけなので、ペアリングも SwitchBot アプリも要らない。絶縁シートを抜いただけで、アプリでの初期設定はしていない。

### スキャン

```sh
uv run ble/scan.py --seconds 20
```

```
18:04:07 id=DF5415A8-... name=None rssi=-42 mfr={'0x0969': 'd5a3c2060c731c0200992900'} svc={}
18:04:07 id=DF5415A8-... name=None rssi=-42 mfr={'0x0969': 'd5a3c2060c731c0200992900'} svc={'fd3d': '7700e4'}
```

- `0x0969` は SwitchBot の企業 ID、`fd3d` は SwitchBot のサービス UUID。
- macOS は機器の MAC アドレスを隠して独自の ID を返す。機器の区別には、データの先頭 6 バイトに入っている MAC アドレスを使う。

### 解読

メーカーデータ(企業 ID の後ろ、12 バイト):

| バイト | 内容 |
|---|---|
| 0〜5 | MAC アドレス |
| 6 | 測定値が変わるたびに 1 増える番号 |
| 7 | 不明(実測では常に 0x02) |
| 8 | 下位 4 ビットが温度の小数第 1 位 |
| 9 | 下位 7 ビットが温度の整数部、最上位ビットが 1 なら正 |
| 10 | 下位 7 ビットが湿度 |
| 11 | 不明 |

サービスデータ(3 バイト): 0 バイト目が機種コード(`w` = 防水温湿度計)、2 バイト目の下位 7 ビットが電池残量。

確かめ方: 最初は 2 台とも小数が .0 で、位置を取り違えているかもしれないと疑った。`scan.py` を 2 分動かして値の変化を見た。

| 時刻 | 機器 | 番号 | 温度 | 湿度 |
|---|---|---|---|---|
| 18:11:17 | 4125 | 05 | 26.0℃ | 37% |
| 18:12:47 | 4125 | 06 | 25.6℃ | 34% |
| 18:13:07 | 4125 | 07 | 25.2℃ | 34% |
| 18:14:06 | 4125 | 08 | 24.8℃ | 34% |
| 18:12:50 | 0c73 | 1c | 25.0℃ | 41% |
| 18:13:50 | 0c73 | 1d | 25.2℃ | 38% |

- 0.4℃ ずつなめらかに変わり、繰り上がりも自然につながる。小数の位置は合っていた。
- 6 バイト目は、当初「電波を出すたびの連番」だと思っていたが違った。値が変わらない間は、まったく同じデータを出し続ける(1 台目は 7 分間 1 バイトも変わらなかった)。

未確認: 氷点下の符号、電池残量の位置(2 台とも 100% のまま)。

気づき:

- 番号が変わったときだけ送れば、同じ値を繰り返し保存せずに済む。番号が飛んでいれば受信漏れがわかる。

### EdgeX 側の定義と送信

- Device Profile `switchbot-outdoor-meter`: temperature(Float32、degC)、humidity(Uint8、%RH)、battery(Uint8、%)、rssi(Int8、dBm)。
- Device: `switchbot-meter-0c73`、`switchbot-meter-4125`(MAC アドレスの末尾 4 桁)。serviceName は `device-rest`。

```sh
./edgex/register.sh               # core-metadata に登録
uv run ble/bridge.py --interval 10
```

```
18:11:05 D5:A3:C2:06:41:25 26.0℃ 37% 電池 100% rssi -67 -> switchbot-meter-4125
18:11:05 D5:A3:C2:06:0C:73 25.0℃ 41% 電池 100% rssi -48 -> switchbot-meter-0c73
```

core-data から読み戻して、4 項目とも型と単位つきで入っていることを確かめた。

気づき:

- device-rest は 1 回の POST で 1 項目しか受け取れない。同時に測った 4 項目が、時刻の少しずれた 4 つの別イベントになる。device-mqtt なら 1 イベントにまとめられるはずなので、あとで比べる。
- 通常の Device Service は、読み取り間隔や「変化したときだけ送る」を機器ごとに設定できる(AutoEvents)。device-rest は外から送られるのを待つだけなので、その役目は中継スクリプトが担う。

### 保存について調べた

core-data の設定(`curl -s http://localhost:59880/api/v3/config`)を読んだ。

- `PersistData: true`。届いたイベントは全部、届いた直後に PostgreSQL に保存される。
- 保持設定は `DefaultDuration: 168h`、`Interval: 10m`、`DefaultMaxCap: -1`、`DefaultMinCap: 1`。7 日より古いものを 10 分ごとに消す設定だと読める(各項目の意味はドキュメントで未確認)。
- この時点で 52,526 イベント。ほとんどは device-virtual の乱数。

気づき:

- 初期設定のままだと、糠床の熟成(60 日以上)の記録は EdgeX の中に残らない。エッジは直近のデータを一時的に持つ場所で、長期保存は別に用意する設計になっている。

## 2026-11-25〜26 ラズパイのセットアップ

### 組み立て

- 熱伝導パッドは両面のフィルムをはがす。片面を残すと熱が伝わらない。
- 基板の FAN コネクターには、出荷時に小さなキャップがはまっている。外してからファンのコネクターを挿す。
- microSD なしで電源を入れると、LED はつくがファンは回らない。これは正常。ファンは OS が CPU 温度に応じて制御し、50℃ から回り始める。

### OS の書き込み

Raspberry Pi Imager で Raspberry Pi OS Lite(64 ビット)を書き込んだ。

- カスタマイズ設定で、ホスト名(`pi01`)、ユーザー、Wi-Fi、SSH(公開鍵認証)を入れておけば、モニターとキーボードなしで使い始められる。
- Raspberry Pi Connect は無効のままにした。自宅内は SSH で足りる。
- Mac に 8TB の外付けディスクがつながっていたので、書き込み先の選び間違いに注意した。

### つまずき 1: 1 回つながった SSH が、2 回目からつながらない

症状:

```
$ ssh h8gi@pi01.local
ssh: connect to host pi01.local port 22: Undefined error: 0

$ ping 192.168.10.142
ping: sendto: No route to host
```

切り分け:

| 宛先 | 結果 |
|---|---|
| ルーター(192.168.10.1) | 通る |
| インターネット(1.1.1.1) | 通る |
| ラズパイ | `No route to host` |
| 同じ LAN の iPad など | `No route to host` |
| 存在しないアドレス | `No route to host` |

- ラズパイだけでなく、LAN 内のほかの機器にも届かない。ルーターと外には出られる。
- 原因は Mac 側だった。macOS の「ローカルネットワーク」の許可が iTerm2 になかった。

直し方: システム設定 → プライバシーとセキュリティ → ローカルネットワークで iTerm をオンにし、iTerm2 を起動し直す。

気づき:

- `Undefined error: 0` や `No route to host` というメッセージからは、許可の問題だとわからない。「ルーターには届くのに、LAN 内のほかの機器には全部届かない」が見分ける手がかりになる。
- 1 回目につながった理由はわかっていない。

### つまずき 2: ログインのたびにロケールの警告が出る

```
-bash: warning: setlocale: LC_ALL: cannot change locale (ja_JP.UTF-8): No such file or directory
```

- Mac の ssh が自分の言語設定(`ja_JP.UTF-8`)をラズパイに伝えるが、ラズパイには英語(`en_GB.UTF-8`)のロケールしか入っていなかった。
- Imager のロケール設定は、タイムゾーンとキーボード配列のためのもので、言語のロケールは作られなかった。

直し方:

```sh
sudo sed -i 's/^# *ja_JP.UTF-8 UTF-8/ja_JP.UTF-8 UTF-8/' /etc/locale.gen
sudo locale-gen
```

### ラズパイの状態(2026-11-26 時点)

| 項目 | 値 |
|---|---|
| OS | Debian GNU/Linux 13 (trixie)、arm64、カーネル 6.18.50 |
| メモリ | 4.0GB 中、使用 234MB |
| microSD | 58GB 中、使用 2.0GB |
| CPU 温度 | 36.2℃(ファン停止) |
| Bluetooth | 有効 |
| Python | 3.13.5 |
| Docker、git | 未導入 |

Docker は EdgeX に必須ではない(各サービスは Go 製の実行ファイル)。ただ、公式の配布が Docker イメージで、14 個を 1 行で起動できるので、Docker を使う。

## 2026-11-26 ラズパイで EdgeX を動かし、温湿度計をつないだ

### Docker の導入

Docker 公式の手順(Debian 用の apt リポジトリ)で入れた。ラズパイ上で実行。

```sh
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y git ca-certificates curl

sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=arm64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian trixie stable" | sudo tee /etc/apt/sources.list.d/docker.list

sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker h8gi
sudo reboot
```

結果:

- Docker 29.10.1、Docker Compose v5.8.0、git 2.47.3。
- `full-upgrade` でカーネルが 6.18.50 から 6.18.60 に上がった。
- `docker run --rm hello-world` が `sudo` なしで通った。

### EdgeX の起動

Mac のときと同じ手順がそのまま通った。

```sh
mkdir -p ~/Projects && cd ~/Projects
git clone -b palau https://github.com/edgexfoundry/edgex-compose.git
cd edgex-compose
make run no-secty
```

- イメージの取得から 14 コンテナの起動まで 45 秒。
- arm64 用の指定は何も要らなかった。
- ポートは UI(4000)だけが外向きに開き、ほかは `127.0.0.1` に限定されている。Mac のブラウザから `http://pi01.local:4000` で UI を開ける。core-data などの API は、ラズパイの中からしか呼べない。

### つまずき: `docker stats` のメモリが全部 0B

```
0B / 0B 0.24% edgex-core-data
0B / 0B 0.16% edgex-postgres
...
```

- 原因: Raspberry Pi OS は、初期設定でメモリの cgroup を無効にしている。`/proc/cmdline` に `cgroup_disable=memory` があった。
- 直すには `/boot/firmware/cmdline.txt` に `cgroup_enable=memory cgroup_memory=1` を足して再起動する(未実施)。
- コンテナのメモリ制限(`mem_limit`)も、この状態では効かないはず(未確認)。

代わりの測り方:

システム全体(`free -m` の used):

| 時点 | 使用メモリ |
|---|---|
| EdgeX 起動前(Docker 導入前) | 234MB |
| EdgeX 起動後 | 669MB |

差は約 435MB。Docker 本体(dockerd 122MB、containerd 70MB、コンテナごとの containerd-shim 計 164MB)も含む。利用可能メモリは 3,379MB 残っている。

コンテナごと(`docker top <名前> -o pid,rss` でプロセスの RSS を合計):

| コンテナ | RSS |
|---|---|
| edgex-postgres | 214.6MB |
| edgex-kuiper | 45.5MB |
| edgex-support-notifications | 39.9MB |
| Go 製の各サービス | 30〜36MB |
| edgex-ui-go | 22.3MB |
| edgex-mqtt-broker | 4.2MB |
| 合計 | 603.7MB |

- RSS の合計は実際より大きく出る。プロセス間で共有しているメモリを重複して数えるため。postgres は複数のプロセスが共有メモリを使うので、特に大きく出ている。
- Mac の `docker stats` では合計 186MiB、postgres 53MB だった。測り方が違うので、そのまま比べられない。
- 信頼できる数字は「システム全体で約 435MB 増えた」のほう。

起動直後の CPU 温度は 46.6℃。

### 中継スクリプトをラズパイで動かした

リポジトリは private なので、ラズパイに GitHub の認証情報を置かず、Mac から SSH 経由で push する形にした。

```sh
# ラズパイ側
git init ~/Projects/edgex-nukadoko
cd ~/Projects/edgex-nukadoko
git config receive.denyCurrentBranch updateInstead
git symbolic-ref HEAD refs/heads/main

# Mac 側
git remote add pi01 h8gi@pi01.local:Projects/edgex-nukadoko
git push pi01 main
```

`updateInstead` を設定すると、push した内容が作業フォルダにも反映される。以後は Mac で `git push pi01 main` するだけで配れる。

Python の環境(ラズパイ側、`sudo` 不要):

```sh
cd ~/Projects/edgex-nukadoko
python3 -m venv .venv
.venv/bin/pip install bleak
```

登録と送信:

```sh
./edgex/register.sh
.venv/bin/python ble/bridge.py --interval 10 --once
```

```
01:00:46 D5:A3:C2:06:0C:73 23.3℃ 36% 電池 100% rssi -58 -> switchbot-meter-0c73
01:00:46 D5:A3:C2:06:41:25 22.5℃ 34% 電池 100% rssi -75 -> switchbot-meter-4125
```

- Mac で書いた `bridge.py` が、1 行も変えずにラズパイで動いた。
- Linux では Bluetooth の許可を求められなかった。`h8gi` は `bluetooth` グループに入っていないが、SSH 越しでもスキャンできた。
- ラズパイ側の core-data から読み戻して、2 台とも 4 項目が入っていることを確かめた。

気づき:

- macOS は機器の MAC アドレスを隠すが、Linux では見える。データの中の MAC アドレスで機器を区別する作りにしておいたので、どちらでも同じコードで動く。

### 次にやること

1. `bridge.py` を常時稼働にする(systemd)。いまは手で起動した 1 回分しか送っていない。
2. メモリの cgroup を有効にして、`docker stats` で測り直す。
3. device-virtual を止めて、保存されるデータを糠床のものだけにする。
4. Mac 側の EdgeX を止める(`make down`)。
5. eKuiper のルールで通知を出す。

## 2026-12-11〜12 2 環境比較のためのルール通知と LAN 閲覧画面を作る

アドベントカレンダーの題材を「いくつかの野菜を 2 つの環境(暖かい部屋・冷蔵庫)で漬けて比べる」に決めた。外部サービスへのトークン配置やポート開放を避け、通知の記録は EdgeX 標準の `support-notifications` に残し、普段使いの PC から LAN 内(`http://pi01.local:8080`)で温度推移・積算温度・通知履歴・CSV を見られる構成にした。

### 15 日動かしたラズパイと EdgeX の状態確認

```sh
ssh h8gi@pi01.local "uptime; curl -s http://localhost:59880/api/v3/event/count; curl -s http://localhost:59720/"
```

```
22:29:27 up 15 days, 5:41, 1 user, load average: 0.00, 0.00, 0.00
{"apiVersion":"v3","statusCode":200,"count":383096}
{"version":"2.3.1","os":"linux","arch":"arm64","upTimeSeconds":1316569,"cpuUsage":"0.01%","memoryUsed":"53952512","memoryTotal":"4245618688"}
```

- 14 コンテナすべて 2 週間落ちずに動いていた。
- イベント数は 383,096 件。`device-virtual` が乱数を送り続け、保持期間(`168h`)で古い分が消えて頭打ちになっていた。
- `device-virtual` は再起動でも戻らないよう止めた。

```sh
docker update --restart=no edgex-device-virtual && docker stop edgex-device-virtual
```

### eKuiper と support-notifications のつながりを確かめた

設定の確認(`docker exec edgex-kuiper cat etc/sources/edgex.yaml` と `http://localhost:59701/api/v3/config`、`http://localhost:59860/api/v3/config`):

- `app-rules-engine` が MessageBus の `edgex/events/#` を購読し、`edgex/rules-events` トピックへイベント本体を流し直す。
- `edgex-kuiper`(v2.3.1)の `etc/sources/edgex.yaml` は最初から `edgex-mqtt-broker:1883` の `edgex/rules-events` を向いている。ただし初期状態ではストリームもルールも空(`[]`)だった。
- `support-notifications` は `Retention.Enabled: false` になっており、7 日を過ぎても通知が消えない。Subscription を作らなくても `POST /api/v3/notification` だけで PostgreSQL に保存され、`GET /api/v3/notification/category/nukadoko` で読み出せることを確かめた。

実イベントの構造を `SELECT *, meta(*) AS m FROM events` で確かめた出力:

```json
{"m":{"deviceName":"switchbot-meter-4125","origin":1796997265606492200,"profileName":"switchbot-outdoor-meter","sourceName":"temperature",...},"temperature":23.700000762939453}
```

- `meta(sourceName)` に `"temperature"` が入るので、4 項目の別イベントから温度だけを拾える。
- `meta(origin)` はナノ秒の UNIX 時刻(`3600000000000.0` で割ると時間になる)。

### つまずき 1: `WHERE temperature != nil` で 1 件も通らない

最初に書いたルール:

```sql
SELECT temperature, meta(*) as m FROM events WHERE temperature != nil
```

- エラーにはならないが、イベントを送ってもシンクに 1 件も出てこなかった。
- 原因: eKuiper SQL ではクォートなしの `nil` が識別子(存在しないフィールド名)として扱われる。
- 直し方: `WHERE meta(sourceName) = "temperature"` で絞るようにした。

### つまずき 2: `/rules/validate` は通るのに `POST /rules` で弾かれる

積算温度 `acc_sum(...)` のしきい値到達を 1 回だけ通知しようとして、`HAVING had_changed(true, deg_h >= 150.0) OVER (...)` を試した。

- `POST /rules/validate` は `{"sources":["events"],"valid":true}` を返した。
- しかし実際に `POST /rules` で登録すると、次のエラーになった。

```json
{"error":1000,"message":"Not allowed to call non-aggregate functions in HAVING clause: ..."}
```

- 原因: `validate` は SQL の構文解析だけを行い、実行計画の検査までは通していない。また、単一クエリの `WHERE` は `SELECT` の分析関数(`acc_sum`)より先に評価される。
- 直し方: eKuiper の `memory` シンク/ソースで 2 段に分けた。
  1. `nukadoko-metrics`: `events` から機器ごとの積算温度 `deg_h`(℃・h)を計算し、メモリトピック `nukadoko/metrics` に流す。通信断のあとに偽の積算が増えないよう、前回測定との間隔が 2 時間を超えた区間は加算しない(`<= 7200000000000.0` ナノ秒)。
  2. 後段の 4 ルール(`nukadoko-ready-soft`: 150 ℃・h、`nukadoko-ready-hard`: 250 ℃・h、`nukadoko-temp-high`: 26℃ 以上、`nukadoko-summary`: 6 時間ごとの `TUMBLINGWINDOW(hh, 6)`)が `metrics` ストリームを読む。

しきい値をまたいだ瞬間だけ 1 回通知する条件は、`WHERE deg_h >= 150.0 AND lag(deg_h, 1, 0.0) OVER (PARTITION BY device) < 150.0` と書けた。実機で 25℃ を 3 回送って確かめた結果:

```
23:05:16 test_metrics: [{"deg_h":0,"device":"switchbot-meter-0c73","temp":25}]
23:05:18 test_metrics: [{"deg_h":0.013955,"device":"switchbot-meter-0c73","temp":25}]
23:05:18 test_ready:   [{"deg_h":0.013955,"device":"switchbot-meter-0c73","temp":25}]  <- 0.005 を超えた回だけ発火
23:05:19 test_metrics: [{"deg_h":0.020968,"device":"switchbot-meter-0c73","temp":25}]  <- 2 回目は発火しない
```

気づき:

- 2 段に分けたことで、複数のルールが同じ積算温度 `deg_h` を共有できるようになった。新しい野菜を漬け始めるときも、`POST /rules/nukadoko-metrics/restart` で積算値を 0 に戻せる(`./edgex/start-batch.sh` にまとめた)。
- eKuiper の `/rules/validate` が `valid: true` でも実行時に弾かれることがある。必ず `POST /rules` と実データ投入まで確かめる必要がある。

### つまずき 3: ルール JSON 内の Go テンプレートのエスケープ

`edgex/rules/*.json` の `dataTemplate` の中で `{{printf \\\"%.1f\\\" .deg_h}}` と書いたところ、登録時に次のエラーになった。

```json
{"error":2201,"message":"template: sink:1: unexpected \"\\\\\" in operand"}
```

- JSON の文字列デコード後に `{{printf \"%.1f\" .deg_h}}` が残り、Go の `text/template` がバックスラッシュを解釈できなかった。JSON 上は `\"%.1f\"` でよい。

### つまずき 4: `core-data` の期間指定 API の上限値

`GET /api/v3/reading/device/name/.../start/0/end/9999999999999999999` を呼ぶと 400 になった。

```json
{"apiVersion":"v3","message":"failed to parse path param end's value 9999999999999999999 into integer. Error:strconv.ParseInt: parsing \"9999999999999999999\": value out of range","statusCode":400}
```

- `end` は Go の符号付き 64 ビット整数(最大 `9223372036854775807`)で解釈される。現在時刻のナノ秒(`int(time.time() * 1e9)`)を渡すようにした。

### つまずき 5: `pi01.local` への IPv6 接続タイムアウトと `pkill -f` の自爆

- Mac から `rsync` や `ssh` を実行したとき、`pi01.local` が IPv6(`240b:...`)に解決された回で `Operation timed out` や `Connection closed` が起きた。`ssh -4` / `scp -4` で IPv4 を指定すると即座に通る。
- `ssh h8gi@pi01.local "pkill -f ...; nohup ... ble/bridge.py ..."` のように 1 行にまとめて実行すると、リモート側の `sh -c "..."` 自身のコマンド文字列に `pkill -f` が一致して SSH セッションごと終了(終了コード 255)した。停止と起動を分けるか、スクリプトファイルの中から呼ぶ必要がある。

### LAN 内の閲覧サーバー(`web/viewer.py`)と実機確認

Python 標準ライブラリだけで動く読み取り専用サーバー `web/viewer.py` を作り、ラズパイ上で `bridge.py --interval 60` とあわせて起動した(`systemd/install.sh` で `systemd` 常時稼働にも切り替えられる)。

- `GET` 以外は受け付けず、ラズパイ内部の `localhost:59880`(`core-data`)と `localhost:59860`(`support-notifications`)だけを読む。外部 CDN も使わない。
- `device-rest` で 4 イベントに分かれて保存された温度・湿度・電池・RSSI を、CSV 出力(`/export/readings.csv`)時に 2 秒以内の同一バッチで 1 行に束ねるようにした。

Mac から LAN 越しに確かめた結果:

```sh
curl -4 -s "http://pi01.local:8080/api/status?range=6h"
curl -4 -s "http://pi01.local:8080/export/readings.csv?range=6h" | tail -n 2
```

```
# /api/status (抜粋)
"notifications": [{
  "time_str": "12/12 00:55:19",
  "severity": "NORMAL",
  "sender": "ekuiper",
  "device": "switchbot-meter-0c73",
  "label": "暖かい環境 (0c73)",
  "tags": ["temp-high"],
  "content": "[暖かい環境 (0c73)] 温度が高めです（26.6℃）。酸味が出やすいため混ぜるか涼しい場所へ（積算 0.0 ℃・h）"
}]

# /export/readings.csv (末尾 2 行)
2026-12-12T00:55:19+09:00,1797004519.754,switchbot-meter-0c73,暖かい環境 (0c73),26.60,39,100,-60,60.825
2026-12-12T00:55:19+09:00,1797004519.763,switchbot-meter-4125,冷蔵庫 (4125),24.10,37,100,-77,7.125
```

- 60 秒周期の最初の BLE 受信で `0c73` が 26.6℃ だったため、`nukadoko-temp-high` ルールが発火し、`support-notifications` への保存から Mac 側の閲覧 API 取得まで一通り自動で通った。

### つまずき 6: Firefox で `pi01.local:8080` が開けず、開いた画面も「読み込み中...」のまま止まる

1. `http://pi01.local:8080` が Firefox で「サーバーが見つかりませんでした」になった。
   - Mac の `curl` からは `pi01.local` が `192.168.10.142` に解決されて `200 OK` が返る一方、Firefox だけが `.local` の名前解決に失敗していた。`http://192.168.10.142:8080` の IP 直指定で開けた(あわせて `viewer.py` の待ち受けも IPv4/IPv6 デュアルスタック `::` に変更した)。
2. ページを開いても「読み込み中...」のままデータが出なかった。
   - 原因: `web/viewer.py` の `INDEX_HTML = """..."""` が raw 文字列(`r"""..."""`)になっていなかったため、HTML エスケープ関数内の `"\"":"&quot;"` のバックスラッシュが Python 側で消費され、ブラウザに渡る JavaScript が `""":"&quot;"`(構文エラー)になっていた。
   - 直し方: `INDEX_HTML = r"""..."""` に直し、配信される HTML から `<script>` を抜き出して `node --check` で構文検査を通した。

### 実験を始める手順

1. 片方の温湿度計(`4125`、入れ替える場合は `ble/devices.toml` の `[labels]` を編集)を冷蔵庫に入れ、`http://192.168.10.142:8080` で数分後に温度低下と RSSI(電波が届いているか)を確かめる。
2. ラズパイ再起動後も自動起動するよう `ssh -4 -t h8gi@pi01.local ~/Projects/edgex-nukadoko/systemd/install.sh` を 1 回実行する(`sudo` パスワード入力)。
3. 野菜を 2 つの環境に漬けたら、`ssh -4 h8gi@pi01.local '~/Projects/edgex-nukadoko/edgex/log.py start "きゅうり×2,ダイコン,にんじん,ししとう,ミョウガ"'` で記録と積算温度リセットを行う。

## 2026-12-13 実験の作業記録(`log.py`)・データ一括回収(`pull-data.sh`)・手順書の整備

- 約 45 時間連続稼働した状態を確認。2 台のセンサーとも欠損なく 60 秒周期で記録され、`150 ℃・h`・`250 ℃・h`・6 時間サマリー(0 時 / 6 時 / 12 時 / 18 時)・26℃ 高温通知の計 22 件が `support-notifications` に記録されていた。
- 「いつ・どの環境に・何を漬け始めたか(`start`)」「いつ何を取り出したか(`out`、積算温度はリセットせず継続)」「味見や観察のメモ(`note`)」を、その時点の温度・積算温度・RSSI のスナップショットつきで残す `edgex/log.py` を追加し、ラズパイへ配布した。ローカルの追記ファイル(`state/experiment.jsonl`)と EdgeX の `support-notifications` の両方に二重保存する。
- ラズパイ上の全測定値 CSV・通知履歴 CSV・作業ログを Mac の `data/日時/` に一括回収する `scripts/pull-data.sh` を作成し、現時点までの 5,223 件の測定データが回収できることを確かめた。
- 5 種類の野菜(きゅうり、ダイコン、にんじん、ししとう、ミョウガ)での通し手順を `docs/experiment-procedure.md` にまとめた。
- 21:00 に `switchbot-meter-0c73` を冷蔵庫に入れて電波確認。扉を閉めた状態で RSSI は `-73〜-88 dBm`(室内は `-65〜-73 dBm`)まで約 15〜20 dB 減衰したが、60 秒周期の記録は欠損ゼロで継続し、約 35 分後に庫内温度 `5.6℃` で安定した。`ble/devices.toml` の表示名を `4125 = 常温・暖かい環境`、`0c73 = 冷蔵庫` に合わせた。
- **23:41 に 1 回目(常温)の漬け込みを開始**: きゅうり、ししとう、ミョウガ、ダイコン、にんじんの 5 種(すべて塩もみなし・水気拭き取り)を埋め、`edgex/log.py start` で開始記録と eKuiper 積算温度のリセットを実行した(開始時の室温 `23.1℃`、冷蔵庫 `5.6℃`)。

## 2026-12-14 1 回目(常温)の取り出し(10 時間・229.4 ℃・h)

- 一晩(602 分)で 1 回の受信漏れもなく記録が続いた。
  - 常温側(`4125`): 平均 `22.9℃`(`22.5〜23.3℃`)。`06:21` に `150.1 ℃・h` 到達で eKuiper の早漬け食べ頃通知が発火した。
  - 冷蔵庫側(`0c73`): 平均 `3.6℃`(`-1.0〜8.1℃`)。コンプレッサーの冷却周期で `-1.0℃` まで下がり、これまで未確認だった **SwitchBot 防水温湿度計の氷点下の符号ビット解釈(`mfr[9] & 0x80`)が 0℃ をまたいでも連続的につながることを実機で確認できた**。
- **09:42 に 5 種類を取り出し**(`経過 10.02 時間`、常温側の積算温度 **`229.43 ℃・h`**、同時刻の冷蔵庫側は `35.88 ℃・h`)。`edgex/log.py out` で記録し、取り出し後の写真を EXIF 除去のうえ `photos/2026-12-14-warm-after.jpg` に保存した。
- **11:13 に 2 回目(冷蔵庫)の漬け込みを開始**: 常温回の余熱を持ち込まないよう糠床を事前に約 1 時間冷蔵庫で冷やしたうえで、同じ切り方の 5 種類(塩もみなし・水気拭き取り)を投入。`edgex/log.py start` で開始記録と積算温度リセットを実行し(開始時の冷蔵庫 `4.4℃`、RSSI `-84 dBm`)、漬ける前の写真を `photos/2026-12-14-cold-before.jpg` に保存した。

## 2026-12-15 2 回目(冷蔵庫)の取り出し(21.5 時間・80.2 ℃・h)

- 冷蔵庫内でも 1,290 回以上欠損ゼロで記録が続いた(平均 `3.7℃`、`0.8〜7.2℃`)。
- **08:45 ごろに 5 種類を取り出し**(`経過 21.53 時間`、冷蔵庫側の積算温度 **`80.17 ℃・h`**)。`edgex/log.py out` で記録し、取り出し後と切断後の写真を EXIF 除去のうえ `photos/2026-12-15-cold-after.jpg`、`photos/2026-12-15-cold-cut.jpg` に保存した。
- **実食比較(`docs/aji_memo.md`)**:
  - きゅうり: 常温 10 時間とほぼ変わらず、むしろ若干塩味が濃いくらい。摂氏の単純積算(`229.4` vs `80.2 ℃・h`)では約 1/3 なのに塩味が追いついて追い越しており、食塩拡散のアレニウス式($E_a \approx 17\text{ kJ/mol}$ で 22.9℃ と 3.7℃ の拡散速度比は約 1.6 倍 → 冷蔵 21.5 時間は常温約 13 時間相当)とよく整合した。
  - ダイコン: 漬かりすぎたのか少し苦みが出た。常温 10 時間の方が風味がよくおいしい。
  - ニンジン: 相変わらず密度が高くニンジン感が強い。みょうがは素材自体の風味が強く大差なし、ししとうは常温より苦みを感じた。

## 2026-12-16 記事の構成図の確認:イベントは core-data を経由せず MessageBus に直接出ている

記事草稿の構成図が「device-rest → core-data → MessageBus → app-rules-engine」と直列になっていたので、実際の流れを確かめた。

```sh
ssh -4 h8gi@pi01.local "docker exec edgex-mqtt-broker mosquitto_sub -t 'edgex/#' -F '%t' -C 6 -W 75"
```

```
edgex/events/device/device-rest/switchbot-outdoor-meter/switchbot-meter-4125/temperature
edgex/rules-events
edgex/events/device/device-rest/switchbot-outdoor-meter/switchbot-meter-4125/humidity
edgex/rules-events
edgex/events/device/device-rest/switchbot-outdoor-meter/switchbot-meter-4125/battery
edgex/rules-events
```

確かめたこと:

- トピックは `edgex/events/device/<Device Service 名>/<Profile 名>/<Device 名>/<リソース名>`。発行元は `device-rest` 自身。
- 1 件のイベントにつき `edgex/rules-events` が 1 件続く。`app-rules-engine` の設定(`http://localhost:59701/api/v3/config`)は `Trigger.SubscribeTopics: events/#`、`PublishTopic: rules-events`、`BaseTopicPrefix: edgex`。
- `edgex/events/core/...` のような、core-data が出し直したトピックは流れていなかった。
- `app-rules-engine` のパイプラインには `FilterByDeviceName` などのフィルターが用意されているが、パラメータは空(全件通過)。

推測(ドキュメントでは未確認):

- core-data も同じ `edgex/events/device/#` を購読して保存している。つまり core-data と app-rules-engine は直列ではなく、同じバスにぶら下がる並列の購読者。

気づき:

- 「core-data を止めてもルール判定は動く」構成になっている。保存と判定が互いに依存しないのが、MessageBus を真ん中に置く設計の要点。
- トピック名に Profile・Device・リソースが入っているので、購読側はトピックのワイルドカードだけで機器や項目を絞れる。

### 続き:core-data の購読を起動ログで確かめ、草稿を直した

```sh
ssh -4 h8gi@pi01.local 'docker logs edgex-core-data 2>&1 | grep -i "subscrib\|topic" | head -5; docker logs edgex-device-rest 2>&1 | grep -i "publish\|topic\|messagebus" | head -5'
```

```
app=core-data source=subscriber.go:51 msg="Subscribed to topics: edgex/events/device/#"
app=core-data source=system_event.go:31 msg="Subscribing to System Events on topic: edgex/system-events/core-metadata/device/#"
app=device-rest source=command.go:45 msg="Subscribing to command requests on topic: edgex/device/command/request/device-rest/#"
app=device-rest source=callback.go:36 msg="Subscribing to System Events on topics: edgex/system-events/core-metadata/+/+/device-rest/# and edgex/system-events/core-metadata/deviceprofile/delete/#"
```

確かめたこと:

- core-data は `edgex/events/device/#` を購読している。上の「推測」は確認済みになった。
- device-rest は、命令の要求(`edgex/device/command/request/device-rest/#`)と、core-metadata の変更通知(`edgex/system-events/core-metadata/...`)も MessageBus で受けている。
- 動いているコンテナは 12 個(`device-virtual` は自分で止めた。`core-common-config-bootstrapper` は一覧にない)。

直したもの:

- `docs/article-draft.md` の 2 章の構成図と 2-3 節の冒頭。「device-rest → core-data → MessageBus」の直列を、MessageBus を core-data と app-rules-engine が並列に購読する形にした。

気づき:

- MessageBus はセンサー値だけの通り道ではない。命令も、台帳(Profile / Device)の変更通知も同じバスを通る。Device を登録し直しても Device Service の再起動が要らないのは、この変更通知のおかげだと読める(ログからの推測。11/24 の登録時に再起動した記録はないが、通知で反映されたことまでは確かめていない)。
