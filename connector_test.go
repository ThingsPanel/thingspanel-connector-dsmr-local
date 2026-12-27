package main

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gorilla/websocket"
	sdk "github.com/thingspanel/device-connector-sdk-go"
)

const synthetic = "/TEST5P1\r\n\r\n0-0:96.1.1(544553542D4D455445522D3031)\r\n1-0:1.7.0(00.125*kW)\r\n1-0:2.7.0(00.250*kW)\r\n1-0:1.8.1(001.500*kWh)\r\n1-0:1.8.2(002.000*kWh)\r\n1-0:2.8.1(000.000*kWh)\r\n1-0:31.7.0(000*A)\r\n1-0:32.7.0(230.1*V)\r\n1-0:21.7.0(00.125*kW)\r\n1-0:22.7.0(00.250*kW)\r\n!"

func wire(body string) string { return fmt.Sprintf("%s%04X\r\n", body, crc([]byte(body))) }
func allowLoop(t *testing.T) []*net.IPNet {
	t.Helper()
	a, e := parseCIDRs("", false)
	if e != nil {
		t.Fatal(e)
	}
	return a
}
func check(t *testing.T, s sample) {
	t.Helper()
	for k, v := range map[string]float64{"power_import_w": 125, "power_export_w": 250, "power_net_w": -125, "energy_import_kwh": 3.5, "energy_export_t1_kwh": 0, "current_l1_a": 0, "voltage_l1_v": 230.1, "power_net_l1_w": -125} {
		if s.values[k] != v {
			t.Fatalf("%s=%v want %v", k, s.values[k], v)
		}
	}
	for _, k := range []string{"energy_export_kwh", "voltage_l2_v", "power_net_l2_w"} {
		if _, ok := s.values[k]; ok {
			t.Fatalf("invented incomplete field %s", k)
		}
	}
	if !strings.HasPrefix(s.remoteID, "p1-") || len(s.remoteID) != 35 || time.Since(s.observed) > time.Minute {
		t.Fatal("invalid ID/time")
	}
}
func TestCRCAndMapping(t *testing.T) {
	if crc([]byte("123456789")) != 0xbb3d {
		t.Fatal("CRC standard vector mismatch")
	}
	stream := "garbage\n" + synthetic + "0000\r\n" + wire(synthetic)
	s, e := readFrame(bufio.NewReader(strings.NewReader(stream)), "first")
	if e != nil {
		t.Fatal(e)
	}
	check(t, s)
	s2, e := readFrame(bufio.NewReader(strings.NewReader(wire(synthetic))), "other")
	if e != nil || s2.remoteID != s.remoteID {
		t.Fatal("meter identity should be stable across transports")
	}
	for _, bad := range []string{strings.Replace(synthetic, "00.125*kW", "00.125*W", 1), strings.Replace(synthetic, "00.125*kW", "NaN*kW", 1), strings.Replace(synthetic, "!", "1-0:1.7.0(999*kW)\r\n!", 1)} {
		if _, e := readFrame(bufio.NewReader(strings.NewReader(wire(bad))), "x"); e == nil {
			t.Fatal("bad known register unexpectedly accepted")
		}
	}
	if _, e := readFrame(bufio.NewReader(strings.NewReader(synthetic+"0000\r\n")), "x"); e == nil {
		t.Fatal("bad CRC accepted")
	}
	if _, e := readFrame(bufio.NewReader(strings.NewReader("/"+strings.Repeat("x", maxFrame))), "x"); e == nil {
		t.Fatal("oversized frame accepted")
	}
}
func tcpGateway(t *testing.T, fail *atomic.Bool) (string, int, func()) {
	t.Helper()
	l, e := net.Listen("tcp", "127.0.0.1:0")
	if e != nil {
		t.Fatal(e)
	}
	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		for {
			c, e := l.Accept()
			if e != nil {
				return
			}
			wg.Add(1)
			go func() {
				defer wg.Done()
				defer c.Close()
				if fail != nil && fail.Load() {
					return
				}
				w := wire(synthetic)
				_, _ = io.WriteString(c, w[:13])
				_, _ = io.WriteString(c, w[13:])
			}()
		}
	}()
	a := l.Addr().(*net.TCPAddr)
	return a.IP.String(), a.Port, func() { l.Close(); wg.Wait() }
}
func TestTCPReplay(t *testing.T) {
	host, port, close := tcpGateway(t, nil)
	defer close()
	c, e := parseConfig(map[string]any{"host": host, "port": port})
	if e != nil {
		t.Fatal(e)
	}
	s, e := collect(context.Background(), c, allowLoop(t))
	if e != nil {
		t.Fatal(e)
	}
	check(t, s)
	deny, _ := parseCIDRs("192.0.2.10/32", true)
	if _, e := collect(context.Background(), c, deny); e == nil {
		t.Fatal("allowlist bypass")
	}
	if _, e := parseCIDRs("0.0.0.0/0", true); e == nil {
		t.Fatal("open allowlist")
	}
	if _, e := parseCIDRs("", true); e == nil {
		t.Fatal("managed startup accepted without allowlist")
	}
}
func TestHomeyWebsocketReplay(t *testing.T) {
	u := websocket.Upgrader{}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/ws" {
			http.NotFound(w, r)
			return
		}
		c, e := u.Upgrade(w, r, nil)
		if e != nil {
			return
		}
		defer c.Close()
		v := wire(synthetic)
		_ = c.WriteMessage(websocket.TextMessage, []byte(v[:37]))
		_ = c.WriteMessage(websocket.BinaryMessage, []byte(v[37:]))
	}))
	defer server.Close()
	parsed, _ := url.Parse(server.URL)
	host, portStr, _ := net.SplitHostPort(parsed.Host)
	port, _ := strconv.Atoi(portStr)
	c, e := parseConfig(map[string]any{"host": host, "port": port, "transport": "ws"})
	if e != nil {
		t.Fatal(e)
	}
	s, e := collect(context.Background(), c, allowLoop(t))
	if e != nil {
		t.Fatal(e)
	}
	check(t, s)
}
func TestSDKDiscoveryAndForm(t *testing.T) {
	host, port, close := tcpGateway(t, nil)
	defer close()
	h := newHandler(sdk.ConnectorInfo{}, allowLoop(t))
	defer h.clearBindings()
	server := httptest.NewServer(sdk.NewServer(sdk.ConnectorInfo{ServiceIdentifier: "dsmr-local", InstanceID: "test"}, h))
	defer server.Close()
	get := func(path string) string {
		r, e := http.Get(server.URL + path)
		if e != nil {
			t.Fatal(e)
		}
		defer r.Body.Close()
		b, e := io.ReadAll(r.Body)
		if e != nil {
			t.Fatal(e)
		}
		return string(b)
	}
	if !strings.Contains(get("/health"), "ok") || !strings.Contains(get("/api/v1/form/config"), "transport") || !strings.Contains(get("/api/v1/form/config?form_type=CFG"), "remote_id") {
		t.Fatal("SDK health/form")
	}
	voucher := marshal(map[string]any{"host": host, "port": port, "private_demo": "secret-never-return"})
	result, err := h.ListDevices(context.Background(), sdk.DeviceListRequest{Voucher: voucher, Page: 1})
	if err != nil || len(result.List) != 1 {
		t.Fatalf("discovery failed: %v", err)
	}
	device := result.List[0]
	var identity map[string]string
	if err := json.Unmarshal([]byte(device.ProtocolConfig), &identity); err != nil || identity["device_number"] != device.DeviceNumber || identity["remote_id"] != device.DeviceNumber {
		t.Fatal("v1.4.10 external discovery identity must match exact original device_number")
	}
	discovered := get("/api/v1/plugin/device/list?voucher=" + url.QueryEscape(voucher) + "&page=1")
	if !strings.Contains(discovered, "remote_id") || strings.Contains(discovered, "secret-never-return") || strings.Contains(discovered, "54455354") {
		t.Fatal("discovery missing or leaked values")
	}
	if strings.Contains(get("/api/v1/plugin/device/list?voucher="+url.QueryEscape(voucher)+"&page=2"), "device_name") {
		t.Fatal("pagination")
	}
	r, e := http.Post(server.URL+"/api/v1/device/command", "application/json", strings.NewReader(`{"device_id":"test","command":{"set":1}}`))
	if e != nil {
		t.Fatal(e)
	}
	defer r.Body.Close()
	if r.StatusCode < 300 {
		t.Fatal("readonly command accepted")
	}
}

type event struct {
	id, token string
	online    bool
}

func expect(t *testing.T, events <-chan event, token string, online bool) {
	t.Helper()
	select {
	case got := <-events:
		if got.id != "bound" || got.token != token || got.online != online {
			t.Fatalf("unexpected event: %+v", got)
		}
	case <-time.After(6 * time.Second):
		t.Fatal("missing lifecycle event")
	}
}
func TestMockPlatformLifecycle(t *testing.T) {
	var fail atomic.Bool
	host, port, close := tcpGateway(t, &fail)
	defer close()
	cfg := map[string]any{"host": host, "port": port, "interval_seconds": 1, "timeout_seconds": 1}
	c, e := parseConfig(cfg)
	if e != nil {
		t.Fatal(e)
	}
	s, e := collect(context.Background(), c, allowLoop(t))
	if e != nil {
		t.Fatal(e)
	}
	var mu sync.Mutex
	token := "device-A"
	present := true
	platform := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer runtime-only" || r.URL.Path != "/api/v1/plugin/service/access/list" {
			w.WriteHeader(403)
			return
		}
		mu.Lock()
		defer mu.Unlock()
		devices := []map[string]any{}
		if present {
			devices = append(devices, map[string]any{"id": "bound", "device_number": "svc-namespaced-platform-number", "protocol_config": map[string]any{"remote_id": s.remoteID, "device_number": s.remoteID, "host": "169.254.169.254"}, "voucher": map[string]any{"username": token}})
		}
		_ = json.NewEncoder(w).Encode(map[string]any{"data": []map[string]any{{"voucher": cfg, "devices": devices}}})
	}))
	defer platform.Close()
	info := sdk.ConnectorInfo{ServiceIdentifier: "dsmr-local", RuntimeToken: "runtime-only", BackendURL: platform.URL}
	h := newHandler(info, allowLoop(t))
	defer h.clearBindings()
	client := sdk.NewPlatformClient(info, nil)
	events := make(chan event, 20)
	h.sink = func(id, token string, s *sample) error { events <- event{id, token, s != nil}; return nil }
	if e := reconcileOnce(context.Background(), client, h); e != nil {
		t.Fatal(e)
	}
	bound, _ := h.snapshot()
	if value(bound["bound"], "device_number") != s.remoteID || value(bound["bound"], "remote_id") != s.remoteID {
		t.Fatal("platform namespaced number replaced original meter identity")
	}
	expect(t, events, "device-A", true)
	fail.Store(true)
	expect(t, events, "device-A", false)
	fail.Store(false)
	expect(t, events, "device-A", true)
	mu.Lock()
	token = "device-B"
	mu.Unlock()
	if e := reconcileOnce(context.Background(), client, h); e != nil {
		t.Fatal(e)
	}
	expect(t, events, "device-B", true)
	mu.Lock()
	present = false
	mu.Unlock()
	if e := reconcileOnce(context.Background(), client, h); e != nil {
		t.Fatal(e)
	}
	if b, _ := h.snapshot(); len(b) != 0 {
		t.Fatal("binding left after unbind")
	}
	select {
	case <-events:
		t.Fatal("worker published after unbind")
	case <-time.After(1100 * time.Millisecond):
	}
}
