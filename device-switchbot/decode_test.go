package main

import "testing"

func TestDecode(t *testing.T) {
	mac := []byte{0xD5, 0xA3, 0xC2, 0x06, 0x41, 0x25}
	mfr := func(frac, whole, hum byte) []byte {
		return append(append([]byte{}, mac...), 0x10, 0x02, frac, whole, hum, 0x00)
	}

	t.Run("正の温度と電池残量", func(t *testing.T) {
		m, ok := decode(mfr(0x03, 0x80|21, 55), []byte{'w', 0x00, 0x80 | 87})
		if !ok {
			t.Fatal("解読できるはず")
		}
		want := Measurement{MAC: "D5:A3:C2:06:41:25", Temperature: 21.3, Humidity: 55, Battery: 87, HasBattery: true}
		if m != want {
			t.Errorf("got %+v, want %+v", m, want)
		}
	})

	t.Run("符号ビットが 0 なら負", func(t *testing.T) {
		m, _ := decode(mfr(0x05, 2, 40), nil)
		if m.Temperature != -2.5 {
			t.Errorf("got %v, want -2.5", m.Temperature)
		}
	})

	t.Run("サービスデータが無い回は電池残量なし", func(t *testing.T) {
		m, ok := decode(mfr(0x00, 0x80|5, 60), nil)
		if !ok || m.HasBattery {
			t.Errorf("got ok=%v HasBattery=%v", ok, m.HasBattery)
		}
	})

	t.Run("別の機種は対象外", func(t *testing.T) {
		if _, ok := decode(mfr(0x00, 0x80|5, 60), []byte{'T', 0x00, 0x64}); ok {
			t.Error("機種コードが違うので解読しないはず")
		}
	})

	t.Run("短いメーカーデータは対象外", func(t *testing.T) {
		if _, ok := decode(mac, nil); ok {
			t.Error("長さが足りないので解読しないはず")
		}
	})
}
