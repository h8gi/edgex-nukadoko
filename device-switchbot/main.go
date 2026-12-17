// device-switchbot は、SwitchBot 防水温湿度計の BLE アドバタイズを読む EdgeX の Device Service。
//
// 温湿度計は約 2 秒ごとに測定値を電波で流している。このサービスはそれを聞き続けて
// 機器ごとの最新値を覚えておき、EdgeX から読み取りの要求(AutoEvents や core-command)が
// 来たらその値を返す。
package main

import (
	"github.com/edgexfoundry/device-sdk-go/v4/pkg/startup"
)

const (
	serviceName = "device-switchbot"
	version     = "0.1.0"
)

func main() {
	startup.Bootstrap(serviceName, version, &Driver{})
}
