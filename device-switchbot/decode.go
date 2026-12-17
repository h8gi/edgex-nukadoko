package main

import (
	"fmt"
	"strings"
)

const (
	switchBotCompanyID = 0x0969
	switchBotService   = 0xfd3d
	// サービスデータ先頭バイトの機種コード。'w' が防水温湿度計
	modelOutdoorMeter = 'w'
)

// Measurement は 1 回のアドバタイズから読み取れた値。
type Measurement struct {
	MAC         string
	Temperature float32
	Humidity    uint8
	Battery     uint8
	HasBattery  bool
}

// decode は防水温湿度計のアドバタイズを解読する。別の機器なら ok は false。
//
// メーカーデータ(企業 ID の後ろ、12 バイト):
//
//	0〜5   MAC アドレス
//	6      測定値が変わるたびに 1 増える番号
//	7      不明(実測では常に 0x02)
//	8      下位 4 ビットが温度の小数第 1 位
//	9      下位 7 ビットが温度の整数部、最上位ビットが 1 なら正
//	10     下位 7 ビットが湿度
//	11     不明
//
// サービスデータ(3 バイト):
//
//	0      機種コード
//	2      下位 7 ビットが電池残量
//
// サービスデータは届かない回があるので、無ければ nil を渡す。
// ble/bridge.py の decode と同じ規則(氷点下の符号と電池残量の位置は未確認)。
func decode(mfr, svc []byte) (m Measurement, ok bool) {
	if len(mfr) < 11 {
		return m, false
	}
	if svc != nil && (len(svc) < 3 || svc[0] != modelOutdoorMeter) {
		return m, false
	}

	// 小数を含む足し算を float32 でやると 20.3 が 20.299999 になるので、10 倍の整数で持つ
	tenths := int(mfr[9]&0x7f)*10 + int(mfr[8]&0x0f)
	if mfr[9]&0x80 == 0 {
		tenths = -tenths
	}
	m.MAC = formatMAC(mfr[0:6])
	m.Temperature = float32(tenths) / 10
	m.Humidity = mfr[10] & 0x7f
	if svc != nil {
		m.Battery = svc[2] & 0x7f
		m.HasBattery = true
	}
	return m, true
}

func formatMAC(b []byte) string {
	parts := make([]string, len(b))
	for i, v := range b {
		parts[i] = fmt.Sprintf("%02X", v)
	}
	return strings.Join(parts, ":")
}
