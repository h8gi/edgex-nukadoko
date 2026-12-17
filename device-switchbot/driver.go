package main

import (
	"fmt"
	"strings"
	"sync"
	"time"

	"github.com/edgexfoundry/device-sdk-go/v4/pkg/interfaces"
	sdkModels "github.com/edgexfoundry/device-sdk-go/v4/pkg/models"
	"github.com/edgexfoundry/go-mod-core-contracts/v4/clients/logger"
	"github.com/edgexfoundry/go-mod-core-contracts/v4/common"
	"github.com/edgexfoundry/go-mod-core-contracts/v4/models"
	"tinygo.org/x/bluetooth"
)

const (
	// Device の protocols に書くキー: {"ble": {"MAC": "D5:A3:C2:06:41:25"}}
	protocolName = "ble"
	macProperty  = "MAC"
	// これより古い値は返さない(電波が届かなくなったことを EdgeX 側に伝える)
	maxAge = 5 * time.Minute
)

type latest struct {
	Measurement
	RSSI int8
	At   time.Time
}

// Driver は BLE を聞き続けて機器ごとの最新値を覚え、読み取りの要求に答える。
type Driver struct {
	lc      logger.LoggingClient
	adapter *bluetooth.Adapter

	mu     sync.Mutex
	values map[string]latest // キーは大文字の MAC
}

func (d *Driver) Initialize(sdk interfaces.DeviceServiceSDK) error {
	d.lc = sdk.LoggingClient()
	d.values = make(map[string]latest)
	d.adapter = bluetooth.DefaultAdapter
	if err := d.adapter.Enable(); err != nil {
		return fmt.Errorf("Bluetooth アダプターを使えない: %w", err)
	}
	return nil
}

func (d *Driver) Start() error {
	go func() {
		d.lc.Info("BLE アドバタイズの受信を始める")
		if err := d.adapter.Scan(d.onAdvertisement); err != nil {
			d.lc.Errorf("BLE の受信が止まった: %v", err)
		}
	}()
	return nil
}

func (d *Driver) Stop(force bool) error {
	// 起動の途中で止められると、Initialize より先にここへ来る
	if d.adapter == nil {
		return nil
	}
	return d.adapter.StopScan()
}

func (d *Driver) onAdvertisement(_ *bluetooth.Adapter, result bluetooth.ScanResult) {
	var mfr, svc []byte
	for _, e := range result.ManufacturerData() {
		if e.CompanyID == switchBotCompanyID {
			mfr = e.Data
		}
	}
	if mfr == nil {
		return
	}
	for _, e := range result.ServiceData() {
		if e.UUID == bluetooth.New16BitUUID(switchBotService) {
			svc = e.Data
		}
	}
	m, ok := decode(mfr, svc)
	if !ok {
		return
	}

	d.mu.Lock()
	defer d.mu.Unlock()
	// 電池残量は届かない回があるので、最後に届いた値を引き継ぐ
	if prev, seen := d.values[m.MAC]; seen && !m.HasBattery {
		m.Battery, m.HasBattery = prev.Battery, prev.HasBattery
	}
	if _, seen := d.values[m.MAC]; !seen {
		d.lc.Infof("温湿度計を見つけた: %s", m.MAC)
	}
	d.values[m.MAC] = latest{Measurement: m, RSSI: int8(result.RSSI), At: time.Now()}
}

func (d *Driver) HandleReadCommands(deviceName string, protocols map[string]models.ProtocolProperties, reqs []sdkModels.CommandRequest) ([]*sdkModels.CommandValue, error) {
	mac, err := macOf(protocols)
	if err != nil {
		return nil, err
	}
	d.mu.Lock()
	v, seen := d.values[mac]
	d.mu.Unlock()
	if !seen {
		return nil, fmt.Errorf("%s (%s) の電波をまだ受信していない", deviceName, mac)
	}
	if age := time.Since(v.At); age > maxAge {
		return nil, fmt.Errorf("%s (%s) の電波が %s 届いていない", deviceName, mac, age.Round(time.Second))
	}

	res := make([]*sdkModels.CommandValue, 0, len(reqs))
	for _, req := range reqs {
		var cv *sdkModels.CommandValue
		switch req.DeviceResourceName {
		case "temperature":
			cv, err = sdkModels.NewCommandValue(req.DeviceResourceName, common.ValueTypeFloat32, v.Temperature)
		case "humidity":
			cv, err = sdkModels.NewCommandValue(req.DeviceResourceName, common.ValueTypeUint8, v.Humidity)
		case "battery":
			if !v.HasBattery {
				return nil, fmt.Errorf("%s の電池残量をまだ受信していない", deviceName)
			}
			cv, err = sdkModels.NewCommandValue(req.DeviceResourceName, common.ValueTypeUint8, v.Battery)
		case "rssi":
			cv, err = sdkModels.NewCommandValue(req.DeviceResourceName, common.ValueTypeInt8, v.RSSI)
		default:
			return nil, fmt.Errorf("知らない項目: %s", req.DeviceResourceName)
		}
		if err != nil {
			return nil, err
		}
		cv.Origin = v.At.UnixNano()
		res = append(res, cv)
	}
	return res, nil
}

func (d *Driver) HandleWriteCommands(deviceName string, _ map[string]models.ProtocolProperties, _ []sdkModels.CommandRequest, _ []*sdkModels.CommandValue) error {
	return fmt.Errorf("%s は読み取り専用", deviceName)
}

func (d *Driver) ValidateDevice(device models.Device) error {
	_, err := macOf(device.Protocols)
	return err
}

func (d *Driver) AddDevice(deviceName string, protocols map[string]models.ProtocolProperties, _ models.AdminState) error {
	mac, _ := macOf(protocols)
	d.lc.Infof("Device が登録された: %s (%s)", deviceName, mac)
	return nil
}

func (d *Driver) UpdateDevice(string, map[string]models.ProtocolProperties, models.AdminState) error {
	return nil
}

func (d *Driver) RemoveDevice(string, map[string]models.ProtocolProperties) error {
	return nil
}

func (d *Driver) Discover() error {
	return fmt.Errorf("自動検出は実装していない")
}

func macOf(protocols map[string]models.ProtocolProperties) (string, error) {
	props, ok := protocols[protocolName]
	if !ok {
		return "", fmt.Errorf("protocols に %q が無い", protocolName)
	}
	mac, ok := props[macProperty].(string)
	if !ok || mac == "" {
		return "", fmt.Errorf("protocols.%s.%s が無い", protocolName, macProperty)
	}
	return strings.ToUpper(mac), nil
}
